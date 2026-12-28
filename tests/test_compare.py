"""Tests for the FITS product comparison used by `integral validate` and validation/."""

import importlib.util
import subprocess
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from typer.testing import CliRunner

from integral.cli.main import app
from integral.validation.compare import compare_images, compare_tables

runner = CliRunner()


def write_table(path: Path, flux, names=("CRAB", "CYG X-1"), **extra) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        fits.Column(name="NAME", format="20A", array=np.array(names)),
        fits.Column(name="FLUX", format="E", array=np.array(flux, dtype="f4")),
        *(fits.Column(name=k, **v) for k, v in extra.items()),
    ]
    hdu = fits.BinTableHDU.from_columns(columns, name="ISGR-SRCL-RES")
    fits.HDUList([fits.PrimaryHDU(), hdu]).writeto(path)
    return path


def write_image(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.HDUList([fits.PrimaryHDU(), fits.ImageHDU(np.array(data, dtype="f4"))]).writeto(path)
    return path


def validate(tmp_path: Path):
    return runner.invoke(
        app, ["validate", str(tmp_path / "ref"), str(tmp_path / "test")], env={"COLUMNS": "200"}
    )


def test_equal_tables_and_images_pass(tmp_path):
    for run in ("ref", "test"):
        write_table(tmp_path / run / "src.fits", [1.0, np.nan])
        write_image(tmp_path / run / "img.fits", [[1.0, np.nan], [np.inf, 0.0]])
    result = validate(tmp_path)
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("ref", "test"),
    [
        ([1.0, 2.0], [1.0, 100.0]),
        ([np.nan, 1.0], [np.nan, 100.0]),  # the NaN used to hide the second row
        ([np.nan, 1.0], [2.0, 1.0]),
        ([1.0, 1.0], [np.nan, 1.0]),
        ([np.inf, 1.0], [5.0, 1.0]),
        ([1.0, 2.0], [1.0]),
    ],
)
def test_table_differences_fail(tmp_path, ref, test):
    a = write_table(tmp_path / "ref" / "src.fits", ref, names=["A", "B"][: len(ref)])
    b = write_table(tmp_path / "test" / "src.fits", test, names=["A", "B"][: len(test)])
    assert compare_tables(a, b) is False
    result = validate(tmp_path)
    assert result.exit_code == 1
    assert "DIFF" in result.output


def test_strings_vectors_and_column_sets_are_compared(tmp_path):
    vector = {"format": "3E", "array": np.ones((2, 3))}
    changed = {"format": "3E", "array": np.array([[1, 1, 1], [1, 1, 2]])}
    ref = write_table(tmp_path / "ref.fits", [1, 2], SPEC=vector)
    assert not compare_tables(ref, write_table(tmp_path / "a.fits", [1, 2], SPEC=changed))
    assert not compare_tables(ref, write_table(tmp_path / "b.fits", [1, 2]))
    assert not compare_tables(
        ref, write_table(tmp_path / "c.fits", [1, 2], names=("CRAB", "OTHER"), SPEC=vector)
    )
    varying = {"format": "PE()", "array": np.array([np.ones(2), np.ones(3)], dtype=object)}
    longer = {"format": "PE()", "array": np.array([np.ones(2), np.ones(4)], dtype=object)}
    d = write_table(tmp_path / "d.fits", [1, 2], SPEC=varying)
    assert compare_tables(d, d)
    assert not compare_tables(d, write_table(tmp_path / "e.fits", [1, 2], SPEC=longer))


def test_file_creation_dates_are_ignored(tmp_path):
    a, b = (
        write_table(
            tmp_path / f"{day}.fits", [1, 2], DATE={"format": "19A", "array": np.array([day] * 2)}
        )
        for day in ("2026-01-01", "2026-01-02")
    )
    assert compare_tables(a, b)


def test_image_nan_and_faint_pixels_are_not_hidden(tmp_path):
    ref = write_image(tmp_path / "ref.fits", [[1000.0, 0.5], [0.0, 1.0]])
    assert compare_images(ref, ref)
    # A 100% error on a faint pixel, and a NaN where the reference has zero.
    assert not compare_images(ref, write_image(tmp_path / "a.fits", [[1000.0, 1.0], [0.0, 1.0]]))
    assert not compare_images(
        ref, write_image(tmp_path / "b.fits", [[1000.0, 0.5], [np.nan, 1.0]])
    )


def test_missing_products_and_type_changes_fail(tmp_path):
    write_image(tmp_path / "ref" / "a.fits.gz", [[1.0]])
    write_image(tmp_path / "ref" / "b.fits", [[1.0]])
    write_image(tmp_path / "test" / "a.fits", [[1.0]])
    result = validate(tmp_path)
    assert result.exit_code == 1
    assert "1 passed, 0 different, 1 missing" in result.output

    write_table(tmp_path / "test" / "b.fits", [1.0, 2.0])
    result = validate(tmp_path)
    assert result.exit_code == 1
    assert "1 passed, 1 different, 0 missing" in result.output


def test_nothing_to_compare_is_a_failure(tmp_path):
    (tmp_path / "ref").mkdir()
    (tmp_path / "test").mkdir()
    assert validate(tmp_path).exit_code == 1


# --- validation/run_testdata_validation.py ----------------------------------------------------


@pytest.fixture
def testdata_validation(monkeypatch):
    path = Path(__file__).parent.parent / "validation" / "run_testdata_validation.py"
    spec = importlib.util.spec_from_file_location("run_testdata_validation", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: None)
    return module


def run_validation(module, tmp_path: Path):
    return runner.invoke(
        module.app, ["ibis", "-d", str(tmp_path / "data"), "-w", str(tmp_path / "work")]
    )


def test_testdata_validation_exit_codes(testdata_validation, tmp_path):
    ref = tmp_path / "data" / "ibisdocker_outref" / "run" / "obs" / "osatest"
    test = tmp_path / "work" / "obs" / "osatest"
    (tmp_path / "data").mkdir()
    assert run_validation(testdata_validation, tmp_path).exit_code == 1  # no reference

    write_table(ref / "src.fits", [1.0, 2.0])
    assert run_validation(testdata_validation, tmp_path).exit_code == 1  # missing product

    write_table(test / "src.fits", [1.0, 100.0])
    assert run_validation(testdata_validation, tmp_path).exit_code == 1  # different table

    (test / "src.fits").unlink()
    write_table(test / "src.fits", [1.0, 2.0])
    result = run_validation(testdata_validation, tmp_path)
    assert result.exit_code == 0, result.output


def test_testdata_validation_fails_when_the_pipeline_fails(
    testdata_validation, tmp_path, monkeypatch
):
    def fail(cmd, **kwargs):
        raise subprocess.CalledProcessError(234, cmd)

    (tmp_path / "data").mkdir()
    monkeypatch.setattr(testdata_validation.subprocess, "run", fail)
    assert run_validation(testdata_validation, tmp_path).exit_code == 1
