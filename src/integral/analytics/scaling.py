"""Run time against number of science windows, from ``run_phase_b_benchmark.py`` output."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from integral.analytics.runs import BUILD_LABELS, BUILDS, Issue, Run, timing_problem


@dataclass(frozen=True)
class ScalingCell:
    """All repeats of one build at one number of windows."""

    windows: int
    build: str
    seconds: tuple[float, ...]  # successful repeats with a trustworthy run time
    failures: int
    image_id: str
    label: str
    directories: tuple[Path, ...]  # working directories of all successful repeats
    timed: tuple[Path, ...]  # working directories matching ``seconds``

    @property
    def mean(self) -> float:
        return float(np.mean(self.seconds)) if self.seconds else float("nan")

    @property
    def deviation(self) -> float | None:
        """Sample standard deviation, or None when one repeat gives no spread."""
        return float(np.std(self.seconds, ddof=1)) if len(self.seconds) > 1 else None


@dataclass
class Scaling:
    cells: list[ScalingCell] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    host_cpu: str = ""
    energy_band: str = ""
    test_data: bool = False

    @property
    def usable(self) -> bool:
        return any(c.seconds for c in self.cells) and not any(
            i.level == "refuse" for i in self.issues
        )

    @property
    def sizes(self) -> list[int]:
        return sorted({c.windows for c in self.cells})

    def cell(self, windows: int, build: str) -> ScalingCell | None:
        return next((c for c in self.cells if (c.windows, c.build) == (windows, build)), None)


def load_scaling(path: Path, runs: list[Run], host_cpu: str, test_data: bool = False) -> Scaling:
    """Load a scaling benchmark and check it against the validation runs.

    ``test_data`` skips the provenance checks so the plotting code can be exercised on old
    files. Everything drawn from it is stamped, and none of it reaches a table or macro.
    """
    scaling = Scaling(test_data=test_data)
    if not path.exists():
        scaling.issues.append(
            Issue("warn", f"Scaling benchmark not run yet: no {'/'.join(path.parts[-3:])}.")
        )
        return scaling
    try:
        data: dict[str, Any] = json.loads(path.read_text())
    except ValueError:
        scaling.issues.append(Issue("refuse", "Scaling results are not valid JSON."))
        return scaling
    metadata = data.get("metadata", {})
    scaling.host_cpu = str(metadata.get("host", {}).get("cpu", ""))
    scaling.energy_band = str(metadata.get("energy_band", ""))

    refuse: list[str] = []
    images: dict[str, set[str]] = {}
    tools: dict[str, set[str]] = {}
    for cell in data.get("cells", []):
        build, windows = cell["arch"], int(cell["scw_count"])
        if build not in BUILDS:
            refuse.append(f"unknown build {build}")
            continue
        succeeded = [
            (n, r) for n, r in enumerate(cell.get("runs", []), start=1) if r.get("success")
        ]
        base = path.parent / f"run_scw{windows}_{build}"
        identity = str(cell.get("image_identity", {}).get("id", ""))
        images.setdefault(build, set()).add(identity)
        for _, run in succeeded:
            versions = run.get("tool_versions") or {}
            if not versions:
                refuse.append(f"{run.get('run_id')}: tool versions not recorded")
            for tool, found in versions.items():
                tools.setdefault(tool, set()).update(found)
        trusted = []
        for n, run in succeeded:
            problem = timing_problem(run, base / f"rep_{n}" / "commonlog.txt")
            if problem:
                scaling.issues.append(
                    Issue(
                        "warn",
                        f"Scaling, {windows} windows, {BUILD_LABELS[build]}, repeat {n}: "
                        f"{problem}. Its time is not used.",
                    )
                )
            else:
                trusted.append((n, run))
        scaling.cells.append(
            ScalingCell(
                windows,
                build,
                tuple(float(r["elapsed_seconds"]) for _, r in trusted),
                len(cell.get("runs", [])) - len(succeeded),
                identity,
                str(cell.get("arch_label", "")),
                tuple(base / f"rep_{n}" for n, _ in succeeded),
                tuple(base / f"rep_{n}" for n, _ in trusted),
            )
        )
        if failures := scaling.cells[-1].failures:
            scaling.issues.append(
                Issue(
                    "warn", f"Scaling, {windows} windows, {BUILD_LABELS[build]}: {failures} failed."
                )
            )
    if test_data:
        scaling.issues.append(
            Issue("warn", "Scaling results are TEST DATA. They are not used in tables or macros.")
        )
        return scaling

    for run in runs:
        for tool, found in (run.record or {}).get("tool_versions", {}).items():
            if run.ok and tool in tools:
                tools[tool].update(found)
    refuse += [f"{t} versions differ: {sorted(v)}" for t, v in tools.items() if len(v) > 1]
    for build, ids in images.items():
        if "" in ids:
            refuse.append(f"{BUILD_LABELS[build]}: image id not recorded")
        elif len(ids) > 1:
            refuse.append(f"{BUILD_LABELS[build]}: {len(ids)} different images")
        validated = {r.image_id for r in runs if r.ok and r.build == build}
        if validated and ids - {""} and not ids <= validated:
            scaling.issues.append(
                Issue(
                    "warn", f"Scaling used a different {BUILD_LABELS[build]} image to validation."
                )
            )
    if scaling.host_cpu and scaling.host_cpu != host_cpu:
        refuse.append(f"ran on {scaling.host_cpu}, but the host is set to {host_cpu}")
    scaling.issues += [Issue("refuse", f"Scaling: {m}.") for m in dict.fromkeys(refuse)]
    scaling.issues.append(
        Issue("note", "The scaling benchmark does not record its calibration checksum.")
    )
    return scaling
