"""Tests for the commands and parameters that `integral analyse` hands to the OSA container."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from integral.cli.main import app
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
