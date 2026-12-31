"""Matplotlib figures at MNRAS column widths.

Colours were checked for colour-vision deficiency and are spaced in lightness so that they
survive greyscale printing. Markers and hatching repeat the same information.
"""

from __future__ import annotations

import math
from typing import Any

import matplotlib as mpl
import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

from integral.analytics.residuals import EXPOSURE_CUT, ImageComparison, SourceComparison
from integral.analytics.runs import BUILD_LABELS, BUILDS, INSTRUMENT_LABELS, INSTRUMENTS, REFERENCES
from integral.analytics.scaling import Scaling
from integral.analytics.stages import REMAINDER

SINGLE = 84 / 25.4  # inches
DOUBLE = 174 / 25.4
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
COLOURS = {"arm64": "#1757ac", "x86": "#e0662a", "x86-isdc": "#f2a600"}
MARKERS = {"arm64": "o", "x86": "s", "x86-isdc": "D"}
HATCHES = {"arm64": "", "x86": "////", "x86-isdc": "...."}
SHORT_LABELS = {"arm64": "ARM64", "x86": "x86-64 rebuild", "x86-isdc": "x86-64 official"}

STYLE: Any = {
    "font.family": "STIXGeneral",
    "mathtext.fontset": "stix",
    "font.size": 8,
    "axes.titlesize": 8,
    "axes.labelsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "legend.frameon": False,
    "axes.edgecolor": MUTED,
    "axes.linewidth": 0.5,
    "axes.labelcolor": INK,
    "text.color": INK,
    "xtick.color": INK,
    "ytick.color": INK,
    "xtick.major.width": 0.5,
    "ytick.major.width": 0.5,
    "hatch.linewidth": 0.4,
    "lines.linewidth": 1.2,
    "pdf.fonttype": 42,
    "svg.fonttype": "none",
}


def _figure(width: float, height_mm: float) -> Figure:
    return Figure(figsize=(width, height_mm / 25.4), layout="constrained")


def _clean(ax: Axes, grid: str) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis=grid, color=GRID, linewidth=0.5)  # pyright: ignore[reportArgumentType]
    ax.set_axisbelow(True)


def _build_handles(builds: tuple[str, ...]) -> list[Patch]:
    return [
        Patch(
            facecolor=COLOURS[b],
            edgecolor=INK,
            linewidth=0.4,
            hatch=HATCHES[b],
            label=BUILD_LABELS[b],
        )
        for b in builds
    ]


def _bar(ax: Axes, y: float, height: float, build: str, value: float, spread: float | None) -> None:
    ax.barh(
        y,
        value,
        height=height,
        color=COLOURS[build],
        edgecolor=INK,
        linewidth=0.4,
        hatch=HATCHES[build],
        xerr=spread,
        error_kw={"elinewidth": 0.8, "capsize": 1.5, "ecolor": INK},
    )


def runtimes(
    times: dict[tuple[str, str], list[float]], gaps: dict[tuple[str, str], str], execution: str
) -> Figure:
    """Run time by instrument and build. ``gaps`` holds the reason for each absent bar."""
    with mpl.rc_context(STYLE):
        fig = _figure(SINGLE, 88)
        ax = fig.subplots()
        longest = max((np.mean(v) for v in times.values()), default=1.0)
        counts = {len(v) for v in times.values() if v}
        for i, instrument in enumerate(INSTRUMENTS):
            for j, build in enumerate(BUILDS):
                y = i + (j - 1) * 0.27
                values = times.get((instrument, build))
                if not values:
                    reason = gaps.get((instrument, build), "no usable run")
                    ax.text(longest * 0.012, y, reason, va="center", fontsize=7, color=MUTED)
                    continue
                mean = float(np.mean(values))
                spread = float(np.std(values, ddof=1)) if len(values) > 1 else None
                _bar(ax, y, 0.23, build, mean, spread)
                suffix = f" ({len(values)})" if len(counts) > 1 else ""
                ax.text(
                    mean + (spread or 0) + longest * 0.015,
                    y,
                    f"{mean:.0f}{suffix}",
                    va="center",
                    fontsize=7,
                )
        ax.set_yticks(range(len(INSTRUMENTS)), [INSTRUMENT_LABELS[i] for i in INSTRUMENTS])
        ax.tick_params(axis="y", length=0)
        ax.set_ylim(len(INSTRUMENTS) - 0.5, -0.5)
        ax.set_xlim(0, longest * 1.14)
        ax.set_xlabel(f"Wall-clock time (s), {_runs_text(counts)} per bar\n{execution}")
        _clean(ax, "x")
        fig.legend(handles=_build_handles(BUILDS), loc="outside upper left", ncols=1)
        return fig


SHORT_STAGE = 5.0  # seconds
SHORT_STAGES = "Other stages"
Panel = dict[str, dict[str, list[float]]]  # build, stage, one value per repeat


def _fold_short_stages(panel: Panel) -> Panel:
    """Add up stages under 5 s, or under 1% of the longest run. Totals are unchanged."""
    names = [s for s in next(iter(panel.values())) if s != REMAINDER]
    longest = max(sum(np.mean(v) for v in times.values()) for times in panel.values())
    limit = max(SHORT_STAGE, 0.01 * longest)
    kept = [s for s in names if any(np.mean(times[s]) >= limit for times in panel.values())]
    short = [s for s in names if s not in kept]
    folded: Panel = {}
    for build, times in panel.items():
        folded[build] = {s: times[s] for s in kept}
        if any(any(t[s]) for t in panel.values() for s in short):
            columns = zip(*(times[s] for s in short), strict=True)
            folded[build][SHORT_STAGES] = [sum(c) for c in columns]
        folded[build][REMAINDER] = times[REMAINDER]
    return folded


def stages(panels: dict[str, Panel], notes: dict[str, str], execution: str) -> Figure:
    """Exclusive time by stage, averaged over repeats: ``panels[title][build][stage]``."""
    panels = {title: _fold_short_stages(panel) for title, panel in panels.items()}
    with mpl.rc_context(STYLE):
        rows = {title: list(next(iter(panel.values()))) for title, panel in panels.items()}
        fig = _figure(SINGLE, 30 + sum(8 * len(r) + 8 for r in rows.values()))
        axes = np.atleast_1d(
            fig.subplots(len(panels), 1, height_ratios=[len(r) for r in rows.values()])
        )
        shown = tuple(b for b in BUILDS if any(b in p for p in panels.values()))
        repeats: set[int] = set()
        for ax, (title, panel) in zip(axes, panels.items(), strict=True):
            builds = [b for b in BUILDS if b in panel]
            step = 0.82 / max(len(builds), 1)
            longest = max(float(np.mean(v)) for b in panel.values() for v in b.values())
            for i, stage in enumerate(rows[title]):
                for j, build in enumerate(builds):
                    y = i + (j - (len(builds) - 1) / 2) * step
                    values = panel[build][stage]
                    repeats.add(len(values))
                    # Rounding of log times can make the remainder a fraction of a second negative.
                    mean = max(float(np.mean(values)), 0.0)
                    spread = float(np.std(values, ddof=1)) if len(values) > 1 else None
                    _bar(ax, y, step * 0.86, build, mean, spread)
                    ax.text(
                        mean + (spread or 0) + longest * 0.015,
                        y,
                        f"{mean:.0f}",
                        va="center",
                        fontsize=6.5,
                    )
            ax.set_yticks(range(len(rows[title])), rows[title])
            ax.tick_params(axis="y", length=0)
            ax.set_ylim(len(rows[title]) - 0.45, -0.55)
            ax.set_xlim(0, longest * 1.12)
            ax.set_title("\n".join(filter(None, (title, notes.get(title)))), loc="left")
            _clean(ax, "x")
        axes[-1].set_xlabel(f"Exclusive time (s), {_runs_text(repeats)} per bar\n{execution}")
        fig.legend(handles=_build_handles(shown), loc="outside upper left", ncols=1)
        return fig


def _runs_text(counts: set[int]) -> str:
    if not counts:
        return "no runs"
    text = "-".join(str(n) for n in sorted({min(counts), max(counts)}))
    return f"{text} run" if text == "1" else f"{text} runs"


def _log_with_zero(ax: Axes, floor: float, top: float) -> None:
    """Log axis whose lowest gridline is relabelled zero, for exactly equal values."""
    ax.set_yscale("log")
    low, high = math.log10(floor), math.log10(top)
    step = max(1, math.ceil((high - low - 1) / 5))
    ticks = [10.0**e for e in range(0, int(low), -step)][::-1]
    ax.yaxis.set_major_locator(FixedLocator([floor, *ticks]))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(
        FuncFormatter(lambda v, _: "0" if v <= floor * 1.01 else f"$10^{{{round(math.log10(v))}}}$")
    )
    ax.set_ylim(floor / 3, top)
    ax.axhline(floor * 3, color=MUTED, linewidth=0.5)
    ax.axhline(1, color=INK, linewidth=0.7)


def _floor(values: list[np.ndarray]) -> float:
    smallest = min((v[v > 0].min() for v in values if (v > 0).any()), default=1e-3)
    return 10.0 ** (math.floor(math.log10(smallest)) - 1)


def sources(
    comparisons: dict[tuple[str, str, str], SourceComparison],
) -> Figure:
    """Flux (top) and position (bottom) residuals of ARM64 against each x86-64 build."""
    with mpl.rc_context(STYLE):
        fig = _figure(DOUBLE, 105)
        grid = fig.subplots(2, len(INSTRUMENTS), sharex=True, sharey="row")
        mine = {
            (i, r): c
            for (i, first, r), c in comparisons.items()
            if first == "arm64" and r in REFERENCES
        }
        kinds = (
            ("flux_sigma", "signal_to_noise", r"$|\Delta F|\,/\,\sigma_F$", "fluxes"),
            (
                "position_sigma",
                "position_signal_to_noise",
                r"$|\Delta\theta|\,/\,\sigma_\theta$",
                "positions",
            ),
        )
        for row, (field, across, label, noun) in enumerate(kinds):
            floor = _floor([getattr(c, field) for c in mine.values()])
            for column, instrument in enumerate(INSTRUMENTS):
                ax: Axes = grid[row, column]
                if row == 1 and instrument == "spi":
                    ax.set_axis_off()
                    handles = [
                        Line2D(
                            [],
                            [],
                            linestyle="",
                            marker=MARKERS[r],
                            markersize=3 if r == "x86" else 5,
                            markerfacecolor=COLOURS[r],
                            markeredgecolor=INK,
                            markeredgewidth=0 if r == "x86" else 0.3,
                            label=f"ARM64 $-$\n{SHORT_LABELS[r]}",
                        )
                        for r in REFERENCES
                    ]
                    handles.append(
                        Line2D([], [], color=INK, linewidth=0.7, label="Statistical error")
                    )
                    ax.legend(
                        handles=handles, loc="upper center", labelspacing=1.0, borderaxespad=0
                    )
                    ax.text(
                        0.5,
                        0.02,
                        "SPI positions are fixed\nat catalogue values",
                        transform=ax.transAxes,
                        ha="center",
                        fontsize=7,
                        color=MUTED,
                    )
                    continue
                counts: dict[str, int | None] = {}
                for reference in REFERENCES:
                    comparison = mine.get((instrument, reference))
                    if comparison is None:
                        counts[reference] = None
                        continue
                    y, x = getattr(comparison, field), getattr(comparison, across)
                    counts[reference] = len(y)
                    filled = reference == "x86"
                    ax.plot(
                        x,
                        np.where(y > 0, y, floor),
                        linestyle="",
                        marker=MARKERS[reference],
                        markersize=(2.2 if filled else 4.4) * (0.6 if len(y) > 100 else 1),
                        markerfacecolor=COLOURS[reference],
                        markeredgecolor=INK,
                        markeredgewidth=0 if filled else 0.3,
                        clip_on=False,
                        zorder=3 if filled else 2,
                        rasterized=len(y) > 5000,
                    )
                ax.set_xscale("log")
                _log_with_zero(ax, floor, 5)
                _clean(ax, "y")
                ax.set_title(
                    f"{INSTRUMENT_LABELS[instrument]} {noun}\n{_count_text(counts)}", loc="left"
                )
                if column == 0:
                    ax.set_ylabel(label)
        grid[0, 0].set_xlim(4e-3, 1e3)
        grid[0, 0].xaxis.set_major_locator(FixedLocator([1e-2, 1, 1e2]))
        grid[0, 0].xaxis.set_minor_locator(NullLocator())
        grid[0, 2].tick_params(labelbottom=True)
        fig.supxlabel(r"Signal-to-noise ratio of the flux, $|F|/\sigma_F$", fontsize=8)
        return fig


def _count_text(counts: dict[str, int | None]) -> str:
    present = {n for n in counts.values() if n is not None}
    missing = [SHORT_LABELS[r].removeprefix("x86-64 ") for r, n in counts.items() if n is None]
    if not present:
        return "no usable runs"
    text = f"$n={'$, $'.join(str(n) for n in sorted(present))}$"
    return f"{text} ({', '.join(missing)}: no run)" if missing else text


def exceedance(values: np.ndarray, points: int = 400) -> tuple[np.ndarray, np.ndarray]:
    """Fraction of values above each threshold, on a log grid covering the non-zero values."""
    ordered = np.sort(values)
    positive = ordered[ordered > 0]
    if positive.size == 0:
        return np.empty(0), np.empty(0)
    grid = np.geomspace(positive[0] * 0.999, positive[-1], points)
    above = ordered.size - np.searchsorted(ordered, grid, side="right")
    return grid, above / ordered.size


IMAGE_PANELS = (
    ("ibis", "windows", "IBIS/ISGRI, windows"),
    ("ibis", "mosaic", "IBIS/ISGRI, mosaic"),
    ("jemx", "windows", "JEM-X 2, windows"),
    ("jemx", "mosaic", "JEM-X 2, mosaic"),
    ("spi", "observation", "SPI, observation image"),
)


def images(comparisons: dict[tuple[str, str, str], dict[str, ImageComparison]]) -> Figure:
    """Fraction of pixels whose residual exceeds a given multiple of the local noise."""
    with mpl.rc_context(STYLE):
        fig = _figure(DOUBLE, 105)
        grid = fig.subplots(2, 3, sharex=True, sharey=True)
        axes = list(grid.flat)
        for ax, (instrument, group, title) in zip(axes, IMAGE_PANELS, strict=False):
            lines = []
            for reference in REFERENCES:
                pooled = comparisons.get((instrument, "arm64", reference), {}).get(group)
                name = SHORT_LABELS[reference].removeprefix("x86-64 ")
                if pooled is None:
                    lines.append(f"{name} no run")
                    continue
                equal = pooled.equal / max(pooled.sigma.size, 1)
                x, y = exceedance(pooled.sigma)
                lines.append(f"{name} {_equal_text(equal)}")
                thick = reference == "x86-isdc"
                ax.plot(
                    x,
                    y,
                    color=COLOURS[reference],
                    linewidth=3 if thick else 1.1,
                    linestyle="-" if thick else (0, (4, 1.5)),
                    zorder=2 if thick else 3,
                )
            sizes = [
                p[group].sigma.size
                for r in REFERENCES
                if group in (p := comparisons.get((instrument, "arm64", r), {}))
            ]
            n = f" ($n={_size(sizes[0])}$)" if sizes else ""
            ax.set_title(f"{title}{n}\nEqual: {', '.join(lines)}", loc="left")
            ax.axvline(1, color=INK, linewidth=0.7)
            _clean(ax, "both")
        axes[0].set_xscale("log")
        axes[0].set_yscale("log")
        axes[0].set_xlim(1e-9, 5)
        axes[0].set_ylim(1e-9, 2)
        for ax in axes[:5]:
            ax.xaxis.set_major_locator(FixedLocator([1e-8, 1e-6, 1e-4, 1e-2, 1]))
            ax.xaxis.set_minor_locator(NullLocator())
            ax.yaxis.set_major_locator(FixedLocator([1e-6, 1e-4, 1e-2, 1]))
            ax.yaxis.set_minor_locator(NullLocator())
        axes[2].tick_params(labelbottom=True)
        axes[5].set_axis_off()
        axes[5].legend(
            handles=[
                Line2D(
                    [],
                    [],
                    color=COLOURS["x86"],
                    linewidth=1.1,
                    linestyle=(0, (4, 1.5)),
                    label="ARM64 $-$ x86-64 rebuild",
                ),
                Line2D(
                    [],
                    [],
                    color=COLOURS["x86-isdc"],
                    linewidth=3,
                    label="ARM64 $-$ x86-64 official",
                ),
                Line2D([], [], color=INK, linewidth=0.7, label="Local noise ($1\\,\\sigma$)"),
            ],
            loc="center left",
            labelspacing=1.0,
        )
        fig.supxlabel(
            r"$x$, pixel residual in units of local noise, $|\Delta I|/\sigma_I$ "
            f"(pixels above {100 * EXPOSURE_CUT:.0f}% of the largest exposure)",
            fontsize=8,
        )
        fig.supylabel(r"Fraction of pixels with residual above $x$", fontsize=8)
        return fig


def _equal_text(fraction: float) -> str:
    """Percentage that never rounds up to 100 unless every value is equal."""
    if fraction == 1:
        return "100%"
    return f"{math.floor(fraction * 1000) / 10:.1f}%"


def _size(n: int) -> str:
    if n < 10_000:
        return str(n)
    exponent = int(math.log10(n))
    return rf"{n / 10**exponent:.2f}\times10^{{{exponent}}}"


def scaling(data: Scaling, execution: str) -> Figure:
    """Total time and time per window against number of windows."""
    with mpl.rc_context(STYLE):
        fig = _figure(SINGLE, 115)
        top, bottom = fig.subplots(2, 1, sharex=True)
        repeats: set[int] = set()
        shown = []
        for build in BUILDS:
            cells = [c for n in data.sizes if (c := data.cell(n, build)) and c.seconds]
            if not cells:
                continue
            shown.append(build)
            repeats |= {len(c.seconds) for c in cells}
            for ax, scale in (
                (top, [60.0] * len(cells)),
                (bottom, [float(c.windows) for c in cells]),
            ):
                x = [c.windows for c in cells]
                y = [c.mean / s for c, s in zip(cells, scale, strict=True)]
                ax.plot(
                    x,
                    y,
                    color=COLOURS[build],
                    marker=MARKERS[build],
                    markersize=5,
                    markeredgecolor=INK,
                    markeredgewidth=0.4,
                )
                spread = [
                    (n, v, c.deviation / s)
                    for n, v, c, s in zip(x, y, cells, scale, strict=True)
                    if c.deviation is not None
                ]
                if spread:
                    ax.errorbar(
                        *zip(*spread, strict=True),
                        linestyle="",
                        ecolor=INK,
                        elinewidth=0.8,
                        capsize=2,
                        zorder=1,
                    )
        top.set_ylabel("Total time (min)")
        bottom.set_ylabel("Time per window (s)")
        for ax in (top, bottom):
            ax.set_ylim(bottom=0)
            _clean(ax, "y")
        bottom.set_xlim(left=0)
        ticks: list[int] = []
        for size in data.sizes:  # skip a label that would touch the previous one
            if not ticks or size - ticks[-1] > 0.08 * max(data.sizes):
                ticks.append(size)
        bottom.set_xticks(ticks)
        bars = (
            "\n(bars: $\\pm1$ s.d., where larger than the marker)"
            if any(r > 1 for r in repeats)
            else ""
        )
        bottom.set_xlabel(f"Science windows, {_runs_text(repeats)} per point{bars}\n{execution}")
        handles = [
            Line2D(
                [],
                [],
                color=COLOURS[b],
                marker=MARKERS[b],
                markersize=5,
                markeredgecolor=INK,
                markeredgewidth=0.4,
                label=BUILD_LABELS[b],
            )
            for b in shown
        ]
        fig.legend(handles=handles, loc="outside upper left", ncols=1)
        if data.test_data:
            top.set_title("TEST DATA: not a result", loc="left", color="#dc3c3d", fontweight="bold")
        return fig


def processors(rows: list[tuple[str, str, float, float | None, bool]], windows: int) -> Figure:
    """Run time of the same work on each processor: (processor, build, mean, spread, emulated)."""
    with mpl.rc_context(STYLE):
        names = list(dict.fromkeys(r[0] for r in rows))
        fig = _figure(SINGLE, 22 + 5.2 * len(rows) + 3 * len(names))
        ax = fig.subplots()
        longest = max(r[2] for r in rows)
        y, ticks = 0.0, []
        for name in names:
            group = [r for r in rows if r[0] == name]
            ticks.append(y + (len(group) - 1) / 2)
            for _, build, mean, spread, emulated in group:
                _bar(ax, y, 0.8, build, mean, spread)
                text = f"{mean:.0f}" + (" emulated" if emulated else "")
                ax.text(mean + (spread or 0) + longest * 0.015, y, text, va="center", fontsize=7)
                y += 1
            y += 0.7
        ax.set_yticks(ticks, names)
        ax.tick_params(axis="y", length=0)
        ax.set_ylim(y - 1.1, -0.7)
        ax.set_xlim(0, longest * 1.27)
        ax.set_xlabel(f"Wall-clock time for {windows} science windows (s)")
        _clean(ax, "x")
        fig.legend(handles=_build_handles(BUILDS), loc="outside upper left", ncols=1)
        return fig
