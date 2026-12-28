# Calibration

## How OSA chooses calibration files

OSA looks up calibration files in three steps:

1. You give it an alias. The default is `OSA`.
2. `idx/ic/ic_master_file.fits` lists, for each alias, a version number for every type of calibration file.
3. An index file, such as `idx/ic/JMX2-IMOD-GRP-IDX.fits`, gives the file to use for that version and
   observation date.

To make a result repeatable, record the alias, the reference catalogue version and a checksum of the master file:

```bash
shasum -a 256 ~/integral_data/idx/ic/ic_master_file.fits
```

`integral` uses reference catalogue 43 by default.

## The JEM-X change in older copies

!!! warning "Check your master file"
    In some copies of `ic_master_file.fits` used in this project, the JEM-X instrument model versions
    (`JMX1_IMOD_GRP` and `JMX2_IMOD_GRP`) were set to 25 for every alias. The file was edited in place, so
    nothing in its name shows this.

We compared the edited file with an original 11.2 file. Both have 31 aliases. These two columns were the only
difference in the alias table:

| Aliases | Original value | Edited value |
| --- | --- | --- |
| `OSA` (the default), `NRT`, `CONS`, `OSA9` | 27 | 25 |
| `IC_10.2`, `IC_10.2_final`, `IC_11.0`, `IC_11.1_final`, `IC_11.2` | 25 | 25 |
| The other 22 | 6 to 22 | 25 |

So the edit changes 26 of the 31 aliases, including the default. Version 27 also covers later dates in more detail:
version 25 has a single model from INTEGRAL day 5458 onwards, where version 27 has several.
The edit can change JEM-X results. It does not affect IBIS, OMC or SPI.

To check your copy:

```bash
uv run python - <<'EOF'
from astropy.io import fits
from integral.core.config import config

path = config.current_ic / "idx/ic/ic_master_file.fits"
for row in fits.getdata(path, 3):
    if row["MNEMONIC"].strip() in ("OSA", "IC_11.2"):
        print(row["MNEMONIC"], row["JMX1_IMOD_GRP"], row["JMX2_IMOD_GRP"])
EOF
```

An original 11.2 file gives 27 for `OSA` and 25 for `IC_11.2`. To undo the edit, move the edited file aside and
run `integral data download calibration`, which fetches the original.

If you want version 25, use an alias instead of editing the file:

```bash
uv run integral analyse jemx rev:0102:5 --unit 2 --ic-alias IC_11.2
```

An alias changes the versions of other calibration files too. For example, `IC_11.2` uses version 1 of the ISGRI
efficiency files (`ISGR_EFFC_MOD`), where `OSA` uses version 2.

## Commands that edit the master file

| Command | What it does | Backup |
| --- | --- | --- |
| `integral data download ...` | Removes entries for index files that name files you do not have, so that OSA does not stop with error -2004. It tells you what it left out | `ic_master_file.fits.bak` |
| `integral cal prune-master` | Keeps only the index files for the instruments you name | `ic_master_file.fits.bak` |
| `integral cal restore-master` | Puts the backup back | Not applicable |

The tool checks the new file before it replaces the old one, and never overwrites a backup it did not make.

!!! warning "If you used an earlier version of `cal prune-master`"
    It edited the wrong table and could leave OSA unable to find any alias. Run `integral cal restore-master`, or
    download the file again.

The download step does not change version numbers. Keep a checksum of the original file
if you need to prove which one you used.

## Calibration profiles

A profile makes a separate copy of the index that selects particular versions of some files. It does not edit your
archive.

```bash
uv run integral cal list
uv run integral cal show esa-2022
uv run integral cal provision esa-2022
```

| Built-in profile | Effect |
| --- | --- |
| `latest` | No limits |
| `esa-2022` | Makes the `OSA` alias use the versions of `IC_11.1_final`, which match the logs of ESA's 2022 IBIS, JEM-X 2 and OMC test runs. SPI is refused, because its test run used a version that alias does not have |

`integral analyse` has no profile option. To use a copy, set `CURRENT_IC` to its directory,
`~/.integral/cal_profiles/envs/<profile>`.

!!! warning "Rebuild older copies"
    Copies of `esa-2022` made with earlier versions of this tool mixed calibration versions. Run `cal provision` again.

The new profile was checked on a copy of the index, but no OSA run has been made with it yet.
