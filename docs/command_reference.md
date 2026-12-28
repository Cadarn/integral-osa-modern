# Command reference

Run each command as `uv run integral <command>`. This page is generated from the program's help text by
`scripts/generate_command_reference.py`, so do not edit it by hand.

!!! warning "Where the help text is wrong or incomplete"
    - `docker build` fails. Use [plain `docker build`](install.md#2-build-the-osa-image).
    - `analyse ibis` starts at `DEAD` by default. [Set `--start-level COR`](tutorials/ibis.md#3-run). Being corrected.
    - `analyse jemx --bands` selects the [wrong energies](tutorials/jemx.md#energy-bands) for most bands. Being corrected.
    - `analyse spi` [ignores its level options](tutorials/spi.md), and `SPIMODFIT` is not available.
    - `analyse ibis --time-step` appears to have [no effect](tutorials/ibis.md#spectra-and-light-curves) in standard mode.
      Being corrected.
    - `analyse omc` also accepts the level `IMA2`.
    - `analyse` commands [delete an earlier run](quickstart.md#3-run-the-analysis) with the same `--og` name
      before asking you to confirm. Being corrected.
    - `cal prune-master` [damages the master file](calibration.md#commands-that-edit-the-master-file). Being corrected.
    - Do not use the [`esa-2022` profile](calibration.md#calibration-profiles) yet. Being corrected.

INTEGRAL OSA Local Analysis & Container Management CLI

**Usage**:

```console
$ integral [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--install-completion`: Install completion for the current shell.
* `--show-completion`: Show completion for the current shell, to copy it or customize the installation.
* `--help`: Show this message and exit.

**Commands**:

* `status`: Display local Docker environment status...
* `validate`: Numerically compare all science products...
* `tui`: Launch the interactive terminal UI for...
* `info`: Display overall system architecture,...
* `docker`: Manage & build Docker containers for local...
* `data`: Manage local observation data, imports,...
* `cal`: Manage calibration profiles and historical...
* `analyse`: Execute science analysis pipelines...
* `view`: Visualise and inspect FITS images,...
* `benchmark`: Run performance benchmarks and multi-tier...

## `integral status`

Display local Docker environment status and image information.

**Usage**:

```console
$ integral status [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

## `integral validate`

Numerically compare all science products between two run directories.

**Usage**:

```console
$ integral validate [OPTIONS] {ref_dir} {test_dir}
```

**Arguments**:

* `ref_dir`: Path to reference run directory (e.g. x86_64 run)  [required]
* `test_dir`: Path to test run directory (e.g. ARM64 run)  [required]

**Options**:

* `-t, --tol <float>`: Relative difference tolerance for science products  [default: 0.001]
* `--help`: Show this message and exit.

## `integral tui`

Launch the interactive terminal UI for configuring and running analyses

**Usage**:

```console
$ integral tui [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

## `integral info`

Display overall system architecture, paths, and Docker configuration.

**Usage**:

```console
$ integral info [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

## `integral docker`

Manage & build Docker containers for local hardware

**Usage**:

```console
$ integral docker [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `build`: Build the optimised INTEGRAL OSA Docker...
* `run`: Launch the INTEGRAL OSA container with...
* `status`: Display local Docker environment status...
* `package`: Package dedicated instrument Docker...

### `integral docker build`

Build the optimised INTEGRAL OSA Docker container image for local hardware.

**Usage**:

```console
$ integral docker build [OPTIONS]
```

**Options**:

* `-a, --arch <str>`: Target architecture: auto, arm64 (Apple Silicon/Graviton), x86 (Intel/AMD)  [default: auto]
* `-t, --tag <str>`: Tag for the built image  [default: latest]
* `--no-cache`: Build image without using cache
* `--help`: Show this message and exit.

### `integral docker run`

Launch the INTEGRAL OSA container with local data mounts and correct UID/GID.

**Usage**:

```console
$ integral docker run [OPTIONS] [command]
```

**Arguments**:

* `command`: Command to run inside the container

**Options**:

* `-i, --image <str>`: Docker image override
* `-w, --workdir <path>`: Host directory to mount as /home/integral
* `-g, --gui`: Enable X11 GUI forwarding
* `--help`: Show this message and exit.

### `integral docker status`

Display local Docker environment status and image information.

**Usage**:

```console
$ integral docker status [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

### `integral docker package`

Package dedicated instrument Docker containers with baked-in IC calibration.

**Usage**:

```console
$ integral docker package [OPTIONS]
```

**Options**:

* `-i, --instrument <str>`: Target instrument to package: ibis, jemx, omc, spi, or all  [default: all]
* `-a, --arch <str>`: Architecture: auto, arm64 (Apple Silicon/Graviton), x86 (Intel/AMD)  [default: auto]
* `-p, --profile <str>`: Calibration profile: 'latest' (modern dynamic) or 'esa-2022' (legacy testset)  [default: latest]
* `-c, --cal-tag <str>`: Explicit calibration label (e.g. ic202505, esa2022, bkg10). Defaults to detected release date.
* `-r, --registry <str>`: Docker image registry repository prefix (e.g. cadarn/osa or myuser/osa)  [default: cadarn/osa]
* `-v, --version <str>`: Base OSA version prefix for tags (e.g. 11.2)  [default: 11.2]
* `--date-tag`: Append an explicit YYYYMMDD build snapshot tag to the built images
* `--no-digest`: Do not append a content digest tag (hash of staged calibration files)
* `--dry-run`: Generate Dockerfiles and show build/push commands without running docker build
* `--push`: Directly push built images to registry (requires docker login)
* `--no-cache`: Build images without using Docker layer cache
* `--help`: Show this message and exit.

## `integral data`

Manage local observation data, imports, and downloads

**Usage**:

```console
$ integral data [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `init`: Initialise local data archive structure...
* `import-local`: Import local Revolution data into the...
* `status`: Detailed audit of local archive showing...
* `mirror`: Show, test, or configure the default...
* `download`: Download Science Windows, calibration, and...

### `integral data init`

Initialise local data archive structure with standard subdirectories.

**Usage**:

```console
$ integral data init [OPTIONS]
```

**Options**:

* `-p, --path <path>`: Target base directory for INTEGRAL data archive  [default: `~/science/integral_data_archive`]
* `--help`: Show this message and exit.

### `integral data import-local`

Import local Revolution data into the standard archive hierarchy.

**Usage**:

```console
$ integral data import-local [OPTIONS] {source_dir}
```

**Arguments**:

* `source_dir`: Source directory containing revolution data (e.g. ~/Sites/0060/0060)  [required]

**Options**:

* `-r, --rev <str>`: Revolution number (e.g. 0060, auto-detected if omitted)
* `-l, --link`: Create symlinks instead of copying files
* `--help`: Show this message and exit.

### `integral data status`

Detailed audit of local archive showing exact counts for Catalogs, Indexes, and IC trees.

**Usage**:

```console
$ integral data status [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

### `integral data mirror`

Show, test, or configure the default archive mirror.

**Usage**:

```console
$ integral data mirror [OPTIONS] [name]
```

**Arguments**:

* `name`: Mirror name ('heasarc', 's3', 'isla') or custom URL to set as default

**Options**:

* `-t, --test`: Test latency and availability of all known mirrors
* `--help`: Show this message and exit.

### `integral data download`

Download Science Windows, calibration, and support data from HEASARC or ESA ISLA. Every download prints a per-phase timing/throughput summary.

**Usage**:

```console
$ integral data download [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `revolution`: Download whole revolution(s) (or a slice)...
* `scw`: Download one or more specific Science...
* `file`: Download every Science Window listed in a...
* `calibration`: Download catalogs and the IC index without...

#### `integral data download revolution`

Download whole revolution(s) (or a slice) plus their calibration/support data.

**Usage**:

```console
$ integral data download revolution [OPTIONS] {rev}
```

**Arguments**:

* `rev`: Revolution(s): a number (0060), a range (0060-0065), or a comma list (0060,0071,0102-0104)  [required]

**Options**:

* `-n, --count <int>`: Fetch only the first N pointing ScWs of each revolution (default: every pointing ScW)
* `--from <str>`: Explicit range start (12-digit ScW ID, inclusive) - overrides --count and includes non-pointing ScWs
* `--to <str>`: Explicit range end (12-digit ScW ID, inclusive)
* `--science-only`: Skip catalogs/IC/aux, fetch only Science Window data
* `--calib-only`: Skip Science Window data, only ensure catalogs/IC/aux are present
* `--instruments <str>`: Comma-separated IC instruments (ibis, jmx1, jmx2, omc, spi, sc, irem, or 'all'); default: the configured default_instrument + sc + irem
* `--ic-trees`: Also fetch full per-instrument IC calibration trees (response matrices, background models, etc.) - can be multiple GB per instrument, so opt-in rather than part of the default catalogs+IC-index+aux fetch
* `--cat-version <str>`: Catalog version (e.g. 0043)  [default: 0043]
* `-j, --concurrency <int>`: Concurrent HTTP/2 download streams  [default: 16]
* `--force-refresh`: Re-download even if files already exist locally
* `-m, --mirror <str>`: Archive source: 'heasarc' (NASA HTTPS, full archive tree), 's3' (the same archive in NASA's public AWS bucket s3://nasa-heasarc, no credentials needed), 'isla' (ESA; Science Window data only - catalogs/IC/aux still come from HEASARC), a custom https:// base URL, or an s3://bucket/prefix of a public HEASARC-style tree. Default: configured archive_mirror or 'heasarc'
* `--dry-run`: Show what would be downloaded without downloading anything
* `--stats-file <path>`: Append a JSON line with this run's timings, volumes and throughput (per phase and total) to this file - handy for comparing mirrors across runs
* `-y, --yes`: Non-interactive mode: skip confirmation, and never switch mirrors automatically
* `--help`: Show this message and exit.

#### `integral data download scw`

Download one or more specific Science Windows plus their calibration/support data.

**Usage**:

```console
$ integral data download scw [OPTIONS] {scw_spec}
```

**Arguments**:

* `scw_spec`: A ScW ID (e.g. 006000010010) or comma-separated list of ScW IDs  [required]

**Options**:

* `--science-only`: Skip catalogs/IC/aux, fetch only Science Window data
* `--calib-only`: Skip Science Window data, only ensure catalogs/IC/aux are present
* `--instruments <str>`: Comma-separated IC instruments (ibis, jmx1, jmx2, omc, spi, sc, irem, or 'all'); default: the configured default_instrument + sc + irem
* `--ic-trees`: Also fetch full per-instrument IC calibration trees (response matrices, background models, etc.) - can be multiple GB per instrument, so opt-in rather than part of the default catalogs+IC-index+aux fetch
* `--cat-version <str>`: Catalog version (e.g. 0043)  [default: 0043]
* `-j, --concurrency <int>`: Concurrent HTTP/2 download streams  [default: 16]
* `--force-refresh`: Re-download even if files already exist locally
* `-m, --mirror <str>`: Archive source: 'heasarc' (NASA HTTPS, full archive tree), 's3' (the same archive in NASA's public AWS bucket s3://nasa-heasarc, no credentials needed), 'isla' (ESA; Science Window data only - catalogs/IC/aux still come from HEASARC), a custom https:// base URL, or an s3://bucket/prefix of a public HEASARC-style tree. Default: configured archive_mirror or 'heasarc'
* `--dry-run`: Show what would be downloaded without downloading anything
* `--stats-file <path>`: Append a JSON line with this run's timings, volumes and throughput (per phase and total) to this file - handy for comparing mirrors across runs
* `-y, --yes`: Non-interactive mode: skip confirmation, and never switch mirrors automatically
* `--help`: Show this message and exit.

#### `integral data download file`

Download every Science Window listed in a text file, plus their calibration/support data.

**Usage**:

```console
$ integral data download file [OPTIONS] {path}
```

**Arguments**:

* `path`: Text file with one ScW ID per line (# comments allowed)  [required]

**Options**:

* `--science-only`: Skip catalogs/IC/aux, fetch only Science Window data
* `--calib-only`: Skip Science Window data, only ensure catalogs/IC/aux are present
* `--instruments <str>`: Comma-separated IC instruments (ibis, jmx1, jmx2, omc, spi, sc, irem, or 'all'); default: the configured default_instrument + sc + irem
* `--ic-trees`: Also fetch full per-instrument IC calibration trees (response matrices, background models, etc.) - can be multiple GB per instrument, so opt-in rather than part of the default catalogs+IC-index+aux fetch
* `--cat-version <str>`: Catalog version (e.g. 0043)  [default: 0043]
* `-j, --concurrency <int>`: Concurrent HTTP/2 download streams  [default: 16]
* `--force-refresh`: Re-download even if files already exist locally
* `-m, --mirror <str>`: Archive source: 'heasarc' (NASA HTTPS, full archive tree), 's3' (the same archive in NASA's public AWS bucket s3://nasa-heasarc, no credentials needed), 'isla' (ESA; Science Window data only - catalogs/IC/aux still come from HEASARC), a custom https:// base URL, or an s3://bucket/prefix of a public HEASARC-style tree. Default: configured archive_mirror or 'heasarc'
* `--dry-run`: Show what would be downloaded without downloading anything
* `--stats-file <path>`: Append a JSON line with this run's timings, volumes and throughput (per phase and total) to this file - handy for comparing mirrors across runs
* `-y, --yes`: Non-interactive mode: skip confirmation, and never switch mirrors automatically
* `--help`: Show this message and exit.

#### `integral data download calibration`

Download catalogs and the IC index without any Science Window data (no revolution context).

Pass --ic-trees to also fetch full per-instrument calibration trees (large).

**Usage**:

```console
$ integral data download calibration [OPTIONS]
```

**Options**:

* `--instruments <str>`: Comma-separated IC instruments (ibis, jmx1, jmx2, omc, spi, sc, irem, or 'all'); default: the configured default_instrument + sc + irem
* `--ic-trees`: Also fetch full per-instrument IC calibration trees (response matrices, background models, etc.) - can be multiple GB per instrument, so opt-in rather than part of the default catalogs+IC-index+aux fetch
* `--cat-version <str>`: Catalog version (e.g. 0043)  [default: 0043]
* `-j, --concurrency <int>`: Concurrent HTTP/2 download streams  [default: 16]
* `--force-refresh`: Re-download even if files already exist locally
* `-m, --mirror <str>`: Archive source: 'heasarc' (NASA HTTPS, full archive tree), 's3' (the same archive in NASA's public AWS bucket s3://nasa-heasarc, no credentials needed), 'isla' (ESA; Science Window data only - catalogs/IC/aux still come from HEASARC), a custom https:// base URL, or an s3://bucket/prefix of a public HEASARC-style tree. Default: configured archive_mirror or 'heasarc'
* `--dry-run`: Show what would be downloaded without downloading anything
* `--stats-file <path>`: Append a JSON line with this run's timings, volumes and throughput (per phase and total) to this file - handy for comparing mirrors across runs
* `-y, --yes`: Non-interactive mode: skip confirmation, and never switch mirrors automatically
* `--help`: Show this message and exit.

## `integral cal`

Manage calibration profiles and historical replay environments

**Usage**:

```console
$ integral cal [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: List available calibration profiles...
* `show`: Display rules and details of a calibration...
* `provision`: Provision/pre-build the isolated IC tree...
* `create`: Create a new calibration profile via...
* `export`: Export calibration profile definition to...
* `prune-master`: Prune ic_master_file.fits to resolve DAL...
* `restore-master`: Restore ic_master_file.fits from its .bak...

### `integral cal list`

List available calibration profiles (built-in and custom).

**Usage**:

```console
$ integral cal list [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

### `integral cal show`

Display rules and details of a calibration profile.

**Usage**:

```console
$ integral cal show [OPTIONS] {name}
```

**Arguments**:

* `name`: Name of calibration profile to inspect  [required]

**Options**:

* `--help`: Show this message and exit.

### `integral cal provision`

Provision/pre-build the isolated IC tree for a calibration profile.

**Usage**:

```console
$ integral cal provision [OPTIONS] {name}
```

**Arguments**:

* `name`: Name of calibration profile to provision  [required]

**Options**:

* `--help`: Show this message and exit.

### `integral cal create`

Create a new calibration profile via config file or interactive wizard.

**Usage**:

```console
$ integral cal create [OPTIONS] [name]
```

**Arguments**:

* `name`: Name of profile to create

**Options**:

* `-f, --from-file <path>`: Create from an existing JSON config file
* `--help`: Show this message and exit.

### `integral cal export`

Export calibration profile definition to JSON for publications/git.

**Usage**:

```console
$ integral cal export [OPTIONS] {name}
```

**Arguments**:

* `name`: Name of profile to export  [required]

**Options**:

* `-o, --output <path>`: Output file path  [default: cal_profile.json]
* `--help`: Show this message and exit.

### `integral cal prune-master`

Prune ic_master_file.fits to resolve DAL error -2004 for partial CALDB downloads.

**Usage**:

```console
$ integral cal prune-master [OPTIONS]
```

**Options**:

* `-i, --instruments <str>`: Comma-separated instruments to retain (e.g. 'ibis' or 'ibis,jemx'). Auto-detects if omitted.
* `-m, --master-file <path>`: Path to ic_master_file.fits. Auto-detects from config or archive if omitted.
* `--backup / --no-backup`: Create a .bak copy of ic_master_file.fits before pruning.  [default: backup]
* `--help`: Show this message and exit.

### `integral cal restore-master`

Restore ic_master_file.fits from its .bak backup.

**Usage**:

```console
$ integral cal restore-master [OPTIONS]
```

**Options**:

* `-m, --master-file <path>`: Path to ic_master_file.fits to restore. Auto-detects if omitted.
* `--help`: Show this message and exit.

## `integral analyse`

Execute science analysis pipelines (IBIS/JEM-X/OMC/SPI)

**Usage**:

```console
$ integral analyse [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `ibis`: Run IBIS/ISGRI science analysis pipeline...
* `jemx`: Run JEM-X science analysis pipeline...
* `omc`: Run OMC science analysis pipeline...
* `spi`: Run SPI science analysis pipeline...

### `integral analyse ibis`

Run IBIS/ISGRI science analysis pipeline (imaging & mosaicing) with interactive wizard or direct CLI flags.

**Usage**:

```console
$ integral analyse ibis [OPTIONS] [scw_input]
```

**Arguments**:

* `scw_input`: Science Window ID (e.g. 006000010010), comma-separated list, revolution (e.g. 'rev:0060' or 'rev:0060:5'), or path to scw.list. If omitted in interactive mode, prompts for input.

**Options**:

* `-b, --bands <str>`: Energy band specification in keV: e.g. '18-60' or '20-40, 40-100' (multiple non-overlapping contiguous bands supported). Overrides --e-min/--e-max.
* `--e-min <str>`: Minimum energy in keV (used if --bands is not set, default: 18)  [default: 18]
* `--e-max <str>`: Maximum energy in keV (used if --bands is not set, default: 60)  [default: 60]
* `--start-level <str>`: Pipeline start level (COR, GTI, DEAD, BIN_I, CAT_I, IMA)  [default: DEAD]
* `--end-level <str>`: Pipeline end level override (IMA, IMA2, SPE, LCR)
* `-i, --image <str>`: Docker image to run (default: config.docker_image)
* `-w, --workdir <path>`: Working directory for analysis  [default: `<current directory>/work`]
* `-o, --og <str>`: Observation group name (outputs written to `work/obs/<og_name>`)  [default: obs_ibis]
* `--isgri / --no-isgri`: Enable ISGRI detector analysis (default: enabled)  [default: isgri]
* `--picsit / --no-picsit`: Enable PiCSIT detector analysis (default: disabled)  [default: no-picsit]
* `--compton / --no-compton`: Enable Compton coincidence analysis (default: disabled)  [default: no-compton]
* `--clean-mode <int>`: Ghost cleaning mode for deconvolution (OBS1_CleanMode: 0=None, 1=Standard/Ghost cleaning)  [default: 1]
* `--bright-threshold <float>`: Bright PIF threshold for background calculation (brPifThreshold)  [default: 0.0001]
* `--time-step <float>`: Lightcurve time step / bin size in seconds (IBIS_II_lcr_timeStep, default: 10.0s)  [default: 10.0]
* `--timing-mode <str>`: Timing analysis mode: 'standard' (regular lightcurve) or 'pif' (pixel illumination fraction / fast pulsar timing)  [default: standard]
* `--mosaic / --no-mosaic`: Run multi-ScW mosaicing stage (IMA2)  [default: mosaic]
* `--clean / --no-clean`: Clean prior observation group directory before run  [default: clean]
* `--ic-alias <str>`: Instrument calibration alias name in ic_master_file (default: OSA)  [default: OSA]
* `-y, --yes`: Non-interactive mode: accept all defaults and skip confirmation
* `--help`: Show this message and exit.

### `integral analyse jemx`

Run JEM-X science analysis pipeline (j_science_analysis) with native ARM64 container.

**Usage**:

```console
$ integral analyse jemx [OPTIONS] {scw_input}
```

**Arguments**:

* `scw_input`: Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')  [required]

**Options**:

* `-u, --unit <int>`: JEM-X unit number (1 or 2, default: 1)  [default: 1]
* `-b, --bands <str>`: Energy band specification in keV: e.g. '3-10', '10-25', or '3-10, 10-25' (converted to JEM-X channels).
* `--time-step <float>`: Lightcurve time bin size in seconds (LCR_timeStep, default: 4.0s)  [default: 4.0]
* `--start-level <str>`: Start level (COR, DEAD, BIN_I, IMA, IMA2)  [default: COR]
* `--end-level <str>`: End level (IMA, IMA2, SPE, LCR)  [default: IMA2]
* `-i, --image <str>`: Docker image to run
* `-w, --workdir <path>`: Working directory for analysis  [default: `<current directory>/work`]
* `-o, --og <str>`: Observation group name  [default: obs_jemx]
* `--clean / --no-clean`: Clean prior observation group directory before run  [default: clean]
* `--ic-alias <str>`: Instrument calibration alias name in ic_master_file (default: OSA)  [default: OSA]
* `--help`: Show this message and exit.

### `integral analyse omc`

Run OMC science analysis pipeline (omc_science_analysis) with native ARM64 container.

**Usage**:

```console
$ integral analyse omc [OPTIONS] {scw_input}
```

**Arguments**:

* `scw_input`: Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')  [required]

**Options**:

* `--start-level <str>`: Start level (COR, IMA)  [default: COR]
* `--end-level <str>`: End level (COR, IMA)  [default: IMA]
* `-i, --image <str>`: Docker image to run
* `-w, --workdir <path>`: Working directory for analysis  [default: `<current directory>/work`]
* `-o, --og <str>`: Observation group name  [default: obs_omc]
* `--clean / --no-clean`: Clean prior observation group directory before run  [default: clean]
* `--ic-alias <str>`: Instrument calibration alias name in ic_master_file (default: OSA)  [default: OSA]
* `--help`: Show this message and exit.

### `integral analyse spi`

Run SPI science analysis pipeline (spi_science_analysis) with native ARM64 container.

**Usage**:

```console
$ integral analyse spi [OPTIONS] {scw_input}
```

**Arguments**:

* `scw_input`: Science Window ID (e.g. 006000010010), comma-separated list, or revolution (e.g. 'rev:0060:5')  [required]

**Options**:

* `--start-level <str>`: Start level (COR, DEAD, POINT, BKG, SPIROS, SPIMODFIT)  [default: COR]
* `--end-level <str>`: End level (COR, DEAD, POINT, BKG, SPIROS, SPIMODFIT)  [default: SPIROS]
* `-i, --image <str>`: Docker image to run
* `-w, --workdir <path>`: Working directory for analysis  [default: `<current directory>/work`]
* `-o, --og <str>`: Observation group name  [default: obs_spi]
* `--clean / --no-clean`: Clean prior observation group directory before run  [default: clean]
* `--ic-alias <str>`: Instrument calibration alias name in ic_master_file (default: OSA)  [default: OSA]
* `--help`: Show this message and exit.

## `integral view`

Visualise and inspect FITS images, mosaics, and source lists

**Usage**:

```console
$ integral view [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `image`: Render a 2D FITS image with WCS equatorial...
* `sources`: Parse and print detected point sources...

### `integral view image`

Render a 2D FITS image with WCS equatorial coordinates and save/display.

**Usage**:

```console
$ integral view image [OPTIONS] {fits_path}
```

**Arguments**:

* `fits_path`: Path to FITS image file (e.g. isgri_mosa_ima.fits, isgri_sky_ima.fits)  [required]

**Options**:

* `-e, --ext <int>`: Optional extension number (HDU index) to render
* `-o, --output <path>`: Optional output PNG image path
* `-t, --title <str>`: Plot title
* `--help`: Show this message and exit.

### `integral view sources`

Parse and print detected point sources with coordinates, flux, and detection SNR.

**Usage**:

```console
$ integral view sources [OPTIONS] {fits_path}
```

**Arguments**:

* `fits_path`: Path to source results FITS file (e.g. isgri_mosa_res.fits, isgri_srcl_res.fits)  [required]

**Options**:

* `-s, --min-snr <float>`: Minimum detection significance (SNR)  [default: 3.0]
* `--help`: Show this message and exit.

## `integral benchmark`

Run performance benchmarks and multi-tier comparisons

**Usage**:

```console
$ integral benchmark [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `run`: Run comparative benchmark across legacy...
* `compare`: Compare science results (detection...

### `integral benchmark run`

Run comparative benchmark across legacy emulation vs native modernized components.

**Usage**:

```console
$ integral benchmark run [OPTIONS]
```

**Options**:

* `-s, --scws <str>`: Science Windows to benchmark (e.g. rev:0060:10 or rev:0060:5)  [default: rev:0060:10]
* `--e-min <str>`: Minimum energy in keV  [default: 18]
* `--e-max <str>`: Maximum energy in keV  [default: 60]
* `-w, --workdir <path>`: Working directory for benchmark  [default: `<current directory>/work_bench`]
* `-o, --output <path>`: JSON output file for benchmark metrics  [default: `<current directory>/benchmark_results.json`]
* `--help`: Show this message and exit.

### `integral benchmark compare`

Compare science results (detection significance, fluxes, coordinates) between two runs.

**Usage**:

```console
$ integral benchmark compare [OPTIONS] {run_a} {run_b}
```

**Arguments**:

* `run_a`: Path to first observation run directory  [required]
* `run_b`: Path to second observation run directory  [required]

**Options**:

* `--label-a <str>`: Display label for Run A  [default: Run A]
* `--label-b <str>`: Display label for Run B  [default: Run B]
* `--help`: Show this message and exit.
