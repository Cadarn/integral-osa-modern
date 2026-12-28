"""Write docs/command_reference.md from the integral program's own help text.

uv run python scripts/generate_command_reference.py
"""

import html
import re
import subprocess
import sys
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent.parent / "docs" / "command_reference.md"

INTRO = """# Command reference

Run each command as `uv run integral <command>`. This page is generated from the program's help text by
`scripts/generate_command_reference.py`, so do not edit it by hand.

!!! warning "Where the help text is wrong or incomplete"
    - `docker build` fails. Use [plain `docker build`](install.md#2-build-the-osa-image).
    - `analyse ibis` starts at `DEAD` by default. [Set `--start-level COR`](tutorials/ibis.md#3-run). Being corrected.
    - `analyse jemx --bands` selects the [wrong energies](tutorials/jemx.md#energy-bands) for most bands. Being corrected.
    - `analyse spi` [ignores its level options](tutorials/spi.md), and `SPIMODFIT` is not available.
    - `analyse ibis --time-step` appears to have [no effect](tutorials/ibis.md#spectra-and-light-curves) in standard mode.
      Being corrected.
    - `analyse omc` also accepts the level `IMA2`.
    - `analyse` commands [delete an earlier run](quickstart.md#3-run-the-analysis) with the same `--og` name
      before asking you to confirm. Being corrected.
    - `cal prune-master` [damages the master file](calibration.md#commands-that-edit-the-master-file). Being corrected.
    - Do not use the [`esa-2022` profile](calibration.md#calibration-profiles) yet. Being corrected.
"""


def generate() -> str:
    result = subprocess.run(
        [sys.executable, "-m", "typer", "integral.cli.main", "utils", "docs", "--name", "integral"],
        capture_output=True,
        text=True,
        check=True,
    )
    text = result.stdout.split("\n", 1)[1]
    # Defaults hold this computer's own paths.
    text = text.replace(str(Path.cwd()), "<current directory>").replace(str(Path.home()), "~")
    # Show command-line placeholders as code; html.unescape is safe only inside backticks.
    text = html.unescape(text)
    text = re.sub(r"\[default: (<current directory>[^\]]*|~[^\]]*)\]", r"[default: `\1`]", text)
    text = text.replace("work/obs/<og_name>", "`work/obs/<og_name>`")
    return INTRO + text.rstrip() + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(generate())
