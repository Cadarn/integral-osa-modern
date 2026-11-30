# Data Download Quickstart

How to fetch INTEGRAL data into a local archive with the `integral` CLI.

## 1. Choose where the data goes

Downloads always go to the configured archive root; there is no per-command destination flag.
Set the root once with `data init`:

```bash
uv run integral data init --path /Volumes/data/integral_archive
```

This creates the standard subdirectories and saves the path to `~/.integralrc.json`, so every
later download and analysis run uses it.

To override the root for a single shell session instead, set `REP_BASE_PROD`. The environment
variable takes precedence over the saved path:

```bash
export REP_BASE_PROD=/Volumes/data/integral_archive
```

If you set neither, data goes to `~/science/integral_data_archive`.

## 2. Choose a source

Pick the archive with `--mirror` (`-m`):

| Name      | Source                           | Notes                                                           |
| --------- | -------------------------------- | --------------------------------------------------------------- |
| `heasarc` | NASA HEASARC over HTTPS          | Full archive tree. The default.                                 |
| `s3`      | NASA HEASARC public AWS S3 bucket | Same archive as `heasarc`; no credentials needed.               |
| `isla`    | ESA ISLA                         | Science Window data only; catalogues, IC and aux come from HEASARC. |

To change the default rather than passing `--mirror` each time:

```bash
uv run integral data mirror s3
uv run integral data mirror --test    # check which mirrors are reachable
```

## 3. Download a revolution

```bash
uv run integral data download revolution 0060 --mirror s3
```

This fetches every pointing Science Window (ScW) in revolution 0060, plus the catalogues, IC
index and aux files needed to analyse them. Files already on disk are skipped unless you pass
`--force-refresh`.

Useful options:

- `--count N` (`-n`): fetch only the first N selected ScWs of each revolution.
- `--scw-types pointing,slew,engineering` (or `all`): also fetch slew and engineering ScWs.
  The default is `pointing`. The type is the last digit of the ScW ID: `0` pointing, `1` slew,
  `2` engineering.
- `--dry-run`: show what would be fetched without downloading anything.
- `--yes` (`-y`): skip the confirmation prompt, for scripted runs.

## 4. Download several revolutions in parallel

Pass all the revolutions to one command:

```bash
uv run integral data download revolution 0060-0065,0071 --mirror s3 -j 32
```

- **Revolution syntax:** a single number (`0060`), a range (`0060-0065`), or a comma list mixing
  both (`0060,0071,0102-0104`).
- **How it parallelises:** the revolution listings are fetched together, then all the selected
  ScWs go into one pool of download streams, so files from different revolutions download side
  by side.
- **Tuning:** `--concurrency` (`-j`) sets the number of simultaneous streams (default 16). With
  `--mirror isla` the tool caps it to go easy on ESA's service.

Use one command with a higher `-j` rather than several separate download processes. Separate
processes would each fetch the shared catalogue, IC and aux files and could write the same
files at the same time.

Add `--stats-file timings.jsonl` to record timings and throughput if you want to compare `-j`
values or mirrors.

## 5. Restrict what is downloaded

By default a download fetches both the ScW data and the minimal support data. Two mutually
exclusive flags narrow that down, and a separate command fetches calibration on its own.

### Science Window data only

```bash
uv run integral data download revolution 0060-0065 --science-only --mirror s3
```

`--science-only` skips the catalogues, IC and aux files.

### Support data only, for specific revolutions

```bash
uv run integral data download revolution 0060-0065 --calib-only
```

`--calib-only` skips the ScW data and only makes sure the catalogues, IC and aux files for
those revolutions are present.

### Calibration with no revolution context

```bash
uv run integral data download calibration
uv run integral data download calibration --ic-trees --instruments ibis,sc
```

This fetches the catalogues and the IC index, with no ScW data.

### Options for the calibration side

- `--ic-trees`: also fetch the full per-instrument calibration trees (response matrices,
  background models and so on). These can be several GB per instrument, so they are off by
  default.
- `--instruments`: a comma-separated list from `ibis`, `jmx1`, `jmx2`, `omc`, `spi`, `sc`,
  `irem`, or `all`. The default is your configured default instrument plus `sc` and `irem`.
- `--cat-version`: the reference catalogue version (default `0043`).
