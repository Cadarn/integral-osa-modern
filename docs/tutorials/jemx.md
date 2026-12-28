# JEM-X tutorial

!!! note "What was tested"
    We checked the options against `--help` and the OSA parameter files. We did not run these commands
    while writing this page.

## 1. Get the data

JEM-X has two units. Not every ScW has data from both.

```bash
uv run integral data download calibration --ic-trees --instruments jmx1,jmx2,sc,irem
uv run integral data download revolution 0102 --count 5 -y
```

## 2. Run

```bash
uv run integral analyse jemx rev:0102:5 --unit 2 --og crab_jemx2
```

This runs `jemx_science_analysis` from `COR` to `IMA2` in four energy bands: 3.0–6.0, 6.0–10.1, 10.1–15.0 and
15.0–34.9 keV. Run it again with `--unit 1` and another `--og` name for the other unit.

## 3. Look at the results

```bash
uv run integral view image work/obs/crab_jemx2/jmx2_mosa_ima.fits --output jemx2.png
uv run integral view sources work/obs/crab_jemx2/jmx2_obs_res.fits
```

## Energy bands

!!! danger "`--bands` selects the wrong energies for most bands"
    OSA selects JEM-X bands by detector channel. The tool's conversion from keV does not match the
    channel energies in the JEM-X calibration files (`jmx1_rmf_grp_0046.fits` and `jmx2_rmf_grp_0046.fits`):

    | You ask for | You get |
    | --- | --- |
    | `3-35` | 3.0–34.9 keV (correct) |
    | `3-10` | 3.0–6.0 keV |
    | `10-25` | 6.0–15.0 keV |
    | `3-25` | two bands, 3.0–10.1 and 10.1–34.9 keV |
    | `3-10, 10-25` | the same two bands |
    | any other band, such as `5-15` | too low: 1.9–7.1 keV |

    This is being corrected. Until then, use the default bands or `--bands 3-35`.

For other bands, run `jemx_science_analysis` yourself. This opens a shell in the container:

```bash
uv run integral docker run --workdir work
```

Then set `nChanBins`, `chanLow` and `chanHigh` in channels. Some useful channel limits are:

| Channel | Lower edge (keV) |
| --- | --- |
| 46 | 3.04 |
| 83 | 6.00 |
| 129 | 10.08 |
| 160 | 15.04 |

Channel 223 ends at 34.88 keV.

## Calibration version

The default alias in an unedited 11.2 calibration index uses JEM-X instrument model version 27. Some copies
used in this project were edited to version 25, which changes the results. See [Calibration](../calibration.md).
