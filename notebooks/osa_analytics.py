import marimo

__generated_with = "0.24.0"
app = marimo.App(width="medium", app_title="INTEGRAL OSA 11.2: paper results")


@app.cell(hide_code=True)
def _():
    from pathlib import Path

    import marimo as mo

    from integral.analytics import paper
    from integral.analytics.runs import BUILD_LABELS, INSTRUMENT_LABELS, Settings

    return BUILD_LABELS, INSTRUMENT_LABELS, Path, Settings, mo, paper


@app.cell(hide_code=True)
def _(mo):
    mo.md(r"""
    # INTEGRAL OSA 11.2: paper results

    Every figure, table and quoted number is computed from saved runs. Nothing is typed in.
    Export everything without opening the notebook:

    ```bash
    uv run --extra analytics python notebooks/osa_analytics.py -- --results-root PATH
    ```

    `PATH` is the folder that holds `validation_runs/` and `benchmark_runs/`. It defaults to
    `INTEGRAL_RESULTS_ROOT`, then to this repository. Files go to `--output-dir`,
    `INTEGRAL_PAPER_OUTPUT` or `paper_output/`.
    """)
    return


@app.cell(hide_code=True)
def _(Path, Settings, mo):
    _args = mo.cli_args()
    _defaults = Settings.from_environment(
        Path(__file__).resolve().parent.parent,
        results_root=_args.get("results-root"),
        output_dir=_args.get("output-dir"),
        host_cpu=_args.get("host-cpu"),
        scaling_test_file=_args.get("scaling-test-file"),
    )
    form = mo.md("{results_root}\n\n{output_dir}\n\n{host_cpu}").batch(
        results_root=mo.ui.text(
            str(_defaults.results_root), label="Results folder", full_width=True
        ),
        output_dir=mo.ui.text(str(_defaults.output_dir), label="Output folder", full_width=True),
        host_cpu=mo.ui.text(_defaults.host_cpu, label="Host processor"),
    )
    scaling_test_file = _defaults.scaling_test_file
    poll = mo.ui.refresh(options=["30s", "2m"], default_interval="30s", label="Check for new runs")
    mo.vstack([form, poll])
    return form, poll, scaling_test_file


@app.cell(hide_code=True)
def _(mo):
    get_seen, set_seen = mo.state(None)
    return get_seen, set_seen


@app.cell(hide_code=True)
def _(Path, Settings, form, get_seen, paper, poll, scaling_test_file, set_seen):
    # Re-analyse only when a run record has changed, not at every poll.
    poll
    settings = Settings(
        results_root=Path(form.value["results_root"]).expanduser(),
        output_dir=Path(form.value["output_dir"]).expanduser(),
        host_cpu=form.value["host_cpu"],
        scaling_test_file=scaling_test_file,
    )
    _now = (settings, paper.fingerprint(settings))
    if get_seen() != _now:
        set_seen(_now)
    return (settings,)


@app.cell(hide_code=True)
def _(get_seen, mo, paper, settings):
    get_seen()
    with mo.status.spinner("Reading runs") as _spinner:
        analysis = paper.analyse(settings, say=lambda text: _spinner.update(text))
    figures = paper.make_figures(analysis)
    return analysis, figures


@app.cell(hide_code=True)
def _(BUILD_LABELS, INSTRUMENT_LABELS, analysis, mo):
    _kinds = {"refuse": "danger", "warn": "warn", "note": "neutral"}
    _titles = {
        "refuse": "Refused: these runs cannot be compared",
        "warn": "Warnings",
        "note": "Notes",
    }
    _callouts = [
        mo.callout(
            mo.md(f"**{_titles[_level]}**\n\n" + "\n".join(f"- {_m}" for _m in _messages)),
            kind=_kind,
        )
        for _level, _kind in _kinds.items()
        if (_messages := [_i.message for _i in analysis.issues if _i.level == _level])
    ]
    _rows = [
        {
            "Instrument": INSTRUMENT_LABELS[_r.instrument],
            "Build": BUILD_LABELS[_r.build],
            "Repeat": _r.repeat,
            "Status": _r.status,
            "Detail": _r.detail,
            "Used": _r in analysis.selected.get((_r.instrument, _r.build), []),
            "Seconds": round(_r.seconds, 1) if _r.record else None,
            "Timing": _r.timing_problem or ("used" if _r.ok else "not used"),
            "Image": _r.image_id.removeprefix("sha256:")[:12],
            "Finished": str((_r.record or {}).get("finished", ""))[:19],
        }
        for _r in analysis.runs
    ]
    mo.vstack(
        [
            mo.md("## Runs and provenance"),
            *_callouts,
            mo.ui.table(_rows, selection=None, pagination=False),
        ]
    )
    return


@app.cell(hide_code=True)
def _(figures, mo):
    _captions = {
        "fig_runtimes": "Wall-clock time by instrument and build, container start-up included.",
        "fig_stages": "Time spent in each stage, excluding time in tasks that a task launched. "
        "Driver tasks include the start-up of each program they launch, up to its first log line.",
        "fig_source_residuals": (
            "Difference in source flux and position between ARM64 and each x86-64 build, in units "
            "of the error of one run. Points on the bottom line are exactly equal. A source counts "
            "once per window and energy band."
        ),
        "fig_image_residuals": (
            "Fraction of image pixels whose difference exceeds a multiple of the local noise. "
            "Only pixels above 10% of the largest exposure count. Curves start below 1 where the remaining pixels are exactly equal."
        ),
        "fig_scaling": "IBIS/ISGRI run time against number of science windows.",
        "fig_scaling_stages": "Stage times of the largest scaling run.",
        "fig_processors": "IBIS/ISGRI run time of the same work on each processor.",
    }
    mo.vstack(
        [mo.md("## Figures")]
        + [
            mo.vstack([_figure, mo.md(f"**{_name}**: {_captions[_name.removeprefix('TEST_')]}")])
            for _name, _figure in figures.items()
        ]
    )
    return


@app.cell(hide_code=True)
def _(analysis, mo, paper):
    mo.vstack(
        [
            mo.md("## Quoted numbers"),
            mo.ui.table(
                [
                    {"Macro": f"\\osa{_k}", "Value": _v or "no valid run"}
                    for _k, _v in paper.make_macros(analysis).items()
                ],
                selection=None,
            ),
            mo.md("## Tables"),
            mo.accordion(
                {_k: mo.md(f"```latex\n{_v}```") for _k, _v in paper.make_tables(analysis).items()}
            ),
        ]
    )
    return


@app.cell(hide_code=True)
def _(mo):
    export_button = mo.ui.run_button(label="Export figures, tables and numbers")
    export_button
    return (export_button,)


@app.cell(hide_code=True)
def _(analysis, export_button, mo, paper):
    _message = None
    if export_button.value or mo.app_meta().mode == "script":
        _files = paper.export(analysis)
        _message = f"Wrote {len(_files)} files to {analysis.settings.output_dir}"
        if mo.app_meta().mode == "script":
            for _issue in analysis.issues:
                print(f"{_issue.level.upper()}: {_issue.message}")
            print(_message)
    mo.md(_message) if _message else None
    return


if __name__ == "__main__":
    app.run()
