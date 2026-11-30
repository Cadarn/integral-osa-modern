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
    for scw_id in ["006000010010", "006000010020", "006000010031", "006000020012"]:
        (scw_dir / f"{scw_id}.001").mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))

    # Pointing ScWs have type flag 0 (last digit); every subdivision of a pointing is selected.
    assert _resolve_scw_ids("rev:0060") == ["006000010010", "006000010020"]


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
    # No pointing ScWs (type flag 0), so the fallback (any directory with a long enough name) applies.
    for scw_id in ["006000010021", "006000020012"]:
        (scw_dir / f"{scw_id}.001").mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))

    assert _resolve_scw_ids("rev:0060") == ["006000010021", "006000020012"]


def test_revolution_spec_missing_directory_exits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))
    with pytest.raises(typer.Exit):
        _resolve_scw_ids("rev:0099")


def test_parse_jemx_energy_channels_standard():
    from integral_cli.analysis import parse_jemx_energy_channels

    low, high, n = parse_jemx_energy_channels("3-10")
    assert low == "46"
    assert high == "82"
    assert n == 1

    low2, high2, n2 = parse_jemx_energy_channels("3-10, 10-25")
    assert low2 == "46 129"
    assert high2 == "128 223"
    assert n2 == 2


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
