"""Tests for reading the cloud runs."""

import json
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from integral.analytics import stages
from integral.analytics.cloud import CLOUD_DIR, load_cloud, mosaics_equal, observation, ratio
from integral.analytics.paper import Analysis, _processor_stage_macros, _processor_stage_table
from integral.analytics.runs import Settings
from integral.analytics.scaling import Scaling


def write_mosaic(directory: Path, value: float) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    plane = fits.ImageHDU(np.full((3, 3), value, dtype=np.float32))
    plane.header["IMATYPE"] = "INTENSITY"
    fits.HDUList([fits.PrimaryHDU(), plane]).writeto(directory / "isgri_mosa_ima.fits")
    fits.HDUList([fits.PrimaryHDU()]).writeto(directory / "isgri_mosa_res.fits")


def add_run(
    root: Path, job: str, build: str, windows: int, rep: int = 1, **changes: object
) -> Path:
    folder = (
        root / CLOUD_DIR / job / "runs" / "osa11.2" / f"run_scw{windows}_{build}" / f"rep_{rep}"
    )
    write_mosaic(observation(folder), 1.0)
    result = {
        "success": True,
        "elapsed_seconds": 100.0,
        "image_id": build,
        "timing_checks": {"suspect": False},
        **changes,
    }
    (folder / "result.json").write_text(json.dumps(result))
    return folder


@pytest.fixture(autouse=True)
def no_source_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("integral.analytics.cloud.read_sources", lambda *_: [])


def test_jobs_are_grouped_by_machine_build_and_size(tmp_path: Path) -> None:
    add_run(tmp_path, "intel-x86-isdc-small", "x86-isdc", 10, elapsed_seconds=120.0)
    add_run(tmp_path, "intel-x86-small", "x86", 10, rep=1, elapsed_seconds=90.0)
    add_run(tmp_path, "intel-x86-small", "x86", 10, rep=2, elapsed_seconds=110.0)
    add_run(tmp_path, "intel-x86-small", "x86", 2)
    cloud = load_cloud(tmp_path, [], Scaling())
    assert set(cloud.cells) == {("intel", "x86-isdc", 10), ("intel", "x86", 10)}
    assert cloud.cells["intel", "x86", 10].seconds == (90.0, 110.0)
    assert ratio(cloud, ("intel", "x86-isdc"), ("intel", "x86"), 10) == pytest.approx(1.2)
    assert np.isnan(ratio(cloud, ("amd", "x86"), ("intel", "x86"), 10))


def test_failed_and_stalled_runs_are_reported_and_not_timed(tmp_path: Path) -> None:
    add_run(tmp_path, "amd-x86-small", "x86", 10, rep=1, success=False)
    stalled = {"suspect": True, "wall_seconds": 500, "longest_log_gap_seconds": 90}
    add_run(tmp_path, "amd-x86-small", "x86", 10, rep=2, timing_checks=stalled)
    cloud = load_cloud(tmp_path, [], Scaling())
    assert cloud.cells["amd", "x86", 10].seconds == ()
    assert cloud.cells["amd", "x86", 10].failures == 1
    assert len([i for i in cloud.issues if i.level == "warn"]) == 2


def test_two_images_for_one_build_are_refused(tmp_path: Path) -> None:
    add_run(tmp_path, "amd-x86-small", "x86", 10, rep=1)
    add_run(tmp_path, "amd-x86-small", "x86", 10, rep=2, image_id="other")
    assert not load_cloud(tmp_path, [], Scaling()).usable


def test_mosaics_are_compared_between_processors(tmp_path: Path) -> None:
    add_run(tmp_path, "intel-x86-small", "x86", 10)
    changed = add_run(tmp_path, "amd-x86-small", "x86", 10)
    cloud = load_cloud(tmp_path, [], Scaling())
    assert (cloud.mosaics_compared, cloud.mosaics_equal) == (1, 1)
    (observation(changed) / "isgri_mosa_ima.fits").unlink()
    (observation(changed) / "isgri_mosa_res.fits").unlink()
    write_mosaic(observation(changed), 1.0000001)
    cloud = load_cloud(tmp_path, [], Scaling())
    assert (cloud.mosaics_compared, cloud.mosaics_equal) == (1, 0)


def test_a_mosaic_without_images_is_an_error(tmp_path: Path) -> None:
    fits.HDUList([fits.PrimaryHDU()]).writeto(tmp_path / "isgri_mosa_ima.fits")
    with pytest.raises(ValueError, match="no mosaic images"):
        mosaics_equal(tmp_path, tmp_path)


def test_stage_table_separates_driver_time_on_each_processor() -> None:
    def times(driver: float) -> dict[str, list[float]]:
        filled = {name: [1.0, 3.0] for name in stages.stage_names("ibis")}
        return {**filled, stages.DRIVERS: [driver, driver]}

    analysis = Analysis(Settings(Path(), Path()), [], [], {}, Scaling())
    analysis.scaling_stages = {(25, "arm64"): times(10), (10, "arm64"): times(99)}
    analysis.cloud_stages = {("intel", "x86"): times(30)}
    table = _processor_stage_table(analysis)
    assert "Driver tasks (own time) & 10 & 30" in table
    assert "99" not in table
    others = len(stages.stage_names("ibis")) - 1
    assert f"Total & {10 + 2 * others} & {30 + 2 * others}" in table
    macros = _processor_stage_macros(analysis)
    assert macros["StageIntelRebuildDriverSeconds"] == "30"
    assert macros["StageAppleArmToolSeconds"] == str(2 * others)
