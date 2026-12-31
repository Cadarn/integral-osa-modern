"""Tests for resuming the scaling benchmark."""

import json
import sys
from pathlib import Path

import pytest
import typer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_phase_b_benchmark as bench  # pyright: ignore[reportMissingImports]


@pytest.fixture(autouse=True)
def fake_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "image_identity", lambda image: {"id": "sha256:a"})
    monkeypatch.setattr(bench, "docker_version", lambda: "29.10.2")


def save(path: Path, **changes: object) -> dict:
    result = {"success": True, "image_id": "sha256:a", "docker_version": "29.10.2", **changes}
    (path / bench.RESULT_FILE).write_text(json.dumps(result))
    return result


def test_unfinished_run_has_no_saved_result(tmp_path: Path) -> None:
    (tmp_path / "commonlog.txt").write_text("started")
    assert bench.saved_result(tmp_path, "img") is None


@pytest.mark.parametrize("success", [True, False])
def test_finished_run_is_kept_even_if_it_failed(tmp_path: Path, success: bool) -> None:
    assert bench.saved_result(tmp_path, "img") is None
    expected = save(tmp_path, success=success)
    assert bench.saved_result(tmp_path, "img") == expected


@pytest.mark.parametrize("change", [{"image_id": "sha256:b"}, {"docker_version": "29.9"}])
def test_result_from_another_setup_is_refused(tmp_path: Path, change: dict) -> None:
    save(tmp_path, **change)
    with pytest.raises(typer.BadParameter):
        bench.saved_result(tmp_path, "img")
