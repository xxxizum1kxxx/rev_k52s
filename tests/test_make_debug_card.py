"""Firmware-free unit tests for tools/make_debug_card.py and sdcard/ presets."""
import pathlib
import re
import struct

import emulate_parse
import make_debug_card as mdc
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_command_tables_complete_and_match_emulator_log():
    # Risk buckets are pairwise disjoint and cover all 56 commands.
    assert mdc.FLAG_CMDS.isdisjoint(mdc.READONLY_CMDS)
    assert mdc.FLAG_CMDS.isdisjoint(mdc.DANGEROUS_CMDS)
    assert mdc.READONLY_CMDS.isdisjoint(mdc.DANGEROUS_CMDS)
    assert len(mdc.KNOWN) == 56

    # Execution tiers in ScriptMode_execute (22 + 20 + 14 == 56).
    assert mdc.EXCLUSIVE_ACTIONS.isdisjoint(mdc.FLAG_ACTIONS)
    assert mdc.EXCLUSIVE_ACTIONS.isdisjoint(mdc.UI_ACTIONS)
    assert mdc.FLAG_ACTIONS.isdisjoint(mdc.UI_ACTIONS)
    assert len(mdc.EXCLUSIVE_ACTIONS) == 22
    assert len(mdc.FLAG_ACTIONS) == 20
    assert len(mdc.UI_ACTIONS) == 14
    assert (mdc.EXCLUSIVE_ACTIONS | mdc.FLAG_ACTIONS | mdc.UI_ACTIONS) == mdc.KNOWN

    # Cross-check command set and cmd[] slot indices against notes/emulate_parse_all.txt.
    positive_emu = [c for c in emulate_parse.ALL_COMMANDS if c in mdc.KNOWN]
    assert len(positive_emu) == 56
    assert set(mdc.CMD_SLOTS) == mdc.KNOWN

    log_lines = (ROOT / "notes" / "emulate_parse_all.txt").read_text(encoding="utf-8").splitlines()
    logged_slots = {}
    for line in log_lines:
        if "->" not in line:
            continue
        left, right = line.split("->", 1)
        tok = left.split("'", 2)[1]
        slot_str = right.strip()
        if slot_str != "-":
            slot_hex = int(slot_str.split("=", 1)[0], 16)
            logged_slots[tok] = slot_hex
    assert logged_slots == mdc.CMD_SLOTS


def test_pcode_and_fremulator_parse_logs_agree():
    def rows(filename):
        lines = (ROOT / "notes" / filename).read_text(encoding="utf-8").splitlines()
        return [re.sub(r"\s+->\s+", " -> ", line.partition(" steps=")[0].strip()) for line in lines]

    pcode = rows("emulate_parse_all.txt")
    assert len(pcode) == len(emulate_parse.ALL_COMMANDS)
    assert pcode == rows("fremulator_parse_all.txt")


@pytest.mark.skipif(not mdc.DEC_FW.is_file(), reason="decoded FR80 firmware not present")
def test_sd_path_strings_and_recorded_references_match_stock():
    fw = mdc.DEC_FW.read_bytes()
    entries = (ROOT / "notes/sd_paths_raw.txt").read_text(encoding="ascii").splitlines()
    assert entries
    for line in entries:
        addr, path, refs = line.split("\t")
        va = int(addr, 16)
        assert fw.startswith(path.encode("ascii") + b"\0", va - 0x10000000), addr
        for ref in filter(None, refs.split(",")):
            off = int(ref, 16) - 0x10000000
            assert struct.unpack_from(">I", fw, off + 2)[0] == va, ref


def test_firmware_tokens_comments_and_limits():
    raw = (
        b"; leading comment\r\n"
        b"[DEBUG_MODE EN] [SW_DEBUG_MENU EN] ; trailing comment [IGNORED]\r\n"
        b"! bang comment [ALSO_IGNORED]\r\n"
        b"[OPEN_DEBUG_MENU]\r\n"
        b"\x00[AFTER_NUL]\r\n"
    )
    assert mdc.firmware_tokens(raw) == ["DEBUG_MODE EN", "SW_DEBUG_MENU EN", "OPEN_DEBUG_MENU"]

    with pytest.raises(ValueError, match="0x400"):
        mdc.firmware_tokens(b"A" * 0x400 + b"\r\n")

    with pytest.raises(ValueError, match="token too long"):
        mdc.firmware_tokens(b"[" + b"X" * 0x80 + b"]\r\n")


def test_validate_script_bytes_and_check_cli_reject_bad_endings(tmp_path):
    # LF-only file starting with ';' would silently drop all commands on hardware!
    lf_file = tmp_path / "00077681.541"
    lf_file.write_bytes(b"; header\n[DEBUG_MODE EN]\n")
    errs = mdc.validate_script_bytes(lf_file.read_bytes())
    assert any("LF line ending without CR" in e for e in errs)
    with pytest.raises(SystemExit) as exc:
        mdc.main(["check", str(lf_file)])
    assert exc.value.code == 1

    # Bare CR eats the first byte of the following line on hardware.
    cr_file = tmp_path / "bare_cr.541"
    cr_file.write_bytes(b"[DEBUG_MODE EN]\r[SW_DEBUG_MENU EN]\r\n")
    errs_cr = mdc.validate_script_bytes(cr_file.read_bytes())
    assert any("CR without following LF" in e for e in errs_cr)
    with pytest.raises(SystemExit):
        mdc.main(["check", str(cr_file)])

    # Missing final CRLF.
    no_eof_crlf = tmp_path / "no_eof.541"
    no_eof_crlf.write_bytes(b"[DEBUG_MODE EN]")
    assert any("final line" in e for e in mdc.validate_script_bytes(no_eof_crlf.read_bytes()))

    # Unknown command must fail check.
    unknown_file = tmp_path / "unknown.541"
    unknown_file.write_bytes(b"[NOT_A_REAL_COMMAND]\r\n")
    with pytest.raises(SystemExit) as exc_unk:
        mdc.main(["check", str(unknown_file)])
    assert exc_unk.value.code == 1


def test_dangerous_guard_and_conflict_warnings(tmp_path, capsys):
    with pytest.raises(SystemExit, match="--allow-dangerous"):
        mdc.build(["USR_DAT_CLEAR"])
    raw = mdc.build(["USR_DAT_CLEAR"], allow_dangerous=True)
    assert mdc.firmware_tokens(raw) == ["USR_DAT_CLEAR"]

    # Valid combinations: multiple distinct flags + at most 1 UI action.
    assert mdc.check_conflicts(["DEBUG_MODE EN", "SW_DEBUG_MENU EN"]) == []
    assert mdc.check_conflicts(["DEBUG_MODE EN", "OPEN_DEBUG_MENU"]) == []

    # Exclusive action preempting a flag command.
    w_preempt = mdc.check_conflicts(["DEBUG_MODE EN", "CPU_ROM_STORE"])
    assert any("preempts flag/UI commands" in w for w in w_preempt)

    # Multiple exclusive actions.
    w_excl = mdc.check_conflicts(["CPU_ROM_STORE", "DSP_ROM_STORE"])
    assert any("multiple exclusive actions" in w for w in w_excl)

    # Multiple UI screens.
    w_ui = mdc.check_conflicts(["OPEN_DEBUG_MENU", "CAM_LOG_DISP"])
    assert any("multiple UI commands" in w for w in w_ui)

    # Contradictory commands targeting the same cmd[] slot.
    w_slot = mdc.check_conflicts(["DEBUG_MODE EN", "DEBUG_MODE DIS"])
    assert any("overwrites earlier" in w for w in w_slot)

    # End-to-end write + check roundtrip in tmp_path.
    mdc.main(["write", str(tmp_path), "--preset", "enable"])
    capsys.readouterr()
    mdc.main(["check", str(tmp_path / "00077681.541")])
    out = capsys.readouterr()
    assert "[DEBUG_MODE EN]" in out.out
    assert out.err == ""


def test_script_name_reads_firmware_header(tmp_path):
    missing = tmp_path / "missing.bin"
    assert mdc.script_name(missing) == "00077681.541"

    fake_hdr = bytearray(0x20)
    struct.pack_into(">II", fake_hdr, 0x10, 505, 77430)
    k5_fw = tmp_path / "fwdc209b.bin"
    k5_fw.write_bytes(fake_hdr)
    assert mdc.script_name(k5_fw) == "00077430.505"


def test_repo_sdcard_presets_are_valid():
    sdcard = ROOT / "sdcard"
    for preset, expected_cmds in mdc.PRESETS.items():
        pdir = sdcard / preset
        assert pdir.is_dir(), f"missing sdcard/{preset}/"
        mod = (pdir / "DEVELOP.MOD").read_bytes()
        assert mod == mdc.DEVELOP_MOD
        raw = (pdir / "00077681.541").read_bytes()
        assert mdc.validate_script_bytes(raw) == []
        toks = mdc.firmware_tokens(raw)
        assert toks == expected_cmds
        assert mdc.check_conflicts(toks) == []

    sysparam = (sdcard / "sysparam-laptime" / "SYSPARAM.TXT").read_text(encoding="ascii")
    assert "[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@" in sysparam
    assert "#" in sysparam
