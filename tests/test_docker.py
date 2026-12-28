"""Tests for the docker commands. No test runs docker."""

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from integral.cli.main import app
from integral.core import docker

runner = CliRunner()


@pytest.mark.parametrize("arch", ["arm64", "x86"])
def test_docker_build_finds_the_dockerfiles_in_a_checkout(monkeypatch, arch):
    commands: list[list[str]] = []
    monkeypatch.setattr(docker.subprocess, "run", lambda cmd, **kwargs: commands.append(cmd))
    monkeypatch.setattr(type(docker.config), "save", lambda self: None)
    monkeypatch.setattr(docker.config, "docker_image", "unchanged")

    result = runner.invoke(app, ["docker", "build", "--arch", arch])

    assert result.exit_code == 0, result.output
    command = commands[0]
    context = Path(command[-1])
    assert Path(command[command.index("-f") + 1]).is_file()
    assert (context / "pyproject.toml").is_file()


def test_docker_build_outside_a_checkout_explains_itself(monkeypatch, tmp_path):
    monkeypatch.setattr(docker, "SOURCE_ROOT", tmp_path, raising=False)
    monkeypatch.setattr(docker.subprocess, "run", lambda *a, **k: pytest.fail("docker was run"))
    result = runner.invoke(app, ["docker", "build", "--arch", "arm64"])
    assert result.exit_code == 1
    assert "source" in result.output


class FakeDocker:
    """Stands in for the docker command."""

    def __init__(self, labels, local=True, can_pull=True):
        self.labels, self.local, self.can_pull = labels, local, can_pull
        self.commands: list[list[str]] = []

    def __call__(self, cmd, check=False, **kwargs):
        self.commands.append(cmd)
        if cmd[1] == "pull":
            if not self.can_pull:
                raise subprocess.CalledProcessError(1, cmd)
            self.local = True
        failed = cmd[1:3] == ["image", "inspect"] and not self.local
        return subprocess.CompletedProcess(cmd, int(failed), json.dumps(self.labels), "")


PACKAGED = {"org.opencontainers.image.calibration_label": "ic202505"}


@pytest.mark.parametrize(("labels", "mounts_calibration"), [(PACKAGED, False), (None, True)])
def test_packaged_image_hides_the_local_calibration(
    monkeypatch, tmp_path, labels, mounts_calibration
):
    for name in ("scw", "ic", "idx", "cat"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("REP_BASE_PROD", str(tmp_path))
    monkeypatch.setenv("CURRENT_IC", str(tmp_path))
    fake = FakeDocker(labels)
    monkeypatch.setattr(docker.subprocess, "run", fake)

    docker.run_container(command="true", image="x/osa:arm64-ibis", workdir=tmp_path / "work")

    run = " ".join(fake.commands[-1])
    assert ":/data/scw:ro" in run
    for name in ("ic", "idx", "cat"):
        assert (f":/data/{name}:ro" in run) is mounts_calibration


def test_image_is_pulled_before_its_calibration_is_read(monkeypatch):
    fake = FakeDocker(PACKAGED, local=False)
    monkeypatch.setattr(docker.subprocess, "run", fake)
    assert docker.container_calibration("x/osa:arm64-ibis").label == "ic202505"
    assert fake.commands[1] == ["docker", "pull", "--platform=linux/arm64", "x/osa:arm64-ibis"]


def test_unknown_image_is_an_error(monkeypatch):
    fake = FakeDocker(None, local=False, can_pull=False)
    monkeypatch.setattr(docker.subprocess, "run", fake)
    with pytest.raises(RuntimeError, match="Cannot inspect"):
        docker.container_calibration("x/none")
