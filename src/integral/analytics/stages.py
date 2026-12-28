"""Exclusive time per pipeline stage, measured from an OSA common log.

OSA tasks call one another, so a parent's start-to-end time contains its children. Each
second is assigned here to the innermost task that was running, so times add up to the
time the logged tasks took and nothing is counted twice.

Log timestamps have a resolution of one second.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_EVENT = re.compile(
    r"^\w+_\d\s+(?P<time>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\s+\S+\s+[\d.]+:\s+"
    r"Task (?P<task>\S+) (?P<event>running|terminating with status (?P<status>-?\d+))"
)

DRIVERS = "Driver tasks (own time)"
OTHER = "Other tasks"
REMAINDER = "Outside logged tasks"  # container start-up and shutdown

# Leaf tasks by stage, in processing order. Tasks that launch others are drivers.
STAGES: dict[str, dict[str, tuple[str, ...]]] = {
    "ibis": {
        "Set-up": ("og_create", "dal_create", "dal_attach"),
        "Energy correction": ("ibis_isgr_energy", "ibis_isgr_evts_tag"),
        "Good times, dead time": (
            "gti_create",
            "gti_attitude",
            "gti_data_gaps",
            "gti_merge",
            "ibis_isgr_deadtime",
        ),
        "Shadowgrams, background": (
            "ii_shadow_build",
            "ii_map_rebin",
            "ii_pif",
            "ii_shadow_ubc",
            "ghost_busters",
        ),
        "Catalogue": ("cat_extract", "src_collect", "q_identify_srcs"),
        "Imaging and mosaic": ("ii_skyimage",),
    },
    "jemx": {
        "Set-up": ("og_create", "dal_create", "dal_attach"),
        "Event correction": ("j_cor_gain", "j_cor_position"),
        "Good times, dead time": (
            "gti_create",
            "gti_attitude",
            "gti_data_gaps",
            "gti_merge",
            "j_dead_time_calc",
        ),
        "Shadowgrams": ("j_ima_shadowgram",),
        "Catalogue": ("cat_extract", "src_collect", "q_identify_srcs"),
        "Window imaging": ("j_ima_iros",),
        "Mosaic": ("j_ima_mosaic",),
        "Spectra": ("j_src_extract_spectra", "j_reform_spectra"),
    },
}
DRIVER_TASKS = ("ibis_bounds", "ibis_scw2_analysis")  # launch nothing at the levels run here


@dataclass
class TaskTime:
    task: str
    inclusive: float
    exclusive: float
    parent: str | None
    closed: bool  # False when the log has no end record for this task
    status: int | None


@dataclass
class _Open:
    task: str
    start: datetime
    children: float = 0.0


@dataclass
class LogProfile:
    tasks: list[TaskTime] = field(default_factory=list)
    span: float = 0.0  # first to last task event

    @property
    def unclosed(self) -> list[str]:
        return sorted({t.task for t in self.tasks if not t.closed})

    @property
    def total(self) -> float:
        return sum(t.exclusive for t in self.tasks)


def profile_log(path: Path) -> LogProfile:
    """Return the exclusive time of every task call in a common log.

    A task without an end record (``ghost_busters`` never writes one) is closed when the
    task that launched it ends, so its time is an upper limit.
    """
    profile = LogProfile()
    stack: list[_Open] = []
    first = last = None

    def close(end: datetime, closed: bool, status: int | None) -> None:
        item = stack.pop()
        inclusive = (end - item.start).total_seconds()
        parent = stack[-1] if stack else None
        if parent:
            parent.children += inclusive
        profile.tasks.append(
            TaskTime(
                item.task,
                inclusive,
                inclusive - item.children,
                parent.task if parent else None,
                closed,
                status,
            )
        )

    with open(path, errors="replace") as lines:
        for line in lines:
            match = _EVENT.match(line)
            if not match:
                continue
            now = datetime.fromisoformat(match["time"])
            first, last = first or now, now
            if match["event"] == "running":
                stack.append(_Open(match["task"], now))
                continue
            if match["task"] not in [item.task for item in stack]:
                continue
            while stack[-1].task != match["task"]:
                close(now, closed=False, status=None)
            close(now, closed=True, status=int(match["status"]))
    if first and last:
        profile.span = (last - first).total_seconds()
        while stack:
            close(last, closed=False, status=None)
    return profile


def stage_names(instrument: str) -> list[str]:
    return [*STAGES[instrument], DRIVERS, OTHER, REMAINDER]


def stage_times(profile: LogProfile, instrument: str, run_seconds: float) -> dict[str, float]:
    """Exclusive seconds per stage. The values sum to the run time.

    The remainder can be slightly negative, because log times are cut to whole seconds.
    """
    lookup = {task: stage for stage, tasks in STAGES[instrument].items() for task in tasks}
    parents = {t.parent for t in profile.tasks if t.parent}
    totals = dict.fromkeys(stage_names(instrument), 0.0)
    for item in profile.tasks:
        stage = lookup.get(item.task)
        if stage is None:
            is_driver = item.task in parents or item.task in DRIVER_TASKS
            stage = DRIVERS if is_driver else OTHER
        totals[stage] += item.exclusive
    totals[REMAINDER] = run_seconds - profile.total
    return totals


def stage_repeats(
    runs: list[tuple[Path, float]], instrument: str
) -> tuple[dict[str, list[float]], list[str]]:
    """Stage times of every repeat, given each log and run time, and any unassigned tasks."""
    collected: dict[str, list[float]] = {name: [] for name in stage_names(instrument)}
    unknown: set[str] = set()
    for log, seconds in runs:
        profile = profile_log(log)
        unknown.update(unassigned_tasks(profile, instrument))
        for name, value in stage_times(profile, instrument, seconds).items():
            collected[name].append(value)
    return collected, sorted(unknown)


def unassigned_tasks(profile: LogProfile, instrument: str) -> list[str]:
    """Tasks that fell into ``OTHER``, so that a new tool is noticed."""
    known = {task for tasks in STAGES[instrument].values() for task in tasks}
    parents = {t.parent for t in profile.tasks if t.parent}
    return sorted({t.task for t in profile.tasks} - known - parents - set(DRIVER_TASKS))
