from __future__ import annotations

import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import inspect_blob_101 as ib  # noqa: E402


def test_parse_synthetic_pack(tmp_path: pathlib.Path):
    # Build synthetic pack at offset 0 with 3 entries (entry 0 empty, 1=16x8, 2=32x16)
    buf = bytearray(0x400)
    struct.pack_into(">4H", buf, 0, 3, 1000, 1010, 0)
    # blob starts at (8 + 3*20 + 7) & ~7 = 72 (0x48)
    struct.pack_into(">4I2H", buf, 8 + 20 * 1, 0, 40, 128, 0, 16, 8)
    struct.pack_into(">4I2H", buf, 8 + 20 * 2, 40, 96, 512, 128, 32, 16)
    buf[0x48:0x48 + 136] = bytes(range(136))

    info = ib.parse_pack(bytes(buf), pack_off=0)
    assert info["table0_count"] == 3
    assert info["table1_range"] == [1000, 1010]
    assert info["nonzero_entries"] == 2
    assert info["exact_wh_matches"] == 2
    assert info["total_compressed_bytes"] == 136
    assert info["total_decoded_bytes"] == 640
    assert info["out_of_bounds"] == 0

    p = tmp_path / "pack.bin"
    p.write_bytes(buf)
    assert ib.main([str(p), "--offset", "0", "--top", "2", "--json"]) == 0
