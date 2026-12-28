# OMC tutorial

!!! note "What was tested"
    We checked the options against `--help` and the OSA parameter files. We did not run these commands
    while writing this page.

## 1. Get the data

```bash
uv run integral data download calibration --ic-trees --instruments omc,sc,irem
uv run integral data download revolution 0102 --count 5 -y
```

The download includes the OMC reference catalogue.

## 2. Run

```bash
uv run integral analyse omc rev:0102:5 --og crab_omc
```

This runs `omc_science_analysis`, which calibrates the images, selects good times and measures source
fluxes and magnitudes. `--start-level` and `--end-level` set the range. OSA accepts `COR`, `GTI`, `IMA` and
`IMA2`, although the tool's help text does not list `IMA2`.

The tool does not check for missing OMC data before it starts, unlike for IBIS and JEM-X.

## 3. Look at the results

```bash
find work/obs/crab_omc -name "*.fits*"
```

`integral view sources` was written for high-energy source lists. Use another FITS viewer for the OMC tables. The
OSA log is copied to `work/obs/crab_omc/crab_omc_run.log`.

## OMC settings

The tool offers no other OMC parameters. To set them, open a shell with `uv run integral docker run --workdir work`
and run `omc_science_analysis` there. The OMC manual explains the parameters.
