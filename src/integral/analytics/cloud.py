"""Run times and mosaics from cloud machines, written by ``scripts/aws_timing``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits

from integral.analytics.residuals import SourceComparison, compare_sources, read_sources
from integral.analytics.runs import BUILD_LABELS, BUILDS, Issue, Run, timing_problem
from integral.analytics.scaling import Scaling, ScalingCell

CLOUD_DIR = Path("benchmark_runs") / "osa11.2_aws"
MACHINES = {
    "intel": "Intel Xeon 6975P-C (c8i)",
    "amd": "AMD EPYC 9R14 (c7a)",
    "graviton4": "AWS Graviton4 (c8g)",
}
MACHINE_MACROS = {"intel": "Intel", "amd": "Amd", "graviton4": "Graviton"}


@dataclass
class Cloud:
    cells: dict[tuple[str, str, int], ScalingCell] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    # The same build on two processors: number of mosaics compared, and how many were bitwise equal.
    mosaics_compared: int = 0
    mosaics_equal: int = 0
    # ARM64 against each x86-64 build at the largest number of windows.
    largest: dict[str, SourceComparison] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return bool(self.cells) and not any(i.level == "refuse" for i in self.issues)

    @property
    def sizes(self) -> list[int]:
        return sorted({n for _, _, n in self.cells})


def observation(directory: Path) -> Path:
    return directory / "obs" / "og_benchmark"


def mosaics_equal(first: Path, second: Path) -> bool:
    """Whether every image plane of two mosaics has the same bits. An empty mosaic is an error."""
    planes = []
    for path in (first, second):
        with fits.open(path / "isgri_mosa_ima.fits") as hdus:
            everything: list[Any] = list(hdus)
            images = [h for h in everything if h.is_image and h.data is not None]
            planes.append([(h.header.get("IMATYPE"), h.data.tobytes()) for h in images])
    if not planes[0]:
        raise ValueError(f"{first} has no mosaic images")
    return planes[0] == planes[1]


def load_cloud(root: Path, runs: list[Run], local: Scaling) -> Cloud:
    """Load every finished cloud run and compare its products across processors."""
    cloud = Cloud()
    found: dict[tuple[str, str, int], list[tuple[Path, dict[str, Any]]]] = {}
    for path in sorted((root / CLOUD_DIR).glob("*/runs/osa11.2/run_scw*/rep_*/result.json")):
        job = path.relative_to(root / CLOUD_DIR).parts[0]
        machine, _, rest = job.partition("-")
        build = rest.rpartition("-")[0]
        result = json.loads(path.read_text())
        windows = int(path.parent.parent.name.removeprefix("run_scw").partition("_")[0])
        if windows < 10:  # the short check at the start of each job
            continue
        if machine not in MACHINES or build not in BUILDS:
            cloud.issues.append(Issue("refuse", f"Cloud: unknown job {job}."))
            continue
        found.setdefault((machine, build, windows), []).append((path.parent, result))

    for (machine, build, windows), repeats in found.items():
        where = f"Cloud, {MACHINES[machine]}, {windows} windows, {BUILD_LABELS[build]}"
        succeeded = [(d, r) for d, r in repeats if r.get("success")]
        trusted = []
        for directory, result in succeeded:
            if problem := timing_problem(result, directory / "commonlog.txt"):
                cloud.issues.append(Issue("warn", f"{where}: {problem}. Its time is not used."))
            else:
                trusted.append((directory, result))
        ids = {str(r.get("image_id", "")) for _, r in repeats}
        validated = {r.image_id for r in runs if r.ok and r.build == build}
        if len(ids) != 1 or (validated and not ids <= validated):
            cloud.issues.append(Issue("refuse", f"{where}: image differs from validation."))
        if failures := len(repeats) - len(succeeded):
            cloud.issues.append(Issue("warn", f"{where}: {failures} failed."))
        cloud.cells[machine, build, windows] = ScalingCell(
            windows,
            build,
            tuple(float(r["elapsed_seconds"]) for _, r in trusted),
            failures,
            next(iter(ids)),
            MACHINES[machine],
            tuple(d for d, _ in succeeded),
            tuple(d for d, _ in trusted),
        )
    if cloud.usable:
        _compare(cloud, local)
    return cloud


def _compare(cloud: Cloud, local: Scaling) -> None:
    for build in BUILDS:
        for windows in cloud.sizes:
            cells = [c for (_, b, n), c in cloud.cells.items() if (b, n) == (build, windows)]
            here = local.cell(windows, build) if local.usable and not local.test_data else None
            places = [c.directories[0] for c in [here, *cells] if c and c.directories]
            for other in places[1:]:
                cloud.mosaics_compared += 1
                cloud.mosaics_equal += mosaics_equal(observation(places[0]), observation(other))
    windows = cloud.sizes[-1]
    lists = {}
    for machine, build in (("graviton4", "arm64"), ("intel", "x86"), ("intel", "x86-isdc")):
        cell = cloud.cells.get((machine, build, windows))
        if cell and cell.directories:
            # Only the mosaic was kept, not the images of single windows.
            lists[build] = [
                s
                for s in read_sources("ibis", observation(cell.directories[0]))
                if s.product == "mosaic"
            ]
    if "arm64" in lists:
        cloud.largest = {
            b: compare_sources(lists["arm64"], s) for b, s in lists.items() if b != "arm64"
        }


def ratio(cloud: Cloud, top: tuple[str, str], bottom: tuple[str, str], windows: int) -> float:
    """Mean run time of one machine and build over that of another."""
    a, b = (cloud.cells.get((*key, windows)) for key in (top, bottom))
    if a is None or b is None or not a.seconds or not b.seconds:
        return float("nan")
    return float(np.divide(a.mean, b.mean))
