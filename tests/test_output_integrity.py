"""Input identity, build guards and failure-safe file publication without stock firmware."""
import pathlib
import subprocess
import zipfile

import firmware_setup
import pytest
import verified_io

from mods import build_fw, common


def test_camera_dumps_are_ignored_on_case_sensitive_checkouts():
    names = [
        "card/kb541cpu.bin", "KB541DSP.BIN", "Kb541.ADJ", "kb541.adj", "Kb541Cam.Log",
        "Lens001.lns", "kb541.csv", "KB541.Usr", "chkdat.541", "._FWDC218B.BIN", "FWDC218B.bin",
        "K5_2S107.ZIP", "k5-v116-fwdc209b.bin", "subcpu_arm.bin", "bodycpu_fr.bin",
    ]
    result = subprocess.run(
        ["git", "-c", "core.ignorecase=false", "check-ignore", "--no-index", "--stdin"],
        cwd=common.ROOT, input="\n".join([*names, "sdcard/autorun-hello/AUTORUN.541"]) + "\n",
        text=True, capture_output=True, check=True,
    )
    assert result.stdout.splitlines() == names


def test_both_stock_files_are_pinned(tmp_path, monkeypatch):
    enc = tmp_path / "fwdc218b.bin"
    dec = tmp_path / "fwdc218b_dec.bin"
    enc.write_bytes(b"stock")
    dec.write_bytes(b"decoded")
    monkeypatch.setattr(common, "STOCK_ENC", enc)
    monkeypatch.setattr(common, "STOCK_DEC", dec)
    monkeypatch.setattr(common, "STOCK_ENC_SHA256", common.sha256_hex(b"stock"))
    monkeypatch.setattr(common, "STOCK_DEC_SHA256", common.sha256_hex(b"decoded"))
    assert common.read_verified_stock() == b"stock"
    for path in (enc, dec):
        original = path.read_bytes()
        path.write_bytes(original[::-1])
        with pytest.raises(SystemExit, match=path.name):
            common.verify_stock_files()
        path.write_bytes(original)


def test_bad_derivative_does_not_overwrite_prior_import(tmp_path, monkeypatch):
    source = tmp_path / "input.bin"
    source.write_bytes(b"input")
    firmware = tmp_path / "fw"
    firmware.mkdir()
    existing = firmware / "fwdc218b.bin"
    existing.write_bytes(b"prior")
    monkeypatch.setattr(firmware_setup, "FW", firmware)
    monkeypatch.setattr(firmware_setup, "identify_bin", lambda data: "k5iis")
    monkeypatch.setattr(firmware_setup, "derive", lambda key, data: {existing.name: b"bad"})
    with pytest.raises(SystemExit, match="reference hashes"):
        firmware_setup.cmd_import(source)
    assert existing.read_bytes() == b"prior"


def test_import_checks_zip_members_before_reading_them(tmp_path, monkeypatch):
    archive = tmp_path / "firmware.zip"
    member = firmware_setup.TARGETS["k5iis"]["member"]
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("other.bin", b"x")
    with pytest.raises(SystemExit, match=r"no fwdc218b\.bin"):
        firmware_setup.read_input(archive)
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("one/" + member.upper(), b"abc")
    with pytest.raises(SystemExit, match="unexpected firmware size"):
        firmware_setup.read_input(archive)
    monkeypatch.setattr(firmware_setup.pentax_fw, "LAYOUTS", {3: []})
    assert firmware_setup.read_input(archive) == b"abc"
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("two/" + member, b"abc")
    with pytest.raises(SystemExit, match="multiple copies"):
        firmware_setup.read_input(archive)


def test_read_only_output_blocks_entire_batch(tmp_path):
    old = tmp_path / "previous"
    old.write_bytes(b"original")
    old.chmod(0o444)
    with pytest.raises(SystemExit, match="read-only"):
        verified_io.write_verified_files({tmp_path / "other": b"other", old: b"bad"})
    assert old.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [old]


def test_generated_text_cannot_replace_its_inputs(tmp_path):
    import fr80_asm
    import gen_seeds
    import gen_stubs

    src = tmp_path / "script.s"
    src.write_text("NOP\n")
    alias = tmp_path / "bundle.json"
    alias.hardlink_to(src)
    with pytest.raises(SystemExit, match="input file"):
        fr80_asm.main(["assemble", str(src), "--out", str(alias)])
    with pytest.raises(SystemExit, match="input file"):
        gen_seeds.main(src, src)
    assert src.read_text() == "NOP\n"
    names = tmp_path / "names.tsv"
    names.write_text("101f5510\talpha\n")
    with pytest.raises(SystemExit, match="input file"):
        gen_stubs.main(["--names", str(names), "--out", str(names)])
    assert names.read_text() == "101f5510\talpha\n"


def test_output_aliases_and_git_failure(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="Git metadata"):
        common.check_safe_output_path(common.ROOT / ".git" / "config")
    with pytest.raises(SystemExit, match="git-tracked"):
        common.check_safe_output_path(common.ROOT / "readme.MD")
    alias = tmp_path / "alias"
    alias.symlink_to(common.ROOT / "fw", target_is_directory=True)
    with pytest.raises(SystemExit, match="protected fw/"):
        common.check_safe_output_path(alias / "test.bin")
    link = tmp_path / common.SD_FW_NAME
    link.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(SystemExit, match="symbolic link"):
        build_fw.write_to_sd_root(tmp_path, {})
    assert not link.exists()
    monkeypatch.setattr(common.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 128))
    with pytest.raises(SystemExit, match="Cannot verify"):
        common.check_safe_output_path(common.ROOT / "output.bin")


def test_write_failures_preserve_previous_sd_image(tmp_path, monkeypatch):
    image = tmp_path / common.SD_FW_NAME
    image.write_bytes(b"old")
    result = {"bytes": b"new", "sha256": "wrong"}
    with pytest.raises(SystemExit, match="SHA-256"):
        build_fw.write_to_sd_root(tmp_path, result)
    result["sha256"] = common.sha256_hex(result["bytes"])

    def disk_full(fd):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(verified_io.os, "fsync", disk_full)
        with pytest.raises(OSError, match="disk full"):
            build_fw.write_to_sd_root(tmp_path, result)
    with monkeypatch.context() as patch:
        patch.setattr(pathlib.Path, "read_bytes", lambda path: b"bad")
        with pytest.raises(SystemExit, match="Read-back"):
            build_fw.write_to_sd_root(tmp_path, result)
    assert image.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [image]


def test_patch_ranges_and_diff_page_boundaries():
    buf = bytearray(8193)
    for off in (-2, len(buf)):
        with pytest.raises(SystemExit, match="Invalid patch range"):
            common.apply_checked_patch(buf, off, b"\0", b"X", "bad")
    original = bytes(buf)
    changed = [0, 4095, 4096, 8192]
    for off in changed:
        buf[off] = 1
    assert common.diff_offsets(original, buf) == changed
    with pytest.raises(SystemExit, match="outside whitelist"):
        common.verify_whitelist_and_protected(
            label="test", stock_dec=b"\0" * 0x10001, patched_dec=b"\0" * 0x10000 + b"X", whitelist=()
        )
    with pytest.raises(SystemExit, match="protected"):
        common.verify_whitelist_and_protected(
            label="test", stock_dec=original, patched_dec=buf, whitelist=[(0, len(buf))]
        )
    with pytest.raises(SystemExit, match="CONFLICT"):
        common.verify_disjoint_artifacts([
            common.PatchArtifact("a", [(2, 6)]), common.PatchArtifact("b", [(5, 7)])
        ])


def test_shared_assembly_guard_rejects_empty_and_truncated_caves(tmp_path):
    asm = tmp_path / "test.s"
    asm.write_text(".org 0x10000002\n")
    with pytest.raises(SystemExit, match="outside cave"):
        common.assemble_fr80_cave(asm, b"\xff" * 4, 2, 4, label="test")
    asm.write_text(".org 0x10000002\nNOP\n")
    for stock in (b"", b"\xff" * 3):
        with pytest.raises(SystemExit, match="outside cave"):
            common.assemble_fr80_cave(asm, stock, 2, 4, label="test")
    with pytest.raises(SystemExit, match="not all 0xFF"):
        common.assemble_fr80_cave(asm, b"\xff" * 3 + b"\0", 2, 4, label="test")
    assert common.assemble_fr80_cave(asm, b"\xff" * 4, 2, 4, label="test")[2:4] == (2, 4)
