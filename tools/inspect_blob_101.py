#!/usr/bin/env python3
"""Read-only inspector for the K-5 IIs 0x10100000-0x101F3FFF UI sprite/resource pack.

Earlier Ghidra analysis reported 2,363/2,381 decode errors in 0x101xxxxx because
this region holds compressed 8-bpp UI sprites and icons, not FR80 instructions.

Header @ 0x10100000:
  u16 table0_count   (0x031F = 799)
  u16 table1_start   (0x03E8 = 1000)
  u16 table1_end     (0x0486 = 1158)
  u16 pad

Followed at +0x08 (0x10100008) by table0_count x 20-byte big-endian descriptors:
  u32 data_offset    (relative to pixel blob start @ 0x10103E78)
  u32 data_size      (compressed size in bytes)
  u32 decoded_size   (width * height, 8-bpp)
  u32 dst_offset     (cumulative decoded offset)
  u16 width
  u16 height

Usage:
    python3 tools/inspect_blob_101.py fw/fwdc218b_dec.bin [--json] [--top 10]
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import pathlib
from typing import Any

BASE = 0x10000000
PACK_VA = 0x10100000
PACK_OFF = PACK_VA - BASE
DESC_OFF = 8
DESC_SIZE = 20
REGION_END = 0x101F4000 - BASE


@dataclasses.dataclass(frozen=True)
class SpriteDesc:
    index: int
    data_offset: int
    data_size: int
    decoded_size: int
    dst_offset: int
    width: int
    height: int


def shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    return -sum((c / n) * math.log2(c / n) for c in counts if c)


def parse_pack(fw_bytes: bytes, pack_off: int = PACK_OFF) -> dict[str, Any]:
    if pack_off < 0 or pack_off + DESC_OFF > len(fw_bytes):
        raise ValueError(f"image too small for pack header at 0x{pack_off:X}")
    n0, id1_start, id1_end, _pad = (
        int.from_bytes(fw_bytes[pack_off + i:pack_off + i + 2], "big")
        for i in (0, 2, 4, 6)
    )
    if n0 == 0 or n0 > 10000:
        raise ValueError(f"implausible table0_count={n0}")
    raw_blob_off = pack_off + DESC_OFF + n0 * DESC_SIZE
    # Align blob start to 8 bytes (matches 0x10100008 + 799*20 = 0x10103E74 -> 0x10103E78)
    blob_off = (raw_blob_off + 7) & ~7
    if blob_off > len(fw_bytes):
        raise ValueError(f"descriptor table runs past image end (0x{blob_off:X})")

    entries: list[SpriteDesc] = []
    valid_dims = 0
    total_comp = 0
    total_decomp = 0
    max_end = 0
    out_of_bounds = 0
    for i in range(n0):
        o = pack_off + DESC_OFF + i * DESC_SIZE
        d_off = int.from_bytes(fw_bytes[o:o + 4], "big")
        d_sz = int.from_bytes(fw_bytes[o + 4:o + 8], "big")
        dec_sz = int.from_bytes(fw_bytes[o + 8:o + 12], "big")
        dst_off = int.from_bytes(fw_bytes[o + 12:o + 16], "big")
        w = int.from_bytes(fw_bytes[o + 16:o + 18], "big")
        h = int.from_bytes(fw_bytes[o + 18:o + 20], "big")
        s = SpriteDesc(i, d_off, d_sz, dec_sz, dst_off, w, h)
        entries.append(s)
        if d_sz > 0:
            total_comp += d_sz
            total_decomp += dec_sz
            end = blob_off + d_off + d_sz
            if end > max_end:
                max_end = end
            if end > len(fw_bytes):
                out_of_bounds += 1
        if w > 0 and h > 0 and w * h == dec_sz:
            valid_dims += 1

    blob_end = min(len(fw_bytes), max_end or blob_off)
    sample = fw_bytes[blob_off:min(blob_end, blob_off + 0x10000)]
    return {
        "pack_va": f"0x{BASE + pack_off:08X}",
        "blob_va": f"0x{BASE + blob_off:08X}",
        "blob_end_va": f"0x{BASE + blob_end:08X}",
        "table0_count": n0,
        "table1_range": [id1_start, id1_end],
        "nonzero_entries": sum(1 for e in entries if e.data_size > 0),
        "exact_wh_matches": valid_dims,
        "total_compressed_bytes": total_comp,
        "total_decoded_bytes": total_decomp,
        "compression_ratio": round(total_comp / total_decomp, 4) if total_decomp else 0.0,
        "out_of_bounds": out_of_bounds,
        "sample_entropy_bpb": round(shannon_entropy(sample), 3),
        "entries": entries,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("image", type=pathlib.Path)
    ap.add_argument("--offset", type=lambda x: int(x, 0), default=PACK_OFF)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    info = parse_pack(args.image.read_bytes(), pack_off=args.offset)
    entries: list[SpriteDesc] = info.pop("entries")
    if args.json:
        info["sample_entries"] = [dataclasses.asdict(e) for e in entries[:args.top]]
        print(json.dumps(info, indent=2))
    else:
        print(f"Pack @ {info['pack_va']}  blob {info['blob_va']}..{info['blob_end_va']}")
        print(
            f"table0_count={info['table0_count']}  nonzero={info['nonzero_entries']}  "
            f"exact_w*h={info['exact_wh_matches']}  table1_ids={info['table1_range']}"
        )
        print(
            f"compressed={info['total_compressed_bytes']:,} B  "
            f"decoded={info['total_decoded_bytes']:,} B  "
            f"ratio={info['compression_ratio']:.3f}  "
            f"entropy={info['sample_entropy_bpb']:.2f} b/B  oob={info['out_of_bounds']}"
        )
        print(f"First {args.top} non-empty entries:")
        shown = 0
        for e in entries:
            if e.data_size == 0:
                continue
            print(
                f"  [{e.index:3d}] off=0x{e.data_offset:06X} comp={e.data_size:5d} B "
                f"dec={e.decoded_size:6d} B {e.width:3d}x{e.height:<3d}"
            )
            shown += 1
            if shown >= args.top:
                break
    return 0 if info["out_of_bounds"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
