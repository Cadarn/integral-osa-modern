#!/usr/bin/env uv run python
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "astropy>=6.0.0",
#     "numpy>=1.26.0",
#     "rich>=13.7.0",
#     "typer>=0.12.0",
# ]
# ///
"""
Phase B Scaling Benchmark Runner for INTEGRAL OSA Modernisation.

Automates multi-size and multi-repeat benchmark execution on Revolution 0060
data using the latest IC calibration tree and 18-60 keV energy band.
Measures wall-clock timings across Native ARM64 and Emulated x86_64, records
source detection statistics for the Crab, and dumps structured JSON results.
"""

import json
import os
import platform
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import typer
from astropy.io import fits
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from integral.core.scw import filter_pointing_scws, validate_scws_have_data

app = typer.Typer(help="Phase B Scaling Benchmark Suite")
console = Console()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Results from the earlier mixed-version runs (ARM64 11.2 vs x86 11.0) stay in benchmark_runs/phase_b.
OUTPUT_BASE = PROJECT_ROOT / "benchmark_runs" / "osa11.2"
RESULT_FILE = "result.json"

# Every variant is OSA 11.2, so timing and science differences are not version differences.
#   arm64, x86 : same upstream source, patches and compiler (docker/Dockerfile.native-arm64)
#   x86-isdc   : unmodified binaries published by ISDC
VARIANT_IMAGES = {
    "arm64": "cadarn/osa:11.2-src4-arm64",
    "x86": "cadarn/osa:11.2-src4-amd64",
    "x86-isdc": "integralsw/osa:11.2-2-g667521a3-20220403-190332-refcat-43.0-OSA11.0-67-g3ba5a1d",
}
VERSIONED_TOOLS = ("ibis_science_analysis", "ibis_isgr_energy", "ii_shadow_build", "ii_skyimage")


def docker_version() -> str:
    """Return the Docker engine version, which can affect timings."""
    cmd = ["docker", "version", "--format", "{{.Server.Version}}"]
    return subprocess.check_output(cmd, text=True).strip()


def image_identity(image: str) -> dict[str, Any]:
    """Return the immutable ID and registry digests of a local image."""
    out = subprocess.check_output(["docker", "image", "inspect", image], text=True)
    info = json.loads(out)[0]
    return {
        "id": info["Id"],
        "repo_digests": info.get("RepoDigests") or [],
        "architecture": info["Architecture"],
        "created": info["Created"],
    }


def tool_versions(log_file: Path) -> dict[str, list[str]]:
    """Read the tool versions that actually ran from an OSA common log."""
    if not log_file.exists():
        return {}
    text = log_file.read_text(errors="replace")
    return {
        tool: sorted(set(re.findall(rf"\b{tool}[ _](\d+(?:\.\d+)+)", text)))
        for tool in VERSIONED_TOOLS
    }


def timing_checks(elapsed: float, wall: float, log_file: Path) -> dict[str, Any]:
    """Flag runs interrupted by host sleep: perf_counter stops during sleep on macOS."""
    text = log_file.read_text(errors="replace") if log_file.exists() else ""
    stamps = [
        datetime.fromisoformat(t)
        for t in re.findall(r"^\w+\s+(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", text, re.MULTILINE)
    ]
    gaps = [(b - a).total_seconds() for a, b in pairwise(stamps)]
    longest = max(gaps, default=0.0)
    return {
        "wall_seconds": wall,
        "longest_log_gap_seconds": longest,
        "suspect": wall - elapsed > 2 or longest > 60,
    }


def detect_host_hardware() -> dict[str, Any]:
    """Dynamically detect host CPU model, core count, RAM, and OS."""
    os_name = platform.system()
    machine = platform.machine()
    cores = os.cpu_count() or 1
    cpu_model = "Unknown CPU"
    total_ram_gb = 0.0

    if os_name == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip()
            cpu_model = out or "Apple Silicon"
        except Exception:
            cpu_model = "Apple Silicon"
        try:
            mem_bytes = int(
                subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            )
            total_ram_gb = round(mem_bytes / (1024**3), 1)
        except (subprocess.SubprocessError, ValueError):
            total_ram_gb = 0.0
    elif os_name == "Linux":
        try:
            with open("/proc/cpuinfo") as f:
                for line in f:
                    if "model name" in line:
                        cpu_model = line.split(":", 1)[1].strip()
                        break
        except (OSError, UnicodeDecodeError):
            cpu_model = platform.processor() or "Linux x86_64"
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if "MemTotal" in line:
                        kb = int(line.split()[1])
                        total_ram_gb = round(kb / (1024**2), 1)
                        break
        except (OSError, ValueError):
            total_ram_gb = 0.0

    return {
        "cpu": cpu_model,
        "cores": cores,
        "ram_gb": total_ram_gb,
        "os": f"{os_name} {platform.release()}",
        "machine": machine,
    }


def resolve_archive_dir(override: Path | None = None) -> Path:
    """Find the science archive directory across common paths."""
    if override and override.exists():
        return override
    candidates = [
        Path.home() / "experiments" / "integral_data_archive",
        Path.home() / "science" / "integral_data_archive",
        Path.home() / "integral_data_archive",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def get_rev60_pointing_scws(archive_dir: Path | None = None) -> list[str]:
    """Retrieve all valid pointing ScWs (ending in 0010) for Rev 0060 that have event data."""
    base = resolve_archive_dir(archive_dir)
    scw_dir = base / "scw" / "0060"
    if not scw_dir.exists():
        raise FileNotFoundError(f"Revolution 0060 directory not found at {scw_dir}")

    all_ids = sorted(
        [
            d.name.split(".")[0]
            for d in scw_dir.iterdir()
            if d.is_dir() and len(d.name.split(".")[0]) == 12
        ]
    )
    pointings = filter_pointing_scws(all_ids, "0060")

    # Filter for complete ScWs with valid isgri_events.fits to prevent mosaic crashes on unobserved/aborted pointings
    valid_pointings, _dropped = validate_scws_have_data(pointings, base, instrument="IBIS")
    return valid_pointings


def extract_source_stats(mosaic_res_file: Path) -> dict[str, Any]:
    """Extract source detection significance and flux from mosaic source results table."""
    if not mosaic_res_file.exists():
        return {"detected": False, "error": "File not found"}

    try:
        with fits.open(mosaic_res_file) as hdul:
            for hdu in hdul:
                h: Any = hdu
                if h.data is not None and hasattr(h.data, "names") and "NAME" in h.data.names:
                    data = h.data
                    # First check for Crab
                    for row in data:
                        name = str(row["NAME"]).strip()
                        if "CRAB" in name.upper() or "1ES 0534+220" in name:
                            detsig = float(
                                row["DETSIG"] if "DETSIG" in data.names else row.get("DET_SIG", 0.0)
                            )
                            flux = float(np.ravel(row["FLUX"])[0]) if "FLUX" in data.names else 0.0
                            flux_err = (
                                float(np.ravel(row["FLUX_ERR"])[0])
                                if "FLUX_ERR" in data.names
                                else 0.0
                            )
                            ra = float(row["RA_OBJ"]) if "RA_OBJ" in data.names else 0.0
                            dec = float(row["DEC_OBJ"]) if "DEC_OBJ" in data.names else 0.0
                            return {
                                "detected": True,
                                "name": name,
                                "detsig": detsig,
                                "flux": flux,
                                "flux_err": flux_err,
                                "ra": ra,
                                "dec": dec,
                            }
                    # If Crab not in FOV (e.g. Galactic plane pointings), return the brightest source
                    if len(data) > 0:
                        sig_col = (
                            "DETSIG"
                            if "DETSIG" in data.names
                            else ("DET_SIG" if "DET_SIG" in data.names else None)
                        )
                        if sig_col:
                            top_idx = int(np.argmax([float(r[sig_col]) for r in data]))
                            row = data[top_idx]
                            return {
                                "detected": True,
                                "name": str(row["NAME"]).strip(),
                                "detsig": float(row[sig_col]),
                                "flux": float(np.ravel(row["FLUX"])[0])
                                if "FLUX" in data.names
                                else 0.0,
                                "flux_err": float(np.ravel(row["FLUX_ERR"])[0])
                                if "FLUX_ERR" in data.names
                                else 0.0,
                                "ra": float(row["RA_OBJ"]) if "RA_OBJ" in data.names else 0.0,
                                "dec": float(row["DEC_OBJ"]) if "DEC_OBJ" in data.names else 0.0,
                            }
    except Exception as e:
        return {"detected": False, "error": str(e)}

    return {"detected": False, "error": "No sources detected"}


def saved_result(workdir: Path, image: str) -> dict[str, Any] | None:
    """Return the saved result of a finished run, including a failed one, or None if there is none.

    A result from another image or Docker version is an error, because its timing is not comparable.
    """
    path = workdir / RESULT_FILE
    if not path.exists():
        return None
    result = json.loads(path.read_text())
    expected = {"image_id": image_identity(image)["id"], "docker_version": docker_version()}
    found = {key: result.get(key) for key in expected}
    if found != expected:
        raise typer.BadParameter(f"Cannot resume {workdir}: it used {found}, not {expected}")
    return result


def run_single_benchmark(
    scws: list[str],
    image: str,
    arch_label: str,
    run_id: str,
    workdir: Path,
    archive_dir: Path,
) -> dict[str, Any]:
    """Execute a single IBIS pipeline run and return performance and scientific metrics."""
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    scw_file = workdir / "scw.list"
    formatted = [f"{s}.001" if not s.endswith(".001") else s for s in scws]
    scw_file.write_text("\n".join(formatted) + "\n")

    og_name = "og_benchmark"
    obs_dir = workdir / "obs" / og_name
    mosaic_res = obs_dir / "isgri_mosa_res.fits"

    # In-container bash script matching production analysis pipeline
    bash_pipeline = f"""
    set -e
    ulimit -s unlimited || true
    [ -f /init.sh ] && source /init.sh 2>/dev/null || true
    [ -f /opt/osa/bin/isdc_init_env.sh ] && source /opt/osa/bin/isdc_init_env.sh 2>/dev/null || true

    export ISDC_ENV=/opt/osa
    export REP_BASE_PROD=/data
    export CFITSIO_INCLUDE_FILES=/opt/osa/templates
    export ISDC_REF_CAT="/data/cat/hec/gnrl_refr_cat_0043.fits"
    export HOME=/home/integral
    export PFILES="/home/integral/pfiles;/opt/osa/pfiles"
    mkdir -pv /home/integral/pfiles

    export COMMONSCRIPT=1
    export COMMONLOGFILE=+/home/integral/commonlog.txt
    export DISPLAY=""

    # In x86 emulation or legacy container, ensure CentOS system glibc/libstdc++ and ROOT are prioritized
    if [[ "{arch_label}" == *"x86"* ]] && [ -d /opt/osa/root ]; then
        export ROOTSYS=/opt/osa/root
        export LD_LIBRARY_PATH="/opt/osa/root/lib:/opt/osa/lib:/usr/lib64:/lib64:$LD_LIBRARY_PATH"
    fi

    cd /home/integral

    echo "=== Initialising Observation Group ({og_name}) with {len(scws)} ScWs ==="
    og_create idxSwg="scw.list" \
              instrument="IBIS" \
              ogid="{og_name}" \
              baseDir="./" \
              obsDir="obs"

    echo "=== Running ibis_science_analysis (18-60 keV, IMA2) ==="
    cd obs/{og_name}

    ibis_science_analysis \
        startLevel="COR" \
        endLevel="IMA2" \
        IBIS_II_ChanNum=1 \
        IBIS_II_E_band_min="18" \
        IBIS_II_E_band_max="60" \
        SWITCH_disableIsgri="no" \
        SWITCH_disablePICsIT="yes" \
        SWITCH_disableCompton="yes" \
        OBS1_CleanMode=1 \
        brPifThreshold=0.0 \
        CAT_refCat="/data/cat/hec/gnrl_refr_cat_0043.fits[ISGRI_FLAG>0]" \
        brSrcDOL="/data/cat/hec/gnrl_refr_cat_0043.fits[ISGRI_FLAG2==5&&ISGR_FLUX_1>100]" \
        IC_Group="/data/idx/ic/ic_master_file.fits[1]" \
        IC_Alias="OSA"

    cp -v /home/integral/commonlog.txt /home/integral/obs/{og_name}/{og_name}_run.log 2>/dev/null || true
    """

    uid = os.getuid()
    gid = os.getgid()
    platform_arg = (
        ["--platform", "linux/amd64"]
        if "x86" in arch_label.lower()
        else ["--platform", "linux/arm64"]
    )

    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "--ulimit",
        "stack=-1:-1",
        *platform_arg,
        "-u",
        f"{uid}:{gid}",
        "-v",
        f"{workdir}:/home/integral",
        "-v",
        f"{archive_dir}/scw:/data/scw:ro",
        "-v",
        f"{archive_dir}/aux:/data/aux:ro",
        "-v",
        f"{archive_dir}/ic:/data/ic:ro",
        "-v",
        f"{archive_dir}/idx:/data/idx:ro",
        "-v",
        f"{archive_dir}/cat:/data/cat:ro",
        "-e",
        "HOME=/home/integral",
        image,
        "bash",
        "-c",
        bash_pipeline,
    ]

    console.print(f"[cyan]→ Starting {arch_label} [{run_id}] with {len(scws)} ScWs...[/cyan]")
    t0, wall0 = time.perf_counter(), time.time()
    proc = subprocess.run(docker_cmd, capture_output=True, text=True, check=False)
    t_elapsed = time.perf_counter() - t0
    timing = timing_checks(t_elapsed, time.time() - wall0, workdir / "commonlog.txt")
    if timing["suspect"]:
        console.print(f"[bold yellow]Timing not usable, run stalled: {timing}[/bold yellow]")

    if proc.returncode != 0:
        console.print(
            f"[bold red]Run failed (exit code {proc.returncode}):[/bold red]\n{proc.stderr[-1000:]}"
        )
        return {
            "success": False,
            "error": proc.stderr[-2000:],
            "elapsed_seconds": t_elapsed,
            "timing_checks": timing,
            "returncode": proc.returncode,
        }

    source_data = extract_source_stats(mosaic_res)
    src_name = source_data.get("name", "Unknown")
    src_sig = source_data.get("detsig", 0.0)
    console.print(
        f"[green]✓ {arch_label} [{run_id}] completed in {t_elapsed:.2f}s "
        f"({t_elapsed / len(scws):.2f}s/ScW) | {src_name}: {src_sig:.2f}σ[/green]"
    )

    return {
        "success": True,
        "arch": arch_label,
        "image": image,
        "scw_count": len(scws),
        "run_id": run_id,
        "elapsed_seconds": t_elapsed,
        "timing_checks": timing,
        "per_scw_seconds": t_elapsed / len(scws),
        "source_stats": source_data,
        "tool_versions": tool_versions(workdir / "commonlog.txt"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.command()
def run(
    sizes: str = typer.Option(
        "10,25,full", "--sizes", "-s", help="ScW subset sizes to run (e.g. '10,25,full')"
    ),
    repeats: int = typer.Option(3, "--repeats", "-r", help="Number of repeats per test cell"),
    archs: str = typer.Option(
        "arm64,x86,x86-isdc", "--archs", "-a", help="Variants to test: 'arm64', 'x86', 'x86-isdc'"
    ),
    archive_dir: Path | None = typer.Option(
        None, "--archive-dir", "-d", help="Path to science data archive directory"
    ),
    s3_bucket: str | None = typer.Option(
        None, "--s3-bucket", "-b", help="S3 bucket to upload benchmark results to"
    ),
    resume: bool = typer.Option(
        False, "--resume", help="Keep runs that already finished, including failed ones"
    ),
    output_file: Path = typer.Option(
        OUTPUT_BASE / "scaling_results.json", "--output", "-o", help="JSON output path"
    ),
):
    """Execute Phase B scaling benchmark matrix and output comprehensive results."""
    archive_path = resolve_archive_dir(archive_dir)
    all_pointings = get_rev60_pointing_scws(archive_path)
    total_pointings = len(all_pointings)

    hw = detect_host_hardware()
    ram_str = f", {hw['ram_gb']} GB RAM" if hw["ram_gb"] > 0 else ""
    host_is_arm = hw["machine"].lower() in ("arm64", "aarch64")

    console.print(
        Panel(
            f"[bold magenta]INTEGRAL OSA Phase B Scaling Benchmark[/bold magenta]\n\n"
            f"• Dataset:             Rev 0060 ({total_pointings} pointing ScWs available)\n"
            f"• Archive Path:        {archive_path}\n"
            f"• Test Sizes:          {sizes}\n"
            f"• Repeats per cell:    {repeats}\n"
            f"• Architectures:       {archs}\n"
            f"• Host Machine:        {hw['cpu']} ({hw['os']}, {hw['cores']} cores{ram_str})\n"
            f"• Host Architecture:   {hw['machine']} (mode: {'ARM64-native' if host_is_arm else 'x86_64-native'})\n"
            f"• S3 Destination:      {f's3://{s3_bucket}/results/' if s3_bucket else 'Disabled (local only)'}\n"
            f"• Output File:         {output_file}",
            title="Benchmark Plan",
        )
    )

    size_tokens = [s.strip().lower() for s in sizes.split(",") if s.strip()]
    arch_list = [a.strip().lower() for a in archs.split(",") if a.strip()]

    unknown = set(arch_list) - VARIANT_IMAGES.keys()
    if unknown:
        raise typer.BadParameter(f"Unknown variants: {', '.join(sorted(unknown))}")

    target_sizes = []
    for token in size_tokens:
        if token in ("full", "all", "rev60"):
            target_sizes.append((total_pointings, f"Full ({total_pointings} ScWs)"))
        else:
            val = int(token)
            target_sizes.append((val, f"{val} ScWs"))

    output_file.parent.mkdir(parents=True, exist_ok=True)
    if output_file.exists():
        try:
            with open(output_file, "r") as f_in:
                existing = json.load(f_in)
                results_data = existing
                results_data["metadata"]["date"] = datetime.now(timezone.utc).isoformat()
                results_data["metadata"]["host"] = hw
        except Exception:
            results_data = {
                "metadata": {
                    "date": datetime.now(timezone.utc).isoformat(),
                    "host": hw,
                    "energy_band": "18-60 keV",
                    "instrument": "IBIS/ISGRI",
                    "repeats": repeats,
                },
                "cells": [],
            }
    else:
        results_data = {
            "metadata": {
                "date": datetime.now(timezone.utc).isoformat(),
                "host": hw,
                "energy_band": "18-60 keV",
                "instrument": "IBIS/ISGRI",
                "repeats": repeats,
            },
            "cells": [],
        }

    for n_scw, label in target_sizes:
        scw_subset = all_pointings[:n_scw]
        console.print(
            f"\n[bold yellow]══════════ Benchmarking Subset: {label} ══════════[/bold yellow]"
        )

        for arch in arch_list:
            image = VARIANT_IMAGES[arch]
            if arch == "arm64":
                arch_label = "Native ARM64" if host_is_arm else "Emulated ARM64"
            else:
                arch_label = "Emulated x86_64" if host_is_arm else "Native x86_64"
                if arch == "x86-isdc":
                    arch_label += " (ISDC official)"

            timings = []
            runs = []

            for rep in range(1, repeats + 1):
                run_id = f"scw_{n_scw}_{arch}_rep{rep}"
                workdir = OUTPUT_BASE / f"run_scw{n_scw}_{arch}" / f"rep_{rep}"

                res = saved_result(workdir, image) if resume else None
                if res is None:
                    res = run_single_benchmark(
                        scws=scw_subset,
                        image=image,
                        arch_label=arch_label,
                        run_id=run_id,
                        workdir=workdir,
                        archive_dir=archive_path,
                    )
                    res["image_id"] = image_identity(image)["id"]
                    res["docker_version"] = docker_version()
                    (workdir / RESULT_FILE).write_text(json.dumps(res, indent=2))
                else:
                    console.print(f"Using the saved result of {run_id}", markup=False)
                runs.append(res)
                if res.get("success"):
                    timings.append(res["elapsed_seconds"])

            cell_summary = {
                "scw_count": n_scw,
                "label": label,
                "arch": arch,
                "arch_label": arch_label,
                "image": image,
                "image_identity": image_identity(image),
                "docker_version": docker_version(),
                "runs": runs,
                "timings": timings,
                "mean_seconds": float(np.mean(timings)) if timings else 0.0,
                "std_seconds": float(np.std(timings, ddof=1)) if len(timings) > 1 else 0.0,
                "min_seconds": float(np.min(timings)) if timings else 0.0,
                "max_seconds": float(np.max(timings)) if timings else 0.0,
            }
            # Replace existing matching cell or append
            replaced = False
            for idx_c, c in enumerate(results_data["cells"]):
                if c.get("scw_count") == n_scw and c.get("arch") == arch:
                    results_data["cells"][idx_c] = cell_summary
                    replaced = True
                    break
            if not replaced:
                results_data["cells"].append(cell_summary)

            # Checkpoint output JSON after every architecture set
            with open(output_file, "w") as f_out:
                json.dump(results_data, f_out, indent=2)

    # Display final summary table
    table = Table(title="Phase B Scaling Benchmark Summary Matrix")
    table.add_column("ScW Size", style="cyan")
    table.add_column("Architecture", style="bold")
    table.add_column("Mean Wall-clock (s)", justify="right")
    table.add_column("Std Dev (s)", justify="right")
    table.add_column("Per-ScW (s)", justify="right")
    table.add_column("Top Source", style="yellow")
    table.add_column("DetSig (σ)", justify="right")

    for cell in results_data["cells"]:
        mean_t = cell["mean_seconds"]
        std_t = cell["std_seconds"]
        per_scw = mean_t / cell["scw_count"] if cell["scw_count"] > 0 else 0.0
        top_name = "-"
        top_sig = 0.0
        for r in cell["runs"]:
            if r.get("source_stats", {}).get("detected"):
                top_name = r["source_stats"]["name"]
                top_sig = r["source_stats"]["detsig"]
                break

        table.add_row(
            cell["label"],
            cell["arch_label"],
            f"{mean_t:.2f}",
            f"±{std_t:.2f}" if std_t > 0 else "-",
            f"{per_scw:.2f}",
            top_name,
            f"{top_sig:.2f}",
        )

    console.print("\n")
    console.print(table)
    console.print(
        f"\n[bold green]✓ Phase B Benchmark complete! Full structured results saved to {output_file}[/bold green]"
    )

    if s3_bucket:
        try:
            s3_dest = f"s3://{s3_bucket}/results/{output_file.name}"
            console.print(f"[cyan]Uploading results to {s3_dest}...[/cyan]")
            subprocess.run(["aws", "s3", "cp", str(output_file), s3_dest], check=True)
            console.print(
                f"[bold green]✓ Benchmark results successfully uploaded to {s3_dest}[/bold green]"
            )
        except Exception as e:
            console.print(f"[bold red]Failed to upload to S3: {e}[/bold red]")


if __name__ == "__main__":
    app()
