"""
Tests for calibration profile management and cross-run comparison.
"""

import pytest

from integral.core import calibration
from integral.core.ic_master import alias_versions, unresolved_versions
from integral_cli.cal_profiles import (
    CalibrationProfile,
    CalibrationRule,
    get_profile,
    list_profiles,
    save_user_profile,
)
from tests.ic_tree import write_ic_tree


def test_builtin_profiles():
    profiles = list_profiles()
    assert "latest" in profiles
    assert "esa-2022" in profiles

    esa = get_profile("esa-2022")
    assert esa.name == "esa-2022"
    assert esa.alias_source == "IC_11.1_final"
    assert "spi" in esa.unsupported


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(calibration, "PROFILES_DIR", tmp_path / "profiles")
    write_ic_tree(tmp_path / "archive")
    return tmp_path / "archive"


def test_esa_2022_is_consistent(archive):
    """The OSA alias asks for the versions of ESA's run, and the index files have them all."""
    before = (archive / "idx" / "ic" / "ic_master_file.fits").read_bytes()
    idx = calibration.provision_profile_tree(get_profile("esa-2022"), archive) / "idx" / "ic"

    versions = alias_versions(idx / "ic_master_file.fits", "OSA")
    assert versions["ISGR_EFFC_MOD"] == 1
    assert versions["ISGR_RMF_RSP"] == 1
    assert versions["JMX2_IMOD_GRP"] == 25
    assert unresolved_versions(idx, versions) == []
    assert (archive / "idx" / "ic" / "ic_master_file.fits").read_bytes() == before


def test_a_profile_that_removes_what_the_alias_needs_fails(archive):
    profile = CalibrationProfile(
        name="broken",
        description="removes the version the OSA alias asks for",
        rules=[CalibrationRule(index="ISGR-RMF.-RSP-IDX.fits", max_version=1)],
    )
    with pytest.raises(ValueError, match="ISGR_RMF_RSP version 2 is not in"):
        calibration.provision_profile_tree(profile, archive)
    assert not (calibration.get_profiles_dir() / "envs" / "broken").exists()

    consistent = profile.model_copy(update={"alias_source": "IC_11.1_final"})
    calibration.provision_profile_tree(consistent, archive)


def test_a_profile_fails_if_the_alias_changed_or_an_index_is_unknown(archive):
    esa = get_profile("esa-2022")
    changed = esa.model_copy(update={"expected_versions": {"ISGR_EFFC_MOD": 3}})
    with pytest.raises(ValueError, match="ISGR_EFFC_MOD is version 1, expected 3"):
        calibration.provision_profile_tree(changed, archive)
    unknown = CalibrationProfile(
        name="x", description="", rules=[CalibrationRule(index="NO-SUCH-IDX.fits", max_version=1)]
    )
    with pytest.raises(FileNotFoundError, match="NO-SUCH"):
        calibration.provision_profile_tree(unknown, archive)


def test_provisioning_leaves_nothing_of_an_older_build(archive):
    esa = get_profile("esa-2022")
    stale = calibration.provision_profile_tree(esa, archive) / "idx" / "ic" / "OLD-OLD-OLD-IDX.fits"
    stale.write_text("stale")
    calibration.provision_profile_tree(esa, archive)
    assert not stale.exists()


def test_save_and_retrieve_user_profile(tmp_path, monkeypatch):
    import integral_cli.cal_profiles as cp_mod

    monkeypatch.setattr(cp_mod, "PROFILES_DIR", tmp_path / "profiles")

    custom = CalibrationProfile(
        name="custom-test",
        description="Test custom calibration profile",
        rules=[
            CalibrationRule(
                index="ISGR-RMF.-RSP-IDX.fits",
                max_version=1,
                description="Pins to v1",
            )
        ],
    )
    save_path = save_user_profile(custom)
    assert save_path.exists()

    retrieved = get_profile("custom-test")
    assert retrieved.name == "custom-test"
    assert len(retrieved.rules) == 1
    assert retrieved.rules[0].max_version == 1
