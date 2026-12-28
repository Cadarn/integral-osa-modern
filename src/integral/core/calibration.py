"""
integral_cli.cal_profiles
Calibration profile management:
- Declarative calibration configuration (JSON/dict)
- Built-in profiles: 'latest' (current calibration) and 'esa-2022' (ESA test data baseline)
- Profile provisioning and index constraint filtering
- Interactive profile wizard
"""

import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from astropy.io import fits
from pydantic import BaseModel, Field
from rich.console import Console

from integral.core.config import config
from integral.core.ic_master import (
    alias_versions,
    filter_master,
    index_members,
    original_of,
    restore_master,
    set_alias_versions,
    unresolved_versions,
)

console = Console()

PROFILES_DIR = Path.home() / ".integral" / "cal_profiles"


class CalibrationRule(BaseModel):
    """Rule defining a calibration constraint on an index table."""

    index: str = Field(description="Index filename (e.g. 'ISGR-RMF.-RSP-IDX.fits')")
    max_version: int | None = Field(
        default=None, description="Maximum VERSION integer to retain in the index"
    )
    exact_version: int | None = Field(
        default=None, description="Exact VERSION integer to retain in the index"
    )
    override_target: str | None = Field(
        default=None, description="Specific file pattern or substring required"
    )
    description: str | None = Field(default=None, description="Human explanation of this rule")


class CalibrationProfile(BaseModel):
    """Declarative calibration epoch profile."""

    name: str = Field(description="Profile identifier, e.g. 'esa-2022'")
    description: str = Field(description="Summary of the calibration purpose and epoch")
    alias_source: str | None = Field(
        default=None,
        description="Alias in ic_master_file.fits whose versions the OSA alias should use",
    )
    expected_versions: dict[str, int] = Field(
        default_factory=dict,
        description="Versions the OSA alias must have, by alias table column; a mismatch is an error",
    )
    unsupported: dict[str, str] = Field(
        default_factory=dict,
        description="Instruments this profile must not be used for, with the reason",
    )
    rules: list[CalibrationRule] = Field(default_factory=list)


# Built-in baseline profiles
BUILTIN_PROFILES: dict[str, CalibrationProfile] = {
    "latest": CalibrationProfile(
        name="latest",
        description="Modern Gold Standard: unconstrained dynamic IC archive from NASA/HEASARC",
        rules=[],
    ),
    # The logs of ESA's reference run (OSA test data, March 2022) name the calibration files used.
    # IC_11.1_final is the only alias of the current master that gives those versions for IBIS, and
    # it also gives those for JEM-X 2. Newer files exist beside the old ones, so an alias is all it
    # takes; removing index rows would leave the OSA alias pointing at versions that are gone.
    "esa-2022": CalibrationProfile(
        name="esa-2022",
        description="ESA/ISDC 2022 test data baseline for IBIS, JEM-X and OMC: the OSA alias uses "
        "the versions of IC_11.1_final (IBIS RMF 0035, effective area v1, BKG v7, JMX2 IMOD 0382)",
        alias_source="IC_11.1_final",
        expected_versions={
            "IBIS_VETO_MOD": 25,
            "ISGR_BACK_BKG": 7,
            "ISGR_EFFC_MOD": 1,
            "ISGR_GNRL_BTI": 22,
            "ISGR_RISE_MOD": 4,
            "ISGR_RMF_RSP": 1,
            "JMX2_GNRL_BTI": 32,
            "JMX2_IMOD_GRP": 25,
        },
        unsupported={
            "spi": "ESA's SPI reference run used SPI_GNRL_BTI version 8, but IC_11.1_final gives 9"
        },
    ),
}


def get_profiles_dir() -> Path:
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    return PROFILES_DIR


def list_profiles() -> dict[str, CalibrationProfile]:
    """List all built-in and user-defined profiles."""
    profiles = dict(BUILTIN_PROFILES)
    pdir = get_profiles_dir()
    for json_path in pdir.glob("*.json"):
        try:
            with open(json_path) as f:
                data = json.load(f)
            prof = CalibrationProfile(**data)
            profiles[prof.name] = prof
        except Exception as e:
            console.print(f"[dim yellow]Warning: could not read {json_path}: {e}[/dim yellow]")
    return profiles


def get_profile(name: str) -> CalibrationProfile:
    """Retrieve profile by name."""
    profiles = list_profiles()
    if name not in profiles:
        raise ValueError(
            f"Unknown calibration profile '{name}'. Available: {', '.join(sorted(profiles.keys()))}"
        )
    return profiles[name]


def save_user_profile(profile: CalibrationProfile) -> Path:
    """Save user profile to disk."""
    pdir = get_profiles_dir()
    target = pdir / f"{profile.name}.json"
    with open(target, "w") as f:
        json.dump(profile.model_dump(), f, indent=2)
    return target


def provision_profile_tree(profile: CalibrationProfile, base_archive: Path | None = None) -> Path:
    """Provision a customized IC tree applying the profile rules.

    Returns the directory path that should be mounted/used as CURRENT_IC.
    """
    archive = base_archive or config.current_ic
    if not profile.rules and not profile.alias_source and not profile.expected_versions:
        # Standard unconstrained archive
        return archive

    archive = archive.resolve()
    source_idx = archive / "idx" / "ic"
    if not source_idx.is_dir():
        raise FileNotFoundError(f"Source index directory {source_idx} not found.")

    # Build in a new folder and swap it in when complete, so nothing of an older build remains.
    target = get_profiles_dir() / "envs" / profile.name
    target.parent.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".{profile.name}."))
    try:
        # Link ic and cat instead of copying many gigabytes
        for name in ("ic", "cat"):
            if (archive / name).exists():
                (build / name).symlink_to(archive / name)

        idx = build / "idx" / "ic"
        idx.mkdir(parents=True)
        for f in source_idx.glob("*-IDX.fits"):
            shutil.copy2(f, idx / f.name)
        master = idx / "ic_master_file.fits"
        shutil.copy2(original_of(source_idx / "ic_master_file.fits"), master)

        for rule in profile.rules:
            _apply_rule(rule, idx / rule.index)
        if profile.alias_source:
            set_alias_versions(master, "OSA", alias_versions(master, profile.alias_source))
        _check_profile(profile, idx, alias_versions(master, "OSA"))

        build.chmod(0o755)
        if target.exists():
            shutil.rmtree(target)
        build.rename(target)
    finally:
        shutil.rmtree(build, ignore_errors=True)
    return target


def _apply_rule(rule: CalibrationRule, index_file: Path) -> None:
    """Remove the rows of an index file that a rule does not allow."""
    if not index_file.exists():
        raise FileNotFoundError(f"Rule for {rule.index}: there is no such index file.")
    with fits.open(index_file, mode="update") as hdul:
        table: Any = hdul[1]
        data = table.data
        keep = np.ones(len(data), dtype=bool)
        if rule.max_version is not None:
            keep &= data["VERSION"] <= rule.max_version
        if rule.exact_version is not None:
            keep &= data["VERSION"] == rule.exact_version
        if rule.override_target:
            keep &= np.array([rule.override_target in str(loc) for loc in data["MEMBER_LOCATION"]])
        if not keep.any():
            raise ValueError(f"Rule for {rule.index}: no version is left.")
        if not keep.all():
            table.data = data[keep]


def _check_profile(profile: CalibrationProfile, idx_dir: Path, versions: dict[str, int]) -> None:
    """Fail unless the OSA alias has the expected versions and every one of them is available."""
    problems = [
        f"{column} is version {versions.get(column)}, expected {expected}"
        for column, expected in profile.expected_versions.items()
        if versions.get(column) != expected
    ]
    # Calibration files that are not downloaded are a different problem, reported when packaging.
    problems += [p for p in unresolved_versions(idx_dir, versions) if " is not in " in p]
    if problems:
        raise ValueError(
            f"Calibration profile '{profile.name}' is not consistent with this archive, so OSA would "
            f"use the wrong calibration or stop: {'; '.join(problems)}. Set alias_source to an alias "
            "that asks for the versions you want (see `integral cal show esa-2022`)."
        )


# Start of the index file names each instrument needs. GNRL and INTL live in ic/sc, IREM in ic/irem.
_IBIS = ["IBIS", "ISGR", "PICS", "COMP", "GNRL", "INTL", "IREM"]
INSTRUMENT_SUBSYSTEMS: dict[str, list[str]] = {
    "IBIS": _IBIS,
    "ISGRI": _IBIS,
    "JEMX": ["JMX1", "JMX2", "GNRL", "INTL", "IREM"],
    "JEMX1": ["JMX1", "GNRL", "INTL", "IREM"],
    "JEMX2": ["JMX2", "GNRL", "INTL", "IREM"],
    "JMX1": ["JMX1", "GNRL", "INTL", "IREM"],  # name of the ic/ folder
    "JMX2": ["JMX2", "GNRL", "INTL", "IREM"],
    "SPI": ["SPI", "GNRL", "INTL", "IREM"],
    "OMC": ["OMC", "GNRL", "INTL"],
}


def index_filter(instruments: list[str]) -> Callable[[str], bool]:
    """Return a test that accepts the index files needed by the given instruments."""
    unknown = [i for i in instruments if i.upper() not in INSTRUMENT_SUBSYSTEMS]
    if unknown or not instruments:
        raise ValueError(
            f"Unknown instrument(s): {', '.join(unknown) or 'none given'}. "
            f"Choose from {', '.join(INSTRUMENT_SUBSYSTEMS)}."
        )
    prefixes = tuple({p for i in instruments for p in INSTRUMENT_SUBSYSTEMS[i.upper()]})
    return lambda index_file: index_file.startswith(prefixes)


def resolve_ic_master_file(path: Path | None = None) -> Path:
    """Return the given master file, or the one in the configured archive."""
    if path is not None:
        if not path.is_file():
            raise FileNotFoundError(f"{path} does not exist.")
        return path
    for root in (config.current_ic, config.rep_base_prod):
        candidate = root / "idx" / "ic" / "ic_master_file.fits"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Could not find ic_master_file.fits. Give --master-file or set CURRENT_IC."
    )


def detect_ic_instruments(master_file: Path) -> list[str]:
    """Instruments whose ic/ folder, next to this master's idx/ folder, contains files."""
    ic_base = master_file.resolve().parents[2] / "ic"
    if not ic_base.is_dir():
        return []
    return sorted(
        d.name.upper()
        for d in ic_base.iterdir()
        if d.name.upper() in INSTRUMENT_SUBSYSTEMS and any(d.rglob("*.fits"))
    )


def prune_ic_master(
    master_file: Path | None = None, instruments: list[str] | None = None
) -> tuple[int, int, Path]:
    """Limit ic_master_file.fits to the index files of selected instruments.

    This avoids DAL error -2004 (DAL_FILE_NOT_ACCESSIBLE), which occurs when the master lists
    instruments that are not in the local IC tree. The untouched original is kept as
    ic_master_file.fits.bak, and every call starts from it, so instruments can be added back.

    Returns:
        tuple[int, int, Path]: (kept_rows, original_rows, master_file_path)
    """
    target = resolve_ic_master_file(master_file)
    if instruments is None:
        instruments = detect_ic_instruments(target)
        if not instruments:
            raise ValueError("No instrument files found in ic/. Name them with --instruments.")
    removed, _ = filter_master(target, index_filter(instruments))
    kept = len(index_members(target))
    return kept, kept + len(removed), target


def restore_ic_master(master_file: Path | None = None) -> tuple[Path, Path]:
    """Restore ic_master_file.fits from its .bak backup.

    Returns:
        tuple[Path, Path]: (master_file_path, backup_path)
    """
    target = resolve_ic_master_file(master_file)
    return target, restore_master(target)
