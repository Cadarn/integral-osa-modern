"""Small synthetic results in the layout written by the validation and benchmark scripts."""

import json
from pathlib import Path

import numpy as np
from astropy.io import fits

BUILD_ARCH = {"arm64": "arm64", "x86": "amd64", "x86-isdc": "amd64"}
IMAGES = {
    "arm64": "example/osa:11.2-src-arm64",
    "x86": "example/osa:11.2-src-amd64",
    "x86-isdc": "official/osa:11.2",
}
TOOLS = {
    "ibis": {"ibis_science_analysis": ["1.0"], "ibis_isgr_energy": ["2.0"], "ii_skyimage": ["3.0"]},
    "jemx": {"jemx_science_analysis": ["1.0"], "j_ima_iros": ["2.0"]},
    "spi": {"spi_science_analysis": ["1.0"], "spiros": ["2.0"]},
    "omc": {"omc_science_analysis": ["1.0"], "o_src_get_fluxes": ["2.0"]},
}
SECONDS = {"arm64": 21.0, "x86": 42.0, "x86-isdc": 52.5}
WINDOWS = ("000100010010.001", "000100020010.001")

# Parent 0-20 s; child 2-10 s, itself launching a task for 3-7 s; one never-closed task 12-20 s.
LOG = """\
Log_1   2026-01-01T00:00:00 ibis_science_analysis 1.0: Task ibis_science_analysis running in SINGLE mode
Log_1   2026-01-01T00:00:01 ibis_science_analysis 1.0: Parameter chatter = 2
Log_1   2026-01-01T00:00:02 ibis_gti 1.0: Task ibis_gti running in SINGLE mode
Log_1   2026-01-01T00:00:03 gti_create 1.0: Task gti_create running in SINGLE mode
Log_1   2026-01-01T00:00:07 gti_create 1.0: Task gti_create terminating with status 0
Log_1   2026-01-01T00:00:10 ibis_gti 1.0: Task ibis_gti terminating with status 0
Log_1   2026-01-01T00:00:12 ghost_busters 1.0: Task ghost_busters running in SINGLE mode
Log_1   2026-01-01T00:00:20 ibis_science_analysis 1.0: Task ibis_science_analysis terminating with status 0
"""


def image(values, kind, band=(20.0, 40.0)):
    hdu = fits.ImageHDU(np.asarray(values, dtype=np.float32))
    hdu.header["IMATYPE"], hdu.header["E_MIN"], hdu.header["E_MAX"] = kind, *band
    return hdu


def table(columns, band=None):
    hdu = fits.BinTableHDU.from_columns(
        [fits.Column(name=n, format=f, array=np.array(v)) for n, f, v in columns]
    )
    if band:
        hdu.header["E_MIN"], hdu.header["E_MAX"] = band
    return hdu


def save(path, *hdus):
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.HDUList([fits.PrimaryHDU(), *hdus]).writeto(path, overwrite=True)


def ibis_sources(flux):
    """Crab with a fitted position, and a weak source without a listed flux error.

    The test images have no sky projection, so position (2, 3) is column 1, row 2.
    """
    return table(
        [
            ("SOURCE_ID", "16A", ["J05", "J06"]),
            ("NAME", "20A", ["Crab", "Weak"]),
            ("RA_OBJ", "1E", [83.6, 2.0]),
            ("DEC_OBJ", "1E", [22.0, 3.0]),
            ("RA_FIN", "1E", [83.7, 2.0]),
            ("DEC_FIN", "1E", [22.0, 3.0]),
            ("FIN_RD_ERR", "1E", [0.01, 0.0]),
            ("FLUX", "1E", [flux, 1.0]),
            ("FLUX_ERR", "1E", [2.0, 0.0]),
            ("DETSIG", "1E", [50.0, 1.0]),
        ],
        band=(20.0, 40.0),
    )


def band_sources(flux):
    """One source with fluxes in a vector of bands, of which only the first is filled."""
    return table(
        [
            ("SOURCE_ID", "16A", ["J05"]),
            ("NAME", "20A", ["Crab"]),
            ("DAY_ID", "1D", [np.random.default_rng().random()]),  # differs in every run
            ("RA_OBJ", "1E", [83.6]),
            ("DEC_OBJ", "1E", [22.0]),
            ("ERR_RAD", "1E", [0.03]),
            ("E_MIN", "3E", [[20.0, 0, 0]]),
            ("E_MAX", "3E", [[40.0, 0, 0]]),
            ("FLUX", "3E", [[flux, 0, 0]]),
            ("FLUX_ERR", "3E", [[0.5, 0, 0]]),
            ("DETSIG", "1E", [30.0]),
        ]
    )


def write_products(instrument, observation, shift=0.0):
    """Write the products the analysis reads.

    ``shift`` is added to the fluxes and to pixel (0, 0). Pixel (3, 3) is not observed, and
    pixel (3, 0) has 5% of the exposure and a large difference that the cut must remove.
    """
    plane = np.ones((4, 4))
    plane[0, 0] += shift
    plane[3, 0] += 100 * shift
    noise = np.full((4, 4), 4.0)  # a variance, but an error for SPI: one sigma is 2, or 4
    noise[3, 0] = 4.0 / (0.05**0.5 if instrument == "spi" else 0.05)
    noise[3, 3] = 0
    exposure = np.ones((4, 4))
    exposure[3, 0] = 0.05
    planes = [image(noise, "VARIANCE")]
    if instrument == "ibis":
        planes.append(image(exposure, "EXPOSURE"))
    events = table([("PI", "1J", [1, 2, 3])])
    for window in WINDOWS:
        folder = observation / "scw" / window
        if instrument == "ibis":
            save(folder / "isgri_cor_events.fits", events)
            save(folder / "isgri_cor_shad.fits", image(plane * 0, "SHADOW"))
            save(folder / "isgri_sky_ima.fits", image(plane, "INTENSITY"), *planes)
            save(folder / "isgri_sky_res.fits", ibis_sources(100 + shift))
        elif instrument == "jemx":
            save(folder / "jmx2_full_cor.fits", events)
            save(folder / "jmx2_sky_ima.fits", *planes, image(plane, "RECONSTRUCTED"))
            save(folder / "jmx2_srcl_res.fits", band_sources(10 + shift))
        elif instrument == "omc":
            save(folder / "omc_intg_res.fits", events)
            columns = [("OMC_ID", "12A", ["1", "1"]), ("INTG_NUM", "1I", [1, 1])]
            columns += [
                (n, "1D", v)
                for n, v in {
                    "FLUX_3": [100 + shift, 50.0],
                    "ERFLUX_3": [4.0, 4.0],
                    "RA_FIN": [83.0, 83.0],
                    "DEC_FIN": [21.0, 21.0],
                    "RA_FIN_ERR": [3.0, 3.0],
                    "DEC_FIN_ERR": [4.0, 4.0],
                    "MAG_V": [9.0, 99.0],
                }.items()
            ]
            save(folder / "omc_srcl_res.fits", table(columns))
        else:
            folder.mkdir(parents=True, exist_ok=True)
    if instrument == "ibis":
        save(observation / "isgri_mosa_ima.fits", image(plane, "INTENSITY"), *planes)
        save(observation / "isgri_mosa_res.fits", ibis_sources(100 + shift))
    elif instrument == "jemx":
        save(observation / "jmx2_mosa_ima.fits", image(plane, "RECONSTRUCTED"), *planes)
    elif instrument == "spi":
        save(observation / "evts_det_spec.fits", events)
        save(observation / "source_res.fits", band_sources(10 + shift))
        save(observation / "spiros_image_intensity_result.fits", image(plane, "INTENSITY"))
        save(observation / "spiros_image_error_result.fits", *planes)


def write_run(root: Path, build, instrument, repeat=1, shift=0.0, log=LOG, **changes) -> Path:
    path = root / "validation_runs" / "osa11.2" / build / instrument / f"rep_{repeat}"
    (path / "work").mkdir(parents=True, exist_ok=True)
    (path / "work" / "common_log.txt").write_text(log)
    write_products(instrument, path / "work" / "obs" / "osatest", shift)
    record = {
        "variant": build,
        "instrument": instrument,
        "repeat": repeat,
        "returncode": 0,
        "elapsed_seconds": SECONDS[build] + repeat - 1,
        "finished": "2026-01-01T00:00:21.5+00:00",
        "image": IMAGES[build],
        "image_identity": {
            "id": f"sha256:{build}",
            "repo_digests": [],
            "architecture": BUILD_ARCH[build],
        },
        "tool_versions": TOOLS[instrument],
        "ic_master_sha256": "abc123",
        **changes,
    }
    (path / "run.json").write_text(json.dumps(record))
    return path


def write_matrix(root: Path, repeats=1) -> None:
    """Every run succeeds. The official build differs slightly from the other two."""
    for instrument in TOOLS:
        for build in IMAGES:
            for repeat in range(1, repeats + 1):
                write_run(root, build, instrument, repeat, shift=0.5 * (build == "x86-isdc"))


def write_scaling(root: Path, repeats=3, sizes=(2, 4), **run_changes) -> Path:
    base = root / "benchmark_runs" / "osa11.2"
    cells = []
    for windows in sizes:
        for build in IMAGES:
            runs = []
            for n in range(1, repeats + 1):
                work = base / f"run_scw{windows}_{build}" / f"rep_{n}"
                write_products("ibis", work / "obs" / "og_benchmark")
                (work / "commonlog.txt").write_text(LOG)
                run = {
                    "success": True,
                    "run_id": f"scw_{windows}_{build}_rep{n}",
                    "elapsed_seconds": windows * SECONDS[build] + n,
                    "tool_versions": TOOLS["ibis"],
                }
                runs.append(run | run_changes)
            cells.append(
                {
                    "scw_count": windows,
                    "arch": build,
                    "arch_label": build,
                    "image_identity": {"id": f"sha256:{build}"},
                    "runs": runs,
                }
            )
    path = base / "scaling_results.json"
    metadata = {"host": {"cpu": "Apple M4 Pro"}, "energy_band": "18-60 keV"}
    path.write_text(json.dumps({"metadata": metadata, "cells": cells}))
    return path
