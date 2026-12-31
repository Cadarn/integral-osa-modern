# Changelog

## Unreleased

### Changed

- The package is now called `integral-osa-modern`. The `integral` command and the import names are the same.
- Cloud scripts read the S3 bucket, subnet and instance profile from environment variables. See
  `scripts/aws_settings.py`.
- Working notes moved to `docs/internal/`.

### Added

- Documentation site, `CITATION.cff` and contribution guide.
- A list of every difference from standard OSA.
- A matched OSA 11.2 build for x86_64, from the same source and patches as ARM64.
- Downloads from NASA's S3 bucket and ESA's ISLA archive, and of several revolutions at once.

### Fixed

- 13 unset pointers in `ii_skyimage`. One crashed the x86_64 build.
- Unset pointers in `ii_pif`, `ii_lc_extract` and `ii_spectra_extract`, and two unset arrays in `gti_attitude`. A
  full imaging run passes. Spectra and light curves are still being tested.

### Known problems

- Several `integral analyse` and `integral cal` options are wrong and are being corrected. See the notes at the top of the
  command reference.
- The Kubernetes batch path does not work.

### Withdrawn

- All earlier speed and agreement figures. They compared OSA 11.2 on ARM64 with OSA 11.0 on x86_64.
