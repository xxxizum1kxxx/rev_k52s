"""Tests for tools/dump_ui_assets.py using synthetic fixtures (plus optional real FW check)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import dump_ui_assets as dua  # noqa: E402


def _encode_minus9(text: str) -> bytes:
    return bytes((b - 9) & 0xFF for b in text.encode("latin1")) + b"\x00"


def test_stage1_rle_roundtrip() -> None:
    payload = b"\xdf\xe0\x01\x02" + b"\x00" * 17 + b"\x33\x91" + b"\x00" * 300 + b"\xaa"
    packed = dua.stage1_rle(payload)
    assert len(packed) < len(payload)
    unpacked, consumed = dua.stage1_unrle(packed, 0, len(payload))
    assert unpacked == payload
    assert consumed == len(packed)


def test_synthetic_string_table_decode() -> None:
    base = 0x10000000
    buf = bytearray(0x2000)
    # Place 2 rows x 21 language pointers at offset 0x0400
    tbl_addr = base + 0x0400
    tbl_end = tbl_addr + 2 * 21 * 4
    str_off = 0x0800
    for row_idx, word in enumerate(("Alpha", "Beta")):
        for lang in range(21):
            encoded = _encode_minus9(f"{word}-{lang}")
            buf[str_off : str_off + len(encoded)] = encoded
            ptr = base + str_off
            struct.pack_into(">I", buf, 0x0400 + (row_idx * 21 + lang) * 4, ptr)
            str_off += len(encoded)
    res_en = dua.dump_strings(bytes(buf), lang=0, table_addr=tbl_addr, table_end=tbl_end, base=base)
    assert res_en["rows"] == 2
    assert res_en["entries"][0]["text"] == "Alpha-0"
    assert res_en["entries"][1]["text"] == "Beta-0"
    res_filt = dua.dump_strings(
        bytes(buf), lang=14, search="beta", table_addr=tbl_addr, table_end=tbl_end, base=base
    )
    assert res_filt["returned"] == 1
    assert res_filt["entries"][0]["text"] == "Beta-14"


def test_synthetic_sprite_table_verify_and_export(tmp_path: Path) -> None:
    base = 0x10000000
    buf = bytearray(0x1000)
    desc_addr = base + 0x0100
    blob_addr = base + 0x0200
    s1_raw = b"\xdf\xe0" + b"\x00" * 10 + b"\x11\x22\x33\x44"
    packed = dua.stage1_rle(s1_raw)
    buf[0x0200 : 0x0200 + len(packed)] = packed
    # Entry 0: empty, Entry 1: 4x4 (16 bytes decoded)
    struct.pack_into(">IIIIHH", buf, 0x0100 + 20, 0, len(s1_raw), 16, 0x40, 4, 4)
    out_dir = tmp_path / "s1"
    rep = dua.inspect_sprite_table(
        bytes(buf),
        desc_addr=desc_addr,
        count=2,
        blob_addr=blob_addr,
        id_base=0,
        base=base,
        export_dir=out_dir,
        filter_ids={1},
    )
    assert rep["nonzero"] == 1
    assert rep["exact_wh_eq_decoded"] == 1
    assert rep["stage1_exact_len"] == 1
    assert rep["dfe0_headers"] == 1
    assert rep["exported"] == 1
    assert (out_dir / "sprite_0001_4x4.s1").read_bytes() == s1_raw


def test_real_firmware_counts_if_present() -> None:
    fw_path = ROOT / "fw" / "fwdc218b_dec.bin"
    if not fw_path.exists():
        pytest.skip("fw/fwdc218b_dec.bin not present")
    fw = fw_path.read_bytes()
    s_rep = dua.dump_strings(fw, lang=0, limit=1)
    assert s_rep["rows"] == 903
    assert s_rep["num_langs"] == 21
    t0 = dua.inspect_sprite_table(
        fw,
        dua.SPRITE_TABLE0_DESC,
        dua.SPRITE_TABLE0_COUNT,
        dua.SPRITE_TABLE0_BLOB,
        id_base=0,
    )
    assert t0["nonzero"] == 798
    assert t0["stage1_exact_len"] == 798
    t1 = dua.inspect_sprite_table(
        fw,
        dua.SPRITE_TABLE1_DESC,
        dua.SPRITE_TABLE1_COUNT,
        dua.SPRITE_TABLE1_BLOB,
        id_base=1000,
    )
    assert t1["nonzero"] == 157
    assert t1["exact_wh_eq_decoded"] == 157
    assert t1["stage1_exact_len"] == 157


def test_invalid_asset_ranges_do_not_wrap():
    with pytest.raises(ValueError):
        dua.stage1_unrle(b"abc", -1, 1)
    with pytest.raises(ValueError):
        dua.parse_string_table(b"1234", 0, 4, num_langs=0, base=0)
    with pytest.raises(ValueError):
        dua.parse_string_table(b"1234", 0, 4, num_langs=2, base=0)
    with pytest.raises(ValueError):
        dua.inspect_sprite_table(b"", 0, -1, 0, base=0)


def test_truncated_sprite_is_never_exported(tmp_path):
    fw = struct.pack(">IIIIHH", 0, 4, 4, 0, 2, 2) + b"abc"
    report = dua.inspect_sprite_table(fw, 0, 1, 20, base=0)
    assert report["nonzero"] == 1 and report["stage1_exact_len"] == 0
    with pytest.raises(ValueError, match="Truncated sprite"):
        dua.inspect_sprite_table(fw, 0, 1, 20, base=0, export_dir=tmp_path)
    assert not list(tmp_path.iterdir())
