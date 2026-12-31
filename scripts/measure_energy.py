"""Measure the energy an IBIS run uses on an Apple laptop, for each OSA build.

macOS adds up the power of the whole computer once a second and publishes the total about once a
minute, without administrator rights. Each run is therefore measured from the last total before it
starts to the first total after it ends, and the idle power measured before and after is subtracted
for the extra time. The computer must be on mains power and otherwise idle. Builds take turns, so
slow drifts affect them equally. The power includes the screen and all other parts of the computer.
"""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import typer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_phase_b_benchmark import (  # pyright: ignore[reportMissingImports]
    VARIANT_IMAGES,
    docker_version,
    get_rev60_pointing_scws,
    image_identity,
    run_single_benchmark,
)

POLL = 2.0  # seconds between checks for a new total

Total = tuple[float, int, int]  # time (s), number of readings, sum of readings (mW)


def read_total() -> Total:
    text = subprocess.check_output(["ioreg", "-rn", "AppleSmartBattery"], text=True)
    if '"ExternalConnected" = Yes' not in text:
        raise RuntimeError("The computer is not on mains power")
    found = [
        re.search(rf'"{key}"=(\d+)', text)
        for key in ("SystemLoadAccumulatorCount", "AccumulatedSystemLoad")
    ]
    if None in found:
        raise RuntimeError("This computer does not report its power")
    count, total = (int(match.group(1)) for match in found if match)
    return time.time(), count, total


def next_total() -> Total:
    """Wait until macOS publishes a new total."""
    first = read_total()
    while (new := read_total())[1] == first[1]:
        time.sleep(POLL)
    return new


def watts(start: Total, end: Total) -> float:
    return (end[2] - start[2]) / (end[1] - start[1]) / 1000


def run_energy(
    idle_start: Total, before: Total, after: Total, idle_end: Total, seconds: float
) -> dict[str, float]:
    """Return the energy of a run that lasted ``seconds`` between ``before`` and ``after``."""
    idle = (watts(idle_start, before) + watts(after, idle_end)) / 2
    span = after[1] - before[1]  # one reading a second
    extra = (watts(before, after) - idle) * span
    return {
        "idle_watts": idle,
        "idle_change_watts": watts(after, idle_end) - watts(idle_start, before),
        "run_watts": idle + extra / seconds,
        "extra_wh": extra / 3600,
        "total_wh": (extra + idle * seconds) / 3600,
    }


def main(
    archive_dir: Path = typer.Option(..., help="Science archive"),
    windows: int = typer.Option(10, help="Number of science windows"),
    repeats: int = typer.Option(3, min=1),
    builds: str = typer.Option(",".join(VARIANT_IMAGES), help="Builds to measure"),
    first: int = typer.Option(1, help="Number of the first repeat; above 1 adds to the file"),
    output: Path = typer.Option(ROOT / "benchmark_runs" / "osa11.2_energy"),
) -> None:
    scws = get_rev60_pointing_scws(archive_dir)[:windows]
    output.mkdir(parents=True, exist_ok=True)
    earlier = output / "energy.json"
    records = json.loads(earlier.read_text()) if first > 1 else []
    next_total()  # the first full interval starts here
    idle_start = next_total()
    next_total()
    before = next_total()
    for repeat in range(first, first + repeats):
        for build in builds.split(","):
            image = VARIANT_IMAGES[build]
            label = "Native ARM64" if build == "arm64" else "Emulated x86_64"
            result = run_single_benchmark(
                scws, image, label, f"{build}_rep{repeat}", output / build, archive_dir
            )
            after = next_total()
            next_total()
            idle_end = next_total()
            energy = run_energy(idle_start, before, after, idle_end, result["elapsed_seconds"])
            records.append(
                {
                    "build": build,
                    "repeat": repeat,
                    "windows": windows,
                    "success": result["success"],
                    "timing_checks": result["timing_checks"],
                    "seconds": result["elapsed_seconds"],
                    **energy,
                    "totals": [idle_start, before, after, idle_end],
                    "image_id": image_identity(image)["id"],
                    "docker_version": docker_version(),
                }
            )
            (output / "energy.json").write_text(json.dumps(records, indent=1))
            typer.echo(
                f"{build} rep{repeat} ok={result['success']} {result['elapsed_seconds']:.0f} s, "
                + ", ".join(f"{key} {value:.2f}" for key, value in energy.items())
            )
            # The idle time after this run is also the idle time before the next.
            idle_start, before = after, idle_end


if __name__ == "__main__":
    typer.run(main)
