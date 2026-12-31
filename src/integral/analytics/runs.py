"""Find saved runs, judge whether each is usable, and check their provenance."""

from __future__ import annotations

import json
import os
import re
import warnings
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from astropy.io import fits

VALIDATION_DIR = Path("validation_runs") / "osa11.2"
BENCHMARK_FILE = Path("benchmark_runs") / "osa11.2" / "scaling_results.json"

BUILDS = ("arm64", "x86", "x86-isdc")
REFERENCES = ("x86", "x86-isdc")
PAIRS = (("arm64", "x86"), ("arm64", "x86-isdc"), ("x86", "x86-isdc"))
INSTRUMENTS = ("ibis", "jemx", "spi", "omc")

BUILD_LABELS = {
    "arm64": "ARM64 (this work)",
    "x86": "x86-64 rebuild (this work)",
    "x86-isdc": "x86-64 official (ISDC)",
}
INSTRUMENT_LABELS = {"ibis": "IBIS/ISGRI", "jemx": "JEM-X 2", "spi": "SPI", "omc": "OMC"}
BUILD_ARCHITECTURE = {"arm64": "arm64", "x86": "amd64", "x86-isdc": "amd64"}

# Tools whose version a run is expected to record; a gap is reported, not hidden.
EXPECTED_TOOLS = {
    "ibis": ("ibis_science_analysis", "ibis_isgr_energy", "ii_skyimage"),
    "jemx": ("jemx_science_analysis", "j_ima_iros"),
    "spi": ("spi_science_analysis", "spiros"),
    "omc": ("omc_science_analysis", "o_src_get_fluxes"),
}
# Files a finished run must contain: per observation, and per science window.
OBSERVATION_PRODUCTS = {
    "ibis": ("isgri_mosa_ima.fits", "isgri_mosa_res.fits"),
    "jemx": ("jmx2_mosa_ima.fits",),
    "spi": (
        "source_res.fits",
        "spiros_image_intensity_result.fits",
        "spiros_image_error_result.fits",
    ),
    "omc": (),
}
WINDOW_PRODUCTS = {
    "ibis": ("isgri_sky_ima.fits", "isgri_sky_res.fits"),
    "jemx": ("jmx2_sky_ima.fits", "jmx2_srcl_res.fits"),
    "spi": (),
    "omc": ("omc_srcl_res.fits",),
}

# A pause this long in a log means the host slept: OSA tasks log at least every few seconds.
MAX_LOG_GAP_SECONDS = 60.0

_TIMESTAMP = re.compile(r"^\w+_\d\s+(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\s", re.MULTILINE)


@dataclass(frozen=True)
class Settings:
    """Where results are read from and written to, and what machine produced them.

    The validation run records do not name the host, so it is a setting. It is checked
    against the host recorded by the scaling benchmark when that file exists.
    """

    results_root: Path
    output_dir: Path
    host_cpu: str = "Apple M4 Pro"
    host_architecture: str = "arm64"
    emulator: str = "Rosetta 2"
    scaling_test_file: Path | None = None

    @classmethod
    def from_environment(cls, repository: Path, **overrides: Any) -> Settings:
        """Read settings from overrides, then environment variables, then defaults."""

        def pick(name: str, variable: str, default: str) -> str:
            return str(overrides.get(name) or os.environ.get(variable) or default)

        test_file = pick("scaling_test_file", "INTEGRAL_SCALING_TEST_FILE", "")
        return cls(
            results_root=Path(
                pick("results_root", "INTEGRAL_RESULTS_ROOT", str(repository))
            ).expanduser(),
            output_dir=Path(
                pick("output_dir", "INTEGRAL_PAPER_OUTPUT", str(repository / "paper_output"))
            ).expanduser(),
            host_cpu=pick("host_cpu", "INTEGRAL_HOST_CPU", cls.host_cpu),
            scaling_test_file=Path(test_file).expanduser() if test_file else None,
        )

    def execution(self, build: str) -> str:
        """Say whether a build ran natively or under emulation on this host."""
        native = BUILD_ARCHITECTURE[build] == self.host_architecture
        return "native" if native else f"emulated ({self.emulator})"


@dataclass(frozen=True)
class Issue:
    """A provenance finding. ``refuse`` blocks the comparisons it applies to."""

    level: str  # "refuse", "warn" or "note"
    message: str
    instrument: str | None = None  # None applies to every instrument


@dataclass(frozen=True)
class Run:
    build: str
    instrument: str
    repeat: int
    path: Path
    record: dict[str, Any] | None
    status: str  # "ok", "failed", "incomplete", "stale" or "missing"
    detail: str = ""
    timing_problem: str = ""  # why the run time cannot be used, although the products can

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def observation(self) -> Path:
        return self.path / "work" / "obs" / "osatest"

    @property
    def log(self) -> Path:
        return self.path / "work" / "common_log.txt"

    @property
    def seconds(self) -> float:
        return float((self.record or {}).get("elapsed_seconds", float("nan")))

    @property
    def image_id(self) -> str:
        return str((self.record or {}).get("image_identity", {}).get("id", ""))

    @property
    def windows(self) -> int:
        return len(window_directories(self.observation))


def window_directories(observation: Path) -> list[Path]:
    """Science window directories of an observation group."""
    return sorted(p for p in (observation / "scw").glob("*") if p.is_dir())


def unreadable_product(path: Path) -> str:
    """Return why a FITS file cannot be used, or an empty string if it can."""
    if not path.exists():
        return f"{path.name} missing"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # astropy only warns about truncated files
            with fits.open(path) as hdus:
                last: Any = hdus[-1]
                if len(hdus) < 2 or last.data is None:
                    return f"{path.name} has no data"
                last.data.shape  # noqa: B018 - forces the last extension to be read
    except Exception as error:
        return f"{path.name} unreadable ({type(error).__name__})"
    return ""


def timing_problem(record: dict[str, Any], log: Path) -> str:
    """Return why a run time is suspect, or an empty string.

    ``time.perf_counter`` stops while macOS sleeps, so an interrupted run reports a time
    that is not the time it took. New records say so themselves; for older ones the pause
    shows as a gap in the log.
    """
    checks = record.get("timing_checks")
    if checks is not None:
        if not checks.get("suspect"):
            return ""
        return (
            f"run stalled: {float(checks['wall_seconds']):.0f} s by the clock, longest log gap "
            f"{float(checks['longest_log_gap_seconds']):.0f} s"
        )
    if not log.exists():
        return "no log to check the run time against"
    times = [datetime.fromisoformat(t) for t in _TIMESTAMP.findall(log.read_text(errors="replace"))]
    longest = max(((b - a).total_seconds() for a, b in pairwise(times)), default=0.0)
    return f"run stalled: log gap of {longest:.0f} s" if longest > MAX_LOG_GAP_SECONDS else ""


def _judge(path: Path, instrument: str, record: dict[str, Any]) -> tuple[str, str]:
    code = record.get("returncode")
    if code != 0:
        return "failed", f"exit code {code}"
    log = path / "work" / "common_log.txt"
    if not log.exists():
        return "incomplete", "common log missing"
    times = _TIMESTAMP.findall(log.read_text(errors="replace"))
    if not times:
        return "incomplete", "common log has no timestamps"
    # run.json is only written at the end, so while a run is being repeated the
    # directory holds a new log beside the previous record.
    finished = datetime.fromisoformat(record["finished"]).replace(tzinfo=None)
    if (datetime.fromisoformat(max(times)) - finished).total_seconds() > 2:
        return "stale", "products are newer than run.json; a repeat is probably running"
    observation = path / "work" / "obs" / "osatest"
    windows = window_directories(observation)
    if not windows:
        return "incomplete", "no science windows"
    needed = [observation / name for name in OBSERVATION_PRODUCTS[instrument]]
    needed += [w / name for w in windows for name in WINDOW_PRODUCTS[instrument]]
    for product in needed:
        if problem := unreadable_product(product):
            return "incomplete", problem
    return "ok", ""


def load_runs(results_root: Path) -> list[Run]:
    """Return one entry for every expected run, including missing and failed ones."""
    base = results_root / VALIDATION_DIR
    repeats = {
        int(p.name[4:]) for p in base.glob("*/*/rep_*") if p.is_dir() and p.name[4:].isdigit()
    } or {1}
    runs = []
    for instrument in INSTRUMENTS:
        for build in BUILDS:
            for repeat in sorted(repeats):
                path = base / build / instrument / f"rep_{repeat}"
                record, status, detail, timing = None, "missing", "no run.json", ""
                if (path / "run.json").exists():
                    try:
                        record = json.loads((path / "run.json").read_text())
                        status, detail = _judge(path, instrument, record or {})
                        timing = timing_problem(record or {}, path / "work" / "common_log.txt")
                    except (ValueError, KeyError, TypeError) as error:
                        status, detail = "incomplete", f"run.json unusable ({error!r})"
                runs.append(Run(build, instrument, repeat, path, record, status, detail, timing))
    return runs


def _tag_stem(image: str) -> str:
    """Drop the architecture suffix, so tags of one source tree compare equal."""
    return re.sub(r"-(arm64|amd64)$", "", image)


def check_provenance(runs: Iterable[Run]) -> list[Issue]:
    """Check that the runs being compared share calibration, tool versions and builds."""
    runs = list(runs)
    usable = [r for r in runs if r.ok and r.record]
    issues: list[Issue] = []

    for run in runs:
        if not run.ok:
            issues.append(
                Issue(
                    "warn",
                    f"{INSTRUMENT_LABELS[run.instrument]}, {BUILD_LABELS[run.build]}, repeat "
                    f"{run.repeat}: {run.status} ({run.detail}). Excluded from every result.",
                    run.instrument,
                )
            )

        elif run.timing_problem:
            issues.append(
                Issue(
                    "warn",
                    f"{INSTRUMENT_LABELS[run.instrument]}, {BUILD_LABELS[run.build]}, repeat "
                    f"{run.repeat}: {run.timing_problem}. Its products are compared, but its time "
                    "is not used.",
                    run.instrument,
                )
            )

    checksums = {str((r.record or {}).get("ic_master_sha256")) for r in usable}
    if "None" in checksums:
        issues.append(Issue("refuse", "A run does not record its calibration checksum."))
    elif len(checksums) > 1:
        issues.append(Issue("refuse", "Runs used different calibration master files."))

    for build in BUILDS:
        mine = [r for r in usable if r.build == build]
        ids = {r.image_id for r in mine}
        if "" in ids:
            issues.append(Issue("refuse", f"{BUILD_LABELS[build]}: image id not recorded."))
        elif len(ids) > 1:
            issues.append(
                Issue("refuse", f"{BUILD_LABELS[build]}: runs used {len(ids)} different images.")
            )
        wanted = BUILD_ARCHITECTURE[build]
        found = {str((r.record or {}).get("image_identity", {}).get("architecture")) for r in mine}
        if mine and found != {wanted}:
            issues.append(
                Issue("refuse", f"{BUILD_LABELS[build]}: image is {sorted(found)}, not {wanted}.")
            )
        if mine and not any((r.record or {})["image_identity"].get("repo_digests") for r in mine):
            issues.append(
                Issue("note", f"{BUILD_LABELS[build]}: image has no registry digest to cite.")
            )

    stems = {
        _tag_stem(str((r.record or {}).get("image"))) for r in usable if r.build in ("arm64", "x86")
    }
    if len(stems) > 1:
        issues.append(
            Issue("refuse", f"ARM64 and x86-64 rebuild come from different tags: {sorted(stems)}.")
        )

    for instrument in INSTRUMENTS:
        mine = [r for r in usable if r.instrument == instrument]
        versions = {json.dumps((r.record or {}).get("tool_versions"), sort_keys=True) for r in mine}
        if len(versions) > 1:
            issues.append(
                Issue(
                    "refuse",
                    f"{INSTRUMENT_LABELS[instrument]}: tool versions differ: {sorted(versions)}.",
                    instrument,
                )
            )
        if len({r.windows for r in mine}) > 1:
            issues.append(
                Issue(
                    "refuse",
                    f"{INSTRUMENT_LABELS[instrument]}: runs processed different windows.",
                    instrument,
                )
            )
        recorded = {
            t for r in mine for t, v in (r.record or {}).get("tool_versions", {}).items() if v
        }
        gaps = [t for t in EXPECTED_TOOLS[instrument] if t not in recorded]
        if mine and gaps:
            issues.append(
                Issue(
                    "warn",
                    f"{INSTRUMENT_LABELS[instrument]}: version not recorded for {', '.join(gaps)}, "
                    "so agreement of that tool is not verified.",
                    instrument,
                )
            )
    return issues


def refused(issues: Iterable[Issue], instrument: str) -> bool:
    return any(i.level == "refuse" and i.instrument in (None, instrument) for i in issues)


def select_runs(runs: Iterable[Run], issues: Iterable[Issue]) -> dict[tuple[str, str], list[Run]]:
    """Usable runs by (instrument, build), dropping instruments that provenance refuses."""
    issues = list(issues)
    chosen: dict[tuple[str, str], list[Run]] = {}
    for run in runs:
        if run.ok and not refused(issues, run.instrument):
            chosen.setdefault((run.instrument, run.build), []).append(run)
    return chosen
