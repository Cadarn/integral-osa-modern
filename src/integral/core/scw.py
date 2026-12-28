from pathlib import Path


def scw_type(scw_id: str) -> str:
    """Return POINTING, SLEW or OTHER for a 12-digit Science Window ID.

    The last digit is the type flag: 0 pointing, 1 slew, 2 other. This is how OSA itself sets the
    SW_TYPE keyword (make_swg_lib/c_make_swg_lib.cpp: SCW_FLAG = 11, swTypeNames). The digits before
    it count subdivisions, so a long pointing continues as ...0020, ...0030 and so on.
    """
    return {"0": "POINTING", "1": "SLEW"}.get(scw_id[11:12], "OTHER")


def filter_pointing_scws(scw_ids: list[str], rev_id: str) -> list[str]:
    """Select every pointing ScW of a revolution, including later subdivisions of a pointing."""
    return sorted(s for s in scw_ids if s.startswith(rev_id) and scw_type(s) == "POINTING")


def validate_scws_have_data(
    scw_ids: list[str],
    archive_base: "Path",
    instrument: str = "IBIS",
) -> tuple[list[str], list[str]]:
    """Validate that Science Windows exist locally and contain required raw science telemetry.

    Filters out aborted, unobserved, or corrupt pointing ScWs that lack raw science event
    files (e.g., missing isgri_events.fits for IBIS), preventing mosaic segmentation faults
    in ii_skyimage (rotat_) on ARM64 and other modern architectures.

    Returns:
        tuple[list[str], list[str]]: (valid_scws, dropped_scws)
    """
    inst = instrument.upper()
    valid: list[str] = []
    dropped: list[str] = []

    # Map instrument to primary science payload indicator
    required_file_map = {
        "IBIS": "isgri_events.fits",
        "ISGRI": "isgri_events.fits",
        "JEMX": "jmx1_events.fits",  # checked flexibly below
        "JEMX1": "jmx1_events.fits",
        "JEMX2": "jmx2_events.fits",
        "OMC": "omc_shots.fits",
        "SPI": "spi_oper.fits",
    }

    scw_base = archive_base / "scw"

    for scw_id in scw_ids:
        rev = scw_id[:4]
        # Check standard .001 directory or unversioned directory
        scw_dir = scw_base / rev / f"{scw_id}.001"
        if not scw_dir.exists():
            scw_dir = scw_base / rev / scw_id

        if not scw_dir.exists():
            dropped.append(scw_id)
            continue

        if inst in ("IBIS", "ISGRI"):
            evt = scw_dir / "isgri_events.fits"
            evt_gz = scw_dir / "isgri_events.fits.gz"
            # Valid event tables are typically > 50 KB (empty/aborted tables are absent or headers only)
            if (evt.exists() and evt.stat().st_size > 50000) or evt_gz.exists():
                valid.append(scw_id)
            else:
                dropped.append(scw_id)
        elif inst.startswith("JEMX"):
            # Check either JMX1 or JMX2 events depending on instrument specified
            target = "jmx2_events.fits" if "2" in inst else "jmx1_events.fits"
            f_un = scw_dir / target
            f_gz = scw_dir / f"{target}.gz"
            if (f_un.exists() and f_un.stat().st_size > 10000) or f_gz.exists():
                valid.append(scw_id)
            else:
                dropped.append(scw_id)
        else:
            req = required_file_map.get(inst)
            if req:
                f_un = scw_dir / req
                f_gz = scw_dir / f"{req}.gz"
                if f_un.exists() or f_gz.exists():
                    valid.append(scw_id)
                else:
                    dropped.append(scw_id)
            else:
                # Default: accept if directory exists
                valid.append(scw_id)

    return valid, dropped
