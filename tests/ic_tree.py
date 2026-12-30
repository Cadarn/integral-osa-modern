"""A small Instrument Characteristics tree with the same structure as the real one."""

from pathlib import Path

import numpy as np
from astropy.io import fits

# index file: (ic/ folder, versions in the index)
INDEXES = {
    "GNRL-INTL-BTI-IDX.fits": ("sc", [1]),
    "IBIS-VETO-MOD-IDX.fits": ("ibis", [25, 28]),
    "IREM-CONV-MOD-IDX.fits": ("irem", [1]),
    "ISGR-BACK-BKG-IDX.fits": ("ibis", [7, 10]),
    "ISGR-EFFC-MOD-IDX.fits": ("ibis", [1, 2]),
    "ISGR-GNRL-BTI-IDX.fits": ("ibis", [22, 25]),
    "ISGR-RISE-MOD-IDX.fits": ("ibis", [4, 5]),
    "ISGR-RMF.-RSP-IDX.fits": ("ibis", [1, 2]),
    "JMX1-IMOD-GRP-IDX.fits": ("jmx1", [25, 27]),
    "JMX2-GNRL-BTI-IDX.fits": ("jmx2", [32, 47]),
    "JMX2-IMOD-GRP-IDX.fits": ("jmx2", [25, 27]),
    "OMC.-FLAT-CAL-IDX.fits": ("omc", [5]),
    "SPI.-GNRL-BTI-IDX.fits": ("spi", [9]),
}


def column_name(index_file: str) -> str:
    return "_".join(part.strip(".") for part in index_file.split("-")[:3])


def _group(name: str, locations: list[str], extra: list[fits.Column] | None = None):
    hdu = fits.BinTableHDU.from_columns(
        [
            fits.Column(
                name="MEMBER_NAME", format="20A", array=np.array(["GROUPING"] * len(locations))
            ),
            fits.Column(name="MEMBER_LOCATION", format="80A", array=np.array(locations)),
            *(extra or []),
        ],
        name="GROUPING",
    )
    hdu.header["GRPNAME"] = name
    hdu.header["DATE"] = "2025-05-28T08:31:52"
    return hdu


def write_master(path: Path) -> Path:
    """Write a master with the three extensions of the real file and two aliases."""
    path.parent.mkdir(parents=True, exist_ok=True)
    first = [versions[0] for _, versions in INDEXES.values()]
    last = [versions[-1] for _, versions in INDEXES.values()]
    aliases = fits.BinTableHDU.from_columns(
        [
            fits.Column(name="MNEMONIC", format="20A", array=np.array(["OSA", "IC_11.1_final"])),
            *(
                fits.Column(name=column_name(idx), format="J", array=np.array([new, old]))
                for idx, new, old in zip(INDEXES, last, first, strict=True)
            ),
        ],
        name="GNRL-CHAR-LST",
    )
    hdus = [
        fits.PrimaryHDU(),
        _group("GNRL-CHAR-GRP", ["", ""]),
        _group("GNRL-IDX.-GRP", list(INDEXES)),
        aliases,
    ]
    fits.HDUList(hdus).writeto(path, checksum=True)
    return path


def write_ic_tree(root: Path) -> Path:
    """Write idx/ic, ic/ and cat/ below `root` and return the master file."""
    for index_file, (folder, versions) in INDEXES.items():
        locations = []
        for version in versions:
            name = f"{column_name(index_file).lower()}_{version:04d}.fits"
            target = root / "ic" / folder / "mod" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"calibration {name}")
            locations.append(f"../../ic/{folder}/mod/{name}")
        path = root / "idx" / "ic" / index_file
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [fits.Column(name="VERSION", format="J", array=np.array(versions))]
        fits.HDUList([fits.PrimaryHDU(), _group("INDEX", locations, rows)]).writeto(path)
    for name in ("hec/gnrl_refr_cat_0043.fits", "omc/omc_refr_cat_0005.fits"):
        (root / "cat" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "cat" / name).write_text(f"catalogue {name}")
    return write_master(root / "idx" / "ic" / "ic_master_file.fits")
