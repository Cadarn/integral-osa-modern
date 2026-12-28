"""Tests for the ScW-resolution helper shared by all `integral analyse` commands."""

from pathlib import Path

import pytest
import typer

from integral_cli.analysis import _resolve_scw_ids, parse_energy_bands


def test_parse_energy_bands_single():
    mins, maxs, n = parse_energy_bands("18-60")
    assert mins == "18"
    assert maxs == "60"
    assert n == 1


def test_parse_energy_bands_multi():
    mins, maxs, n = parse_energy_bands("20-40, 40-100")
    assert mins == "20 40"
    assert maxs == "40 100"
    assert n == 2


def test_parse_energy_bands_overlap_error():
    with pytest.raises(ValueError, match="Overlapping energy bands"):
        parse_energy_bands("20-50, 40-100")


def test_parse_energy_bands_inverted_bounds():
    with pytest.raises(ValueError, match="must be strictly less"):
        parse_energy_bands("60-20")


def test_bare_scw_id_passthrough():
    assert _resolve_scw_ids("006000010010") == ["006000010010"]


def test_comma_separated_list():

    assert _resolve_scw_ids("006000010010,006000020010") == [
        "006000010010",
        "006000020010",
    ]


def test_comma_separated_list_strips_whitespace():
    assert _resolve_scw_ids("006000010010, 006000020010 ,") == [
        "006000010010",
        "006000020010",
    ]


def test_file_path_skips_blank_lines_and_comments(tmp_path: Path):
    scw_list = tmp_path / "scw.list"
    scw_list.write_text("006000010010.001\n# a comment\n\n006000020010.001\n")
    assert _resolve_scw_ids(str(scw_list)) == [
        "006000010010.001",
        "006000020010.001",
    ]


def test_revolution_spec_selects_pointing_scws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    scw_dir = tmp_path / "scw" / "0060"
    scw_dir.mkdir(parents=True)
    for scw_id in ["006000010010", "006000020010", "006000030030"]:
        (scw_dir / f"{scw_id}.001").mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))

    # Only the two ScWs ending in "0010" are pointing ScWs and should be selected.
    assert _resolve_scw_ids("rev:0060") == ["006000010010", "006000020010"]


def test_revolution_spec_respects_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    scw_dir = tmp_path / "scw" / "0060"
    scw_dir.mkdir(parents=True)
    for scw_id in ["006000010010", "006000020010", "006000030010"]:
        (scw_dir / f"{scw_id}.001").mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))

    assert _resolve_scw_ids("rev:0060:2") == ["006000010010", "006000020010"]


def test_revolution_spec_falls_back_when_no_pointing_scws(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    scw_dir = tmp_path / "scw" / "0060"
    scw_dir.mkdir(parents=True)
    # None of these end in "0010", so the fallback (any directory with a long enough name) applies.
    for scw_id in ["006000010020", "006000020030"]:
        (scw_dir / f"{scw_id}.001").mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))

    assert _resolve_scw_ids("rev:0060") == ["006000010020", "006000020030"]


def test_revolution_spec_missing_directory_exits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))
    with pytest.raises(typer.Exit):
        _resolve_scw_ids("rev:0099")


# (channel, E_MIN, E_MAX) read from the EBOUNDS table of jmx1_rmf_grp_0046.fits.
JEMX_EBOUNDS = [
    (0, 0.0, 0.06),
    (46, 3.04, 3.12),
    (82, 5.92, 6.00),
    (83, 6.00, 6.08),
    (128, 9.92, 10.08),
    (129, 10.08, 10.24),
    (159, 14.88, 15.04),
    (160, 15.04, 15.30),
    (223, 34.52, 34.88),
    (255, 74.56, 81.92),
]


@pytest.mark.parametrize(("channel", "e_min", "e_max"), JEMX_EBOUNDS)
def test_jemx_channel_table_matches_ebounds(channel: int, e_min: float, e_max: float):
    from integral.instruments.jemx_channels import N_CHANNELS, channels_to_kev

    assert N_CHANNELS == 256
    assert channels_to_kev(channel, channel) == pytest.approx((e_min, e_max))


@pytest.mark.parametrize(
    ("bands", "low", "high"),
    [
        ("3-10", "46", "128"),
        ("3-35", "46", "223"),
        # The OSA default bands in jemx_science_analysis.par.
        ("3-6, 6-10, 10-15, 15-35", "46 83 129 160", "82 128 159 223"),
        ("3-10, 10-25", "46 129", "128 196"),
        # One band means one band; this used to be split in two.
        ("3-25", "46", "196"),
        ("5-7", "71", "95"),
    ],
)
def test_parse_jemx_energy_channels(bands: str, low: str, high: str):
    from integral.instruments.common import parse_jemx_energy_channels

    assert parse_jemx_energy_channels(bands) == (low, high, len(low.split()))


def test_jemx_bands_extract_the_requested_energies():
    from integral.cli.tui.app import INSTRUMENT_ENERGY_PRESETS
    from integral.instruments.common import parse_energy_bands, parse_jemx_energy_channels
    from integral.instruments.jemx_channels import channels_to_kev

    presets = [value for _, value in INSTRUMENT_ENERGY_PRESETS["jemx"] if value != "custom"]
    for spec in [*presets, "4-8", "20-30"]:
        lows, highs, _ = parse_jemx_energy_channels(spec)
        mins, maxs, _ = parse_energy_bands(spec)
        for low, high, e_min, e_max in zip(
            lows.split(), highs.split(), mins.split(), maxs.split(), strict=True
        ):
            got_min, got_max = channels_to_kev(int(low), int(high))
            assert got_min == pytest.approx(float(e_min), abs=0.19)
            assert got_max == pytest.approx(float(e_max), abs=0.19)


def test_parse_jemx_energy_channels_rejects_impossible_bands():
    from integral.instruments.common import parse_jemx_energy_channels

    with pytest.raises(ValueError, match="channel range"):
        parse_jemx_energy_channels("10-100")
    with pytest.raises(ValueError, match="narrower than one channel"):
        parse_jemx_energy_channels("30.1-30.2")


def test_validate_time_step_bounds():
    from integral_cli.analysis import validate_time_step

    # Positive standard steps succeed
    validate_time_step(10.0, "standard")
    validate_time_step(0.5, "standard")

    # Non-positive steps fail
    with pytest.raises(ValueError, match="strictly positive"):
        validate_time_step(0.0, "standard")
    with pytest.raises(ValueError, match="strictly positive"):
        validate_time_step(-5.0, "standard")

    # Too small standard step fails
    with pytest.raises(ValueError, match="too fine"):
        validate_time_step(0.01, "standard")

    # Fine PIF step succeeds
    validate_time_step(0.005, "pif")
    validate_time_step(0.0001, "pif")

    # Sub-microsecond step fails even in PIF mode
    with pytest.raises(ValueError, match="cannot be smaller"):
        validate_time_step(0.000001, "pif")
