"""Tests for the commands and parameters that `integral analyse` hands to the OSA container."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from integral.cli.main import app
from integral.core.docker import ContainerCalibration
from integral.instruments import analysis

runner = CliRunner()

INSTRUMENTS = ["ibis", "jemx", "omc", "spi"]
EVENT_FILES = [
    "isgri_events.fits",
    "jmx1_events.fits",
    "jmx2_events.fits",
    "omc_shots.fits",
    "spi_oper.fits",
]


class Container:
    """Records what would have been run in the container."""

    def __init__(self):
        self.commands: list[str] = []

    def __call__(self, command, workdir=None, image=None, **kwargs):
        self.commands.append(command)

    def param(self, name: str) -> str | None:
        """Value of an OSA `name=value` argument in the last command."""
        match = re.search(rf"(?<!\S){name}=(\"[^\"]*\"|\S+)", self.commands[-1])
        return match.group(1).strip('"') if match else None


@pytest.fixture
def container(monkeypatch):
    fake = Container()
    monkeypatch.setattr(
        analysis, "container_calibration", lambda image: ContainerCalibration(), raising=False
    )
    monkeypatch.setattr(analysis, "run_container", fake)
    return fake


@pytest.fixture
def archive(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "archive"
    for scw_id in ["006000020010", "006000030010", "006000040010"]:
        scw_dir = root / "scw" / "0060" / f"{scw_id}.001"
        scw_dir.mkdir(parents=True)
        for name in EVENT_FILES:
            (scw_dir / name).write_bytes(b"0" * 60000)
    (root / "idx" / "ic").mkdir(parents=True)
    (root / "idx" / "ic" / "ic_master_file.fits").write_bytes(b"")
    monkeypatch.setenv("REP_BASE_PROD", str(root))
    monkeypatch.setenv("CURRENT_IC", str(root))
    return root


def old_results(tmp_path: Path, instrument: str) -> Path:
    old = tmp_path / "work" / "obs" / f"obs_{instrument}" / "old.fits"
    old.parent.mkdir(parents=True)
    old.write_text("previous results")
    return old


def analyse(tmp_path: Path, instrument: str, *args: str):
    return runner.invoke(
        app,
        ["analyse", instrument, "006000020010", "--workdir", str(tmp_path / "work"), *args],
    )


@pytest.mark.parametrize("instrument", ["ibis", "jemx", "omc"])
def test_default_start_level_is_cor(tmp_path, archive, container, instrument):
    """COR is the default in every OSA .par file; starting later skips the energy correction."""
    result = analyse(tmp_path, instrument)
    assert result.exit_code == 0, result.output
    assert container.param("startLevel") == "COR"
    assert "skips the" not in result.output


def test_late_start_level_on_raw_data_warns(tmp_path, archive, container):
    result = analyse(tmp_path, "ibis", "--start-level", "DEAD")
    assert result.exit_code == 0, result.output
    assert "energy correction" in " ".join(result.output.split())


def test_benchmark_runs_the_full_reduction_from_cor(tmp_path, archive, container):
    result = runner.invoke(
        app,
        ["benchmark", "run", "-s", "rev:0060:2", "-w", str(tmp_path / "bench")]
        + ["-o", str(tmp_path / "bench.json")],
    )
    assert "Full reduction failed" not in result.output
    assert container.param("startLevel") == "COR"


def test_time_step_reaches_the_real_ibis_parameter(tmp_path, archive, container):
    result = analyse(tmp_path, "ibis", "--end-level", "LCR", "--time-step", "25")
    assert result.exit_code == 0, result.output
    assert container.param("ILCR_delta_t") == "25.0"
    assert "lcr_timeStep" not in container.commands[-1]
    assert container.param("OBS1_SearchMode") is None


def test_time_step_default_is_the_osa_default(tmp_path, archive, container):
    assert analyse(tmp_path, "ibis", "--end-level", "LCR").exit_code == 0
    assert container.param("ILCR_delta_t") == "100.0"


@pytest.mark.parametrize(
    ("instrument", "args"),
    [
        ("ibis", ["--time-step", "0.05"]),
        ("ibis", ["--time-step", "20000"]),
        ("ibis", ["--timing-mode", "pif", "--time-step", "1"]),
        ("jemx", ["--time-step", "0.05"]),
    ],
)
def test_impossible_timing_requests_stop_the_run(tmp_path, archive, container, instrument, args):
    result = analyse(tmp_path, instrument, *args)
    assert result.exit_code == 1
    assert container.commands == []


@pytest.mark.parametrize("instrument", INSTRUMENTS)
@pytest.mark.parametrize(
    ("scw_input", "args"),
    [
        ("009900010010", []),  # not in the archive
        ("rev:0099", []),  # no such revolution
        ("rev:abc", []),
        ("006000020010", ["--end-level", "NONSENSE"]),
        ("006000020010", ["--og", ".."]),
    ],
)
def test_invalid_input_never_deletes_results(
    tmp_path, archive, container, instrument, scw_input, args
):
    old = old_results(tmp_path, instrument)
    result = runner.invoke(
        app, ["analyse", instrument, scw_input, "--workdir", str(tmp_path / "work"), *args]
    )
    assert result.exit_code == 1, result.output
    assert old.exists()
    assert container.commands == []


@pytest.mark.parametrize(
    ("instrument", "args"),
    [("ibis", ["--time-step", "0"]), ("ibis", ["--bands", "60-20"]), ("jemx", ["--bands", "x"])],
)
def test_invalid_options_never_delete_results(tmp_path, archive, container, instrument, args):
    old = old_results(tmp_path, instrument)
    result = analyse(tmp_path, instrument, *args)
    assert result.exit_code == 1, result.output
    assert old.exists()


@pytest.mark.parametrize("instrument", INSTRUMENTS)
@pytest.mark.parametrize("answer", [True, False])
def test_results_are_deleted_only_after_confirmation(
    tmp_path, archive, container, monkeypatch, instrument, answer
):
    old = old_results(tmp_path, instrument)
    asked = []

    def ask(*args, **kwargs):
        asked.append(old.exists())
        return answer

    class Terminal:
        @staticmethod
        def isatty():
            return True

    monkeypatch.setattr(analysis, "Confirm", type("Confirm", (), {"ask": staticmethod(ask)}))
    monkeypatch.setattr(analysis, "sys", type("Sys", (), {"stdin": Terminal}))

    args = ["--bands", "20-40"] if instrument == "ibis" else []
    result = analyse(tmp_path, instrument, *args)

    assert result.exit_code == 0, result.output
    assert asked == [True]  # asked once, while the old results still existed
    assert old.exists() is not answer
    assert len(container.commands) == int(answer)


@pytest.mark.parametrize("instrument", INSTRUMENTS)
def test_yes_replaces_results_without_asking(tmp_path, archive, container, instrument):
    old = old_results(tmp_path, instrument)
    result = analyse(tmp_path, instrument, "--yes")
    assert result.exit_code == 0, result.output
    assert not old.exists()
    assert (tmp_path / "work" / "scw.list").read_text() == "006000020010.001\n"


SPI_STEPS = ["run_pointing", "run_binning", "run_background", "run_cat_extract", "run_spiros"]


@pytest.mark.parametrize(
    ("level", "steps"),
    [
        ("POINT", ["yes", "no", "no", "no", "no"]),
        ("BKG", ["yes", "yes", "yes", "no", "no"]),
        ("SPIROS", ["yes", "yes", "yes", "yes", "yes"]),
    ],
)
def test_spi_uses_parameters_that_exist(tmp_path, archive, container, level, steps):
    result = analyse(tmp_path, "spi", "--end-level", level)
    assert result.exit_code == 0, result.output
    assert [container.param(step) for step in SPI_STEPS] == steps
    assert container.param("obs_group") == "og_spi.fits[GROUPING]"
    assert container.param("startLevel") is None
    assert container.param("endLevel") is None


def test_spimodfit_is_refused_because_it_is_not_built(tmp_path, archive, container):
    from integral.cli.tui.app import INSTRUMENT_PRODUCT_LEVELS

    result = analyse(tmp_path, "spi", "--end-level", "SPIMODFIT")
    assert result.exit_code == 1
    assert "not built" in result.output
    assert container.commands == []
    assert {level for _, level in INSTRUMENT_PRODUCT_LEVELS["spi"]} == set(analysis.SPI_LEVELS)


@pytest.mark.parametrize("instrument", INSTRUMENTS)
def test_osa_runs_non_interactively(tmp_path, archive, container, instrument):
    assert analyse(tmp_path, instrument).exit_code == 0
    assert "export COMMONSCRIPT=1" in container.commands[-1]
    assert "export COMMONLOGFILE=+/home/integral/commonlog.txt" in container.commands[-1]


def test_omc_offers_ima2(tmp_path, archive, container):
    help_text = runner.invoke(app, ["analyse", "omc", "--help"], env={"COLUMNS": "200"}).output
    assert "IMA2" in help_text
    assert analyse(tmp_path, "omc", "--end-level", "ima2").exit_code == 0
    assert container.param("endLevel") == "IMA2"


@pytest.mark.parametrize("instrument", INSTRUMENTS)
def test_packaged_images_use_their_own_calibration(
    tmp_path, archive, container, monkeypatch, instrument
):
    (archive / "idx" / "ic" / "ic_master_file.fits").unlink()  # no local calibration needed
    monkeypatch.setattr(
        analysis, "container_calibration", lambda image: ContainerCalibration("ic202505")
    )
    result = analyse(tmp_path, instrument)
    assert result.exit_code == 0, result.output
    assert "ic202505" in result.output
    command = container.commands[-1]
    assert container.param("IC_Group") == "/opt/osa/caldb/idx/ic/ic_master_file.fits[1]"
    for local in ("/data/idx", "/data/ic", "/data/cat"):
        assert local not in command


@pytest.mark.parametrize("instrument", INSTRUMENTS)
def test_missing_local_calibration_stops_before_deleting(tmp_path, archive, container, instrument):
    old = old_results(tmp_path, instrument)
    (archive / "idx" / "ic" / "ic_master_file.fits").unlink()
    assert analyse(tmp_path, instrument).exit_code == 1
    assert old.exists()
