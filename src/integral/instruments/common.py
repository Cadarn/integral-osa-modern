"""
Shared utilities, parsers, and validation for INTEGRAL instrument pipelines.
"""

from pathlib import Path

import typer
from rich.console import Console

from integral.core.config import config
from integral.core.scw import filter_pointing_scws, validate_scws_have_data
from integral.instruments.jemx_channels import kev_band_to_channels

console = Console()

# Limits of the OSA light-curve bin parameters, from ibis_science_analysis.par (ILCR_delta_t) and
# jemx_science_analysis.par (LCR_timeStep, no upper limit).
IBIS_TIME_STEP_LIMITS = (0.1, 10000.0)
JEMX_TIME_STEP_LIMITS = (0.1, float("inf"))
IBIS_DEFAULT_TIME_STEP = 100.0


def parse_energy_bands(band_spec: str) -> tuple[str, str, int]:
    """Parse and validate one or more energy bands.

    Accepts formats like:
      - "18-60"
      - "18 60"
      - "20-40, 40-100"
      - "20-40; 40-100"

    Returns (min_bands_str, max_bands_str, num_bands) where strings are space-separated
    as required by ISDC parameters (e.g. IBIS_II_E_band_min="20 40").
    """
    parts = [p.strip() for p in band_spec.replace(";", ",").split(",") if p.strip()]
    if not parts:
        raise ValueError("Energy band specification cannot be empty.")

    mins: list[float] = []
    maxs: list[float] = []
    for part in parts:
        if "-" in part:
            lo_str, hi_str = part.split("-", 1)
        elif " " in part.strip():
            tokens = part.strip().split()
            if len(tokens) != 2:
                raise ValueError(f"Cannot parse band boundaries from '{part}'. Use 'Emin-Emax'.")
            lo_str, hi_str = tokens[0], tokens[1]
        else:
            raise ValueError(
                f"Invalid energy band format: '{part}'. Expected 'Emin-Emax' (e.g. 18-60)."
            )

        try:
            lo = float(lo_str.strip())
            hi = float(hi_str.strip())
        except ValueError as err:
            raise ValueError(f"Non-numeric energy boundary in '{part}': {err}") from err

        if lo >= hi:
            raise ValueError(
                f"Lower bound ({lo} keV) must be strictly less than upper bound ({hi} keV)."
            )
        mins.append(lo)
        maxs.append(hi)

    # Check for non-overlapping contiguous/strictly increasing intervals
    for i in range(len(mins) - 1):
        if maxs[i] > mins[i + 1]:
            raise ValueError(
                f"Overlapping energy bands detected: [{mins[i]}, {maxs[i]}] and [{mins[i + 1]}, {maxs[i + 1]}]. "
                "OSA requires non-overlapping energy bands."
            )

    def _fmt(val: float) -> str:
        return str(int(val)) if val.is_integer() else str(val)

    return " ".join(_fmt(x) for x in mins), " ".join(_fmt(x) for x in maxs), len(mins)


def parse_jemx_energy_channels(band_spec: str) -> tuple[str, str, int]:
    """Convert JEM-X energy bands in keV to the PI channel bounds that OSA expects.

    "3-10, 10-25" gives ("46 129", "128 <last>", 2). Channels come from the JEM-X EBOUNDS table;
    see `jemx_channels.describe_channels` for the exact energies a selection covers.

    Returns (chan_low_str, chan_high_str, n_bins).
    """
    mins, maxs, n_bins = parse_energy_bands(band_spec)
    channels = [
        kev_band_to_channels(float(lo), float(hi)) for lo, hi in zip(mins.split(), maxs.split())
    ]
    return (
        " ".join(str(first) for first, _ in channels),
        " ".join(str(last) for _, last in channels),
        n_bins,
    )


def validate_time_step(time_step: float, limits: tuple[float, float]) -> None:
    """Check a light-curve time bin (seconds) against the limits of the OSA parameter."""
    low, high = limits
    if not low <= time_step <= high:
        upper = f" to {high:g}" if high != float("inf") else " or more"
        raise ValueError(
            f"Time step {time_step:g} s is not allowed: OSA light curves need {low:g}{upper} s."
        )


def resolve_scw_ids(scw_input: str, instrument: str | None = None) -> list[str]:
    """Resolve a revolution spec, scw.list path, comma-separated list, or bare ScW ID into IDs.

    With an instrument, "rev:0060:10" means the first 10 pointings that have data for it.
    """
    if scw_input.startswith("rev:"):
        parts = scw_input.split(":")
        rev_id = f"{int(parts[1]):04d}"
        limit = int(parts[2]) if len(parts) > 2 else None

        scw_dir = config.rep_base_prod / "scw" / rev_id
        if not scw_dir.exists():
            console.print(
                f"[bold red]Error: Revolution {rev_id} directory {scw_dir} does not exist.[/bold red]"
            )
            raise typer.Exit(code=1)

        all_ids = sorted(
            d.name.split(".")[0]
            for d in scw_dir.iterdir()
            if d.is_dir() and len(d.name.split(".")[0]) == 12
        )
        found_scws = filter_pointing_scws(all_ids, rev_id)
        if instrument:
            found_scws, empty = validate_scws_have_data(
                found_scws, config.rep_base_prod, instrument=instrument
            )
            if empty:
                console.print(
                    f"[yellow]Notice: {len(empty)} pointing(s) of revolution {rev_id} have no "
                    f"{instrument} data and are left out: {', '.join(empty[:8])}"
                    f"{'...' if len(empty) > 8 else ''}[/yellow]"
                )
        return found_scws[:limit] if limit else found_scws
    elif Path(scw_input).exists():
        return [
            line.strip()
            for line in Path(scw_input).read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]
    elif "," in scw_input:
        return [s.strip() for s in scw_input.split(",") if s.strip()]
    else:
        return [scw_input.strip()]
