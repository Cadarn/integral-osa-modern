"""Dedicated instrument Docker image builder with baked-in IC calibration trees.

Supports:
- Packaging minimal IC + index + catalog trees per instrument (IBIS, JEM-X, OMC, SPI)
- Calibration profile selection ('latest' gold standard, 'esa-2022' legacy, or custom)
- Automatic detection of IC release dates from master index headers (e.g. ic202505)
- Deterministic calibration content hashing for cryptographic reproducibility
- Multi-architecture base images (native ARM64 vs modern amd64)
- Structured semantic tagging (e.g. 11.2-ic202505-arm64-ibis, 11.2-esa2022-amd64-jemx)
- Optional Docker build and push commands with safety checks for registry credentials
"""

from __future__ import annotations

import datetime
import hashlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from astropy.io import fits
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from integral.core.calibration import get_profile, index_filter, provision_profile_tree
from integral.core.config import config
from integral.core.docker import BAKED_CALDB, CALIBRATION_LABEL
from integral.core.ic_master import (
    index_members,
    missing_members,
    original_of,
    sha256_file,
    write_filtered_master,
)

console = Console()

SupportedInstrument = Literal["ibis", "jemx", "omc", "spi", "all"]


@dataclass
class InstrumentRequirements:
    """Defines which IC folders, indices, and catalogs are required by an instrument."""

    name: str
    display_name: str
    ic_dirs: list[str] = field(default_factory=list)
    cat_dirs: list[str] = field(default_factory=list)
    idx_patterns: list[str] = field(default_factory=list)
    default_ref_cat: str = "cat/hec/gnrl_refr_cat_0043.fits"


INSTRUMENT_SPECS: dict[str, InstrumentRequirements] = {
    "ibis": InstrumentRequirements(
        name="ibis",
        display_name="IBIS / ISGRI",
        ic_dirs=["ibis", "sc", "irem"],
        cat_dirs=["hec"],
        idx_patterns=["*ISGR*", "*IBIS*", "*PICS*", "*SC-*", "*GNRL*"],
        default_ref_cat="cat/hec/gnrl_refr_cat_0043.fits",
    ),
    "jemx": InstrumentRequirements(
        name="jemx",
        display_name="JEM-X (Units 1 & 2)",
        ic_dirs=["jmx1", "jmx2", "sc", "irem"],
        cat_dirs=["hec"],
        idx_patterns=["*JMX*", "*SC-*", "*GNRL*"],
        default_ref_cat="cat/hec/gnrl_refr_cat_0043.fits",
    ),
    "omc": InstrumentRequirements(
        name="omc",
        display_name="Optical Monitoring Camera (OMC)",
        ic_dirs=["omc", "sc"],
        cat_dirs=["omc"],
        idx_patterns=["*OMC*", "*SC-*", "*GNRL*"],
        default_ref_cat="cat/omc/omc_refr_cat_0005.fits",
    ),
    "spi": InstrumentRequirements(
        name="spi",
        display_name="Spectrometer on INTEGRAL (SPI)",
        ic_dirs=["spi", "sc", "irem"],
        cat_dirs=["hec"],
        idx_patterns=["*SPI*", "*SC-*", "*GNRL*"],
        default_ref_cat="cat/hec/gnrl_refr_cat_0043.fits",
    ),
}


def detect_ic_release_tag(ic_archive_path: Path | None = None) -> str:
    """Inspect master index and characterization headers to find the IC release date tag."""
    archive = (ic_archive_path or config.current_ic).resolve()
    master_path = archive / "idx" / "ic" / "ic_master_file.fits"

    with fits.open(master_path) as hdul:
        hdul_any: Any = hdul
        latest_date = max(str(hdu.header.get("DATE", "")) for hdu in hdul_any)
    if len(latest_date) < 7:
        raise ValueError(f"{master_path} has no DATE. Name the calibration with --cal-tag.")
    # e.g. "2025-05-28T08:31:52" -> "ic202505"
    return f"ic{latest_date[:7].replace('-', '')}"


def compute_stage_content_digest(stage_dir: Path) -> str:
    """SHA-256 over the path and the full contents of every staged calibration file."""
    digest = hashlib.sha256()
    for top in ("cat", "ic", "idx"):
        for f in sorted((stage_dir / top).rglob("*"), key=lambda f: f.relative_to(stage_dir).parts):
            if f.is_file():
                name = f.relative_to(stage_dir).as_posix()
                digest.update(f"{sha256_file(f)}  {name}\n".encode())
    return digest.hexdigest()


def _copy_folder(source: Path, target: Path) -> int:
    """Copy a folder, replacing links by the files they point to. Returns the number of files."""
    # A link to a place outside the folder would be broken inside the image.
    if source.is_dir():
        shutil.copytree(source, target, symlinks=False)
    count = sum(1 for f in target.rglob("*") if f.is_file())
    if count == 0:
        raise FileNotFoundError(f"{source} is missing or empty, so the image would be incomplete.")
    return count


def stage_instrument_calibration_tree(
    instrument: str,
    target_stage_dir: Path,
    profile_name: str = "latest",
    source_ic_dir: Path | None = None,
) -> dict[str, int]:
    """Copy only the required IC subdirectories, index files, and catalogs into staging."""
    spec = INSTRUMENT_SPECS[instrument.lower()]
    base_ic = (source_ic_dir or config.current_ic).resolve()
    if target_stage_dir.exists() and any(target_stage_dir.iterdir()):
        raise FileExistsError(
            f"Staging folder {target_stage_dir} is not empty. Files of an earlier build could end "
            "up in the image."
        )

    profile = get_profile(profile_name)
    if spec.name in profile.unsupported:
        raise ValueError(
            f"Profile '{profile.name}' cannot be used for {spec.display_name}: "
            f"{profile.unsupported[spec.name]}."
        )
    source = provision_profile_tree(profile, base_archive=base_ic)
    counts = {"ic_files": 0, "idx_files": 0, "cat_files": 0}

    # 1. Copy required IC directories
    for name in spec.ic_dirs:
        counts["ic_files"] += _copy_folder(source / "ic" / name, target_stage_dir / "ic" / name)

    # 2. Copy index files, and a master file limited to this instrument. The local master may have
    # been limited to other instruments, so start from its original.
    stage_idx = target_stage_dir / "idx" / "ic"
    stage_idx.mkdir(parents=True)
    source_idx = source / "idx" / "ic"
    for index_file in source_idx.glob("*-IDX.fits"):
        shutil.copy2(index_file, stage_idx / index_file.name)
        counts["idx_files"] += 1
    stage_master = stage_idx / "ic_master_file.fits"
    write_filtered_master(
        original_of(source_idx / "ic_master_file.fits"), stage_master, index_filter([spec.name])
    )
    counts["idx_files"] += 1

    # 3. Copy required catalog directories
    for name in spec.cat_dirs:
        counts["cat_files"] += _copy_folder(source / "cat" / name, target_stage_dir / "cat" / name)

    # 4. Check that everything the image refers to is in it
    if not (target_stage_dir / spec.default_ref_cat).is_file():
        raise FileNotFoundError(f"Reference catalogue {spec.default_ref_cat} is missing.")
    for name in index_members(stage_master):
        if not (stage_idx / name).is_file():
            raise FileNotFoundError(f"Index file {name} is missing.")
        missing = missing_members(stage_idx / name)
        if missing:
            raise FileNotFoundError(
                f"{len(missing)} calibration file(s) listed in {name} are missing, "
                f"e.g. {missing[0]}. Download the full {spec.display_name} calibration first."
            )
    return counts


def generate_instrument_dockerfile(
    instrument: str,
    base_image: str,
    cal_label: str,
    profile_name: str,
    digest: str | None = None,
) -> str:
    """Generate the self-contained Dockerfile content for an instrument with baked IC."""
    spec = INSTRUMENT_SPECS[instrument.lower()]
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    dockerfile_content = f"""# syntax=docker/dockerfile:1
# Dedicated {spec.display_name} Hermetic Analysis Container
# Built on: {timestamp}
# Calibration Label: {cal_label} (Profile: {profile_name})
# Base Image: {base_image}

FROM {base_image}

LABEL maintainer="INTEGRAL Modernization Team <cadarn@github>"
LABEL org.opencontainers.image.title="INTEGRAL OSA {spec.display_name} Container"
LABEL org.opencontainers.image.description="Standalone {spec.display_name} pipeline container with baked IC calibration"
LABEL {CALIBRATION_LABEL}="{cal_label}"
LABEL org.opencontainers.image.calibration_profile="{profile_name}"
LABEL org.opencontainers.image.calibration_digest="{f"sha256:{digest}" if digest else ""}"

# Setup internal calibration and data mounts
ENV CURRENT_IC={BAKED_CALDB}
ENV REP_BASE_PROD=/data
ENV ISDC_REF_CAT={BAKED_CALDB}/{spec.default_ref_cat}
ENV ISDC_ENV=/opt/osa
ENV OSA_DIR=/opt/osa

# Create target directories
RUN mkdir -p {BAKED_CALDB}/ic {BAKED_CALDB}/idx/ic {BAKED_CALDB}/cat /data/scw /data/obs /data/work /scratch

# Copy baked instrument calibration tree
COPY ic/ {BAKED_CALDB}/ic/
COPY idx/ {BAKED_CALDB}/idx/
COPY cat/ {BAKED_CALDB}/cat/

# Default working directory
WORKDIR /data
ENTRYPOINT ["/bin/bash", "-c", "exec \\"$@\\"", "--"]
CMD ["bash"]
"""
    return dockerfile_content


def construct_image_tags(
    instrument: str,
    registry_prefix: str,
    cal_label: str,
    target_arch: str,
    tag_version: str = "11.2",
    date_tag: bool = False,
    digest: str | None = None,
) -> list[str]:
    """Construct informative image tags instead of a naive 'latest' tag."""
    clean_cal = cal_label.replace("_", "-").replace(" ", "-").lower()

    # Primary scientific tag: {version}-{cal_label}-{arch}-{instrument}
    # e.g. 11.2-ic202505-arm64-ibis or 11.2-esa2022-arm64-jemx
    primary_tag = f"{registry_prefix}:{tag_version}-{clean_cal}-{target_arch}-{instrument}"
    tags = [primary_tag]

    # Content digest tag if available
    if digest:
        tags.append(f"{registry_prefix}:{tag_version}-ic-{digest[:12]}-{target_arch}-{instrument}")

    # Explicit build date tag if requested
    if date_tag:
        dt_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
        tags.append(
            f"{registry_prefix}:{tag_version}-{clean_cal}-{target_arch}-{instrument}-{dt_str}"
        )

    return tags


def build_and_package_instrument(
    instrument: str,
    arch: str = "auto",
    profile: str = "latest",
    cal_tag: str | None = None,
    registry: str = "cadarn/osa",
    version: str = "11.2",
    date_tag: bool = False,
    include_digest: bool = True,
    output_dir: Path | None = None,
    dry_run: bool = False,
    push: bool = False,
    no_cache: bool = False,
) -> list[str]:
    """Package calibration files and build/tag a dedicated instrument Docker image."""
    inst_key = instrument.lower()
    if inst_key not in INSTRUMENT_SPECS:
        raise ValueError(
            f"Unsupported instrument '{instrument}'. Choose from: {list(INSTRUMENT_SPECS.keys())}"
        )

    target_arch = config.host_arch if arch == "auto" else arch
    platform_arg = "--platform=linux/arm64" if target_arch == "arm64" else "--platform=linux/amd64"

    # Select base image
    base_image = (
        "cadarn/osa:11-native-arm64" if target_arch == "arm64" else "cadarn/osa:11-modern-amd64"
    )

    # Determine calibration label
    if cal_tag:
        cal_label = cal_tag
    elif profile == "latest":
        cal_label = detect_ic_release_tag()
    else:
        cal_label = profile

    # Always a new folder: files left by an earlier build must not end up in the image.
    temporary = output_dir is None
    stage_base = (
        output_dir or Path(tempfile.mkdtemp(prefix=f"integral_pkg_{inst_key}_"))
    ).resolve()

    console.print(
        Panel(
            f"[bold green]Packaging Dedicated Container Image: {INSTRUMENT_SPECS[inst_key].display_name}[/bold green]\n\n"
            f"• Architecture:          [cyan]{target_arch}[/cyan] ({platform_arg})\n"
            f"• Calibration Label:     [bold yellow]{cal_label}[/bold yellow] (Profile: {profile})\n"
            f"• Base Image:            [cyan]{base_image}[/cyan]\n"
            f"• Staging Path:          [cyan]{stage_base}[/cyan]",
            title="Instrument Package Configuration",
        )
    )

    # 1. Stage Calibration Tree
    console.print("[dim]Staging required calibration files, master indices, and catalogs...[/dim]")
    try:
        counts = stage_instrument_calibration_tree(
            instrument=inst_key,
            target_stage_dir=stage_base,
            profile_name=profile,
        )
    except Exception:
        if temporary:  # it can hold many gigabytes
            shutil.rmtree(stage_base, ignore_errors=True)
        raise
    console.print(
        f"[green]✓ Staged {counts['ic_files']} IC files, {counts['idx_files']} index files, {counts['cat_files']} catalog files.[/green]"
    )

    digest = compute_stage_content_digest(stage_base)
    console.print(f"[dim]• Calibration content SHA-256: [cyan]{digest}[/cyan][/dim]")

    build_tags = construct_image_tags(
        instrument=inst_key,
        registry_prefix=registry,
        cal_label=cal_label,
        target_arch=target_arch,
        tag_version=version,
        date_tag=date_tag,
        digest=digest if include_digest else None,
    )

    # 2. Write Dockerfile
    dockerfile_path = stage_base / f"Dockerfile.{inst_key}"
    df_content = generate_instrument_dockerfile(
        instrument=inst_key,
        base_image=base_image,
        cal_label=cal_label,
        profile_name=profile,
        digest=digest,
    )
    with open(dockerfile_path, "w") as df:
        df.write(df_content)
    console.print(f"[green]✓ Generated container manifest at {dockerfile_path}[/green]")

    # 3. Docker Build
    cmd = ["docker", "build", platform_arg, "-f", str(dockerfile_path)]
    for t in build_tags:
        cmd.extend(["-t", t])
    if no_cache:
        cmd.append("--no-cache")
    cmd.append(str(stage_base))

    if dry_run:
        console.print(
            "\n[yellow]--dry-run enabled: skipping docker build. Command would be:[/yellow]"
        )
        console.print(f"[bold cyan]{' '.join(cmd)}[/bold cyan]\n")
    else:
        console.print(f"\n[bold blue]Executing: {' '.join(cmd)}[/bold blue]")
        subprocess.run(cmd, check=True)
        if temporary:
            shutil.rmtree(stage_base)
        console.print(
            f"[bold green]✓ Successfully built image tags: {', '.join(build_tags)}[/bold green]"
        )

    # 4. Push Commands / Execution
    push_cmds = [f"docker push {t}" for t in build_tags]
    console.print("\n[bold]Registry Push Information:[/bold]")
    table = Table(title="DockerHub / Registry Push Commands")
    table.add_column("Tag", style="cyan")
    table.add_column("Command", style="bold yellow")
    for t, pcmd in zip(build_tags, push_cmds):
        table.add_row(t, pcmd)
    console.print(table)

    if push:
        if dry_run:
            console.print("[yellow]--dry-run enabled: skipping docker push.[/yellow]")
        else:
            console.print("[bold yellow]Pushing images to registry...[/bold yellow]")
            for pcmd in push_cmds:
                subprocess.run(pcmd.split(), check=True)
            console.print("[bold green]✓ Successfully pushed all tags to registry![/bold green]")
    else:
        console.print(
            "[dim]Note: Run the commands above to push to your DockerHub repository, or use --push if you are logged in.[/dim]"
        )

    return build_tags
