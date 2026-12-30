"""
Docker manager for building, configuring, and launching INTEGRAL OSA container images.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from integral.core.config import config

console = Console()
# Root of a source checkout: this file is src/integral/core/docker.py. The Dockerfiles are not part
# of an installed package.
SOURCE_ROOT = Path(__file__).resolve().parents[3]

# Calibration folder inside images made by `integral docker package`, and the label that marks them.
BAKED_CALDB = "/opt/osa/caldb"
CALIBRATION_LABEL = "org.opencontainers.image.calibration_label"

docker_app = typer.Typer(help="Manage and run INTEGRAL OSA Docker container images")


@docker_app.command("build")
def build_image(
    arch: str = typer.Option(
        "auto",
        "--arch",
        "-a",
        help="Target architecture: auto, arm64 (Apple Silicon/Graviton), x86 (Intel/AMD)",
    ),
    tag: str = typer.Option("latest", "--tag", "-t", help="Tag for the built image"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Build image without using cache"),
):
    """Build the optimised INTEGRAL OSA Docker container image for local hardware."""
    project_root = SOURCE_ROOT
    docker_dir = project_root / "docker"

    if arch == "auto":
        target_arch = config.host_arch
    else:
        target_arch = arch

    if target_arch == "arm64":
        dockerfile = docker_dir / "Dockerfile.native-arm64"
        image_name = (
            f"integralsw/osa:{tag}-native-arm64"
            if tag != "latest"
            else "integralsw/osa:11-native-arm64"
        )
        platform_arg = "--platform=linux/arm64"
    else:
        dockerfile = docker_dir / "Dockerfile.modern"
        image_name = (
            f"integralsw/osa:{tag}-modern-amd64"
            if tag != "latest"
            else "integralsw/osa:11-modern-amd64"
        )
        platform_arg = "--platform=linux/amd64"

    if not dockerfile.is_file():
        console.print(
            f"[bold red]Error: {dockerfile} not found. `integral docker build` needs a source "
            "checkout of the repository.[/bold red]"
        )
        raise typer.Exit(code=1)

    console.print(
        Panel(
            f"[bold green]Building INTEGRAL OSA Container Image[/bold green]\n\n"
            f"• Architecture: [cyan]{target_arch}[/cyan] ({platform_arg})\n"
            f"• Dockerfile:   [cyan]{dockerfile.name}[/cyan]\n"
            f"• Image Tag:    [cyan]{image_name}[/cyan]\n"
            f"• Python env:   [cyan]uv virtualenv (/opt/venv)[/cyan]",
            title="Docker Build Configuration",
        )
    )

    cmd = [
        "docker",
        "build",
        platform_arg,
        "-f",
        str(dockerfile),
        "-t",
        image_name,
        str(project_root),
    ]
    if no_cache:
        cmd.append("--no-cache")

    try:
        subprocess.run(cmd, check=True)
        console.print(f"[bold green]✓ Successfully built {image_name}[/bold green]")
        config.docker_image = image_name
        config.save()
    except subprocess.CalledProcessError as e:
        console.print(f"[bold red]✗ Docker build failed with exit code {e.returncode}[/bold red]")
        raise typer.Exit(code=e.returncode)


@dataclass(frozen=True)
class ContainerCalibration:
    """Where the calibration is inside a container: the mounted archive, or baked into the image."""

    label: str | None = None  # calibration label of a packaged image

    @property
    def root(self) -> str:
        return BAKED_CALDB if self.label else "/data"

    @property
    def master(self) -> str:
        return f"{self.root}/idx/ic/ic_master_file.fits"

    @property
    def description(self) -> str:
        if self.label:
            return f"{self.label}, packaged in the image"
        return f"local archive {config.current_ic}"

    def path(self, container_path: str) -> str:
        """Translate a /data/... calibration or catalogue path to this container."""
        return self.root + container_path.removeprefix("/data") if self.label else container_path


def _platform_flag(image: str) -> str:
    if "arm64" in image or "apple-silicon" in image:
        return "--platform=linux/arm64"
    return "--platform=linux/amd64"


def container_calibration(image: str) -> ContainerCalibration:
    """Find out whether an image brings its own calibration, pulling it first if necessary."""
    inspect = ["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", image]
    try:
        result = subprocess.run(inspect, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            console.print(f"[dim]Image {image} is not available locally, pulling it...[/dim]")
            subprocess.run(["docker", "pull", _platform_flag(image), image], check=True)
            result = subprocess.run(inspect, capture_output=True, text=True, check=True)
        labels = json.loads(result.stdout) or {}
    except (OSError, subprocess.CalledProcessError, ValueError) as err:
        raise RuntimeError(f"Cannot inspect Docker image {image}: {err}") from err
    return ContainerCalibration(labels.get(CALIBRATION_LABEL) or None)


def find_symlink_targets(base_path: Path) -> set[Path]:
    """Find all unique external parent directories targeted by symlinks."""
    targets: set[Path] = set()
    if not base_path.exists():
        return targets

    for p in base_path.rglob("*"):
        if p.is_symlink():
            try:
                resolved = p.resolve()
                if resolved.exists():
                    targets.add(resolved.parent)
                    targets.add(resolved.parents[1])
            except Exception as e:
                console.print(
                    f"[dim yellow]Warning: could not resolve symlink {p}: {e}[/dim yellow]"
                )
    return targets


@docker_app.command("run")
def run_container(
    command: str | None = typer.Argument(None, help="Command to run inside the container"),
    image: str | None = typer.Option(None, "--image", "-i", help="Docker image override"),
    workdir: Path | None = typer.Option(
        None, "--workdir", "-w", help="Host directory to mount as /home/integral"
    ),
    gui: bool = typer.Option(False, "--gui", "-g", help="Enable X11 GUI forwarding"),
):
    """Launch the INTEGRAL OSA container with local data mounts and correct UID/GID."""
    chosen_image = image if (image and isinstance(image, str)) else config.docker_image
    data_path = config.rep_base_prod.resolve()
    ic_path = config.current_ic.resolve()
    target_workdir = (workdir if (workdir and isinstance(workdir, Path)) else Path.cwd()).resolve()

    target_workdir.mkdir(parents=True, exist_ok=True)
    pfiles_dir = target_workdir / "pfiles"
    pfiles_dir.mkdir(parents=True, exist_ok=True)

    uid = os.getuid()
    gid = os.getgid()

    try:
        calibration = container_calibration(chosen_image)
    except RuntimeError as err:
        console.print(f"[bold red]Error: {err}[/bold red]")
        raise typer.Exit(code=1)

    docker_args = [
        "docker",
        "run",
        "--rm",
        _platform_flag(chosen_image),
        "--user",
        f"{uid}:{gid}",
        "-v",
        f"{target_workdir}:/home/integral",
    ]

    # Mount Data paths
    if (data_path / "scw").exists():
        docker_args.extend(["-v", f"{data_path / 'scw'}:/data/scw:ro"])
    if (data_path / "aux").exists():
        docker_args.extend(["-v", f"{data_path / 'aux'}:/data/aux:ro"])
    # A packaged image has its own calibration. Mounting the local one as well would hide mistakes.
    if not calibration.label:
        if (ic_path / "ic").exists():
            docker_args.extend(["-v", f"{ic_path / 'ic'}:/data/ic:ro"])
        if (ic_path / "idx").exists():
            docker_args.extend(["-v", f"{ic_path / 'idx'}:/data/idx:ro"])
        if (data_path / "cat").exists():
            docker_args.extend(["-v", f"{data_path / 'cat'}:/data/cat:ro"])

    # Auto-mount symlink target trees so host symlinks resolve inside container
    symlink_parents = find_symlink_targets(data_path)
    for parent_dir in symlink_parents:
        docker_args.extend(["-v", f"{parent_dir}:{parent_dir}:ro"])

    # X11 GUI forwarding
    if gui and "DISPLAY" in os.environ:
        docker_args.extend(["-e", f"DISPLAY={os.environ['DISPLAY']}"])
        if Path("/tmp/.X11-unix").exists():
            docker_args.extend(["-v", "/tmp/.X11-unix:/tmp/.X11-unix:ro"])

    if not command:
        # Interactive session
        console.print(f"[dim]Calibration: {calibration.description}[/dim]")
        docker_args.extend(
            ["-it", chosen_image, "bash", "-c", "source /init.sh 2>/dev/null || true; exec bash"]
        )
        console.print(
            f"[bold blue]Launching interactive OSA session ({chosen_image})...[/bold blue]"
        )
        subprocess.run(docker_args, check=False)
    else:
        # Non-interactive command
        docker_args.extend(
            [chosen_image, "bash", "-c", f"source /init.sh 2>/dev/null || true; {command}"]
        )
        subprocess.run(docker_args, check=True)


@docker_app.command("status")
def docker_status():
    """Display local Docker environment status and image information."""
    table = Table(title="Docker & Architecture Status")
    table.add_column("Property", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("Host CPU Architecture", config.host_arch)
    table.add_row("Configured OSA Image", config.docker_image)
    table.add_row("Data Directory (REP_BASE_PROD)", str(config.rep_base_prod))
    table.add_row("IC Directory (CURRENT_IC)", str(config.current_ic))

    console.print(table)


@docker_app.command("package")
def package_instrument_cmd(
    instrument: str = typer.Option(
        "all",
        "--instrument",
        "-i",
        help="Target instrument to package: ibis, jemx, omc, spi, or all",
    ),
    arch: str = typer.Option(
        "auto",
        "--arch",
        "-a",
        help="Architecture: auto, arm64 (Apple Silicon/Graviton), x86 (Intel/AMD)",
    ),
    profile: str = typer.Option(
        "latest",
        "--profile",
        "-p",
        help="Calibration profile: 'latest' (local archive as it is) or 'esa-2022' (ESA test data baseline; not for SPI)",
    ),
    cal_tag: str | None = typer.Option(
        None,
        "--cal-tag",
        "-c",
        help="Explicit calibration label (e.g. ic202505, esa2022, bkg10). Defaults to detected release date.",
    ),
    registry: str = typer.Option(
        "cadarn/osa",
        "--registry",
        "-r",
        help="Docker image registry repository prefix (e.g. cadarn/osa or myuser/osa)",
    ),
    version: str = typer.Option(
        "11.2",
        "--version",
        "-v",
        help="Base OSA version prefix for tags (e.g. 11.2)",
    ),
    date_tag: bool = typer.Option(
        False,
        "--date-tag",
        help="Append an explicit YYYYMMDD build snapshot tag to the built images",
    ),
    no_digest: bool = typer.Option(
        False,
        "--no-digest",
        help="Do not append a content digest tag (hash of staged calibration files)",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Generate Dockerfiles and show build/push commands without running docker build",
    ),
    push: bool = typer.Option(
        False,
        "--push",
        help="Directly push built images to registry (requires docker login)",
    ),
    no_cache: bool = typer.Option(
        False,
        "--no-cache",
        help="Build images without using Docker layer cache",
    ),
):
    """Package dedicated instrument Docker containers with baked-in IC calibration."""
    from integral.core.image_packager import INSTRUMENT_SPECS, build_and_package_instrument

    target_instruments = (
        list(INSTRUMENT_SPECS.keys())
        if instrument.lower() in ["all", "*"]
        else [instrument.lower()]
    )

    for inst in target_instruments:
        if inst not in INSTRUMENT_SPECS:
            console.print(
                f"[bold red]Unknown instrument '{inst}'. Choose from: {list(INSTRUMENT_SPECS.keys())} or 'all'[/bold red]"
            )
            raise typer.Exit(code=1)

    for inst in target_instruments:
        try:
            build_and_package_instrument(
                instrument=inst,
                arch=arch,
                profile=profile,
                cal_tag=cal_tag,
                registry=registry,
                version=version,
                date_tag=date_tag,
                include_digest=not no_digest,
                dry_run=dry_run,
                push=push,
                no_cache=no_cache,
            )
        except (OSError, ValueError, subprocess.CalledProcessError) as err:
            console.print(f"[bold red]Error: {inst} image not packaged: {err}[/bold red]")
            raise typer.Exit(code=1)

    console.print(
        f"\n[bold green]✓ Completed packaging {len(target_instruments)} instrument container(s)![/bold green]"
    )
