# Quick start

This makes an IBIS/ISGRI mosaic from five science windows (ScWs) of revolution 0060. First follow
[Install](install.md).

!!! note "What was tested"
    We checked every option on this page against the program's `--help`. We did not run the download
    or analysis commands while writing it.

## 1. Download calibration files

```bash
uv run integral data download calibration --ic-trees --instruments ibis,sc,irem
```

This is a large download, but you need it only once. Without `--ic-trees` you get the catalogues and
calibration index, but not the files the index points to, and the analysis will fail.

## 2. Download the observations

```bash
uv run integral data download revolution 0060 --count 5
uv run integral data status
```

Add `--dry-run` to see what would be downloaded. If a download stops, run the same command again:
complete files are skipped.

## 3. Run the analysis

```bash
uv run integral analyse ibis rev:0060:5 --start-level COR --bands 18-60 --og first_run -y
```

!!! warning "Set `--start-level COR`"
    The tool's default is `DEAD`, which skips energy correction and good-time selection. The run may still finish and
    give plausible but wrong results. OSA's own default is `COR`. This is being corrected.

`rev:0060:5` means the first five pointing ScWs of revolution 0060 in your archive. The tool drops any
that have no usable ISGRI events and lists them.

!!! warning "The previous run is deleted"
    `integral analyse` deletes an existing observation group with the same `--og` name, and does so before it asks you to
    confirm the run. Use a new name for each run you want to keep. This is being corrected.

## 4. Look at the results

Products are in `work/obs/first_run/`:

```bash
find work/obs/first_run -name "isgri_mosa*.fits*"
uv run integral view image work/obs/first_run/isgri_mosa_ima.fits --output mosaic.png
uv run integral view sources work/obs/first_run/isgri_mosa_res.fits
```

If the names on your system differ, use the ones that `find` prints.

## Other ways to run it

- `uv run integral analyse ibis` with no arguments asks for each setting in turn.
- `uv run integral tui` opens a full-screen terminal interface.
- `uv run integral docker run` opens a shell in the container, where you can run OSA programs directly.

Next, read the tutorial for your instrument: [IBIS](tutorials/ibis.md), [JEM-X](tutorials/jemx.md),
[OMC](tutorials/omc.md) or [SPI](tutorials/spi.md).
