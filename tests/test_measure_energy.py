"""The energy sums must not depend on when macOS publishes its totals."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_energy.py"
spec = importlib.util.spec_from_file_location("measure_energy", SCRIPT)
assert spec and spec.loader
measure_energy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure_energy)


@pytest.mark.parametrize(("lead", "lag"), [(0, 0), (5, 55), (30, 20)])
def test_idle_time_around_a_run_is_removed(lead, lag):
    # A 200 s run at 30 W on a computer that idles at 10 W.
    readings = [10_000] * (120 + lead) + [30_000] * 200 + [10_000] * (lag + 120)
    marks = [0, 120, 120 + lead + 200 + lag, len(readings)]
    totals = [(float(n), n, sum(readings[:n])) for n in marks]
    energy = measure_energy.run_energy(*totals, seconds=200)
    assert energy["run_watts"] == pytest.approx(30)
    assert energy["idle_watts"] == pytest.approx(10)
    assert energy["extra_wh"] == pytest.approx(20 * 200 / 3600)
    assert energy["total_wh"] == pytest.approx(30 * 200 / 3600)
