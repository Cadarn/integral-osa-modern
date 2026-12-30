"""Energy records become a table only when every build has a good run."""

import json

import pytest

from integral.analytics import paper
from integral.analytics.energy import ENERGY_FILE, load_energy


def write(root, rows):
    path = root / ENERGY_FILE
    path.parent.mkdir(parents=True)
    keys = ("build", "repeat", "total_wh", "success", "idle_change_watts")
    records = [
        dict(zip(keys, row, strict=True)) | {"extra_wh": 1.0, "run_watts": 30.0, "idle_watts": 10.0}
        for row in rows
    ]
    path.write_text(json.dumps(records))


def test_saving_and_carbon(tmp_path):
    rows = [("arm64", 1, 2.0, True, 0.0), ("arm64", 2, 2.2, True, 0.0)]
    rows += [(b, r, 4.2, True, 0.0) for b in ("x86", "x86-isdc") for r in (1, 2)]
    write(tmp_path, rows)
    energy = load_energy(tmp_path)
    assert energy.usable and energy.repeats == 2
    assert energy.saving_percent("x86-isdc") == pytest.approx(50)
    # 1 Wh at 1 kg per kWh is 1 g.
    assert energy.grams("x86").mean() == pytest.approx(4.2 * 0.14395)
    assert energy.scatter_percent("arm64") == pytest.approx(100 * 0.1 / 2.1)
    assert "Above idle" in paper._energy_table(energy)
    assert paper._energy_macros(energy)["EnergySavingOfficial"] == "50"


def test_bad_runs_are_left_out_and_reported(tmp_path):
    rows = [("arm64", 1, 2.0, True, 9.0), ("x86", 1, 2.0, False, 0.0)]
    write(tmp_path, [*rows, ("x86-isdc", 1, 2.0, True, 0.0)])
    energy = load_energy(tmp_path)
    assert not energy.usable
    assert len(energy.issues) == 2


def test_a_run_on_a_busy_computer_is_left_out(tmp_path):
    write(tmp_path, [(b, 1, 2.0, True, 0.0) for b in ("arm64", "x86", "x86-isdc", "x86-isdc")])
    path = tmp_path / ENERGY_FILE
    rows = json.loads(path.read_text())
    rows[-1]["idle_watts"] = 19.0
    path.write_text(json.dumps(rows))
    energy = load_energy(tmp_path)
    assert len(energy.records["x86-isdc"]) == 1
    assert (energy.runs, len(energy.issues)) == (4, 1)


def test_no_file_is_not_an_error(tmp_path):
    assert not load_energy(tmp_path).usable
