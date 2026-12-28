"""
JEM-X keV <-> PI channel conversion.

The table is the EBOUNDS (JMX?-FBDS-MOD) extension of the JEM-X response files. It is identical in
all 45 released RMFs of JEM-X 1 (jmx1_rmf_grp_0002 to 0046) and all 45 of JEM-X 2, so one table
serves both units and every calibration version. The channel width grows with energy, so no single
"channels per keV" factor is valid.
"""

from itertools import accumulate, chain, repeat

# (channel width in units of 0.01 keV, number of consecutive channels), starting at 0 keV.
_CHANNEL_WIDTHS = (
    (6, 32),
    (8, 80),
    (10, 16),
    (16, 32),
    (26, 32),
    (36, 32),
    (128, 31),
    (736, 1),
)

# Channel i covers _EDGES[i] to _EDGES[i + 1]. Integers, so that ties below are exact.
_EDGES: tuple[int, ...] = tuple(
    accumulate(chain.from_iterable(repeat(w, n) for w, n in _CHANNEL_WIDTHS), initial=0)
)

N_CHANNELS = len(_EDGES) - 1

# Nominal JEM-X band. This is also what the OSA default channels (46 to 223) cover.
NOMINAL_KEV = (3.0, 35.0)


def _nearest_edge(kev: float) -> int:
    """Index of the channel edge nearest to an energy; an exact tie goes to the higher edge.

    This reproduces the OSA defaults (chanLow "46 83 129 160", chanHigh "82 128 159 223") for the
    3-6, 6-10, 10-15 and 15-35 keV bands, and adjacent bands never share or skip a channel.
    """
    target = round(kev * 100)
    return min(range(len(_EDGES)), key=lambda i: (abs(_EDGES[i] - target), -i))


def kev_band_to_channels(e_min: float, e_max: float) -> tuple[int, int]:
    """Return the first and last channel (inclusive) that best cover e_min to e_max in keV."""
    table_max = _EDGES[-1] / 100
    if not (0 <= e_min < e_max <= table_max):
        raise ValueError(
            f"JEM-X band {e_min:g}-{e_max:g} keV is outside the detector's channel range "
            f"(0-{table_max:g} keV) or is not increasing."
        )
    first, end = _nearest_edge(e_min), _nearest_edge(e_max)
    if end <= first:
        raise ValueError(f"JEM-X band {e_min:g}-{e_max:g} keV is narrower than one channel.")
    return first, end - 1


def channels_to_kev(first: int, last: int) -> tuple[float, float]:
    """Return the energy range in keV covered by channels first to last (inclusive)."""
    if not (0 <= first <= last < N_CHANNELS):
        raise ValueError(f"Invalid JEM-X channel range {first}-{last}.")
    return _EDGES[first] / 100, _EDGES[last + 1] / 100


def describe_channels(chan_low: str, chan_high: str) -> str:
    """Describe OSA chanLow/chanHigh strings as the energies that are really extracted."""
    parts: list[str] = []
    for low, high in zip(chan_low.split(), chan_high.split(), strict=True):
        e_lo, e_hi = channels_to_kev(int(low), int(high))
        parts.append(f"{e_lo:.2f}-{e_hi:.2f} keV (channels {low}-{high})")
    return ", ".join(parts)
