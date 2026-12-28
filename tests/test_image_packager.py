"""Tests for dedicated instrument Docker image packager."""

import os
import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from integral.cli.main import app
from integral.core import calibration, image_packager
from integral.core.calibration import prune_ic_master
from integral.core.ic_master import alias_versions, index_members
from integral.core.image_packager import (
    INSTRUMENT_SPECS,
    compute_stage_content_digest,
    construct_image_tags,
    detect_ic_release_tag,
    generate_instrument_dockerfile,
    stage_instrument_calibration_tree,
)
from tests.ic_tree import write_ic_tree


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = tmp_path / "archive"
    write_ic_tree(root)
    monkeypatch.setattr(calibration, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setenv("CURRENT_IC", str(root))
    monkeypatch.setenv("REP_BASE_PROD", str(root))
    return root


def stage(archive, target, instrument="ibis", profile="latest"):
    return stage_instrument_calibration_tree(instrument, target, profile, source_ic_dir=archive)


def test_instrument_specs_coverage():
    """Verify all 4 primary instruments are defined with expected paths."""
    for inst in ["ibis", "jemx", "omc", "spi"]:
        assert inst in INSTRUMENT_SPECS
        spec = INSTRUMENT_SPECS[inst]
        assert len(spec.ic_dirs) > 0
        assert len(spec.idx_patterns) > 0
        assert len(spec.cat_dirs) > 0


def test_detect_ic_release_tag(archive):
    """The tag is the date of the master file, never the current month."""
    assert detect_ic_release_tag(archive) == "ic202505"
    (archive / "idx" / "ic" / "ic_master_file.fits").unlink()
    with pytest.raises(FileNotFoundError):
        detect_ic_release_tag(archive)


def test_construct_image_tags():
    """Verify informative tag generation (cal_label, arch, instrument, digest)."""
    # 1. Detected IC release tag
    tags_latest = construct_image_tags(
        instrument="ibis",
        registry_prefix="cadarn/osa",
        cal_label="ic202505",
        target_arch="arm64",
        tag_version="11.2",
        date_tag=False,
        digest="89505374",
    )
    assert "cadarn/osa:11.2-ic202505-arm64-ibis" in tags_latest
    assert "cadarn/osa:11.2-ic-89505374-arm64-ibis" in tags_latest

    # 2. Legacy esa-2022 profile
    tags_legacy = construct_image_tags(
        instrument="jemx",
        registry_prefix="cadarn/osa",
        cal_label="esa-2022",
        target_arch="amd64",
        tag_version="11.2",
        date_tag=True,
    )
    assert "cadarn/osa:11.2-esa-2022-amd64-jemx" in tags_legacy
    assert any("202" in t for t in tags_legacy)  # Date tag present


def test_generate_instrument_dockerfile():
    """Verify Dockerfile syntax and environment variables."""
    content = generate_instrument_dockerfile(
        instrument="ibis",
        base_image="cadarn/osa:11-native-arm64",
        cal_label="ic202505",
        profile_name="latest",
    )
    assert "FROM cadarn/osa:11-native-arm64" in content
    assert "ENV CURRENT_IC=/opt/osa/caldb" in content
    assert "ENV ISDC_REF_CAT=/opt/osa/caldb/cat/hec/gnrl_refr_cat_0043.fits" in content
    assert "COPY ic/ /opt/osa/caldb/ic/" in content


@pytest.mark.parametrize("instrument", list(INSTRUMENT_SPECS))
def test_stage_holds_everything_the_instrument_needs(archive, tmp_path, instrument):
    counts = stage(archive, tmp_path / "stage", instrument)
    assert all(counts.values())
    kept = index_members(tmp_path / "stage" / "idx" / "ic" / "ic_master_file.fits")
    assert {"ibis": "ISGR", "jemx": "JMX2", "omc": "OMC.", "spi": "SPI."}[instrument] in {
        m[:4] for m in kept
    }


def test_stage_refuses_a_used_folder(archive, tmp_path):
    stage(archive, tmp_path / "stage")
    with pytest.raises(FileExistsError):
        stage(archive, tmp_path / "stage", "jemx")


def test_packaging_uses_a_new_folder_every_time(archive, monkeypatch):
    folders = []

    def fake_stage(target_stage_dir, **kwargs):
        folders.append(target_stage_dir)
        return stage_instrument_calibration_tree(target_stage_dir=target_stage_dir, **kwargs)

    monkeypatch.setattr(image_packager, "stage_instrument_calibration_tree", fake_stage)
    for _ in range(2):
        result = CliRunner().invoke(app, ["docker", "package", "-i", "omc", "--dry-run"])
        assert result.exit_code == 0, result.output
    assert folders[0] != folders[1]
    for folder in folders:
        shutil.rmtree(folder)


def test_stage_uses_the_original_of_a_pruned_master(archive, tmp_path):
    prune_ic_master(archive / "idx" / "ic" / "ic_master_file.fits", ["ibis"])
    stage(archive, tmp_path / "stage", "jemx")
    kept = index_members(tmp_path / "stage" / "idx" / "ic" / "ic_master_file.fits")
    assert "JMX2-IMOD-GRP-IDX.fits" in kept


def test_stage_copies_the_files_behind_links(archive, tmp_path):
    catalogue = archive / "cat" / "hec" / "gnrl_refr_cat_0043.fits"
    elsewhere = tmp_path / "elsewhere.fits"
    catalogue.rename(elsewhere)
    catalogue.symlink_to(elsewhere)
    stage(archive, tmp_path / "stage")
    staged = tmp_path / "stage" / "cat" / "hec" / catalogue.name
    assert not staged.is_symlink()
    assert staged.read_bytes() == elsewhere.read_bytes()


@pytest.mark.parametrize("damage", ["folder", "member", "catalogue", "master"])
def test_an_incomplete_archive_is_an_error(archive, tmp_path, monkeypatch, damage):
    if damage == "folder":
        shutil.rmtree(archive / "ic" / "irem")
    elif damage == "member":
        (archive / "ic" / "ibis" / "mod" / "isgr_rmf_rsp_0002.fits").unlink()
    elif damage == "catalogue":
        (archive / "cat" / "hec" / "gnrl_refr_cat_0043.fits").unlink()
    else:
        (archive / "idx" / "ic" / "ic_master_file.fits").write_text("not a FITS file")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("docker was run"))
    result = CliRunner().invoke(app, ["docker", "package", "-i", "ibis", "-c", "test"])
    assert result.exit_code == 1, result.output


def test_digest_covers_every_byte_and_nothing_else(archive, tmp_path):
    stage(archive, tmp_path / "a")
    digest = compute_stage_content_digest(tmp_path / "a")
    assert len(digest) == 64

    # Same content staged again, at another time and place: same digest.
    stage(archive, tmp_path / "b")
    target = tmp_path / "b" / "ic" / "ibis" / "mod" / "isgr_rmf_rsp_0002.fits"
    os.utime(target, (0, 0))
    assert compute_stage_content_digest(tmp_path / "b") == digest

    # One byte changed, same name and size: different digest.
    content = bytearray(target.read_bytes())
    content[0] ^= 1
    target.write_bytes(content)
    assert compute_stage_content_digest(tmp_path / "b") != digest


def test_esa_2022_image(archive, tmp_path):
    stage(archive, tmp_path / "stage", "ibis", "esa-2022")
    master = tmp_path / "stage" / "idx" / "ic" / "ic_master_file.fits"
    assert alias_versions(master, "OSA")["ISGR_EFFC_MOD"] == 1
    with pytest.raises(ValueError, match="SPI_GNRL_BTI"):
        stage(archive, tmp_path / "spi", "spi", "esa-2022")
