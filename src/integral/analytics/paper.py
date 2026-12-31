"""Load all results once, then export the paper's figures, tables and numbers."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from matplotlib.figure import Figure

from integral.analytics import figures, residuals, stages, tables
from integral.analytics.cloud import (
    CLOUD_DIR,
    MACHINE_MACROS,
    MACHINES,
    Cloud,
    load_cloud,
    ratio,
)
from integral.analytics.energy import ENERGY_FILE, Energy, load_energy
from integral.analytics.residuals import ImageComparison, SourceComparison, ValueComparison
from integral.analytics.runs import (
    BENCHMARK_FILE,
    BUILD_LABELS,
    BUILDS,
    EXPECTED_TOOLS,
    INSTRUMENT_LABELS,
    INSTRUMENTS,
    PAIRS,
    REFERENCES,
    VALIDATION_DIR,
    Issue,
    Run,
    Settings,
    check_provenance,
    load_runs,
    refused,
    select_runs,
)
from integral.analytics.scaling import Scaling, load_scaling

# Below this, one-second log timestamps make a ratio meaningless.
MIN_RATIO_SECONDS = 5.0
MANIFEST = "manifest.json"

BUILD_MACROS = {"arm64": "Arm", "x86": "Rebuild", "x86-isdc": "Official"}
INSTRUMENT_MACROS = {"ibis": "Ibis", "jemx": "Jemx", "spi": "Spi", "omc": "Omc"}
PROCESSOR_FIGURE_WINDOWS = 10  # every build ran three times at this size
PROCESSOR_STAGE_WINDOWS = 25  # the longest runs that were repeated on every processor
PROCESSOR_NAMES = {
    "apple": "Apple M4 Pro",
    "intel": "Intel",
    "amd": "AMD",
    "graviton4": "Graviton4",
}
STAGED = ("ibis", "jemx")  # the SPI log has one task, and OMC stages last under 5 s


StageTimes = dict[str, list[float]]


@dataclass
class Analysis:
    settings: Settings
    runs: list[Run]
    issues: list[Issue]
    selected: dict[tuple[str, str], list[Run]]
    scaling: Scaling
    sources: dict[tuple[str, str, str], SourceComparison] = field(default_factory=dict)
    images: dict[tuple[str, str, str], dict[str, ImageComparison]] = field(default_factory=dict)
    values: dict[tuple[str, str, str], dict[str, ValueComparison]] = field(default_factory=dict)
    crab: dict[tuple[str, str], list[residuals.Source]] = field(default_factory=dict)
    # Seconds per stage, one value per repeat with a trustworthy run time.
    stages: dict[tuple[str, str], StageTimes] = field(default_factory=dict)
    scaling_sources: dict[tuple[int, str, str], SourceComparison] = field(default_factory=dict)
    scaling_stages: dict[tuple[int, str], StageTimes] = field(default_factory=dict)
    cloud_stages: dict[tuple[str, str], StageTimes] = field(default_factory=dict)
    cloud: Cloud = field(default_factory=Cloud)
    energy: Energy = field(default_factory=Energy)

    @property
    def times(self) -> dict[tuple[str, str], list[float]]:
        """Run times by (instrument, build), without stalled runs."""
        timed = {
            key: [r.seconds for r in runs if not r.timing_problem]
            for key, runs in self.selected.items()
        }
        return {key: values for key, values in timed.items() if values}

    @property
    def gaps(self) -> dict[tuple[str, str], str]:
        """Why an instrument and build has no run time."""
        reasons = {}
        for run in self.runs:
            key = (run.instrument, run.build)
            if key in self.times:
                continue
            if run.ok and key in self.selected:
                reasons[key] = "stalled: time not usable"
            elif run.ok or refused(self.issues, run.instrument):
                reasons[key] = "refused: provenance"
            elif key not in reasons:
                reasons[key] = f"{run.status}: {run.detail}" if run.detail else run.status
        return reasons

    @property
    def execution(self) -> str:
        """One line saying where the timings were taken and what was emulated."""
        emulated = [b for b in BUILDS if self.settings.execution(b) != "native"]
        text = self.settings.host_cpu
        return f"{text}; x86-64 emulated by {self.settings.emulator}" if emulated else text

    def mean_seconds(self, instrument: str, build: str) -> float | None:
        values = self.times.get((instrument, build))
        return float(np.mean(values)) if values else None

    def speedup(self, instrument: str, reference: str) -> float | None:
        """How many times faster ARM64 finished than a reference build."""
        ours, theirs = (self.mean_seconds(instrument, b) for b in ("arm64", reference))
        return theirs / ours if ours and theirs else None


def _crab(instrument: str, sources: list[residuals.Source], bands: set[Any]) -> list[Any]:
    """Crab fluxes: from the IBIS mosaic, each JEM-X window (imaging bands), or SPI."""
    found = [s for s in sources if s.name == "Crab" and s.error > 0]
    if instrument == "ibis":
        return [s for s in found if s.product == "mosaic"]
    if instrument == "jemx":
        return [s for s in found if s.band and any(np.allclose(s.band, b) for b in bands)]
    return found


def analyse(settings: Settings, say: Callable[[str], None] = lambda _: None) -> Analysis:
    """Read every saved run and compute all comparisons."""
    say("Checking runs")
    runs = load_runs(settings.results_root)
    issues = check_provenance(runs)
    selected = select_runs(runs, issues)
    test_file = settings.scaling_test_file
    path = test_file or settings.results_root / BENCHMARK_FILE
    scaling = load_scaling(path, runs, settings.host_cpu, test_data=test_file is not None)
    result = Analysis(settings, runs, issues + scaling.issues, selected, scaling)

    for instrument in INSTRUMENTS:
        # Products are compared for the first usable repeat of each build.
        first = {b: selected[instrument, b][0] for b in BUILDS if (instrument, b) in selected}
        say(f"Comparing {INSTRUMENT_LABELS[instrument]} products")
        sources, images = {}, {}
        for build, run in first.items():
            sources[build] = residuals.read_sources(instrument, run.observation)
            images[build] = residuals.read_images(instrument, run.observation)
            bands = {i.band for i in images[build]}
            result.crab[instrument, build] = _crab(instrument, sources[build], bands)
            timed = [r for r in selected[instrument, build] if not r.timing_problem]
            if instrument in STAGED and timed:
                result.stages[instrument, build], unknown = stages.stage_repeats(
                    [(r.log, r.seconds) for r in timed], instrument
                )
                result.issues += _unknown_tasks(
                    f"{INSTRUMENT_LABELS[instrument]}, {BUILD_LABELS[build]}", unknown
                )
        for a, b in PAIRS:
            if a not in first or b not in first:
                continue
            key = (instrument, a, b)
            result.sources[key] = residuals.compare_sources(sources[a], sources[b])
            result.images[key] = residuals.compare_images(images[a], images[b])
            result.values[key] = {
                name: residuals.compare_values(first[a].observation, first[b].observation, pattern)
                for name, pattern in residuals.VALUE_PRODUCTS[instrument].items()
            }
    if scaling.usable:
        say("Reading scaling products")
        _add_scaling_products(result)
    say("Reading cloud runs")
    result.cloud = load_cloud(settings.results_root, runs, scaling)
    result.issues += result.cloud.issues
    _add_cloud_stages(result)
    result.energy = load_energy(settings.results_root)
    result.issues += result.energy.issues
    return result


def _unknown_tasks(where: str, tasks: list[str]) -> list[Issue]:
    return [Issue("warn", f"{where}: tasks without a stage: {', '.join(tasks)}.")] if tasks else []


def _add_cloud_stages(result: Analysis) -> None:
    for (machine, build, windows), cell in result.cloud.cells.items():
        if windows != PROCESSOR_STAGE_WINDOWS:
            continue
        logs = [d / "commonlog.txt" for d in cell.timed]
        timed = [(p, s) for p, s in zip(logs, cell.seconds, strict=True) if p.exists()]
        if timed:
            result.cloud_stages[machine, build], unknown = stages.stage_repeats(timed, "ibis")
            result.issues += _unknown_tasks(f"{MACHINES[machine]}, {BUILD_LABELS[build]}", unknown)


def _add_scaling_products(result: Analysis) -> None:
    for windows in result.scaling.sizes:
        found = {}
        for build in BUILDS:
            cell = result.scaling.cell(windows, build)
            if cell is None or not cell.directories:
                continue
            logs = [d / "commonlog.txt" for d in cell.timed]
            timed = [(p, s) for p, s in zip(logs, cell.seconds, strict=True) if p.exists()]
            if timed:
                result.scaling_stages[windows, build], unknown = stages.stage_repeats(timed, "ibis")
                result.issues += _unknown_tasks(
                    f"Scaling, {windows} windows, {BUILD_LABELS[build]}", unknown
                )
            observation = cell.directories[0] / "obs" / "og_benchmark"
            imaged = len(list(observation.glob("scw/*/isgri_sky_ima.fits")))
            if imaged != windows:
                result.issues.append(
                    Issue(
                        "warn",
                        f"Scaling, {windows} windows, {BUILD_LABELS[build]}: only {imaged} "
                        "produced an image, so time per window is time per requested window.",
                    )
                )
            try:
                found[build] = residuals.read_sources("ibis", observation)
            except (OSError, KeyError) as error:
                result.issues.append(
                    Issue("warn", f"Scaling, {windows} windows, {BUILD_LABELS[build]}: {error!r}.")
                )
        for a, b in PAIRS:
            if a in found and b in found:
                result.scaling_sources[windows, a, b] = residuals.compare_sources(
                    found[a], found[b]
                )


def _processor_rows(a: Analysis, windows: int) -> list[tuple[str, str, float, float | None, bool]]:
    """Run times on this computer and in the cloud, or nothing unless both exist."""
    if not a.cloud.usable or not a.scaling.usable or a.scaling.test_data:
        return []
    rows = []
    for build in BUILDS:
        cell = a.scaling.cell(windows, build)
        if cell and cell.seconds:
            emulated = a.settings.execution(build) != "native"
            rows.append((a.settings.host_cpu, build, cell.mean, cell.deviation, emulated))
    for machine, label in MACHINES.items():
        for build in BUILDS:
            cell = a.cloud.cells.get((machine, build, windows))
            if cell and cell.seconds:
                name = label.partition(" (")[0].replace(" ", "\n", 1)
                rows.append((name, build, cell.mean, cell.deviation, False))
    return rows


# --- figures -----------------------------------------------------------------------------


def make_figures(a: Analysis) -> dict[str, Figure]:
    """Every figure that the available results support, by file name."""
    made: dict[str, Figure] = {}
    if a.times:
        made["fig_runtimes"] = figures.runtimes(a.times, a.gaps, a.execution)
    panels, notes = {}, {}
    for instrument in STAGED:
        panel = {b: a.stages[instrument, b] for b in BUILDS if (instrument, b) in a.stages}
        if panel:
            n = a.selected[instrument, next(iter(panel))][0].windows
            title = f"{INSTRUMENT_LABELS[instrument]}, {n} science windows"
            panels[title] = panel
            absent = [b for b in BUILDS if b not in panel]
            notes[title] = "\n".join(
                f"{figures.SHORT_LABELS[b]} {a.gaps.get((instrument, b), 'missing')}"
                for b in absent
            )
    if panels:
        made["fig_stages"] = figures.stages(panels, notes, a.execution)
    if a.sources:
        made["fig_source_residuals"] = figures.sources(a.sources)
    if any(a.images.values()):
        made["fig_image_residuals"] = figures.images(a.images)
    if a.scaling.usable:
        prefix = "TEST_" if a.scaling.test_data else ""
        made[f"{prefix}fig_scaling"] = figures.scaling(a.scaling, a.execution)
        sizes = sorted({n for n, _ in a.scaling_stages})
        if sizes:
            # The largest size with ARM64 and something to compare it with, if there is one.
            compared = [
                n
                for n in sizes
                if (n, "arm64") in a.scaling_stages
                and any((n, r) in a.scaling_stages for r in REFERENCES)
            ]
            n = (compared or sizes)[-1]
            panel = {b: a.scaling_stages[n, b] for b in BUILDS if (n, b) in a.scaling_stages}
            title = f"IBIS/ISGRI, {n} science windows"
            note = "TEST DATA: not a result" if a.scaling.test_data else ""
            made[f"{prefix}fig_scaling_stages"] = figures.stages(
                {title: panel}, {title: note}, a.execution
            )
    if rows := _processor_rows(a, PROCESSOR_FIGURE_WINDOWS):
        made["fig_processors"] = figures.processors(rows, PROCESSOR_FIGURE_WINDOWS)
    return made


# --- tables ------------------------------------------------------------------------------


def _provenance_table(a: Analysis) -> str:
    rows = []
    for build in BUILDS:
        run = next((r[0] for (_, b), r in a.selected.items() if b == build), None)
        if run is None or run.record is None:
            rows.append([BUILD_LABELS[build], *[tables.ABSENT] * 3, a.settings.execution(build)])
            continue
        identity = run.record["image_identity"]
        rows.append(
            [
                BUILD_LABELS[build],
                rf"\texttt{{{tables.escape(run.record['image'].split(':')[-1])}}}",
                rf"\texttt{{{run.image_id.removeprefix('sha256:')[:12]}}}",
                identity["architecture"],
                a.settings.execution(build),
            ]
        )
    return tables.tabular(
        "lllll",
        [["Build", "Image tag", "Image ID", "Architecture", f"Execution on {a.settings.host_cpu}"]],
        [rows],
    )


def _runtime_table(a: Analysis) -> str:
    rows = []
    for instrument in INSTRUMENTS:
        cells = []
        for build in BUILDS:
            values = a.times.get((instrument, build))
            if not values:
                cells.append(tables.ABSENT)
            elif len(values) > 1:
                cells.append(
                    tables.with_error(float(np.mean(values)), float(np.std(values, ddof=1)))
                )
            else:
                cells.append(f"{values[0]:.1f}")
        runs = [len(a.times.get((instrument, b), [])) for b in BUILDS]
        windows = next((r[0].windows for (i, _), r in a.selected.items() if i == instrument), None)
        rows.append(
            [
                INSTRUMENT_LABELS[instrument],
                str(windows or tables.ABSENT),
                "/".join(map(str, runs)) if len(set(runs)) > 1 else str(runs[0]),
                *cells,
                *(tables.number(a.speedup(instrument, r)) for r in REFERENCES),
            ]
        )
    notes = [f"{a.execution}. Wall-clock time includes container start-up."]
    notes.append(
        "Errors are sample standard deviations, given only where a build ran more than once."
    )
    notes += [f"{INSTRUMENT_LABELS[i]}, {BUILD_LABELS[b]}: {why}" for (i, b), why in a.gaps.items()]
    return tables.tabular(
        "lcccccrr",
        [
            [
                "Instrument",
                "Windows",
                "Runs",
                "ARM64 (s)",
                "Rebuild (s)",
                "Official (s)",
                "Rebuild/ARM64",
                "Official/ARM64",
            ]
        ],
        [rows],
        notes,
    )


def _mean(values: list[float] | None) -> float | None:
    return float(np.mean(values)) if values else None


def _stage_ratio(ours: float | None, theirs: float | None) -> float | None:
    if ours is None or theirs is None or ours < MIN_RATIO_SECONDS:
        return None
    return theirs / ours


def _seconds_cell(values: list[float] | None) -> str:
    """One decimal, with the sample standard deviation when there are repeats."""
    if not values:
        return tables.ABSENT
    text = f"{np.mean(values) + 0.0:.1f}"
    text = "0.0" if text == "-0.0" else text
    return rf"\ensuremath{{{text}\pm{np.std(values, ddof=1):.1f}}}" if len(values) > 1 else text


def _stage_rows(name: str, panel: dict[str, StageTimes], instrument: str) -> list[list[str]]:
    rows = []
    lines: list[tuple[str, dict[str, list[float]]]] = [
        (stage, {b: panel[b][stage] for b in panel}) for stage in stages.stage_names(instrument)
    ]
    whole = {b: [sum(v) for v in zip(*panel[b].values(), strict=True)] for b in panel}
    for stage, times in [*lines, ("Total run time", whole)]:
        if not any(any(values) for values in times.values()):
            continue
        ours = _mean(times.get("arm64"))
        rows.append(
            [
                name if not rows else "",
                stage,
                *(_seconds_cell(times.get(b)) for b in BUILDS),
                *(tables.number(_stage_ratio(ours, _mean(times.get(r))), 2) for r in REFERENCES),
            ]
        )
    return rows


STAGE_HEADER = [
    "Instrument",
    "Stage",
    "ARM64",
    "Rebuild",
    "Official",
    "Rebuild/ARM64",
    "Official/ARM64",
]


def _repeat_note(panels: dict[Any, StageTimes]) -> str:
    counts = {len(next(iter(times.values()))) for times in panels.values()}
    if not counts:
        return "No runs."
    if counts == {1}:
        return "One run per build, so no errors are given."
    return f"Mean and sample standard deviation of {min(counts)} to {max(counts)} runs per build."


def _stage_table(groups: list[list[list[str]]], a: Analysis, repeats: str) -> str:
    return tables.tabular(
        "llrrrrr",
        [STAGE_HEADER],
        groups,
        [
            f"Exclusive seconds: time in a task minus time in tasks it launched. {a.execution}.",
            "The stages add up to the run time. A driver's own time includes the start-up of the",
            "programs it launches, up to their first log line. Log times are cut to whole seconds,",
            "so the time outside logged tasks can be slightly negative, and ratios are given only",
            f"for stages of at least {MIN_RATIO_SECONDS:.0f} s on ARM64.",
            repeats,
        ],
    )


def _pair(a: str, b: str) -> str:
    return rf"{figures.SHORT_LABELS[a]} \ensuremath{{-}} {figures.SHORT_LABELS[b].replace('x86-64 ', '')}"


def _spread_cells(values: np.ndarray) -> list[str]:
    s = residuals.spread(values)
    return [str(s.n), *(tables.bound(v) for v in (s.rms, s.top_percent, s.largest))]


SPREAD_HEADER = [
    r"\ensuremath{n}",
    r"rms/\ensuremath{\sigma}",
    r"99\%/\ensuremath{\sigma}",
    r"max/\ensuremath{\sigma}",
]


def _source_table(
    rows_by_group: list[tuple[str, list[tuple[str, str, SourceComparison | None]]]],
) -> str:
    groups, notes = [], []
    for name, comparisons in rows_by_group:
        rows = []
        for first, second, c in comparisons:
            cells = [tables.ABSENT] * 10
            if c is not None:
                cells = [
                    *_spread_cells(c.flux_sigma),
                    *_spread_cells(c.position_sigma),
                    str(len(c.only_first)),
                    str(len(c.only_second)),
                ]
                notes.append(
                    f"{name}, {first} - {second}: {c.errors_from_image} errors read from the "
                    f"variance image; {c.without_error} matched fluxes have no error at all."
                )
            rows.append([name if not rows else "", _pair(first, second), *cells])
        groups.append(rows)
    return tables.tabular(
        "llrrrrrrrrrr",
        [
            [
                "",
                "",
                r"\multicolumn{4}{c}{Flux}",
                r"\multicolumn{4}{c}{Position}",
                r"\multicolumn{2}{c}{Found only in}",
            ],
            ["Data", "Builds", *SPREAD_HEADER, *SPREAD_HEADER, "first", "second"],
        ],
        groups,
        [
            "All matched sources, in units of the error of one run of the second build.",
            "Where the IBIS source list gives no flux error, the variance image supplies it.",
            "SPI positions are fixed at catalogue values.",
            *notes,
        ],
    )


def _unmatched_table(a: Analysis) -> str:
    rows = [
        [
            INSTRUMENT_LABELS[instrument],
            _pair(first, second),
            figures.SHORT_LABELS[build],
            tables.escape(s.name),
            s.product,
            f"{s.band[0]:g}--{s.band[1]:g}" if s.band else tables.ABSENT,
            tables.number(s.flux),
            tables.number(s.significance),
        ]
        for (instrument, first, second), c in a.sources.items()
        for build, found in ((first, c.only_first), (second, c.only_second))
        for s in found
    ]
    if not rows:
        rows = [[r"\multicolumn{8}{l}{None: every source was found by both builds.}"]]
    header = [
        "Instrument",
        "Builds",
        "Found only in",
        "Source",
        "Image",
        "Band (keV)",
        "Flux",
        "Significance",
    ]
    return tables.tabular("llllllrr", [header], [rows])


def _image_table(a: Analysis) -> str:
    cut = f"{100 * residuals.EXPOSURE_CUT:.0f} per cent"
    groups, notes = [], []
    for instrument in INSTRUMENTS:
        kinds = [group for i, group, _ in figures.IMAGE_PANELS if i == instrument]
        for kind in kinds:
            rows = []
            for first, second in PAIRS:
                p = a.images.get((instrument, first, second), {}).get(kind)
                cells = [tables.ABSENT] * 5
                if p is not None:
                    s = residuals.spread(p.sigma)
                    cells = [
                        tables.number(float(s.n)),
                        tables.percent_equal(p.equal, s.n),
                        *(tables.bound(v) for v in (s.rms, s.top_percent, s.largest)),
                    ]
                    notes.append(
                        f"{INSTRUMENT_LABELS[instrument]} {kind}, {first} - {second}: {p.excluded} "
                        f"pixels below the cut, largest residual there {p.excluded_largest:.2g}; "
                        f"{p.invalid_mismatch} pixels valid in one build."
                    )
                name = f"{INSTRUMENT_LABELS[instrument]}, {kind}"
                rows.append([name if not rows else "", _pair(first, second), *cells])
            groups.append(rows)
    return tables.tabular(
        "llrrrrr",
        [["Image", "Builds", SPREAD_HEADER[0], r"equal (\%)", *SPREAD_HEADER[1:]]],
        groups,
        [
            "Residuals over the noise plane of the second build, all bands pooled.",
            f"Only pixels above {cut} of the largest exposure. JEM-X window and SPI images have no",
            "exposure plane; one over the variance stands in for it.",
            "Pixels in one image are correlated.",
            *notes,
        ],
    )


UNIT_LATEX = {
    "count/s": r"count\,s\ensuremath{^{-1}}",
    "count/s/cm2": r"count\,s\ensuremath{^{-1}}\,cm\ensuremath{^{-2}}",
    "photon/s/cm2": r"photon\,s\ensuremath{^{-1}}\,cm\ensuremath{^{-2}}",
}


def _crab_table(a: Analysis) -> str:
    groups = []
    for instrument in ("ibis", "jemx", "spi"):
        builds = {b: residuals._keyed(a.crab.get((instrument, b), [])) for b in BUILDS}
        rows = []
        for key in dict.fromkeys(k for b in builds.values() for k in b):
            product, _, band, _ = key
            fluxes = {b: s[key] for b, s in builds.items() if key in s}
            cells = [
                tables.with_error(fluxes[b].flux, fluxes[b].error) if b in fluxes else tables.ABSENT
                for b in BUILDS
            ]
            differences = [
                tables.bound(abs(fluxes["arm64"].flux - fluxes[r].flux) / fluxes[r].error)
                if "arm64" in fluxes and r in fluxes
                else tables.ABSENT
                for r in REFERENCES
            ]
            rows.append(
                [
                    INSTRUMENT_LABELS[instrument] if not rows else "",
                    product,
                    f"{band[0]:g}--{band[1]:g}" if band else tables.ABSENT,
                    *cells,
                    *differences,
                    UNIT_LATEX[residuals.FLUX_UNITS[instrument]],
                ]
            )
        groups.append(rows)
    return tables.tabular(
        "lllrrrrrl",
        [
            [
                "",
                "",
                "",
                r"\multicolumn{3}{c}{Crab flux}",
                r"\multicolumn{2}{c}{\ensuremath{|\Delta F|/\sigma_F}}",
                "",
            ],
            [
                "Instrument",
                "Image",
                "Band (keV)",
                "ARM64",
                "Rebuild",
                "Official",
                "Rebuild",
                "Official",
                "Unit",
            ],
        ],
        groups,
        ["Twelve-digit entries are science window identifiers."],
    )


def _value_table(a: Analysis) -> str:
    groups = []
    for instrument in INSTRUMENTS:
        rows = []
        for product in residuals.VALUE_PRODUCTS[instrument]:
            found = [a.values.get((instrument, "arm64", r), {}).get(product) for r in REFERENCES]
            present = next((f for f in found if f), None)
            cells = []
            for f in found:
                if f is None:
                    cells += [tables.ABSENT] * 2
                elif f.problems:
                    cells += [r"\textbf{mismatch}", tables.ABSENT]
                else:
                    cells += [tables.percent_equal(f.equal, f.values), tables.bound(f.max_relative)]
            rows.append(
                [
                    INSTRUMENT_LABELS[instrument] if not rows else "",
                    product,
                    f"{present.values:,}".replace(",", r"\,") if present else tables.ABSENT,
                    *cells,
                ]
            )
        groups.append(rows)
    notes = [
        "Equal: percentage of numbers with the same bit pattern on ARM64 and the reference, rounded down.",
        "Largest difference is relative to the largest value in the same column or image.",
        "The SPI processing date (DAY_ID) is left out.",
    ]
    for (instrument, first, second), products in a.values.items():
        notes += [
            f"{instrument} {first} - {second}, {n}: {p}"
            for n, f in products.items()
            for p in f.problems
        ]
    return tables.tabular(
        "llrrrrr",
        [
            ["", "", "", r"\multicolumn{2}{c}{Rebuild}", r"\multicolumn{2}{c}{Official}"],
            ["Instrument", "Product", "Values", r"equal (\%)", "largest", r"equal (\%)", "largest"],
        ],
        groups,
        notes,
    )


def _scaling_table(a: Analysis) -> str:
    rows = []
    for windows in a.scaling.sizes:
        cells = {b: a.scaling.cell(windows, b) for b in BUILDS}
        row, counts = [], []
        for cell in cells.values():
            counts.append(len(cell.seconds) if cell else 0)
            if cell is None or not cell.seconds:
                row.append(tables.ABSENT)
            elif cell.deviation is None:
                row.append(f"{cell.mean:.1f}")
            else:
                row.append(tables.with_error(cell.mean, cell.deviation))
        ours = cells["arm64"]
        ratios = [
            c.mean / ours.mean if ours and ours.seconds and (c := cells[r]) and c.seconds else None
            for r in REFERENCES
        ]
        runs = "/".join(map(str, counts)) if len(set(counts)) > 1 else str(counts[0])
        rows.append([str(windows), runs, *row, *(tables.number(r) for r in ratios)])
    return tables.tabular(
        "rcrrrrr",
        [
            [
                "Windows",
                "Runs",
                "ARM64 (s)",
                "Rebuild (s)",
                "Official (s)",
                "Rebuild/ARM64",
                "Official/ARM64",
            ]
        ],
        [rows],
        [
            f"IBIS/ISGRI, {a.scaling.energy_band}. {a.execution}.",
            "Errors are sample standard deviations, given only where a build ran more than once.",
            *(i.message for i in a.scaling.issues if i.level == "warn"),
        ],
    )


def _cloud_table(a: Analysis) -> str:
    sizes = a.cloud.sizes
    groups = []
    for machine, label in MACHINES.items():
        rows = []
        for build in BUILDS:
            cells = [a.cloud.cells.get((machine, build, n)) for n in sizes]
            if not any(cells):
                continue
            row = []
            for cell in cells:
                if cell is None or not cell.seconds:
                    row.append(tables.ABSENT)
                elif cell.deviation is None:
                    row.append(f"{cell.mean:.0f}")
                else:
                    row.append(tables.with_error(cell.mean, cell.deviation))
            rows.append(["" if rows else label, BUILD_LABELS[build], *row])
        groups.append(rows)
    return tables.tabular(
        "ll" + "r" * len(sizes),
        [["Processor", "Build", *(f"{n} windows (s)" for n in sizes)]],
        groups,
        [
            "IBIS/ISGRI on AWS EC2 machines with 8 virtual CPUs and 16 GiB. Nothing is emulated.",
            "Errors are sample standard deviations, given only where a build ran more than once.",
        ],
    )


def _processor_stages(a: Analysis) -> list[tuple[str, str, StageTimes]]:
    """Stage times of the same work on every processor, as (processor, build, times)."""
    times = {
        ("apple", b): t for (n, b), t in a.scaling_stages.items() if n == PROCESSOR_STAGE_WINDOWS
    }
    times |= a.cloud_stages
    return [(p, b, times[p, b]) for p in PROCESSOR_NAMES for b in BUILDS if (p, b) in times]


def _processor_stage_table(a: Analysis) -> str:
    columns = _processor_stages(a)
    short = [name for name in stages.STAGES["ibis"] if name in ("Set-up", "Catalogue")]
    minor = [*short, stages.OTHER, stages.REMAINDER]
    rows = [
        [name, *(f"{_mean(times[name]) or 0:.0f}" for _, _, times in columns)]
        for name in stages.stage_names("ibis")
        if name not in minor
    ]
    rows.append(["Other", *(f"{sum(_mean(t[n]) or 0 for n in minor):.0f}" for _, _, t in columns)])
    total = ["Total", *(f"{sum(_mean(v) or 0 for v in t.values()):.0f}" for _, _, t in columns)]
    spans = [(p, sum(q == p for q, _, _ in columns)) for p in dict.fromkeys(c[0] for c in columns)]
    names = {"arm64": "ARM64", "x86": "Rebuild", "x86-isdc": "Official"}
    return tables.tabular(
        "l" + "r" * len(columns),
        [
            ["", *(rf"\multicolumn{{{n}}}{{c}}{{{PROCESSOR_NAMES[p]}}}" for p, n in spans)],
            ["Stage", *(names[b] for _, b, _ in columns)],
        ],
        [rows, [total]],
        [
            f"IBIS/ISGRI, {PROCESSOR_STAGE_WINDOWS} windows. Mean exclusive seconds per stage.",
            "The x86-64 builds are translated on the Apple computer and native elsewhere.",
        ],
    )


def _processor_stage_macros(a: Analysis) -> dict[str, str | None]:
    """Time in the driver programs, and in everything else, on each processor."""
    out: dict[str, str | None] = {}
    seconds: dict[tuple[str, str], tuple[float, float]] = {}
    for processor, build, times in _processor_stages(a):
        name = f"Stage{MACHINE_MACROS.get(processor, 'Apple')}{BUILD_MACROS[build]}"
        driver = _mean(times[stages.DRIVERS]) or 0.0
        total = sum(_mean(v) or 0.0 for v in times.values())
        out[f"{name}DriverSeconds"] = f"{driver:.0f}"
        out[f"{name}DriverPercent"] = f"{100 * driver / total:.0f}"
        out[f"{name}ToolSeconds"] = f"{total - driver:.0f}"
        imaging = _mean(times["Imaging and mosaic"]) or 0.0
        out[f"{name}ImagingSeconds"] = f"{imaging:.0f}"
        out[f"{name}WithoutImagingSeconds"] = f"{total - imaging:.0f}"
        seconds[processor, build] = driver, total
    if ("apple", "arm64") in seconds and ("apple", "x86-isdc") in seconds:
        ours, official = seconds["apple", "arm64"], seconds["apple", "x86-isdc"]
        out["StageAppleSavedDriverSeconds"] = f"{official[0] - ours[0]:.0f}"
        out["StageAppleSavedSeconds"] = f"{official[1] - ours[1]:.0f}"
    return out


def _energy_table(energy: Energy) -> str:
    rows = [
        [
            BUILD_LABELS[build].split(" (")[0],
            f"{energy.values(build, 'run_watts').mean():.1f}",
            f"{energy.values(build, 'total_wh').mean():.2f}",
            f"{energy.values(build, 'extra_wh').mean():.2f}",
            f"{energy.grams(build).mean():.2f}",
        ]
        for build in BUILDS
    ]
    return tables.tabular(
        "lrrrr",
        [
            ["", "Power", "Total", "Above idle", r"CO$_2$e"],
            ["Build", "(W)", "(Wh)", "(Wh)", "(g)"],
        ],
        [rows],
        ["Whole computer, from the totals that macOS keeps."],
    )


def _energy_macros(energy: Energy) -> dict[str, str | None]:
    scatter = [energy.scatter_percent(build) for build in BUILDS]
    out: dict[str, str | None] = {
        "EnergyRepeats": str(energy.repeats),
        "EnergyRuns": str(energy.runs),
        "EnergyRunsLeftOut": str(len(energy.issues)),
        "EnergyScatterPercent": str(math.ceil(max(scatter))),
    }
    for build in BUILDS:
        name = BUILD_MACROS[build]
        out[f"EnergyWatts{name}"] = f"{energy.values(build, 'run_watts').mean():.1f}"
        out[f"EnergyIdleWatts{name}"] = f"{energy.values(build, 'idle_watts').mean():.0f}"
        out[f"EnergyWattHours{name}"] = f"{energy.values(build, 'total_wh').mean():.1f}"
        out[f"EnergyGrams{name}"] = f"{energy.grams(build).mean():.2f}"
        if build != "arm64":
            out[f"EnergySaving{name}"] = f"{energy.saving_percent(build):.0f}"
    return out


def make_tables(a: Analysis) -> dict[str, str]:
    """Every table that the available results support, by file name."""
    made = {
        "tab_builds": _provenance_table(a),
        "tab_runtimes": _runtime_table(a),
        "tab_source_residuals": _source_table(
            [
                (
                    INSTRUMENT_LABELS[i],
                    [(x, y, a.sources.get((i, x, y))) for x, y in PAIRS],
                )
                for i in INSTRUMENTS
            ],
        ),
        "tab_unmatched_sources": _unmatched_table(a),
        "tab_image_residuals": _image_table(a),
        "tab_values": _value_table(a),
        "tab_crab": _crab_table(a),
    }
    groups = [
        _stage_rows(INSTRUMENT_LABELS[i], panel, i)
        for i in STAGED
        if (panel := {b: a.stages[i, b] for b in BUILDS if (i, b) in a.stages})
    ]
    if groups:
        made["tab_stages"] = _stage_table(groups, a, _repeat_note(a.stages))
    if a.cloud.usable:
        made["tab_cloud"] = _cloud_table(a)
    if a.cloud_stages:
        made["tab_processor_stages"] = _processor_stage_table(a)
    if a.energy.usable:
        made["tab_energy"] = _energy_table(a.energy)
    if a.scaling.usable and not a.scaling.test_data:
        made["tab_scaling"] = _scaling_table(a)
        scaled = [
            _stage_rows(f"IBIS, {n}", panel, "ibis")
            for n in a.scaling.sizes
            if (panel := {b: a.scaling_stages[n, b] for b in BUILDS if (n, b) in a.scaling_stages})
        ]
        if scaled:
            made["tab_scaling_stages"] = _stage_table(scaled, a, _repeat_note(a.scaling_stages))
        if a.scaling_sources:
            made["tab_scaling_residuals"] = _source_table(
                [
                    (f"IBIS, {n}", [(x, y, a.scaling_sources.get((n, x, y))) for x, y in PAIRS])
                    for n in a.scaling.sizes
                ],
            )
    return made


# --- quoted numbers ----------------------------------------------------------------------


def _spread_macros(name: str, suffix: str, values: np.ndarray | None) -> dict[str, str | None]:
    """Count, rms, 99th percentile and maximum of residuals in units of the error."""
    s = residuals.spread(values) if values is not None else residuals.Spread(0)
    return {
        f"{name}Count{suffix}": tables.number(float(s.n))
        if s.n >= 10_000
        else str(s.n or "") or None,
        f"{name}SigmaRms{suffix}": tables.bound(s.rms),
        f"{name}SigmaTopPercent{suffix}": tables.bound(s.top_percent),
        f"{name}SigmaMax{suffix}": tables.bound(s.largest),
    }


def make_macros(a: Analysis) -> dict[str, str | None]:
    """Every quoted number. ``None`` marks one that has no valid run behind it."""
    out: dict[str, str | None] = {}
    host = a.settings
    out["HostCpu"], out["Emulator"] = host.host_cpu, host.emulator
    selected = [r for runs in a.selected.values() for r in runs]
    counts = {len(v) for v in a.times.values()}
    out["ValidationRepeats"] = (
        "--".join(map(str, sorted({min(counts), max(counts)}))) if counts else None
    )
    out["RunsUsable"], out["RunsExpected"] = str(len(selected)), str(len(a.runs))
    sha = next((r.record["ic_master_sha256"] for r in selected if r.record), None)
    out["CalibrationChecksum"] = rf"\texttt{{{sha[:12]}}}" if sha else None

    out["ExposureCutPercent"] = f"{100 * residuals.EXPOSURE_CUT:.0f}"

    for instrument in INSTRUMENTS:
        name = INSTRUMENT_MACROS[instrument]
        runs = [r for r in selected if r.instrument == instrument]
        out[f"{name}Windows"] = str(runs[0].windows) if runs else None
        tool = EXPECTED_TOOLS[instrument][0]
        versions = (runs[0].record or {})["tool_versions"].get(tool) if runs else None
        out[f"{name}Version"] = "/".join(versions) if versions else None
        for build in BUILDS:
            seconds = a.mean_seconds(instrument, build)
            out[f"{name}Seconds{BUILD_MACROS[build]}"] = (
                None if seconds is None else f"{seconds:.0f}"
            )
        for reference in REFERENCES:
            suffix = BUILD_MACROS[reference]
            out[f"{name}Speedup{suffix}"] = tables.number(a.speedup(instrument, reference))
            key = (instrument, "arm64", reference)
            sources, pools = a.sources.get(key), a.images.get(key, {})
            out[f"{name}SourcesUnmatched{suffix}"] = (
                str(len(sources.only_first) + len(sources.only_second)) if sources else None
            )
            out |= _spread_macros(f"{name}Flux", suffix, sources and sources.flux_sigma)
            if instrument in residuals.POSITION_INSTRUMENTS:
                out |= _spread_macros(f"{name}Position", suffix, sources and sources.position_sigma)
                out[f"{name}PositionArcsecMax{suffix}"] = (
                    tables.bound(residuals.spread(sources.position_arcsec).largest)
                    if sources
                    else None
                )
            if instrument == "omc":
                magnitudes = residuals.spread(sources.magnitude_difference) if sources else None
                out[f"{name}MagnitudeMax{suffix}"] = magnitudes and tables.bound(magnitudes.largest)
                out[f"{name}MagnitudeCount{suffix}"] = magnitudes and str(magnitudes.n)
            else:
                sigma = np.concatenate([p.sigma for p in pools.values()]) if pools else None
                out |= _spread_macros(f"{name}Pixel", suffix, sigma)
        for build in BUILDS:
            crab = a.crab.get((instrument, build), [])
            if instrument != "omc":
                suffix = BUILD_MACROS[build]
                out[f"{name}CrabFlux{suffix}"] = (
                    tables.with_error(crab[0].flux, crab[0].error) if crab else None
                )
                out[f"{name}CrabSignificance{suffix}"] = (
                    f"{crab[0].significance:.2f}" if crab else None
                )

    for reference in REFERENCES:
        ratios = [a.speedup(i, reference) for i in INSTRUMENTS]
        complete = [r for r in ratios if r is not None]
        whole = len(complete) == len(INSTRUMENTS)
        suffix = BUILD_MACROS[reference]
        out[f"SpeedupSmallest{suffix}"] = tables.number(min(complete)) if whole else None
        out[f"SpeedupLargest{suffix}"] = tables.number(max(complete)) if whole else None

    if a.scaling.usable and not a.scaling.test_data:
        for n in a.scaling.sizes:
            name = f"Scaling{tables.spell(n)}"
            ours = a.scaling.cell(n, "arm64")
            for build in BUILDS:
                cell = a.scaling.cell(n, build)
                has = cell is not None and bool(cell.seconds)
                suffix = BUILD_MACROS[build]
                out[f"{name}Runs{suffix}"] = str(len(cell.seconds)) if cell else "0"
                out[f"{name}Seconds{suffix}"] = f"{cell.mean:.0f}" if cell and has else None
                out[f"{name}SecondsPerWindow{suffix}"] = (
                    tables.number(cell.mean / n) if cell and has else None
                )
                if build != "arm64":
                    out[f"{name}Speedup{suffix}"] = (
                        tables.number(cell.mean / ours.mean)
                        if cell and has and ours and ours.seconds
                        else None
                    )
                    pair = a.scaling_sources.get((n, "arm64", build))
                    out |= _spread_macros(f"{name}Flux", suffix, pair and pair.flux_sigma)
                    # One source at the very edge of a window has a meaningless flux in every build.
                    rest = np.sort(pair.flux_sigma)[:-1] if pair else np.empty(0)
                    out[f"{name}FluxSigmaSecond{suffix}"] = (
                        tables.bound(float(rest[-1])) if rest.size else None
                    )
                    out[f"{name}SourcesOnlyOne{suffix}"] = (
                        str(len(pair.only_first) + len(pair.only_second)) if pair else None
                    )
    if a.cloud.usable:
        out |= _cloud_macros(a.cloud)
        out |= _processor_stage_macros(a)
    if a.energy.usable:
        out |= _energy_macros(a.energy)
    return out


def _cloud_macros(cloud: Cloud) -> dict[str, str | None]:
    out: dict[str, str | None] = {
        "CloudMosaicsCompared": str(cloud.mosaics_compared),
        "CloudMosaicsEqual": str(cloud.mosaics_equal),
    }
    for (machine, build, windows), cell in cloud.cells.items():
        name = f"Cloud{MACHINE_MACROS[machine]}{BUILD_MACROS[build]}{tables.spell(windows)}"
        out[f"{name}Seconds"] = f"{cell.mean:.0f}" if cell.seconds else None
        out[f"{name}Runs"] = str(len(cell.seconds))
    for windows in cloud.sizes:
        size = tables.spell(windows)
        for machine in ("intel", "amd"):
            name = f"Cloud{MACHINE_MACROS[machine]}"
            ours = (machine, "x86")
            slower = ratio(cloud, ("graviton4", "arm64"), ours, windows)
            out[f"{name}GravitonRatio{size}"] = tables.number(slower)
            official = ratio(cloud, (machine, "x86-isdc"), ours, windows)
            out[f"{name}OfficialRatio{size}"] = tables.number(official)
    # ARM64 uses less energy only below this share of the other processor's power.
    if cloud.sizes:
        for machine in ("intel", "amd"):
            slower = ratio(cloud, ("graviton4", "arm64"), (machine, "x86"), cloud.sizes[-1])
            name = f"Cloud{MACHINE_MACROS[machine]}BreakEven"
            out[name] = None if slower is None else f"{100 / slower:.0f}"
    for build, pair in cloud.largest.items():
        name = f"CloudLargest{BUILD_MACROS[build]}"
        out[f"{name}SourcesMatched"] = str(len(pair.flux_sigma) + pair.without_error)
        out[f"{name}SourcesUnmatched"] = str(len(pair.only_first) + len(pair.only_second))
        out |= _spread_macros("CloudLargestFlux", BUILD_MACROS[build], pair.flux_sigma)
    return out


# --- export ------------------------------------------------------------------------------


def fingerprint(settings: Settings) -> tuple[tuple[str, int], ...]:
    """Changes whenever a run record or the scaling results are written."""
    root = settings.results_root
    files = sorted((root / VALIDATION_DIR).glob("*/*/rep_*/run.json"))
    files.append(settings.scaling_test_file or root / BENCHMARK_FILE)
    files += sorted((root / CLOUD_DIR).glob("*/runs/osa11.2/run_scw*/rep_*/result.json"))
    files.append(root / ENERGY_FILE)
    return tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists())


def export(a: Analysis) -> list[Path]:
    """Write figures, tables, numbers and a manifest. Removes files of the last export."""
    out = a.settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / MANIFEST
    if manifest.exists():
        # Otherwise a result that is no longer valid would stay behind looking current.
        for name in json.loads(manifest.read_text()).get("files", []):
            if Path(name).name == name:
                (out / name).unlink(missing_ok=True)
    written = []
    # A fixed date keeps the PDFs byte-identical when nothing has changed.
    info = {"CreationDate": None, "ModDate": None}
    for name, figure in make_figures(a).items():
        figure.savefig(out / f"{name}.pdf", metadata=info)
        written.append(out / f"{name}.pdf")
    for name, text in make_tables(a).items():
        (out / f"{name}.tex").write_text(text)
        written.append(out / f"{name}.tex")
    (out / "numbers.tex").write_text(tables.macros(make_macros(a)))
    written.append(out / "numbers.tex")
    record = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": [p.name for p in written],
        "host": a.execution,
        "issues": [{"level": i.level, "message": i.message} for i in a.issues],
        "runs": [
            {
                "build": r.build,
                "instrument": r.instrument,
                "repeat": r.repeat,
                "status": r.status,
                "detail": r.detail,
                "timing_problem": r.timing_problem,
                "used": r in a.selected.get((r.instrument, r.build), []),
                "finished": (r.record or {}).get("finished"),
                "image_id": r.image_id,
                "calibration": (r.record or {}).get("ic_master_sha256"),
            }
            for r in a.runs
        ],
    }
    manifest.write_text(json.dumps(record, indent=2) + "\n")
    return [*written, manifest]
