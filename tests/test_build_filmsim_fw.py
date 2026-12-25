"""Tests for tools/build_filmsim_fw.py safety gates and exact byte-diff whitelists."""
from __future__ import annotations

import hashlib
import pathlib
import struct
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_filmsim_fw as bfw  # noqa: E402
import dump_ui_assets as dua  # noqa: E402
import pentax_fw as pfw  # noqa: E402

HAS_FW = bfw.STOCK_ENC.is_file() and bfw.STOCK_DEC.is_file()


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_stock_sha256_intact() -> None:
    dec = bfw.STOCK_DEC.read_bytes()
    assert hashlib.sha256(dec).hexdigest() == bfw.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_refuses_writing_inside_fw() -> None:
    with pytest.raises(SystemExit):
        bfw._check_safe_output_path(bfw.ROOT / "fw" / "test_out.bin")


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s0_stock_zero_diff(tmp_path: pathlib.Path) -> None:
    res = bfw.build_stage_bytes("s0-stock", skip_emu=True)
    assert res["diff_bytes"] == 0
    assert res["bytes"] == bfw.STOCK_ENC.read_bytes()
    assert pfw.cmd_checksum(res["bytes"])


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s1_data_only_exact_22_byte_whitelist() -> None:
    res = bfw.build_stage_bytes("s1-data-only", preset="KYUSHU", skip_emu=True)
    assert res["diff_bytes"] <= 22
    assert pfw.cmd_checksum(res["bytes"])
    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(bfw.STOCK_ENC.read_bytes())
    diffs = [i for i, (a, b) in enumerate(zip(stock_dec, dec, strict=True)) if a != b]
    assert all(
        (bfw.MUTED_MAT_OFF <= o < bfw.MUTED_MAT_OFF + bfw.MUTED_MAT_LEN)
        or (bfw.COMP_WORD_OFF <= o < bfw.COMP_WORD_OFF + bfw.COMP_WORD_LEN)
        for o in diffs
    )
    # Zero diffs in BootROM/recovery and Body/Sub-CPU
    assert not any(0 <= o < 0x100000 for o in diffs)
    assert not any(0xA00000 <= o < 0xAC0000 for o in diffs)
    # Verify exact KYUSHU matrix bytes at 0x7AE932
    vals = struct.unpack_from(">9h", dec, bfw.MUTED_MAT_OFF)
    assert list(vals) == res["r_style"]
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s2_full_whitelist_and_protected_regions() -> None:
    res = bfw.build_stage_bytes("s2-full", skip_emu=True)
    assert pfw.cmd_checksum(res["bytes"])
    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(bfw.STOCK_ENC.read_bytes())
    diffs = [i for i, (a, b) in enumerate(zip(stock_dec, dec, strict=True)) if a != b]
    allowed = (
        (bfw.STR_ROW_619_OFF, bfw.STR_ROW_619_OFF + bfw.STR_ROW_619_LEN),
        (bfw.HOOK_KEY_OFF, bfw.HOOK_KEY_OFF + 8),
        (bfw.HOOK_RISING_OFF, bfw.HOOK_RISING_OFF + 8),
        (bfw.HOOK_FALLING_OFF, bfw.HOOK_FALLING_OFF + 8),
        (bfw.HOOK_REPEAT_OFF, bfw.HOOK_REPEAT_OFF + 8),
        (bfw.HOOK_CCM_OFF, bfw.HOOK_CCM_OFF + 8),
        (bfw.HOOK_OSD_PTR_OFF, bfw.HOOK_OSD_PTR_OFF + 4),
        (bfw.HOOK_CI_ENTER_PTR_OFF, bfw.HOOK_CI_ENTER_PTR_OFF + 4),
        (bfw.HOOK_CI_EXIT_PTR_OFF, bfw.HOOK_CI_EXIT_PTR_OFF + 4),
        (bfw.CAVE_START, bfw.CAVE_END),
        (bfw.COMP_WORD_OFF, bfw.COMP_WORD_OFF + bfw.COMP_WORD_LEN),
    )
    # Zero diffs in BootROM (0..64 KiB), ADJ/Recovery (0x030000..0x0FFFFF), Body/Sub-CPU
    assert not any(0 <= o < 0x010000 for o in diffs)
    assert not any(0x030000 <= o < 0x100000 for o in diffs)
    assert not any(0xA00000 <= o < 0xAC0000 for o in diffs)
    assert all(any(lo <= o < hi for lo, hi in allowed) for o in diffs)
    assert res["blob_size"] <= (bfw.I18N_CAVE_OFF - bfw.CAVE_START)
    assert res["i18n_patched_cols"] == 20
    # Verify all 14 Latin columns of ID=619 decode to "Film"
    for col in dua.SINGLE_BYTE_LATIN_LANGS:
        ptr = struct.unpack_from(">I", dec, bfw.STR_ROW_619_OFF + col * 4)[0]
        assert dua.decode_plus9_string(dec, ptr) == "Film"
    # Verify Simplified Chinese (col 12) decodes to verified "FILM" glyph sequence
    zh_ptr = struct.unpack_from(">I", dec, bfw.STR_ROW_619_OFF + 12 * 4)[0]
    assert struct.unpack_from(">5H", dec, zh_ptr - bfw.BASE) == (
        0x00AE, 0x01B8, 0x01AB, 0x006B, 0x0000
    )
    # Unused col 9 pointer stays identical to stock
    assert (
        struct.unpack_from(">I", dec, bfw.STR_ROW_619_OFF + 9 * 4)[0]
        == struct.unpack_from(">I", stock_dec, bfw.STR_ROW_619_OFF + 9 * 4)[0]
    )
    # Screen 0x0113 real onShow/onHide vtable pointers redirected; 0x70FF24/0x70FF2C & all 134 refs untouched
    ci_enter_ptr = struct.unpack_from(">I", dec, bfw.HOOK_CI_ENTER_PTR_OFF)[0]
    ci_exit_ptr = struct.unpack_from(">I", dec, bfw.HOOK_CI_EXIT_PTR_OFF)[0]
    assert bfw.BASE + bfw.CAVE_START <= ci_enter_ptr < bfw.BASE + bfw.I18N_CAVE_OFF
    assert bfw.BASE + bfw.CAVE_START <= ci_exit_ptr < bfw.BASE + bfw.I18N_CAVE_OFF
    assert struct.unpack_from(">I", dec, 0x70FF24)[0] == 0x10234392
    exit_refs = 0
    for off in range(0x6E0000, 0x760000, 4):
        if struct.unpack_from(">I", stock_dec, off)[0] == 0x10230228:
            assert struct.unpack_from(">I", dec, off)[0] == 0x10230228
            exit_refs += 1
    assert exit_refs == 134
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s3_filmsim_bugfix_whitelist_and_fremu_gate() -> None:
    s2 = bfw.build_stage_bytes("s2-full", skip_emu=True)
    # Run WITHOUT skip_emu so both K5Imx071Harness --verify-patched AND K5FilmSimHarness --prepatched execute!
    s3 = bfw.build_stage_bytes("s3-filmsim-bugfix", skip_emu=False)
    assert pfw.cmd_checksum(s3["bytes"])
    assert len(s3["applied_bugfixes"]) == len(bfw.FR80_STOCK_BUGFIXES)

    dec_s2 = pfw.transform(s2["bytes"])
    dec_s3 = pfw.transform(s3["bytes"])
    stock_dec = pfw.transform(bfw.STOCK_ENC.read_bytes())

    # Zero diffs in protected BootROM/recovery and Body/Sub-CPU
    diffs = [i for i, (a, b) in enumerate(zip(stock_dec, dec_s3, strict=True)) if a != b]
    assert not any(0 <= o < 0x010000 for o in diffs)
    assert not any(0x030000 <= o < 0x100000 for o in diffs)
    assert not any(0xA00000 <= o < 0xAC0000 for o in diffs)

    # Delta between s2-full and s3-filmsim-bugfix outside 0x9FFFEC must be EXACTLY the 18 bugfix bytes!
    non_sum_delta = [
        i
        for i, (a, b) in enumerate(zip(dec_s2, dec_s3, strict=True))
        if a != b and not (bfw.COMP_WORD_OFF <= i < bfw.COMP_WORD_OFF + bfw.COMP_WORD_LEN)
    ]
    assert len(non_sum_delta) == 18
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s4_filmsim_astro_dual_emulator_gate_and_protected_regions() -> None:
    # Run WITHOUT skip_emu so both FrEmulator and Unicorn live gates execute!
    s4 = bfw.build_stage_bytes("s4-filmsim-astro", skip_emu=False, true_raw=True)
    assert pfw.cmd_checksum(s4["bytes"])

    dec_s4 = pfw.transform(s4["bytes"])
    stock_dec = pfw.transform(bfw.STOCK_ENC.read_bytes())
    diffs = [i for i, (a, b) in enumerate(zip(stock_dec, dec_s4, strict=True)) if a != b]

    # Zero diffs in FR80 BootROM, Body-CPU Section C, FM3 vectors, FM3 0x30000 flasher, IV & markers
    assert not any(0 <= o < 0x010000 for o in diffs)
    assert not any(0x030000 <= o < 0x100000 for o in diffs)
    assert not any(0xA00000 <= o < 0xA80000 for o in diffs)
    assert not any(0xA80000 <= o < 0xA80200 for o in diffs)
    assert not any(0xAB0000 <= o < 0xAB050C for o in diffs)
    assert not any(0xABFF80 <= o < 0xABFFF8 for o in diffs)

    # Both main and sub zero word-sums must hold
    assert pfw.word_sum(dec_s4, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec_s4, 0xA80000, 0xAC0000) == 0
    # Sub-CPU section must actually contain the AstroTracer fixes
    sub_diffs = [o for o in diffs if 0xA80000 <= o < 0xAC0000]
    assert len(sub_diffs) > 0
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_s5_filmsim_final_dual_emulator_gate_and_protected_regions() -> None:
    # Run WITHOUT skip_emu so FrEmulator (--verify-s5 + FilmSim) AND Unicorn gates all execute!
    s5 = bfw.build_stage_bytes("s5-filmsim-final", skip_emu=False, true_raw=True)
    assert pfw.cmd_checksum(s5["bytes"])

    dec_s5 = pfw.transform(s5["bytes"])
    stock_dec = pfw.transform(bfw.STOCK_ENC.read_bytes())
    diffs = [i for i, (a, b) in enumerate(zip(stock_dec, dec_s5, strict=True)) if a != b]

    # Zero diffs in FR80 BootROM, Body-CPU Section C, FM3 vectors, FM3 0x30000 flasher, IV & markers
    assert not any(0 <= o < 0x010000 for o in diffs)
    assert not any(0x030000 <= o < 0x100000 for o in diffs)
    assert not any(0xA00000 <= o < 0xA80000 for o in diffs)
    assert not any(0xA80000 <= o < 0xA80200 for o in diffs)
    assert not any(0xAB0000 <= o < 0xAB050C for o in diffs)
    assert not any(0xABFF80 <= o < 0xABFFF8 for o in diffs)

    # Both main and sub zero word-sums must hold
    assert pfw.word_sum(dec_s5, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec_s5, 0xA80000, 0xAC0000) == 0

    # Verify final bugfix cave @ 0x7D2000 is populated and Sub-CPU AstroTracer fixes are present
    cave_diffs = [o for o in diffs if bfw.FINAL_CAVE_START <= o < bfw.FINAL_CAVE_END]
    assert len(cave_diffs) > 0
    sub_diffs = [o for o in diffs if 0xA80000 <= o < 0xAC0000]
    assert len(sub_diffs) > 0
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256
