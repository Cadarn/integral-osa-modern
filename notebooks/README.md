# Paper results notebook

`osa_analytics.py` computes every results figure, table and quoted number of the paper from
saved runs. The logic is in `src/integral/analytics/` and its tests in `tests/test_analytics.py`.

Export everything without opening the notebook:

```bash
uv run --extra analytics python notebooks/osa_analytics.py -- --results-root PATH
```

Explore it interactively (it checks for new runs every 30 seconds):

```bash
INTEGRAL_RESULTS_ROOT=PATH uv run --extra analytics marimo edit notebooks/osa_analytics.py
```

| Option | Environment variable | Default |
|---|---|---|
| `--results-root` | `INTEGRAL_RESULTS_ROOT` | this repository |
| `--output-dir` | `INTEGRAL_PAPER_OUTPUT` | `paper_output/` (ignored by git) |
| `--host-cpu` | `INTEGRAL_HOST_CPU` | `Apple M4 Pro` (validation records do not name the host) |
| `--scaling-test-file` | `INTEGRAL_SCALING_TEST_FILE` | none; draws stamped `TEST_` figures only |

The results folder holds `validation_runs/osa11.2/`, written by
`validation/run_version_matched_matrix.py`, and `benchmark_runs/osa11.2/`, written by
`scripts/run_phase_b_benchmark.py`.

The output folder receives:

- `fig_*.pdf`, at MNRAS column widths
- `tab_*.tex`, which need the `booktabs` package
- `numbers.tex`, with one `\newcommand` per quoted number
- `manifest.json`, which lists the runs used, their images and all warnings

## What is left out

- Runs that failed, are incomplete, or whose products are newer than their record.
- Run times of stalled runs (the computer slept). Their products are still compared.
- Everything, if calibration files or images differ between runs of a build. If only tool
  versions differ, just that instrument is left out.

A number without a valid run prints as **[no valid run]** in the paper.

## How differences are measured

- Residuals are divided by the statistical error of one run of the second build. Both builds
  process the same photons, so their errors are not added.
- All matched sources count. Sources found by only one build are listed in
  `tab_unmatched_sources.tex`.
- Image pixels count above 10% of the largest exposure. JEM-X window and SPI images have no
  exposure plane, so one over the variance stands in for it.
- Stage times exclude time spent in tasks that a task launched. The stages and the time outside
  logged tasks add up to the run time.
