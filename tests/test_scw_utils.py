"""Tests for the shared ScW pointing-selection helper (used by both local and remote resolution)."""

import pytest

from integral.core.scw import (
    filter_pointing_scws,
    filter_scws_by_type,
    parse_scw_types,
    scw_type,
)


def test_filters_to_pointing_scws():
    ids = ["006000010010", "006000010021", "006000020010", "006000020022"]
    assert filter_pointing_scws(ids, "0060") == ["006000010010", "006000020010"]


def test_later_subdivisions_of_a_pointing_are_kept():
    # From ESA's own OSA test data: revolution 0039 stares, so pointing 0002 runs to ...0060.
    ids = ["003900020020", "003900020030", "003900020041", "003900020052", "003900020060"]
    assert filter_pointing_scws(ids, "0039") == ["003900020020", "003900020030", "003900020060"]


@pytest.mark.parametrize(
    ("scw_id", "expected"),
    # SW_TYPE keywords read from the swg.fits files of revolution 0060; OSA calls engineering OTHER.
    [
        ("006000010010", "pointing"),
        ("006001010020", "pointing"),
        ("006000010021", "slew"),
        ("006000000041", "slew"),
        ("006000000012", "engineering"),
        ("006001010032", "engineering"),
        ("006000010019", "unknown"),
    ],
)
def test_scw_type_matches_the_sw_type_keyword(scw_id, expected):
    assert scw_type(scw_id) == expected


def test_slews_are_never_used_in_place_of_pointings():
    assert filter_pointing_scws(["006000010021", "006000010032"], "0060") == []


def test_filter_scws_by_type_selects_requested_types_without_fallback():
    ids = ["006000010010", "006000010021", "006000020012", "007000010021"]
    assert filter_scws_by_type(ids, "0060", ("slew",)) == ["006000010021"]
    assert filter_scws_by_type(ids, "0060", ("slew", "engineering")) == [
        "006000010021",
        "006000020012",
    ]
    assert filter_scws_by_type(["006000010010"], "0060", ("slew",)) == []


def test_parse_scw_types():
    assert parse_scw_types("pointing") == ("pointing",)
    assert parse_scw_types("Slew, pointing") == ("pointing", "slew")
    assert parse_scw_types("all") == ("pointing", "slew", "engineering")
    for bad in ["", "pointing,staring"]:
        with pytest.raises(ValueError):
            parse_scw_types(bad)


def test_ignores_ids_from_other_revolutions():
    ids = ["006000010010", "007000010010"]
    assert filter_pointing_scws(ids, "0060") == ["006000010010"]


def test_empty_input_returns_empty():
    assert filter_pointing_scws([], "0060") == []


def test_validate_scws_have_data_ibis(tmp_path):
    from integral.core.scw import validate_scws_have_data

    archive = tmp_path / "archive"
    scw_dir = archive / "scw" / "0060"
    scw_dir.mkdir(parents=True)

    # ScW 1: valid with large isgri_events.fits
    s1 = scw_dir / "006000010010.001"
    s1.mkdir()
    (s1 / "isgri_events.fits").write_bytes(b"0" * 60000)

    # ScW 2: aborted/empty (<50KB)
    s2 = scw_dir / "006000020010.001"
    s2.mkdir()
    (s2 / "isgri_events.fits").write_bytes(b"0" * 1000)

    # ScW 3: non-existent directory
    s3_id = "006000030010"

    # ScW 4: valid with .gz event file
    s4 = scw_dir / "006000040010.001"
    s4.mkdir()
    (s4 / "isgri_events.fits.gz").write_bytes(b"0" * 2000)

    valid, dropped = validate_scws_have_data(
        ["006000010010", "006000020010", s3_id, "006000040010"],
        archive,
        instrument="IBIS",
    )
    assert valid == ["006000010010", "006000040010"]
    assert dropped == ["006000020010", s3_id]
