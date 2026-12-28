# IBIS tutorial

This reduces several revolutions together and makes one ISGRI mosaic.

!!! note "What was tested"
    We checked the options against `--help` and the OSA parameter files. We did not run the download or
    analysis commands while writing this page.

## 1. Get the data

```bash
uv run integral data download calibration --ic-trees --instruments ibis,sc,irem
uv run integral data download revolution 0060-0062 --count 20 -y
```

The `revolution` command accepts one revolution (`0102`), a range (`0060-0065`) or a list
(`0060,0071,0102-0104`). It downloads the pointing ScWs (IDs ending in `0`) and the attitude, orbit and
revolution files that OSA needs.

Choose the archive with `--mirror`:

| Value | Archive | Notes |
| --- | --- | --- |
| `heasarc` | NASA HEASARC over HTTPS | Default. Full archive |
| `s3` | NASA's public AWS bucket | Same files as HEASARC. No AWS account needed |
| `isla` | ESA INTEGRAL Science Legacy Archive | ScWs only, and not every ScW. Other files still come from HEASARC |

## 2. Make a list of science windows

The `rev:0060:20` form covers one revolution. For several, write the IDs to a file, one per line:

```bash
ARCHIVE=$(uv run python -c "from integral.core.config import config; print(config.rep_base_prod)")
for rev in 0060 0061 0062; do
  ls "$ARCHIVE/scw/$rev" | grep -E '^[0-9]{11}0\.001$' | sed 's/\.001$//'
done > my_scws.txt
```

## 3. Run

```bash
uv run integral analyse ibis my_scws.txt \
  --bands "20-40, 40-100" --og three_revs -y
```

The run ends at `IMA2`, which makes the mosaic. It uses ISGRI only. Add `--picsit` for PICsIT.

Before it starts, the tool drops ScWs that have no usable `isgri_events.fits`. The OSA log is
copied to `work/obs/three_revs/three_revs_run.log`.

!!! warning "Running several jobs at once"
    If you run OSA yourself, [mount the archive read-only](../differences_from_osa.md#shared-archive). Otherwise, parallel
    runs can crash each other. `integral analyse` already does this.

## 4. Look at the results

```bash
uv run integral view image work/obs/three_revs/isgri_mosa_ima.fits --output mosaic.png
uv run integral view sources work/obs/three_revs/isgri_mosa_res.fits
```

## Spectra and light curves

Use `--end-level SPE` or `--end-level LCR`.

`--time-step` sets the light-curve bin (`ILCR_delta_t`), from 0.1 to 10000 s. The default is 100 s, as in OSA.
`--bands` does not change the light-curve bands. OSA has separate `ILCR_*` parameters for those.

The image contains the HEASoft program that OSA needs to rebin the ISGRI response. In a full run on four Crab science
windows, ARM64 spectra and light curves agreed with the official build to within 1% of the statistical error.

!!! note "\"unable to use rbnrmf\" in the log"
    This message is expected. OSA then uses another program. See [HEASoft](../differences_from_osa.md#heasoft).
