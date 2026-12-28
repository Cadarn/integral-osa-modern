"""OSA writes link keywords into the input files it can write to.

Two runs sharing a writable archive corrupt each other's reads and make gti_attitude crash, so
every script must mount the archive read-only.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MOUNT = re.compile(
    r":/data(?:/(?:scw|aux|ic|idx|cat))?(?P<mode>:\w+)?(?=[\"'\s\\]|$)", re.MULTILINE
)
FILES = [
    p
    for d in ("src", "scripts", "validation", "pipeline")
    for p in sorted((ROOT / d).rglob("*"))
    if p.suffix in {".py", ".sh"} and MOUNT.search(p.read_text())
]


def test_mounts_are_found():
    assert {"docker.py", "run_phase_b_benchmark.py"} <= {p.name for p in FILES}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_archive_is_mounted_read_only(path: Path):
    writable = [m.group(0) for m in MOUNT.finditer(path.read_text()) if m["mode"] != ":ro"]
    assert not writable
