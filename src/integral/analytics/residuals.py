"""Differences between the products of two builds, in units of the statistical error.

Both builds process the same photons, so their errors are not independent. Residuals are
divided by the single-run error of the second build, not by errors added in quadrature.
"""

from __future__ import annotations

import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS, FITSFixedWarning
from numpy.typing import NDArray

from integral.analytics.runs import window_directories

Array = NDArray[Any]
Band = tuple[float, float]

# Pixels below this fraction of the largest exposure are left out. At the edge of the coded
# field the noise estimate itself is unreliable.
EXPOSURE_CUT = 0.10

FLUX_UNITS = {
    "ibis": "count/s",
    "jemx": "count/s/cm2",
    "spi": "photon/s/cm2",
    "omc": "electron/s",
}
# Instruments whose fitted source positions can be compared. SPI holds them at catalogue values.
POSITION_INSTRUMENTS = ("ibis", "jemx", "omc")

# Products compared value by value, in processing order.
VALUE_PRODUCTS = {
    "ibis": {
        "Corrected events": "scw/*/isgri_cor_events.fits",
        "Shadowgrams": "scw/*/isgri_cor_shad.fits",
        "Window images": "scw/*/isgri_sky_ima.fits",
        "Window source lists": "scw/*/isgri_sky_res.fits",
        "Mosaic images": "isgri_mosa_ima.fits",
        "Mosaic source list": "isgri_mosa_res.fits",
    },
    "jemx": {
        "Corrected events": "scw/*/jmx2_full_cor.fits",
        "Window images": "scw/*/jmx2_sky_ima.fits",
        "Window source lists": "scw/*/jmx2_srcl_res.fits",
        "Mosaic images": "jmx2_mosa_ima.fits",
    },
    "spi": {
        "Detector spectra": "evts_det_spec.fits",
        "Intensity image": "spiros_image_intensity_result.fits",
        "Error image": "spiros_image_error_result.fits",
        "Source list": "source_res.fits",
    },
    "omc": {"Integrations": "scw/*/omc_intg_res.fits", "Photometry": "scw/*/omc_srcl_res.fits"},
}
# SPIROS writes the processing date here, so it differs between any two runs.
IGNORED_COLUMNS = {("source_res.fits", "DAY_ID")}


@dataclass(frozen=True)
class Source:
    """One flux measurement of one source in one energy band."""

    product: str  # "mosaic", "observation" or a science window id
    name: str
    band: Band | None
    flux: float
    error: float
    significance: float = float("nan")
    ra: float = float("nan")  # deg; NaN when the position was not fitted
    dec: float = float("nan")
    position_error: float = float("nan")  # deg
    magnitude: float = float("nan")
    error_from_image: bool = False  # read from the variance image; the list gives none


def _bands(row: Any) -> list[tuple[int, Band]]:
    low, high = np.ravel(row["E_MIN"]), np.ravel(row["E_MAX"])
    return [(i, (float(low[i]), float(high[i]))) for i in range(len(low)) if high[i] > low[i]]


def _tables(path: Path, column: str) -> list[Any]:
    with fits.open(path, memmap=False) as hdus:
        found: list[Any] = [h for h in hdus if isinstance(h, fits.BinTableHDU)]
        tables = [h for h in found if column in h.columns.names]
        for hdu in tables:
            hdu.data  # noqa: B018 - read before the file closes
        return tables


def _name(row: Any) -> str:
    return str(row["NAME"]).strip() or str(row["SOURCE_ID"]).strip()


def _ibis_noise(path: Path) -> dict[Band, tuple[WCS, Array]]:
    """Variance planes by band. Their root at a source is close to its listed flux error."""
    with fits.open(path, memmap=False) as hdus:
        every: list[Any] = list(hdus)
        planes = [h for h in every if str(h.header.get("IMATYPE", "")).strip() == "VARIANCE"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FITSFixedWarning)  # old but valid date keywords
            return {
                (float(h.header["E_MIN"]), float(h.header["E_MAX"])): (
                    WCS(h.header),
                    np.array(h.data),
                )
                for h in planes
            }


def _noise_at(noise: dict[Band, tuple[WCS, Array]], band: Band, ra: float, dec: float) -> float:
    """One-sigma noise of the pixel containing a position; NaN outside the image."""
    if band not in noise:
        return float("nan")
    wcs, variance = noise[band]
    x, y = (float(v) for v in wcs.all_world2pix(ra, dec, 0))
    rows, columns = variance.shape
    if not (-0.5 <= x < columns - 0.5 and -0.5 <= y < rows - 0.5):  # also false for NaN
        return float("nan")
    value = float(variance[round(y), round(x)])
    return float(np.sqrt(value)) if value > 0 else float("nan")


def _ibis_sources(observation: Path) -> list[Source]:
    files = [("mosaic", observation / "isgri_mosa_res.fits")]
    files += [(w.name[:12], w / "isgri_sky_res.fits") for w in window_directories(observation)]
    found = []
    for product, path in files:
        if product != "mosaic" and not path.exists():
            continue  # OSA skips windows without good data; callers check the count
        noise = _ibis_noise(path.with_name(path.name.replace("_res.fits", "_ima.fits")))
        for hdu in _tables(path, "FIN_RD_ERR"):
            band = (float(hdu.header["E_MIN"]), float(hdu.header["E_MAX"]))
            for row in hdu.data:
                # With a fixed position the "fitted" columns repeat the catalogue values.
                fitted = row["FIN_RD_ERR"] > 0 and (
                    row["RA_FIN"] != row["RA_OBJ"] or row["DEC_FIN"] != row["DEC_OBJ"]
                )
                # Weak catalogue sources get a flux but no error in the list.
                error, from_image = float(row["FLUX_ERR"]), False
                if not error > 0:
                    error = _noise_at(noise, band, float(row["RA_FIN"]), float(row["DEC_FIN"]))
                    from_image = error > 0
                found.append(
                    Source(
                        product,
                        _name(row),
                        band,
                        float(row["FLUX"]),
                        error,
                        float(row["DETSIG"]),
                        float(row["RA_FIN"]) if fitted else float("nan"),
                        float(row["DEC_FIN"]) if fitted else float("nan"),
                        float(row["FIN_RD_ERR"]) if fitted else float("nan"),
                        error_from_image=from_image,
                    )
                )
    return found


def _jemx_sources(observation: Path) -> list[Source]:
    found = []
    for window in window_directories(observation):
        for hdu in _tables(window / "jmx2_srcl_res.fits", "FLUX"):
            for row in hdu.data:
                for n, (i, band) in enumerate(_bands(row)):
                    # One position is fitted per source, so attach it to the first band only.
                    fitted = n == 0 and row["ERR_RAD"] > 0
                    found.append(
                        Source(
                            window.name[:12],
                            _name(row),
                            band,
                            float(row["FLUX"][i]),
                            float(row["FLUX_ERR"][i]),
                            float(row["DETSIG"]),
                            float(row["RA_OBJ"]) if fitted else float("nan"),
                            float(row["DEC_OBJ"]) if fitted else float("nan"),
                            float(row["ERR_RAD"]) if fitted else float("nan"),
                        )
                    )
    return found


def _spi_sources(observation: Path) -> list[Source]:
    return [
        Source(
            "observation",
            _name(row),
            band,
            float(row["FLUX"][i]),
            float(row["FLUX_ERR"][i]),
            float(row["DETSIG"]),
        )
        for hdu in _tables(observation / "source_res.fits", "FLUX")
        for row in hdu.data
        for i, band in _bands(row)
    ]


def _omc_sources(observation: Path) -> list[Source]:
    found = []
    for window in window_directories(observation):
        for hdu in _tables(window / "omc_srcl_res.fits", "FLUX_3"):
            for row in hdu.data:
                fitted = row["RA_FIN_ERR"] > 0 and row["DEC_FIN_ERR"] > 0
                error = float(np.hypot(row["RA_FIN_ERR"], row["DEC_FIN_ERR"])) / 3600
                magnitude = float(row["MAG_V"])
                found.append(
                    Source(
                        window.name[:12],
                        f"{str(row['OMC_ID']).strip()}/{int(row['INTG_NUM'])}",
                        None,
                        float(row["FLUX_3"]),
                        float(row["ERFLUX_3"]),
                        float("nan"),
                        float(row["RA_FIN"]) if fitted else float("nan"),
                        float(row["DEC_FIN"]) if fitted else float("nan"),
                        error if fitted else float("nan"),
                        magnitude if magnitude < 90 else float("nan"),  # 99 means no magnitude
                    )
                )
    return found


_SOURCE_READERS = {
    "ibis": _ibis_sources,
    "jemx": _jemx_sources,
    "spi": _spi_sources,
    "omc": _omc_sources,
}


def read_sources(instrument: str, observation: Path) -> list[Source]:
    """Read every source flux an instrument pipeline reports for an observation."""
    return _SOURCE_READERS[instrument](observation)


def separation(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Angular separation in degrees, stable for tiny offsets."""
    r1, d1, r2, d2 = np.radians([ra1, dec1, ra2, dec2])
    h = np.sin((d2 - d1) / 2) ** 2 + np.cos(d1) * np.cos(d2) * np.sin((r2 - r1) / 2) ** 2
    return float(np.degrees(2 * np.arcsin(np.sqrt(h))))


@dataclass
class SourceComparison:
    """Matched measurements. Residuals are absolute and in units of the reference error."""

    names: list[str] = field(default_factory=list)
    flux_sigma: Array = field(default_factory=lambda: np.empty(0))
    signal_to_noise: Array = field(default_factory=lambda: np.empty(0))
    position_sigma: Array = field(default_factory=lambda: np.empty(0))
    position_arcsec: Array = field(default_factory=lambda: np.empty(0))
    position_signal_to_noise: Array = field(default_factory=lambda: np.empty(0))
    magnitude_difference: Array = field(default_factory=lambda: np.empty(0))
    only_first: list[Source] = field(default_factory=list)  # found by one build only
    only_second: list[Source] = field(default_factory=list)
    errors_from_image: int = 0  # matched, with the error read from the variance image
    without_error: int = 0  # matched, but no error is available from either


def _keyed(sources: list[Source]) -> dict[tuple[Any, ...], Source]:
    seen: Counter[tuple[Any, ...]] = Counter()
    keyed = {}
    for source in sources:
        key = (source.product, source.name, source.band)
        keyed[(*key, seen[key])] = source
        seen[key] += 1
    return keyed


def compare_sources(first: list[Source], second: list[Source]) -> SourceComparison:
    """Match two source lists by window, name and band, and difference them."""
    a, b = _keyed(first), _keyed(second)
    result = SourceComparison(
        only_first=[s for k, s in a.items() if k not in b],
        only_second=[s for k, s in b.items() if k not in a],
    )
    flux, snr, offsets, arcsec, offset_snr, magnitudes = [], [], [], [], [], []
    for key in [k for k in a if k in b]:
        x, y = a[key], b[key]
        ratio = float("nan")
        if y.error > 0 and np.isfinite([x.flux, y.flux, y.error]).all():
            ratio = abs(y.flux) / y.error
            result.names.append(y.name)
            flux.append(abs(x.flux - y.flux) / y.error)
            snr.append(ratio)
            result.errors_from_image += y.error_from_image
        else:
            result.without_error += 1
        if y.position_error > 0 and np.isfinite([x.ra, x.dec, y.ra, y.dec]).all():
            offset = separation(x.ra, x.dec, y.ra, y.dec)
            offsets.append(offset / y.position_error)
            arcsec.append(offset * 3600)
            offset_snr.append(ratio)
        if np.isfinite([x.magnitude, y.magnitude]).all():
            magnitudes.append(abs(x.magnitude - y.magnitude))
    result.flux_sigma, result.signal_to_noise = np.array(flux), np.array(snr)
    result.position_sigma, result.position_arcsec = np.array(offsets), np.array(arcsec)
    result.position_signal_to_noise = np.array(offset_snr)
    result.magnitude_difference = np.array(magnitudes)
    return result


@dataclass(frozen=True)
class SkyImage:
    product: str  # "mosaic", "observation" or a science window id
    band: Band
    values: Array
    noise: Array  # one-sigma statistical error of each pixel
    exposure: Array  # fraction of the largest exposure in the image


def _relative_exposure(noise: Array) -> Array:
    """Stand-in for a missing exposure plane: exposure is taken as one over the variance.

    The scale is the 0.1 percentile of the noise, because a few pixels at the edge of SPI
    images carry errors many orders of magnitude too small. Those pixels get zero exposure.
    """
    valid = np.isfinite(noise) & (np.nan_to_num(noise) > 0)
    if not valid.any():
        return np.zeros_like(noise)
    best = np.percentile(noise[valid], 0.1)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        relative = np.where(valid, (best / noise) ** 2, 0)
    return np.where(relative > 10, 0, np.minimum(relative, 1))


def _paired_planes(path: Path, product: str, intensity: str) -> list[SkyImage]:
    planes: dict[str, dict[Band, Array]] = {intensity: {}, "VARIANCE": {}, "EXPOSURE": {}}
    with fits.open(path, memmap=False) as hdus:
        for item in hdus:
            hdu: Any = item
            kind = str(hdu.header.get("IMATYPE", "")).strip()
            if kind in planes:
                band = (float(hdu.header["E_MIN"]), float(hdu.header["E_MAX"]))
                planes[kind][band] = np.asarray(hdu.data, dtype=np.float64)
    if not planes[intensity] or planes[intensity].keys() != planes["VARIANCE"].keys():
        raise ValueError(f"{path.name}: intensity and variance planes do not pair up")
    images = []
    for band, values in planes[intensity].items():
        with np.errstate(invalid="ignore"):
            noise = np.sqrt(planes["VARIANCE"][band])
        exposure = planes["EXPOSURE"].get(band)
        relative = (
            _relative_exposure(noise)  # JEM-X window images have no exposure plane
            if exposure is None
            else np.nan_to_num(exposure) / np.nanmax(exposure)
        )
        images.append(SkyImage(product, band, values, noise, relative))
    return images


def read_images(instrument: str, observation: Path, windows: bool = True) -> list[SkyImage]:
    """Read intensity images and their noise. OMC produces no reconstructed image."""
    if instrument == "omc":
        return []
    if instrument == "spi":
        planes = []
        for kind in ("intensity", "error"):
            path = observation / f"spiros_image_{kind}_result.fits"
            with fits.open(path, memmap=False) as hdus:
                found: list[Any] = [h for h in hdus if isinstance(h, fits.ImageHDU)]
                planes.append([(h.header, np.asarray(h.data, dtype=np.float64)) for h in found])
        # The header calls this plane VARIANCE, but intensity divided by it gives the
        # SPIROS significance image, so it already is a one-sigma error.
        return [
            SkyImage(
                "observation",
                (float(h["E_MIN"]), float(h["E_MAX"])),
                values,
                noise,
                _relative_exposure(noise),
            )
            for (h, values), (_, noise) in zip(*planes, strict=True)
        ]
    stem, kind = ("isgri", "INTENSITY") if instrument == "ibis" else ("jmx2", "RECONSTRUCTED")
    images = _paired_planes(observation / f"{stem}_mosa_ima.fits", "mosaic", kind)
    if windows:
        for window in window_directories(observation):
            images += _paired_planes(window / f"{stem}_sky_ima.fits", window.name[:12], kind)
    return images


@dataclass
class ImageComparison:
    """Pixel residuals pooled over bands (and windows) of one kind of image."""

    sigma: Array  # absolute residual over local noise, valid pixels above the exposure cut
    equal: int  # of those, pixels with exactly equal intensity
    images: int
    invalid_mismatch: int = 0  # pixels valid in only one build
    excluded: int = 0  # valid pixels below the exposure cut
    excluded_largest: float = 0.0  # their largest residual, so the cut hides nothing


def compare_images(first: list[SkyImage], second: list[SkyImage]) -> dict[str, ImageComparison]:
    """Compare images pixel by pixel, pooled as "windows", "mosaic" or "observation"."""
    a = {(i.product, i.band): i for i in first}
    b = {(i.product, i.band): i for i in second}
    if a.keys() != b.keys():
        raise ValueError("the two builds produced different sets of images")
    pooled: dict[str, ImageComparison] = {}
    chunks: dict[str, list[Array]] = {}
    for key, y in b.items():
        x = a[key]
        if x.values.shape != y.values.shape:
            raise ValueError(f"image {key} has a different shape in each build")
        valid = [
            np.isfinite(i.values) & np.isfinite(i.noise) & (np.nan_to_num(i.noise) > 0)
            for i in (x, y)
        ]
        both = valid[0] & valid[1]
        exposed = both & (y.exposure >= EXPOSURE_CUT)
        edge = both & ~exposed
        group = key[0] if key[0] in ("mosaic", "observation") else "windows"
        entry = pooled.setdefault(group, ImageComparison(np.empty(0), 0, 0))
        entry.excluded += int(edge.sum())
        if edge.any():
            residual = np.abs(x.values[edge] - y.values[edge]) / y.noise[edge]
            entry.excluded_largest = max(entry.excluded_largest, float(residual.max()))
        difference = np.abs(x.values[exposed] - y.values[exposed])
        entry.equal += int((difference == 0).sum())
        entry.images += 1
        entry.invalid_mismatch += int((valid[0] != valid[1]).sum())
        chunks.setdefault(group, []).append((difference / y.noise[exposed]).astype(np.float32))
    for group, entry in pooled.items():
        entry.sigma = np.concatenate(chunks[group])
    return pooled


@dataclass(frozen=True)
class Spread:
    """Size of a set of absolute residuals."""

    n: int
    rms: float | None = None
    top_percent: float | None = None  # 99th percentile
    largest: float | None = None


def spread(residuals: Array) -> Spread:
    if residuals.size == 0:
        return Spread(0)
    values = residuals.astype(np.float64)
    return Spread(
        values.size,
        float(np.sqrt(np.mean(values**2))),
        float(np.percentile(values, 99)),
        float(values.max()),
    )


@dataclass
class ValueComparison:
    """Every number in a product, compared without any tolerance."""

    values: int = 0
    equal: int = 0  # same bit pattern
    max_relative: float = 0.0  # largest difference over the largest value in its column or image
    problems: list[str] = field(default_factory=list)

    @property
    def all_equal(self) -> bool:
        return self.values > 0 and self.equal == self.values and not self.problems


def _arrays(path: Path) -> dict[tuple[int, str], Array]:
    """Numeric columns and images of a FITS file, by extension number and column."""
    found: dict[tuple[int, str], Array] = {}
    with fits.open(path, memmap=False) as hdus:
        for number, item in enumerate(hdus):
            hdu: Any = item
            if hdu.data is None or hdu.name == "GROUPING" or "IDX" in hdu.name:
                continue
            names = hdu.data.dtype.names
            columns = {n: hdu.data[n] for n in names} if names else {"image": hdu.data}
            for name, values in columns.items():
                if (path.name, name) in IGNORED_COLUMNS or values.dtype.kind not in "fiub":
                    continue
                found[number, name] = np.ascontiguousarray(values)
    return found


def compare_values(first: Path, second: Path, pattern: str) -> ValueComparison:
    """Compare the numeric content of all files matching ``pattern`` in two observations."""
    result = ValueComparison()
    names = [
        sorted(str(p.relative_to(root)) for p in root.glob(pattern)) for root in (first, second)
    ]
    if names[0] != names[1] or not names[0]:
        result.problems.append("the builds wrote different files")
    for name in [n for n in names[0] if n in names[1]]:
        a, b = _arrays(first / name), _arrays(second / name)
        if a.keys() != b.keys():
            result.problems.append(f"{name}: different columns")
        for key in [k for k in a if k in b]:
            x, y = a[key], b[key]
            if x.shape != y.shape or x.dtype != y.dtype:
                result.problems.append(f"{name} {key[1]}: different shape or type")
                continue
            bits = f"u{x.dtype.itemsize}"
            same = x.view(bits) == y.view(bits)
            result.values += x.size
            result.equal += int(np.count_nonzero(same))
            if same.all():
                continue
            u, v = x.astype(float), y.astype(float)
            finite = np.isfinite(u) & np.isfinite(v)
            if (np.isfinite(u) != np.isfinite(v)).any():
                result.problems.append(f"{name} {key[1]}: finite in only one build")
            if finite.any() and (peak := np.abs(v[finite]).max()) > 0:
                largest = np.abs(u[finite] - v[finite]).max() / peak
                result.max_relative = max(result.max_relative, float(largest))
    return result
