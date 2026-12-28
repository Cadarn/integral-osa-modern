# integral-osa-modern

This project does two things:

- It builds ESA's INTEGRAL Off-line Scientific Analysis software (OSA 11.2) natively for ARM64
  computers, such as Apple Silicon Macs and AWS Graviton. The same recipe also builds for x86_64.
- It provides a command line tool, `integral`, that downloads INTEGRAL data and runs the OSA
  pipelines for IBIS, JEM-X, OMC and SPI in a container.

It is for astronomers who want to reduce INTEGRAL data on current hardware. It does not replace
the OSA manuals: the science programs, their parameters and their products are those of OSA.

!!! warning "The builds contain changes to OSA"
    We patched the OSA source to make it compile and to fix memory errors. Read
    [Differences from standard OSA](differences_from_osa.md) before you use the results in a paper.

## State of each pipeline

| Instrument | OSA program | Native build | Main caution |
| --- | --- | --- | --- |
| IBIS | `ibis_science_analysis` | Yes | [Set `--start-level COR`](tutorials/ibis.md#3-run). Fixes to spectra and light curves are still being tested |
| JEM-X | `jemx_science_analysis` | Yes | `integral analyse jemx --bands` selects the [wrong energies](tutorials/jemx.md#energy-bands) for most bands. This is being corrected |
| OMC | `omc_science_analysis` | Yes | None known |
| SPI | `spi_science_analysis` | Yes, without `spimodfit` | `integral analyse spi` [ignores its level options](tutorials/spi.md) |

The Kubernetes batch files (`k8s/`, `pipeline/runner_scw.sh` and `docker/Dockerfile.batch`) **do not work as
shipped**. The batch image contains no OSA programs, and the script uses a calibration path and alias that do not exist.

## How to cite

If you use this software, please cite all of the following.

1. **This software.** Use the details in
   [`CITATION.cff`](https://github.com/Cadarn/integral-osa-modern/blob/main/CITATION.cff) and state
   the version or commit. A DOI and the paper reference will be added when they exist.
2. **OSA itself**: Courvoisier et al. 2003, A&A, 411, L53,
   [doi:10.1051/0004-6361:20031172](https://doi.org/10.1051/0004-6361:20031172).
3. **The mission and each instrument you used**:

| Subject | Reference |
| --- | --- |
| INTEGRAL mission | Winkler et al. 2003, A&A, 411, L1, [doi:10.1051/0004-6361:20031288](https://doi.org/10.1051/0004-6361:20031288) |
| IBIS | Ubertini et al. 2003, A&A, 411, L131, [doi:10.1051/0004-6361:20031224](https://doi.org/10.1051/0004-6361:20031224) |
| ISGRI (IBIS low-energy detector) | Lebrun et al. 2003, A&A, 411, L141, [doi:10.1051/0004-6361:20031367](https://doi.org/10.1051/0004-6361:20031367) |
| SPI | Vedrenne et al. 2003, A&A, 411, L63, [doi:10.1051/0004-6361:20031482](https://doi.org/10.1051/0004-6361:20031482) |
| JEM-X | Lund et al. 2003, A&A, 411, L231, [doi:10.1051/0004-6361:20031358](https://doi.org/10.1051/0004-6361:20031358) |
| OMC | Mas-Hesse et al. 2003, A&A, 411, L261, [doi:10.1051/0004-6361:20031418](https://doi.org/10.1051/0004-6361:20031418) |

In the methods section, also state the OSA version (11.2), the reference catalogue version, the
`ic_master_file.fits` alias, and that you used a patched build.

## Licence

The MIT licence covers this repository's own code and patches. It does not cover OSA or its
calibration data, which belong to their authors. We found no single licence for OSA. Some parts
have their own terms, and at least one, the SLALIB library, restricts redistribution and
commercial use. We have not confirmed permission to redistribute patched OSA binaries.
