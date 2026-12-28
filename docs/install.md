# Install

You need:

- Git and [uv](https://docs.astral.sh/uv/), which installs Python and the Python packages
- Docker, running
- disk space for the image, the calibration files (several GB per instrument) and your data

## 1. Install the command line tool

```bash
git clone https://github.com/Cadarn/integral-osa-modern.git
cd integral-osa-modern
uv sync
uv run integral --help
```

Run all later commands from this directory.

## 2. Build the OSA image

!!! note "Not run"
    We did not run the Docker commands on this page while writing it.

Use plain `docker build`. The tag below is the name `integral` looks for by default:

```bash
docker build --platform linux/arm64 \
  -t integralsw/osa:11-native-arm64 \
  -f docker/Dockerfile.native-arm64 .
```

The build downloads the OSA 11.2 source from HEASARC and checks its SHA-256 checksum. It compiles
every instrument, so expect it to take a while.

!!! warning "Three things to know about images"
    - The `integral docker build` command currently fails, because it looks for the `docker/`
      directory in the wrong place.
    - `integralsw/osa` is ISDC's own Docker Hub repository. It has no `11-native-arm64` tag, so you
      cannot pull the default image. You must build it.
    - The image on Docker Hub called `cadarn/osa:11-native-arm64` was uploaded in September 2026. It
      predates some of the fixes in [Differences from standard OSA](differences_from_osa.md).
      Build from source to get them.

### On an x86_64 computer

Use the same recipe, so that the source, patches and compiler match the ARM64 build:

```bash
docker build --platform linux/amd64 \
  -t integral-osa:11.2-amd64 \
  -f docker/Dockerfile.native-arm64 .
```

Then set `docker_image` in `~/.integralrc.json` to `integral-osa:11.2-amd64`, or pass
`--image integral-osa:11.2-amd64` to each `integral analyse` command. `integral` runs an image as
ARM64 only when its name contains `arm64` or `apple-silicon`, and as x86_64 otherwise.

Do not use `docker/Dockerfile.modern` for comparisons with OSA 11.2. It repackages the
`integralsw/osa:11.0` image, so it contains OSA 11.0.

## 3. Choose where data goes

```bash
uv run integral data init --path ~/integral_data
uv run integral status
```

`data init` creates the directories and saves the path in `~/.integralrc.json`. For a single shell,
you can override the path with two environment variables: `REP_BASE_PROD` for science data and
`CURRENT_IC` for calibration files.

`status` shows the image name and paths in use. It does not check that the image exists.
