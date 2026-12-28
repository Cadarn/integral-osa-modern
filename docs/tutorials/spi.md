# SPI tutorial

!!! warning "Run SPI directly for now"
    `integral analyse spi` passes `startLevel` and `endLevel` to `spi_science_analysis`, but that program has no
    such parameters. From the source code, we expect OSA to ignore them. Nor does the tool set the switches,
    energy bins or non-interactive mode that SPI needs. This page therefore calls the OSA program
    itself.

!!! note "What was tested"
    The commands follow `validation/scripts/run_spi_test.sh`, which runs the official OSA test data. We
    did not run them in the form shown here.

## 1. Get the data

```bash
uv run integral data download calibration --ic-trees --instruments spi,sc,irem
uv run integral data download revolution 0102 --count 10 -y
```

SPI imaging needs several pointings, so do not use a single ScW.

## 2. Make a list of science windows

```bash
ARCHIVE=$(uv run python -c "from integral.core.config import config; print(config.rep_base_prod)")
mkdir -p work
ls "$ARCHIVE/scw/0102" | grep -E '^[0-9]{8}0010\.001$' | head -10 \
  | sed 's|.*|/data/scw/0102/&/swg.fits[1]|' > work/spi.lst
```

## 3. Run

Open a shell in the container:

```bash
uv run integral docker run --workdir work
```

Inside it:

```bash
cd /home/integral
export PFILES="/home/integral/pfiles;/opt/osa/pfiles"
export COMMONSCRIPT=1                       # do not ask questions
export REP_BASE_PROD=/data
export ISDC_REF_CAT="/data/cat/hec/gnrl_refr_cat_0043.fits[1]"

og_create idxSwg=spi.lst ogid=crab_spi baseDir=./ instrument=SPI \
  obs_id='' purpose='' versioning=0
cd obs/crab_spi

spi_science_analysis \
  obs_group='og_spi.fits[GROUPING]' \
  run_pointing=YES run_binning=YES run_background=YES \
  run_simulation=NO run_cat_extract=YES run_spiros=YES \
  spibounds_nregions=1 spibounds_regions="20,40" spibounds_nbins=1 \
  IC_Group='/data/idx/ic/ic_master_file.fits[1]'
```

This makes one 20–40 keV bin, the OSA default, and runs SPIROS. See the SPI manual for the detector,
background and SPIROS settings, which depend on your observation.

## Not available

- `spimodfit` is not built. The `SPIMODFIT` level in the tool's help does not work.
- `spiaddobs` is also missing. See [the full list](../differences_from_osa.md#programs-that-are-missing).
