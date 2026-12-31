"""Tests of the paper analysis on small synthetic results."""

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from integral.analytics import figures, paper, residuals, stages, tables
from integral.analytics.runs import Settings, check_provenance, load_runs, select_runs
from integral.analytics.scaling import load_scaling
from tests.analytics_fixtures import (
    LOG,
    TOOLS,
    image,
    save,
    write_matrix,
    write_products,
    write_run,
    write_scaling,
)

REPOSITORY = Path(__file__).resolve().parent.parent
STALLED = {"wall_seconds": 900.0, "longest_log_gap_seconds": 850.0, "suspect": True}


def settings(root: Path) -> Settings:
    return Settings(results_root=root, output_dir=root / "out")


def messages(issues, level):
    return " ".join(i.message for i in issues if i.level == level)


def select(root: Path):
    runs = load_runs(root)
    issues = check_provenance(runs)
    return select_runs(runs, issues), issues


def find(root: Path, build: str, instrument: str):
    return next(r for r in load_runs(root) if (r.build, r.instrument) == (build, instrument))


# --- which runs may be used ---------------------------------------------------------------


def test_complete_matrix_is_usable(tmp_path):
    write_matrix(tmp_path)
    chosen, issues = select(tmp_path)
    assert len(chosen) == 12
    assert not messages(issues, "refuse")


def test_missing_and_failed_runs_are_listed_and_excluded(tmp_path):
    write_run(tmp_path, "arm64", "omc")
    write_run(tmp_path, "x86", "omc", returncode=234)
    assert len(load_runs(tmp_path)) == 12
    failed = find(tmp_path, "x86", "omc")
    assert failed.status == "failed"
    assert "234" in failed.detail
    assert find(tmp_path, "x86-isdc", "omc").status == "missing"
    assert list(select(tmp_path)[0]) == [("omc", "arm64")]


def test_truncated_product_is_incomplete_despite_exit_code_zero(tmp_path):
    path = write_run(tmp_path, "arm64", "ibis")
    mosaic = path / "work/obs/osatest/isgri_mosa_ima.fits"
    mosaic.write_bytes(mosaic.read_bytes()[:-2880])
    run = find(tmp_path, "arm64", "ibis")
    assert run.status == "incomplete"
    assert "isgri_mosa_ima.fits" in run.detail


def test_record_older_than_its_log_is_stale(tmp_path):
    write_run(tmp_path, "arm64", "omc", finished="2025-12-31T00:00:00+00:00")
    assert find(tmp_path, "arm64", "omc").status == "stale"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"ic_master_sha256": "other"}, "calibration"),
        ({"image_identity": {"id": "sha256:new", "architecture": "amd64"}}, "different images"),
        ({"image": "example/osa:11.2-src2-amd64"}, "different tags"),
    ],
)
def test_mixed_builds_or_calibration_refuse_everything(tmp_path, changes, expected):
    write_matrix(tmp_path)
    write_run(tmp_path, "x86", "omc", **changes)
    chosen, issues = select(tmp_path)
    assert expected in messages(issues, "refuse")
    assert not chosen


def test_different_tool_versions_refuse_that_instrument_only(tmp_path):
    write_matrix(tmp_path)
    write_run(tmp_path, "x86", "omc", tool_versions={"omc_science_analysis": ["0.9"]})
    chosen, issues = select(tmp_path)
    assert "tool versions differ" in messages(issues, "refuse")
    assert {instrument for instrument, _ in chosen} == {"ibis", "jemx", "spi"}


def test_unrecorded_tool_version_is_reported(tmp_path):
    versions = {"spi_science_analysis": ["1.0"]}
    for build in ("arm64", "x86", "x86-isdc"):
        write_run(tmp_path, build, "spi", tool_versions=versions)
    assert "spiros" in messages(select(tmp_path)[1], "warn")


# --- stalled runs ---------------------------------------------------------------------------


def test_stall_is_read_from_the_record(tmp_path):
    write_run(tmp_path, "arm64", "omc", timing_checks=STALLED)
    write_run(tmp_path, "x86", "omc", timing_checks=STALLED | {"suspect": False})
    assert "stalled" in find(tmp_path, "arm64", "omc").timing_problem
    assert not find(tmp_path, "x86", "omc").timing_problem


@pytest.mark.parametrize(("gap", "stalled"), [(60, False), (61, True)])
def test_stall_is_read_from_the_log_of_older_records(tmp_path, gap, stalled):
    minute, second = divmod(20 + gap, 60)
    log = LOG + f"Log_1   2026-01-01T00:{minute:02}:{second:02} x 1.0: Late line\n"
    write_run(tmp_path, "arm64", "omc", log=log, finished="2026-01-01T00:05:00+00:00")
    run = find(tmp_path, "arm64", "omc")
    assert run.ok
    assert bool(run.timing_problem) is stalled


def test_stalled_run_keeps_its_science_but_not_its_time(tmp_path):
    write_matrix(tmp_path, repeats=2)
    write_run(tmp_path, "x86", "ibis", 1, timing_checks=STALLED)
    result = paper.analyse(settings(tmp_path))
    assert result.times["ibis", "x86"] == [43.0]  # second repeat only
    assert len(result.stages["ibis", "x86"][stages.DRIVERS]) == 1
    assert ("ibis", "arm64", "x86") in result.sources
    assert "repeat 1: run stalled" in messages(result.issues, "warn")
    write_run(tmp_path, "x86", "ibis", 2, timing_checks=STALLED)
    result = paper.analyse(settings(tmp_path))
    assert "stalled" in result.gaps["ibis", "x86"]
    assert result.speedup("ibis", "x86") is None


# --- exclusive times ------------------------------------------------------------------------


def test_nested_time_is_counted_once(tmp_path):
    (tmp_path / "log").write_text(LOG)
    profile = stages.profile_log(tmp_path / "log")
    exclusive = {t.task: t.exclusive for t in profile.tasks}
    assert exclusive == {
        "gti_create": 4,
        "ibis_gti": 4,
        "ghost_busters": 8,
        "ibis_science_analysis": 4,
    }
    assert profile.total == profile.span == 20
    assert profile.unclosed == ["ghost_busters"]


def test_stages_and_remainder_add_up_to_the_run_time(tmp_path):
    (tmp_path / "log").write_text(LOG)
    times = stages.stage_times(stages.profile_log(tmp_path / "log"), "ibis", 23.5)
    assert times["Good times, dead time"] == 4
    assert times[stages.DRIVERS] == 8
    assert times[stages.REMAINDER] == 3.5
    assert sum(times.values()) == 23.5


def test_crashed_task_is_parsed_and_unknown_task_reported(tmp_path):
    text = LOG.splitlines()[0] + (
        "\nLog_1   2026-01-01T00:00:05 new_tool 1.0: Task new_tool running in SINGLE mode"
        "\nError_1 2026-01-01T00:00:09 ibis_science_analysis 1.0: Task new_tool terminating with "
        "status -35606 (shell error 139: Segmentation fault)\n"
    )
    (tmp_path / "log").write_text(text)
    profile = stages.profile_log(tmp_path / "log")
    crashed = next(t for t in profile.tasks if t.task == "new_tool")
    assert (crashed.status, crashed.exclusive) == (-35606, 4)
    assert stages.unassigned_tasks(profile, "ibis") == ["new_tool"]


def test_folding_short_stages_keeps_the_total():
    rest = {stages.REMAINDER: [1.0, 1.0]}
    panel = {
        "arm64": {"a": [50.0, 52.0], "b": [1.0, 1.0], "c": [2.0, 3.0], **rest},
        "x86": {"a": [90.0, 90.0], "b": [4.0, 4.0], "c": [0.0, 0.0], **rest},
    }
    folded = figures._fold_short_stages(panel)
    assert folded["arm64"] == {"a": [50.0, 52.0], figures.SHORT_STAGES: [3.0, 4.0], **rest}


# --- residuals ----------------------------------------------------------------------------


def compare(tmp_path, instrument, shift=0.5):
    for name, value in (("a", 0.0), ("b", shift)):
        write_products(instrument, tmp_path / name, value)
    return [residuals.read_sources(instrument, tmp_path / n) for n in ("a", "b")]


def test_every_matched_flux_is_compared_with_the_single_run_error(tmp_path):
    result = residuals.compare_sources(*compare(tmp_path, "ibis"))
    # Crab: 0.5 / 2. The weak source takes its error of 2 from the variance image.
    assert result.flux_sigma == pytest.approx([0.25, 0] * 3)
    assert result.signal_to_noise[1] == pytest.approx(0.5)
    assert (result.errors_from_image, result.without_error) == (3, 0)
    assert result.only_first == result.only_second == []


def test_flux_without_any_error_is_counted():
    source = residuals.Source("mosaic", "X", None, 1, float("nan"))
    result = residuals.compare_sources([source], [source])
    assert (result.flux_sigma.size, result.without_error) == (0, 1)


def test_position_offset_in_units_of_its_error():
    a = residuals.Source("mosaic", "X", None, 1, 1, ra=10.0, dec=60.0, position_error=0.01)
    b = residuals.Source("mosaic", "X", None, 1, 1, ra=10.01, dec=60.0, position_error=0.01)
    result = residuals.compare_sources([a], [b])
    assert result.position_sigma == pytest.approx([0.5], rel=1e-3)  # cos(60 deg)
    assert result.position_arcsec == pytest.approx([18], rel=1e-3)


def test_fixed_positions_are_not_compared(tmp_path):
    assert residuals.compare_sources(*compare(tmp_path, "spi")).position_sigma.size == 0
    weak = [s for s in compare(tmp_path, "ibis")[0] if s.name == "Weak"]
    assert weak
    assert all(np.isnan(s.position_error) for s in weak)


def test_repeated_names_and_missing_magnitudes(tmp_path):
    result = residuals.compare_sources(*compare(tmp_path, "omc"))
    assert result.flux_sigma.tolist() == [0.125, 0, 0.125, 0]
    assert result.magnitude_difference.tolist() == [0, 0]  # 99 means no magnitude


def test_sources_in_one_build_only_are_listed():
    a = residuals.Source("mosaic", "Only in A", (20, 40), 1, 1)
    b = residuals.Source("mosaic", "Only in B", (20, 40), 1, 1)
    result = residuals.compare_sources([a], [b])
    assert (result.only_first, result.only_second) == ([a], [b])


@pytest.mark.parametrize(
    ("instrument", "group", "sigma"),
    [("ibis", "windows", 2), ("jemx", "mosaic", 2), ("spi", "observation", 4)],
)
def test_pixel_residual_in_units_of_local_noise(tmp_path, instrument, group, sigma):
    compare(tmp_path, instrument)
    images = [residuals.read_images(instrument, tmp_path / n) for n in ("a", "b")]
    pooled = residuals.compare_images(*images)[group]
    # Of 16 pixels, one has no noise estimate and one is below the exposure cut.
    assert pooled.sigma.size == 14 * pooled.images
    assert pooled.sigma.max() == pytest.approx(0.5 / sigma)
    assert pooled.equal == 13 * pooled.images
    assert pooled.excluded == pooled.images
    assert pooled.excluded_largest > 2


def test_pixels_with_tiny_errors_get_no_exposure():
    noise = np.ones(5000)
    noise[0] = 1e-9
    exposure = residuals._relative_exposure(noise)
    assert exposure[0] == 0
    assert (exposure[1:] == 1).all()


def test_spread():
    s = residuals.spread(np.array([3.0, 4.0]))
    assert (s.n, s.largest) == (2, 4)
    assert s.rms == pytest.approx(12.5**0.5)
    assert residuals.spread(np.empty(0)).largest is None


def test_values_compared_bit_by_bit(tmp_path):
    compare(tmp_path, "ibis")
    a, b = tmp_path / "a", tmp_path / "b"
    assert residuals.compare_values(a, b, "scw/*/isgri_cor_events.fits").all_equal
    changed = residuals.compare_values(a, b, "isgri_mosa_ima.fits")
    assert changed.values - changed.equal == 2
    assert changed.max_relative == pytest.approx(50 / 51)
    for name, zero in (("a", 0.0), ("b", -0.0)):
        save(tmp_path / name / "zero.fits", image([[zero]], "X"))
    assert not residuals.compare_values(a, b, "zero.fits").all_equal


def test_processing_date_is_ignored(tmp_path):
    compare(tmp_path, "spi", shift=0.0)
    assert residuals.compare_values(tmp_path / "a", tmp_path / "b", "source_res.fits").all_equal


def test_missing_file_is_a_problem_not_a_match(tmp_path):
    compare(tmp_path, "omc", shift=0.0)
    next((tmp_path / "b").glob("scw/*/omc_srcl_res.fits")).unlink()
    result = residuals.compare_values(tmp_path / "a", tmp_path / "b", "scw/*/omc_srcl_res.fits")
    assert result.problems
    assert not result.all_equal


# --- scaling --------------------------------------------------------------------------------


def test_scaling_statistics(tmp_path):
    write_matrix(tmp_path)
    data = load_scaling(write_scaling(tmp_path), load_runs(tmp_path), "Apple M4 Pro")
    cell = data.cell(2, "arm64")
    assert data.usable
    assert cell is not None
    assert (cell.mean, cell.deviation) == (44, 1)
    single = load_scaling(write_scaling(tmp_path, repeats=1), [], "Apple M4 Pro").cell(2, "x86")
    assert single is not None
    assert single.deviation is None


def test_stalled_scaling_repeats_are_left_out(tmp_path):
    path = write_scaling(tmp_path)
    data = json.loads(path.read_text())
    data["cells"][0]["runs"][0]["timing_checks"] = STALLED
    path.write_text(json.dumps(data))
    scaling = load_scaling(path, [], "Apple M4 Pro")
    cell = scaling.cell(2, "arm64")
    assert cell is not None
    assert cell.seconds == (44, 45)
    assert [p.name for p in cell.timed] == ["rep_2", "rep_3"]
    assert "repeat 1: run stalled" in messages(scaling.issues, "warn")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"tool_versions": {}}, "not recorded"),
        ({"tool_versions": TOOLS["ibis"] | {"ii_skyimage": ["2.9"]}}, "versions differ"),
    ],
)
def test_scaling_with_other_software_is_refused(tmp_path, changes, expected):
    write_matrix(tmp_path)
    data = load_scaling(write_scaling(tmp_path, **changes), load_runs(tmp_path), "Apple M4 Pro")
    assert not data.usable
    assert expected in messages(data.issues, "refuse")


def test_scaling_from_another_host_is_refused(tmp_path):
    assert not load_scaling(write_scaling(tmp_path), [], "Other CPU").usable


# --- number formatting ----------------------------------------------------------------------


def test_bounds_round_up():
    assert tables.bound(0.01210) == "0.013"
    assert tables.bound(0.12) == "0.12"
    assert tables.bound(2.61e-7) == r"\ensuremath{2.7\times10^{-7}}"
    assert tables.bound(0.0) == "0"
    assert tables.bound(None) == tables.ABSENT


def test_numbers():
    assert tables.number(9.996) == "10.0"
    assert tables.number(2.257) == "2.26"
    assert tables.with_error(98.236, 0.328) == r"\ensuremath{98.24\pm0.33}"
    assert tables.percent_equal(99999, 100000) == "99.9"
    assert tables.percent_equal(5, 5) == "100"


def test_macros_are_valid_and_show_missing_numbers():
    text = tables.macros({"Good": "1.5", "Absent": None})
    assert r"\newcommand{\osaGood}{1.5}" in text
    assert r"\newcommand{\osaAbsent}{\osaMissing}" in text
    with pytest.raises(ValueError, match="letters"):
        tables.macros({"x86": "1"})


# --- whole export ---------------------------------------------------------------------------


def exported(root: Path) -> dict[str, str]:
    paper.export(paper.analyse(settings(root)))
    text = (root / "out" / "numbers.tex").read_text()
    return dict(re.findall(r"\\newcommand\{\\osa(\w+)\}\{(.*)\}", text))


def test_full_export(tmp_path):
    write_matrix(tmp_path, repeats=2)
    write_scaling(tmp_path)
    numbers = exported(tmp_path)
    assert numbers["IbisSpeedupRebuild"] == "1.98"  # 42.5 / 21.5
    assert numbers["IbisSpeedupOfficial"] == "2.47"  # 53 / 21.5
    assert numbers["IbisFluxSigmaMaxRebuild"] == "0"
    assert numbers["IbisFluxSigmaMaxOfficial"] == "0.25"
    assert numbers["ScalingFourSecondsArm"] == "86"
    assert r"\osaMissing" not in numbers.values()
    out = tmp_path / "out"
    assert {"fig_scaling.pdf", "fig_scaling_stages.pdf", "tab_scaling.tex"} <= {
        p.name for p in out.iterdir()
    }
    assert r"\pm" in (out / "tab_runtimes.tex").read_text()
    assert r"\ensuremath{21.5\pm0.7}" in (out / "tab_stages.tex").read_text()  # total, 2 repeats


def test_failure_reaches_every_output_and_old_files_go(tmp_path):
    write_matrix(tmp_path)
    write_scaling(tmp_path)
    exported(tmp_path)
    write_run(tmp_path, "x86", "ibis", returncode=1)
    (tmp_path / "benchmark_runs/osa11.2/scaling_results.json").unlink()
    numbers = exported(tmp_path)
    assert numbers["IbisSecondsRebuild"] == r"\osaMissing"
    assert numbers["SpeedupLargestRebuild"] == r"\osaMissing"
    assert not (tmp_path / "out" / "fig_scaling.pdf").exists()
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert any(r["status"] == "failed" and not r["used"] for r in manifest["runs"])
    runtimes = (tmp_path / "out" / "tab_runtimes.tex").read_text()
    assert r"\pm" not in runtimes  # one repeat has no error
    assert "exit code 1" in runtimes


def test_no_results_at_all(tmp_path):
    assert exported(tmp_path)["IbisSecondsArm"] == r"\osaMissing"


def test_test_data_never_reaches_tables_or_numbers(tmp_path):
    write_matrix(tmp_path)
    file = write_scaling(tmp_path)
    chosen = Settings(tmp_path, tmp_path / "out", scaling_test_file=file)
    paper.export(paper.analyse(chosen))
    names = {p.name for p in (tmp_path / "out").iterdir()}
    assert "TEST_fig_scaling.pdf" in names
    assert not {"fig_scaling.pdf", "tab_scaling.tex"} & names
    assert "Scaling" not in (tmp_path / "out" / "numbers.tex").read_text()


def test_figures_have_mnras_widths(tmp_path):
    write_matrix(tmp_path)
    made = paper.make_figures(paper.analyse(settings(tmp_path)))
    widths = {name: figure.get_figwidth() * 25.4 for name, figure in made.items()}
    assert widths["fig_runtimes"] == pytest.approx(84)
    assert widths["fig_image_residuals"] == pytest.approx(174)


def test_notebook_exports_headless(tmp_path):
    pytest.importorskip("marimo")
    write_matrix(tmp_path)
    command = [sys.executable, "notebooks/osa_analytics.py", "--"]
    command += ["--results-root", str(tmp_path), "--output-dir", str(tmp_path / "out")]
    subprocess.run(command, cwd=REPOSITORY, check=True, capture_output=True)
    assert (tmp_path / "out" / "numbers.tex").exists()
