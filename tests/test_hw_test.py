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
