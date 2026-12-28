"""Tests for the docker commands. No test runs docker."""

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
