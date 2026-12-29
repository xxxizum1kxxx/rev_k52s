"""Firmware-free unit tests for tools/hw_test.py."""
import stat

import hw_test
import pytest


def test_stage_lifecycle_preserves_dcim_and_cleans_sidecars(tmp_path):
    dcim = tmp_path / "DCIM" / "100PENTX"
    dcim.mkdir(parents=True)
    photo = dcim / "IMGP0001.PEF"
    photo.write_bytes(b"RAW-DATA")
    (tmp_path / "._00077681.541").write_bytes(b"appledouble")

    # Step 0 stages devmenu + DEVELOP.MOD and strips sidecar.
    r0 = hw_test.stage_step(tmp_path, "0", emulate=False)
    assert r0["written"] == ["00077681.541", "DEVELOP.MOD"]
    assert "._00077681.541" in r0["removed"]
    assert (tmp_path / "00077681.541").exists()
    assert (tmp_path / "DEVELOP.MOD").exists()

    # Step 2 removes script & DEVELOP.MOD so camera boots normally.
    hw_test.stage_step(tmp_path, "2", emulate=False)
    assert not (tmp_path / "00077681.541").exists()
    assert not (tmp_path / "DEVELOP.MOD").exists()

    # Step 6a..6d stage each exclusive backup preset cleanly one at a time.
    for key in ("6a", "6b", "6c", "6d"):
        res = hw_test.stage_step(tmp_path, key, emulate=False)
        assert res["written"] == ["00077681.541", "DEVELOP.MOD"]
        assert not (tmp_path / "SYSPARAM.TXT").exists()

    # Step 7 removes script files and stages only SYSPARAM.TXT.
    hw_test.stage_step(tmp_path, "7", emulate=False)
    assert not (tmp_path / "00077681.541").exists()
    assert not (tmp_path / "DEVELOP.MOD").exists()
    assert (tmp_path / "SYSPARAM.TXT").exists()

    # Step 7b / 11a / 11b stage cleanly and isolate mutually exclusive entry files.
    hw_test.stage_step(tmp_path, "7b", emulate=False)
    assert (tmp_path / "SYSPARAM.TXT").exists()
    assert not (tmp_path / "AUTORUN.541").exists()

    hw_test.stage_step(tmp_path, "11a", emulate=False)
    assert (tmp_path / "00077681.541").exists()
    assert (tmp_path / "DEVELOP.MOD").exists()
    assert not (tmp_path / "SYSPARAM.TXT").exists()

    hw_test.stage_step(tmp_path, "11b", emulate=False)
    assert (tmp_path / "AUTORUN.541").exists()
    assert not (tmp_path / "00077681.541").exists()
    assert not (tmp_path / "DEVELOP.MOD").exists()

    # CHKDAT.541 is preserved unless clean_chkdat=True.
    chk = tmp_path / "CHKDAT.541"
    chk.write_bytes(b"K-5 IIs AUTORUN OK\r\n")
    insp = hw_test.inspect_sd(tmp_path)
    assert insp["chkdat_text"] == "K-5 IIs AUTORUN OK\r\n"

    # Clean removes everything managed without touching DCIM or dumps.
    fake_dump = tmp_path / "KB541CPU.BIN"
    fake_dump.write_bytes(b"\x00" * 16)
    hw_test.stage_step(tmp_path, "clean", emulate=False)
    for name in hw_test.MANAGED_FILES:
        assert not (tmp_path / name).exists()
    assert chk.exists()
    assert photo.read_bytes() == b"RAW-DATA"
    assert fake_dump.exists()

    hw_test.stage_step(tmp_path, "clean", emulate=False, clean_chkdat=True)
    assert not chk.exists()
    assert fake_dump.exists()


def test_inspect_archives_readonly_and_refuses_overwrite(tmp_path):
    sd = tmp_path / "sd"
    sd.mkdir()
    bdir = tmp_path / "backups"
    (sd / "KB541CPU.BIN").write_bytes(b"CPU" * 4)
    (sd / "KB541.ADJ").write_bytes(b"ADJ" * 2)
    (sd / "UNRELATED.TXT").write_bytes(b"ignore me")

    res = hw_test.inspect_sd(sd, bdir)
    assert res["dumps"] == [("KB541.ADJ", 6), ("KB541CPU.BIN", 12)]
    assert (bdir / "KB541CPU.BIN").exists()
    assert (bdir / "KB541.ADJ").exists()
    assert not (bdir / "UNRELATED.TXT").exists()
    mode = stat.S_IMODE((bdir / "KB541CPU.BIN").stat().st_mode)
    assert mode == 0o444

    # Re-running with identical data is idempotent.
    res2 = hw_test.inspect_sd(sd, bdir)
    assert all(status == "already archived" for _, _, status in res2["archived"])

    # Different contents refuse to overwrite existing read-only archive.
    (sd / "KB541.ADJ").write_bytes(b"NEWADJ")
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        hw_test.inspect_sd(sd, bdir)


def test_failed_emulation_leaves_card_untouched(tmp_path, monkeypatch):
    root = tmp_path / "sd"
    root.mkdir()
    script = root / "00077681.541"
    script.write_bytes(b"prior")
    chkdat = root / "CHKDAT.541"
    chkdat.write_bytes(b"prior log")
    monkeypatch.setattr(hw_test.mdc, "DEC_FW", script)
    monkeypatch.setattr(hw_test.mdc, "FREMU_DIR", tmp_path)
    monkeypatch.setattr(hw_test.mdc, "run_emulation", lambda *args: ("fremu", []))
    monkeypatch.setattr(hw_test.mar, "emulate_autorun", lambda path: (1, "FAIL"))
    monkeypatch.setattr(hw_test.msp, "emulate_sysparam", lambda path: (1, "FAIL"))
    for step in ("1", "7", "11b"):
        with pytest.raises(SystemExit, match="FrEmulator"):
            hw_test.stage_step(root, step, clean_chkdat=True)
        assert {f.name: f.read_bytes() for f in root.iterdir()} == {
            script.name: b"prior", chkdat.name: b"prior log"
        }


def test_second_file_and_cleanup_errors_preserve_previous_step(tmp_path, monkeypatch):
    import os

    script = tmp_path / hw_test.SCRIPT_FILE
    marker = tmp_path / hw_test.DEVMOD_FILE
    previous = tmp_path / hw_test.SYSPARAM_FILE
    script.write_bytes(b"prior script")
    previous.write_bytes(b"prior settings")
    marker.symlink_to(tmp_path / "missing")
    with pytest.raises(SystemExit, match="link"):
        hw_test.stage_step(tmp_path, "1", emulate=False)
    with pytest.raises(SystemExit, match="link"):
        hw_test.mdc.main(["write", str(tmp_path), "--preset", "enable"])
    assert script.read_bytes() == b"prior script"
    marker.unlink()
    marker.write_bytes(b"prior marker")
    sidecar = tmp_path / "._AUTORUN.541"
    sidecar.mkdir()
    with pytest.raises(SystemExit, match="non-file"):
        hw_test.stage_step(tmp_path, "1", emulate=False)
    sidecar.rmdir()
    calls = 0

    def fail_second_sync(fd):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", fail_second_sync)
    with pytest.raises(OSError, match="disk full"):
        hw_test.stage_step(tmp_path, "1", emulate=False)
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == {
        script.name: b"prior script", marker.name: b"prior marker", previous.name: b"prior settings"
    }


def test_lens_backup_ignores_sidecars_and_never_follows_links(tmp_path):
    root = tmp_path / "sd"
    root.mkdir()
    lens = root / "Lens001.lns"
    lens.write_bytes(b"lens")
    (root / "._Lens001.lns").write_bytes(b"metadata")
    (root / "KB541.ADJ").symlink_to(lens)
    backup = tmp_path / "backup"
    backup.mkdir()
    destination = backup / lens.name
    destination.symlink_to(tmp_path / "outside")
    with pytest.raises(SystemExit, match="independent"):
        hw_test.inspect_sd(root, backup)
    assert not (tmp_path / "outside").exists()
    destination.unlink()
    result = hw_test.inspect_sd(root, backup)
    assert result["dumps"] == [(lens.name, 4)]
    assert destination.read_bytes() == b"lens"
    with pytest.raises(SystemExit, match="independent"):
        hw_test.inspect_sd(root, root)


def test_incomplete_copy_never_appears_archived(tmp_path, monkeypatch):
    root = tmp_path / "sd"
    root.mkdir()
    backup = tmp_path / "backup"
    (root / "KB541CPU.BIN").write_bytes(b"cpu")
    monkeypatch.setattr(hw_test.shutil, "copyfileobj", lambda src, dst, length: dst.write(b"bad"))
    with pytest.raises(SystemExit, match="read-back"):
        hw_test.inspect_sd(root, backup)
    assert list(backup.iterdir()) == []


def test_all_staged_presets_are_byte_identical_to_repository(tmp_path):
    for key, step in hw_test.STEPS.items():
        if step.label in ("normal-boot", "clean", "sysparam-laptime-burst"):
            continue
        hw_test.stage_step(tmp_path, key, emulate=False)
        preset = hw_test.mdc.ROOT / "sdcard" / step.label
        assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {
            p.name: p.read_bytes() for p in preset.iterdir() if p.name in hw_test.MANAGED_FILES
        }
