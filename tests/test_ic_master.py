"""Tests for editing ic_master_file.fits. They only use a synthetic tree in tmp_path."""

import shutil

import pytest
from astropy.io import fits
from typer.testing import CliRunner

from integral.cli.main import app
from integral.core.calibration import prune_ic_master
from integral.core.data import clean_ic_master_file
from tests.ic_tree import INDEXES, write_ic_tree, write_master

runner = CliRunner()
IBIS = [i for i in INDEXES if i.startswith(("IBIS", "ISGR", "GNRL", "IREM"))]


@pytest.fixture
def master(tmp_path, monkeypatch):
    monkeypatch.setenv("CURRENT_IC", str(tmp_path / "archive"))
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path / "archive"))
    return write_ic_tree(tmp_path / "archive")


def rows(path) -> list[int]:
    with fits.open(path) as hdul:
        return [len(hdu.data) for hdu in hdul[1:]]


def members(path) -> list[str]:
    with fits.open(path) as hdul:
        return list(hdul[2].data["MEMBER_LOCATION"])


def backup_of(master):
    return master.with_name("ic_master_file.fits.bak")


def test_prune_edits_the_index_table_and_keeps_the_original(master):
    original = master.read_bytes()
    kept, before, _ = prune_ic_master(master_file=master, instruments=["ibis"])
    assert (kept, before) == (len(IBIS), len(INDEXES))
    assert members(master) == IBIS
    assert rows(master) == [2, len(IBIS), 2]  # the links and the alias table are intact
    assert backup_of(master).read_bytes() == original


@pytest.mark.parametrize(
    ("name", "expected"),
    [("jmx1", {"JMX1"}), ("JMX2", {"JMX2"}), ("jemx", {"JMX1", "JMX2"}), ("jemx1", {"JMX1"})],
)
def test_prune_knows_both_names_of_jemx(master, name, expected):
    prune_ic_master(master_file=master, instruments=[name])
    assert {m[:4] for m in members(master)} - {"GNRL", "INTL", "IREM"} == expected


def test_auto_detection_uses_folders_with_files(master):
    root = master.parents[2]
    for folder in ("spi", "omc", "ibis"):
        shutil.rmtree(root / "ic" / folder)
    (root / "ic" / "spi").mkdir()  # `integral data init` creates empty folders
    prune_ic_master(master_file=master)
    assert {m[:4] for m in members(master)} == {"JMX1", "JMX2", "GNRL", "IREM"}


def test_pruning_again_starts_from_the_original(master):
    original = master.read_bytes()
    prune_ic_master(master_file=master, instruments=["omc"])
    prune_ic_master(master_file=master, instruments=["ibis"])
    assert members(master) == IBIS
    result = runner.invoke(app, ["cal", "restore-master"])
    assert result.exit_code == 0, result.output
    assert master.read_bytes() == original


def test_a_backup_of_another_master_is_not_overwritten(master):
    backup_of(master).write_text("older original")
    original = master.read_bytes()
    prune_ic_master(master_file=master, instruments=["ibis"])
    assert backup_of(master).read_bytes() == original
    others = [p for p in master.parent.glob("*.bak.*")]
    assert [p.read_text() for p in others] == ["older original"]


def test_errors_leave_the_master_alone(master, tmp_path):
    original = master.read_bytes()
    for args in (
        ["--instruments", "nonsense"],
        ["--master-file", str(tmp_path / "missing.fits")],  # used to fall back to another file
    ):
        result = runner.invoke(app, ["cal", "prune-master", *args])
        assert result.exit_code == 1, result.output
        assert master.read_bytes() == original


def test_a_master_damaged_by_the_old_prune_is_reported(master):
    with fits.open(master, mode="update") as hdul:
        hdul[1].data = hdul[1].data[:0]
    result = runner.invoke(app, ["cal", "prune-master", "--instruments", "ibis"])
    assert result.exit_code == 1
    assert "damaged" in result.output
    assert not backup_of(master).exists()


def test_download_keeps_an_original_and_says_what_changed(master, capsys):
    original = master.read_bytes()
    root = master.parents[2]
    shutil.move(root / "ic" / "spi", root / "spi_later")

    clean_ic_master_file(root)
    output = " ".join(capsys.readouterr().out.split())
    assert "SPI.-GNRL-BTI-IDX.fits" in output
    assert "ic_master_file.fits.bak" in output
    assert "SPI.-GNRL-BTI-IDX.fits" not in members(master)
    assert backup_of(master).read_bytes() == original

    clean_ic_master_file(root)  # nothing new: no edit and no message
    assert "Changed" not in capsys.readouterr().out

    shutil.move(root / "spi_later", root / "ic" / "spi")
    clean_ic_master_file(root)  # the instrument comes back once its files are there
    assert members(master) == list(INDEXES)


def test_download_does_not_touch_a_complete_archive(master):
    original = master.read_bytes()
    clean_ic_master_file(master.parents[2])
    assert master.read_bytes() == original
    assert not backup_of(master).exists()


def test_a_new_master_after_pruning_is_treated_as_an_original(master):
    prune_ic_master(master_file=master, instruments=["ibis"])
    master.unlink()
    write_master(master)
    prune_ic_master(master_file=master, instruments=["omc"])
    assert "OMC.-FLAT-CAL-IDX.fits" in members(master)
