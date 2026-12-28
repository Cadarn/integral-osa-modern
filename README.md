# integral-osa-modern

A native ARM64 build of ESA's INTEGRAL Off-line Scientific Analysis software (OSA 11.2), and `integral`, a command
line tool that downloads INTEGRAL data and runs the IBIS, JEM-X, OMC and SPI pipelines in a container.

It is for astronomers who want to reduce INTEGRAL data on Apple Silicon Macs, ARM64 servers or x86_64 computers.

**We patched OSA to build it.** Read
[Differences from standard OSA](docs/differences_from_osa.md) before you use the results in a paper.

## Quick start

You need Git, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
git clone https://github.com/Cadarn/integral-osa-modern.git
cd integral-osa-modern
uv sync

# Build the OSA image (slow, but needed only once)
docker build --platform linux/arm64 -t integralsw/osa:11-native-arm64 \
  -f docker/Dockerfile.native-arm64 .

# Get the IBIS calibration files (several GB) and five science windows
uv run integral data init
uv run integral data download calibration --ic-trees --instruments ibis,sc,irem
uv run integral data download revolution 0060 --count 5

# Make an 18-60 keV mosaic
uv run integral analyse ibis rev:0060:5 --start-level COR --bands 18-60 --og first_run -y
```

For x86_64, see [Install](docs/install.md).

## Documentation

The documentation is in [`docs/`](docs/index.md):

- [Install](docs/install.md) and [Quick start](docs/quickstart.md)
- Tutorials: [IBIS](docs/tutorials/ibis.md), [JEM-X](docs/tutorials/jemx.md), [OMC](docs/tutorials/omc.md) and
  [SPI](docs/tutorials/spi.md). Some commands have known problems, described there
- [Calibration](docs/calibration.md)
- [Differences from standard OSA](docs/differences_from_osa.md)
- [Reproducing the paper](docs/reproducing_the_paper.md)
- [Command reference](docs/command_reference.md)

To read it as a website, run `uv run --group docs mkdocs serve`.

## Speed and accuracy

We are measuring these again with matched OSA 11.2 builds. Do not quote figures from earlier versions of this
repository: they compared OSA 11.2 on ARM64 with OSA 11.0 on x86_64.

## How to cite

Please cite this software ([`CITATION.cff`](CITATION.cff)), OSA itself
([Courvoisier et al. 2003, A&A, 411, L53](https://doi.org/10.1051/0004-6361:20031172)), and the papers for the
mission and the instruments you used. They are listed under [How to cite](docs/index.md#how-to-cite).

## Licence

The [MIT licence](LICENSE) covers this repository's own code and patches. It does not cover OSA or its calibration
data. Some parts of OSA have their own terms, and some of those restrict redistribution and commercial use. We have not
confirmed permission to redistribute patched OSA binaries.

To report a problem or contribute, see [CONTRIBUTING.md](CONTRIBUTING.md).
