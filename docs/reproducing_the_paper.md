# Reproducing the paper

!!! warning "Old figures"
    Do not quote figures from versions of this repository before 2027. That comparison was not fair: its ARM64 build
    was OSA 11.2, but its x86_64 image was OSA 11.0.

## What is compared

All three variants are OSA 11.2:

| Name | Build | What a comparison tells you |
| --- | --- | --- |
| `arm64` | `docker/Dockerfile.native-arm64` for ARM64 | – |
| `x86` | The same Dockerfile for x86_64 | Against `arm64`: the effect of the processor |
| `x86-isdc` | ISDC's own image, `integralsw/osa:11.2-2-g667521a3-20220403-190332-refcat-43.0-OSA11.0-67-g3ba5a1d` | Against `x86`: the effect of our patches, compiler and libraries |

## Results

| Measurement | Result |
| --- | --- |
| Run time on an Apple M4 Pro, ISDC's image against native ARM64 | 1.96 to 2.90 times as long, depending on the instrument |
| Run time of 100 IBIS windows on cloud servers | Graviton4 takes 1.66 times as long as Intel and 1.20 times as long as AMD |
| Largest flux difference between ARM64 and ISDC's image | 0.014 of the statistical error for four windows, 0.073 for 100 |
| Same build on different processors | IBIS mosaics have identical bits in 12 of 12 comparisons |
| Energy for 10 IBIS windows on an Apple M4 Pro | 60% less with native ARM64 than with ISDC's translated image |

## Steps

!!! note "Not run"
    We did not run these commands while writing this page.

### 1. Build the images

Use the names that the scripts expect:

```bash
docker build --platform linux/arm64 -t cadarn/osa:11.2-src4-arm64 -f docker/Dockerfile.native-arm64 .
docker build --platform linux/amd64 -t cadarn/osa:11.2-src4-amd64 -f docker/Dockerfile.native-arm64 .
docker pull --platform linux/amd64 \
  integralsw/osa:11.2-2-g667521a3-20220403-190332-refcat-43.0-OSA11.0-67-g3ba5a1d
```

On an Apple Silicon Mac, the two x86_64 images run through emulation. Do not use them to judge x86_64
hardware.

### 2. Get the data

Put these two directories next to your clone of this repository:

| Directory | Contents |
| --- | --- |
| `../integral_test_data` | The official OSA 11.2 test data from ISDC, containing `testdata/` and the reference outputs |
| `../integral_data_archive_clean11.2` | Calibration files and catalogues, with an **unedited** `ic_master_file.fits` |

ISDC's web address did not respond when we last tried it (November 2026). You may need to ask ISDC or ESA for the
test data.

```bash
REP_BASE_PROD=../integral_data_archive_clean11.2 CURRENT_IC=../integral_data_archive_clean11.2 \
  uv run integral data download calibration --ic-trees --instruments all -y
```

The download removes master-file entries for missing files. Check the
[JEM-X versions](calibration.md#the-jem-x-change-in-older-copies) before you start.

### 3. Run the official test data

```bash
uv run python validation/run_version_matched_matrix.py --repeats 1
```

This runs all four instruments with all three variants, one at a time. Each result goes in
`validation_runs/osa11.2/<variant>/<instrument>/rep_<n>/`, with a `run.json` that records the time, image
identity, program versions and master-file checksum.

### 4. Run the revolution 0060 timing tests

```bash
REP_BASE_PROD=../integral_data_archive_clean11.2 CURRENT_IC=../integral_data_archive_clean11.2 \
  uv run integral data download revolution 0060 -y
uv run python scripts/run_phase_b_benchmark.py --sizes 10,25,full --repeats 3 \
  --archive-dir ../integral_data_archive_clean11.2
```

Results go in `benchmark_runs/osa11.2/`. Do not run anything else heavy at the same time.

### 5. Run the timings on AWS (optional)

This costs money. Copy `.env.example` to `.env`, fill in your own bucket and instance profile, then:

```bash
set -a; source .env; set +a
uv run python scripts/aws_timing/launch.py --group small --sizes 10,25 --repeats 3 --dry-run
```

Remove `--dry-run` to start the machines. They stop themselves when they finish.

### 6. Compare two runs

```bash
uv run integral validate <reference-run> <test-run>
uv run integral benchmark compare <run-a> <run-b>
```

## Checks on the memory fixes

The repeat tests of `ii_skyimage` are described in
[Differences from standard OSA](differences_from_osa.md#the-13-pointers-we-missed). Their scripts are not yet in
this repository.
