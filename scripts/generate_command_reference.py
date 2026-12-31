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

!!! note "Not yet run end to end"
    Several `analyse` and `cal` options were corrected recently. They were checked against the OSA parameter files and
    source code, but not yet by complete OSA runs.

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
