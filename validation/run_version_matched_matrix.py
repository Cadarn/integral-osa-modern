"""Run the ISDC test data through every OSA 11.2 variant, one run at a time.

Each run gets its own directory and a run.json holding the wall-clock time, image
identity, tool versions and calibration master checksum. Runs are never overlapped,
because concurrent containers would distort the timings.

    uv run python validation/run_version_matched_matrix.py --repeats 1
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import typer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from run_phase_b_benchmark import VARIANT_IMAGES, docker_version, image_identity, timing_checks

TEST_DATA = Path(os.environ.get("OSA_TEST_DATA", Path.home() / "science" / "integral_test_data"))
# Unmodified archive files and the unedited ic_master_file.fits. Set OSA_ARCHIVE to use another copy.
ARCHIVE = Path(
    os.environ.get("OSA_ARCHIVE", Path.home() / "science" / "integral_data_archive_clean11.2")
)
OUTPUT = ROOT / "validation_runs" / "osa11.2"
TOOLS = (
    "ibis_science_analysis",
    "ibis_isgr_energy",
    "ii_skyimage",
    "jemx_science_analysis",
    "j_ima_iros",
    "omc_science_analysis",
    "o_src_get_fluxes",
    "spi_science_analysis",
    "spiros",
)


def main(
    variants: str = typer.Option("arm64,x86,x86-isdc", help="Comma-separated variants"),
    instruments: str = typer.Option("omc,spi,jemx,ibis", help="Comma-separated instruments"),
    repeats: int = typer.Option(1, min=1),
) -> None:
    master = ARCHIVE / "idx" / "ic" / "ic_master_file.fits"
    master_sha = hashlib.sha256(master.read_bytes()).hexdigest()
    failures = []

    for rep in range(1, repeats + 1):
        for instrument in instruments.split(","):
            for variant in variants.split(","):
                image = VARIANT_IMAGES[variant]
                run_dir = OUTPUT / variant / instrument / f"rep_{rep}"
                run_dir.mkdir(parents=True, exist_ok=True)
                work = run_dir / "work"
                script = ROOT / "validation" / "scripts" / f"run_{instrument}_test.sh"

                start, wall_start = time.perf_counter(), time.time()
                with open(run_dir / "console.log", "w") as log:
                    code = subprocess.run(
                        [script, "osatest", image, TEST_DATA, ARCHIVE, work],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        check=False,
                    ).returncode
                elapsed = time.perf_counter() - start
                wall = time.time() - wall_start

                common = work / "common_log.txt"
                text = common.read_text(errors="replace") if common.exists() else ""
                versions = {
                    t: sorted(set(re.findall(rf"\b{t}[ _](\d+(?:\.\d+)+)", text))) for t in TOOLS
                }
                record = {
                    "variant": variant,
                    "instrument": instrument,
                    "repeat": rep,
                    "returncode": code,
                    "elapsed_seconds": elapsed,
                    "timing_checks": timing_checks(elapsed, wall, common),
                    "finished": datetime.now(timezone.utc).isoformat(),
                    "image": image,
                    "image_identity": image_identity(image),
                    "docker_version": docker_version(),
                    "tool_versions": {t: v for t, v in versions.items() if v},
                    "ic_master_sha256": master_sha,
                }
                (run_dir / "run.json").write_text(json.dumps(record, indent=2))
                typer.echo(
                    f"{instrument:5} {variant:9} rep{rep} exit={code} {elapsed:.1f}s "
                    f"{record['tool_versions']}"
                )
                if code:
                    failures.append(str(run_dir))

    if failures:
        typer.echo("Failed runs:\n" + "\n".join(failures))
        raise typer.Exit(1)


if __name__ == "__main__":
    typer.run(main)
