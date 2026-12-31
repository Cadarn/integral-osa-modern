"""Energy used by each build on this computer, written by ``scripts/measure_energy.py``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from integral.analytics.runs import BUILDS, Issue

ENERGY_FILE = Path("benchmark_runs") / "osa11.2_energy" / "energy.json"

# UK Government conversion factors 2026, kg CO2e per kWh: electricity generated (0.13096), and
# transmission and distribution (0.01299). The manufacture of the hardware is not included.
UK_KG_PER_KWH = 0.13096 + 0.01299

# A run is left out if the idle power changed by more than this between its start and end, or
# differed by more than this from the median of all runs. Either means that the computer was in use.
LARGEST_IDLE_DIFFERENCE_WATTS = 3.0


@dataclass
class Energy:
    records: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    runs: int = 0  # including those left out

    @property
    def usable(self) -> bool:
        return set(self.records) == set(BUILDS)

    @property
    def repeats(self) -> int:
        return min(len(rows) for rows in self.records.values())

    def values(self, build: str, key: str) -> np.ndarray:
        return np.array([row[key] for row in self.records[build]], dtype=float)

    def grams(self, build: str) -> np.ndarray:
        """Grams of CO2e for the whole computer while the run lasted."""
        return self.values(build, "total_wh") * UK_KG_PER_KWH

    def scatter_percent(self, build: str) -> float:
        """The largest difference of one run from the mean total energy."""
        total = self.values(build, "total_wh")
        return float(100 * np.abs(total / total.mean() - 1).max())

    def saving_percent(self, build: str) -> float:
        ours = self.values("arm64", "total_wh").mean()
        return float(100 * (1 - ours / self.values(build, "total_wh").mean()))


def load_energy(root: Path) -> Energy:
    result = Energy()
    path = root / ENERGY_FILE
    if not path.exists():
        return result
    rows = json.loads(path.read_text())
    result.runs = len(rows)
    usual = float(np.median([row["idle_watts"] for row in rows]))
    for row in rows:
        name = f"{row['build']} energy run {row['repeat']}"
        change = row["idle_change_watts"]
        problem = None
        if not row["success"]:
            problem = "failed"
        elif abs(change) > LARGEST_IDLE_DIFFERENCE_WATTS:
            problem = f"idle power changed by {change:+.1f} W"
        elif abs(row["idle_watts"] - usual) > LARGEST_IDLE_DIFFERENCE_WATTS:
            problem = f"idle power was {row['idle_watts']:.1f} W, not the usual {usual:.1f} W"
        if problem:
            result.issues.append(Issue("warn", f"{name}: {problem}, so it is left out."))
        else:
            result.records.setdefault(row["build"], []).append(row)
    return result
