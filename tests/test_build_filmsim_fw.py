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
    assert hashlib.sha256(bfw.STOCK_DEC.read_bytes()).hexdigest() == bfw.STOCK_DEC_SHA256
