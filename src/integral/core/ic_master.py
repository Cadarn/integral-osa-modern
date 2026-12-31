"""
Safe reading and editing of ic_master_file.fits, the root of the Instrument Characteristics tree.

The real file has three extensions, and two of them are grouping tables with the same columns:

1. GNRL-CHAR-GRP: links to the next two. Its MEMBER_LOCATION values are empty.
2. GNRL-IDX.-GRP: one row per index file, e.g. ISGR-RMF.-RSP-IDX.fits.
3. GNRL-CHAR-LST: one row per alias (OSA, IC_11.2, ...) with the version of each structure.

Edits are never made in place. The original is kept beside the file as ic_master_file.fits.bak, and
the edited version is written to a temporary file, checked, and then moved into place.
"""

import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits

LINK_GROUP = "GNRL-CHAR-GRP"
INDEX_GROUP = "GNRL-IDX.-GRP"
ALIAS_TABLE = "GNRL-CHAR-LST"

# Header key in an edited master: start of the SHA-256 of the original it was made from.
SOURCE_KEY = "PRUNESRC"

# Alias table columns that describe the row and do not hold a version.
_ALIAS_TEXT_COLUMNS = {"MNEMONIC", "COMMENT", "DATE_START", "DATE_STOP"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def find_table(hdul: Any, name: str) -> Any:
    """Return the extension whose GRPNAME (grouping tables) or EXTNAME is `name`."""
    for hdu in hdul[1:]:
        if hdu.header.get("GRPNAME", hdu.name) == name and hdu.data is not None:
            return hdu
    raise ValueError(f"No {name} table found; this is not a valid ic_master_file.fits.")


def _check_intact(hdul: Any, path: Path) -> None:
    if len(find_table(hdul, LINK_GROUP).data) == 0:
        raise ValueError(
            f"{path} is damaged: its {LINK_GROUP} table is empty, so OSA cannot find the alias "
            "table. An earlier version of `integral cal prune-master` did this. "
            "Run `integral cal restore-master`, or download the file again."
        )
    find_table(hdul, ALIAS_TABLE)


def index_column_file(column: str) -> str:
    """Index file for an alias table column, e.g. ISGR_RMF_RSP -> ISGR-RMF.-RSP-IDX.fits."""
    instrument, structure, kind = column.split("_")
    return f"{instrument:.<4}-{structure:.<4}-{kind}-IDX.fits"


def alias_versions(master: Path, alias: str) -> dict[str, int]:
    """Version of every structure that an alias asks for. Undefined entries are left out."""
    with fits.open(master) as hdul:
        table = find_table(hdul, ALIAS_TABLE).data
        rows = np.flatnonzero(np.char.strip(table["MNEMONIC"]) == alias)
        if len(rows) != 1:
            raise ValueError(f"Alias '{alias}' not found in {master}.")
        return {
            column: int(table[column][rows[0]])
            for column in table.names
            if column not in _ALIAS_TEXT_COLUMNS and table[column][rows[0]] > 0
        }


def _verified_copy(source: Path, target: Path) -> None:
    """Copy through a temporary file and check the bytes before the copy becomes visible."""
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    os.close(fd)
    tmp = Path(name)
    try:
        shutil.copy2(source, tmp)
        if sha256_file(tmp) != sha256_file(source):
            raise OSError(f"Copy of {source} to {target} does not match the original.")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def backup_path(master: Path) -> Path:
    return master.with_name(master.name + ".bak")


def _source_of(master: Path) -> str | None:
    """Start of the hash of the original that a master was made from, or None for an original."""
    with fits.open(master) as hdul:
        return find_table(hdul, INDEX_GROUP).header.get(SOURCE_KEY)


def original_of(master: Path) -> Path:
    """Path of the unedited master: the matching backup if there is one, else the file itself."""
    source = _source_of(master)
    if source is None:
        return master
    backup = backup_path(master)
    if backup.exists() and sha256_file(backup).startswith(source):
        return backup
    raise FileNotFoundError(
        f"{master} was edited before and its original {backup.name} is missing or different. "
        "Download the file again."
    )


def _ensure_backup(master: Path) -> Path:
    """Make sure a verified copy of the original exists, without overwriting another backup."""
    original = original_of(master)
    backup = backup_path(master)
    if original == backup:
        return backup
    if backup.exists():
        old_hash = sha256_file(backup)
        if old_hash == sha256_file(master):
            return backup
        # The backup belongs to a different master, e.g. from before a new download. Keep both.
        os.replace(backup, backup.with_name(f"{backup.name}.{old_hash[:8]}"))
    _verified_copy(master, backup)
    return backup


def index_members(master: Path) -> list[str]:
    """Index files listed in a master, in order."""
    with fits.open(master) as hdul:
        return [str(loc).strip() for loc in find_table(hdul, INDEX_GROUP).data["MEMBER_LOCATION"]]


def _write_with_new_rows(
    source: Path, target: Path, name: str, edit: Callable[[Any], Any], source_hash: str
) -> None:
    """Write `source` to `target` with the rows of one table changed.

    Works on the raw bytes. Writing through astropy would also change the padding of the text
    columns, and everything outside the edited rows should stay identical.
    """
    with fits.open(source) as hdul:
        hdu = find_table(hdul, name)
        info, header = hdu.fileinfo(), hdu.header.copy()
        dtype = hdu.columns.dtype.newbyteorder(">")
        n_rows = header["NAXIS2"]
    if header["PCOUNT"] or dtype.itemsize != header["NAXIS1"]:
        raise ValueError(f"The {name} table of {source} has an unexpected layout.")

    content = source.read_bytes()
    start = info["datLoc"]
    rows = edit(np.frombuffer(content, dtype=dtype, count=n_rows, offset=start).copy())
    data = rows.tobytes()
    data += b"\0" * (-len(data) % 2880)
    header["NAXIS2"] = len(rows)
    header[SOURCE_KEY] = (source_hash[:16], "SHA-256 start of unedited file")
    for key in ("CHECKSUM", "DATASUM"):  # optional keywords that no longer apply
        header.remove(key, ignore_missing=True)
    target.write_bytes(
        content[: info["hdrLoc"]]
        + header.tostring().encode("ascii")
        + data
        + content[start + info["datSpan"] :]
    )


def _index_rows(index_file: Path) -> Any:
    with fits.open(index_file) as hdul:
        table: Any = hdul[1]
        return table.data.copy()


def missing_members(index_file: Path) -> list[str]:
    """Calibration files that an index file lists but that do not exist."""
    locations = [str(loc).strip() for loc in _index_rows(index_file)["MEMBER_LOCATION"]]
    return [loc for loc in locations if not (index_file.parent / loc).exists()]


def unresolved_versions(idx_dir: Path, versions: dict[str, int]) -> list[str]:
    """Versions that an alias asks for but the index files in `idx_dir` cannot provide.

    Structures without an index file are skipped: that instrument is not installed.
    """
    problems = []
    for column, version in versions.items():
        index_file = idx_dir / index_column_file(column)
        if not index_file.exists():
            continue
        rows = _index_rows(index_file)
        rows = rows[rows["VERSION"] == version]
        if len(rows) == 0:
            problems.append(f"{column} version {version} is not in {index_file.name}")
        elif not any((idx_dir / str(loc).strip()).exists() for loc in rows["MEMBER_LOCATION"]):
            problems.append(f"the files of {column} version {version} are missing")
    return problems


def write_filtered_master(source: Path, target: Path, keep: Callable[[str], bool]) -> list[str]:
    """Write a copy of `source` to `target` with only the index files that `keep` accepts.

    `target` is replaced only after the new file has been read back and checked.
    Returns the index files that were left out.
    """
    with fits.open(source) as hdul:
        _check_intact(hdul, source)
    members = index_members(source)
    kept = [m for m in members if keep(m)]
    if not kept:
        raise ValueError(f"No index file of {source} would be left; nothing was changed.")
    mask = np.array([m in kept for m in members])

    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".fits")
    os.close(fd)
    tmp = Path(name)
    try:
        _write_with_new_rows(source, tmp, INDEX_GROUP, lambda r: r[mask], sha256_file(source))
        with fits.open(source) as before, fits.open(tmp) as after:
            for name in (LINK_GROUP, ALIAS_TABLE):
                old, new = find_table(before, name).data, find_table(after, name).data
                if not all(np.array_equal(old[c], new[c]) for c in old.names):
                    raise OSError(f"The {name} table changed while writing {target}.")
        if index_members(tmp) != kept:
            raise OSError(f"The index list of {target} was not written correctly.")
        shutil.copymode(source, tmp)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return [m for m in members if m not in kept]


def filter_master(master: Path, keep: Callable[[str], bool]) -> tuple[list[str], Path]:
    """Limit a master to some index files, starting from its original every time.

    Returns the index files that are left out, and the path of the untouched original.
    """
    master = master.resolve()
    with fits.open(original_of(master)) as hdul:
        _check_intact(hdul, master)
    if not any(keep(m) for m in index_members(original_of(master))):
        raise ValueError(f"No index file of {master} would be left; nothing was changed.")
    backup = _ensure_backup(master)
    return write_filtered_master(backup, master, keep), backup


def restore_master(master: Path) -> Path:
    """Put the original back. Returns the backup path; the backup is kept."""
    master = master.resolve()
    backup = backup_path(master)
    if not backup.exists():
        raise FileNotFoundError(f"No backup file found at {backup}")
    _verified_copy(backup, master)
    return backup


def set_alias_versions(master: Path, alias: str, versions: dict[str, int]) -> None:
    """Make an alias ask for the given versions. Only for private copies of a master."""

    def edit(rows: Any) -> Any:
        names = [name.rstrip(b" \0").decode("ascii") for name in rows["MNEMONIC"]]
        for column in rows.dtype.names:
            if column not in _ALIAS_TEXT_COLUMNS:
                rows[column][names.index(alias)] = versions.get(column, -999)
        return rows

    _write_with_new_rows(master, master, ALIAS_TABLE, edit, sha256_file(master))
    if alias_versions(master, alias) != versions:
        raise OSError(f"Alias {alias} was not written correctly to {master}.")
