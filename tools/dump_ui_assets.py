#!/usr/bin/env python3
"""Offline K-5 IIs 1.07 UI localized string table and sprite Stage-1 inspector.

Supports:
  1. Decoding the 903x21 localized UI string table (0x1001915C..0x1002B9A8),
     where Latin single-byte columns use (byte + 9) & 0xFF obfuscation.
  2. Parsing UI sprite descriptor tables 0 (0x10100008, 799 entries,
     blob 0x10103E78) and 1 (0x10929DC8, 158 entries, blob 0x1092AA38),
     running exact Stage-1 Zero-RLE expansion (firmware 0x10405382),
     and verifying 0xDF 0xE0 PRIME II hardware codec headers.

Stage-2 sprite decompression is executed by the PRIME II hardware codec ASIC
at MMIO 0x40090000 (no software fallback exists in FR80 ROM), so this tool
exports Stage-1 streams rather than fabricated pixel images.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .verified_io import write_verified
else:
    from verified_io import write_verified

BASE_ADDR = 0x10000000
STR_TABLE_ADDR = 0x1001915C
STR_TABLE_END = 0x1002B9A8
NUM_LANGS = 21

# Columns verified to hold single-byte Latin text with (byte + 9) & 0xFF shift.
SINGLE_BYTE_LATIN_LANGS = frozenset({0, 1, 2, 3, 4, 5, 6, 7, 14, 15, 16, 17, 18, 19})
LANG_LABELS = {
    0: "en",
    1: "fr",
    2: "de",
    3: "es",
    4: "pt",
    5: "it",
    6: "sv",
    7: "nl",
    8: "custom_1b_8",
    9: "cjk_16b_9",
    10: "cjk_16b_10",
    11: "cjk_16b_11",
    12: "cjk_16b_12",
    13: "cjk_16b_13",
    14: "da",
    15: "fi",
    16: "pl",
    17: "cs",
    18: "hu",
    19: "tr",
    20: "custom_1b_20",
}

SPRITE_TABLE0_DESC = 0x10100008
SPRITE_TABLE0_COUNT = 799
SPRITE_TABLE0_BLOB = 0x10103E78
SPRITE_TABLE0_ID_BASE = 0

SPRITE_TABLE1_DESC = 0x10929DC8
SPRITE_TABLE1_COUNT = 158
SPRITE_TABLE1_BLOB = 0x1092AA38
SPRITE_TABLE1_ID_BASE = 1000


def stage1_unrle(src: bytes, start: int, out_len: int) -> tuple[bytes, int]:
    """Exact replica of FR80 Zero-RLE expander at 0x10405382."""
    if start < 0 or start > len(src) or out_len < 0:
        raise ValueError("Invalid Zero-RLE range")
    out = bytearray()
    i = start
    end = len(src)
    while len(out) < out_len and i < end:
        b = src[i]
        if b == 0:
            if i + 1 >= end:
                break
            cnt = src[i + 1]
            out.extend(b"\x00" * cnt)
            i += 2
        else:
            out.append(b)
            i += 1
    return bytes(out[:out_len]), i - start


def stage1_rle(data: bytes) -> bytes:
    """Inverse Zero-RLE encoder used for synthetic unit tests."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        if data[i] == 0:
            run = 0
            while i + run < n and data[i + run] == 0 and run < 255:
                run += 1
            out.append(0)
            out.append(run)
            i += run
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def decode_plus9_string(fw: bytes, addr: int, base: int = BASE_ADDR) -> str:
    off = addr - base
    if off < 0 or off >= len(fw):
        return ""
    end = fw.find(b"\x00", off, min(len(fw), off + 512))
    if end < 0:
        end = min(len(fw), off + 512)
    decoded = bytes((b + 9) & 0xFF for b in fw[off:end])
    return decoded.decode("latin1")


def parse_string_table(
    fw: bytes,
    table_addr: int = STR_TABLE_ADDR,
    table_end: int = STR_TABLE_END,
    num_langs: int = NUM_LANGS,
    base: int = BASE_ADDR,
) -> list[list[int]]:
    """Return rows x num_langs table of ROM string pointers."""
    start = table_addr - base
    end = table_end - base
    if start < 0 or end > len(fw) or start >= end:
        raise ValueError(f"string table 0x{table_addr:08X}..0x{table_end:08X} out of bounds")
    stride = num_langs * 4
    if stride <= 0 or (end - start) % stride:
        raise ValueError("Invalid language count or partial string table row")
    n_rows = (end - start) // stride
    rows: list[list[int]] = []
    for r in range(n_rows):
        row_off = start + r * stride
        ptrs = list(struct.unpack_from(f">{num_langs}I", fw, row_off))
        rows.append(ptrs)
    return rows


def dump_strings(
    fw: bytes,
    lang: int = 0,
    search: str | None = None,
    limit: int = 0,
    table_addr: int = STR_TABLE_ADDR,
    table_end: int = STR_TABLE_END,
    base: int = BASE_ADDR,
) -> dict[str, Any]:
    rows = parse_string_table(fw, table_addr=table_addr, table_end=table_end, base=base)
    if not (0 <= lang < NUM_LANGS):
        raise ValueError(f"lang must be in 0..{NUM_LANGS - 1}")
    entries: list[dict[str, Any]] = []
    needle = search.lower() if search else None
    for row_id, ptrs in enumerate(rows):
        ptr = ptrs[lang]
        if lang in SINGLE_BYTE_LATIN_LANGS:
            text = decode_plus9_string(fw, ptr, base=base)
            if needle and needle not in text.lower():
                continue
            entries.append({"id": row_id, "addr": f"0x{ptr:08X}", "text": text})
        else:
            off = ptr - base
            preview = fw[off : off + 16].hex() if 0 <= off < len(fw) else ""
            if needle and needle not in preview.lower():
                continue
            entries.append({"id": row_id, "addr": f"0x{ptr:08X}", "raw_hex": preview})
        if limit > 0 and len(entries) >= limit:
            break
    return {
        "table_addr": f"0x{table_addr:08X}",
        "rows": len(rows),
        "num_langs": NUM_LANGS,
        "lang": lang,
        "lang_label": LANG_LABELS.get(lang, str(lang)),
        "single_byte_latin": lang in SINGLE_BYTE_LATIN_LANGS,
        "returned": len(entries),
        "entries": entries,
    }


def inspect_sprite_table(
    fw: bytes,
    desc_addr: int,
    count: int,
    blob_addr: int,
    id_base: int = 0,
    base: int = BASE_ADDR,
    export_dir: Path | None = None,
    filter_ids: set[int] | None = None,
) -> dict[str, Any]:
    desc_off = desc_addr - base
    blob_off = blob_addr - base
    if count < 0 or desc_off < 0 or desc_off + count * 20 > len(fw):
        raise ValueError(f"descriptor table 0x{desc_addr:08X} out of bounds")
    if not 0 <= blob_off <= len(fw):
        raise ValueError(f"sprite blob 0x{blob_addr:08X} out of bounds")
    nonzero = 0
    exact_wh = 0
    stage1_ok = 0
    dfe0_headers = 0
    exported = 0
    samples: list[dict[str, Any]] = []
    if export_dir is not None:
        export_dir.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        sprite_id = id_base + i
        off, sz, dec_sz, dst, w, h = struct.unpack_from(">IIIIHH", fw, desc_off + i * 20)
        if sz == 0 and dec_sz == 0:
            continue
        nonzero += 1
        if w * h == dec_sz:
            exact_wh += 1
        raw_start = blob_off + off
        exporting = export_dir is not None and (filter_ids is None or sprite_id in filter_ids)
        if raw_start < 0 or raw_start >= len(fw):
            if exporting:
                raise ValueError(f"Sprite {sprite_id} starts outside the image")
            continue
        s1, consumed = stage1_unrle(fw, raw_start, sz)
        ok = len(s1) == sz
        if ok:
            stage1_ok += 1
        has_dfe0 = s1[:2] == b"\xdf\xe0"
        if has_dfe0:
            dfe0_headers += 1
        if len(samples) < 8 or (filter_ids and sprite_id in filter_ids):
            samples.append(
                {
                    "id": sprite_id,
                    "width": w,
                    "height": h,
                    "stage1_len": len(s1),
                    "desc_size": sz,
                    "decoded_size": dec_sz,
                    "consumed_rom": consumed,
                    "dfe0": has_dfe0,
                    "dst_offset": f"0x{dst:06X}",
                }
            )
        if exporting:
            if not ok:
                raise ValueError(f"Truncated sprite {sprite_id}: decoded {len(s1)} of {sz} bytes")
            out_path = export_dir / f"sprite_{sprite_id:04d}_{w}x{h}.s1"
            write_verified(out_path, s1)
            exported += 1
    return {
        "desc_addr": f"0x{desc_addr:08X}",
        "blob_addr": f"0x{blob_addr:08X}",
        "count": count,
        "nonzero": nonzero,
        "exact_wh_eq_decoded": exact_wh,
        "stage1_exact_len": stage1_ok,
        "dfe0_headers": dfe0_headers,
        "exported": exported,
        "samples": samples,
    }


def _parse_ids(spec: str | None) -> set[int] | None:
    if not spec:
        return None
    ids: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        ids.add(int(part, 0))
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="K-5 IIs 1.07 UI string/sprite inspector")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_str = sub.add_parser("strings", help="Decode the 903x21 localized UI string table")
    p_str.add_argument("fw", type=Path, help="Decrypted FR80 image (fw/fwdc218b_dec.bin)")
    p_str.add_argument("--lang", type=int, default=0, help="Language index 0..20 (default 0)")
    p_str.add_argument("--search", type=str, default=None, help="Case-insensitive filter")
    p_str.add_argument("--limit", type=int, default=0, help="Maximum entries to print")
    p_str.add_argument("--json", action="store_true", help="Emit JSON")

    p_spr = sub.add_parser("sprites", help="Verify Stage-1 Zero-RLE sprite tables")
    p_spr.add_argument("fw", type=Path, help="Decrypted FR80 image (fw/fwdc218b_dec.bin)")
    p_spr.add_argument("--table", choices=("0", "1", "all"), default="all")
    p_spr.add_argument("--dump-stage1", type=Path, default=None, help="Output directory")
    p_spr.add_argument("--ids", type=str, default=None, help="Comma-separated sprite IDs")
    p_spr.add_argument("--json", action="store_true", help="Emit JSON")

    args = parser.parse_args(argv)
    fw = args.fw.read_bytes()

    if args.cmd == "strings":
        res = dump_strings(fw, lang=args.lang, search=args.search, limit=args.limit)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"String table {res['table_addr']}: {res['rows']} rows x "
                f"{res['num_langs']} langs | lang={res['lang']} ({res['lang_label']})"
            )
            for ent in res["entries"]:
                val = ent.get("text", f"<hex:{ent.get('raw_hex', '')}>")
                print(f"  [{ent['id']:3d}] {ent['addr']}: {val!r}")
        return 0

    filter_ids = _parse_ids(args.ids)
    reports = []
    if args.table in ("0", "all"):
        reports.append(
            inspect_sprite_table(
                fw,
                SPRITE_TABLE0_DESC,
                SPRITE_TABLE0_COUNT,
                SPRITE_TABLE0_BLOB,
                id_base=SPRITE_TABLE0_ID_BASE,
                export_dir=args.dump_stage1,
                filter_ids=filter_ids,
            )
        )
    if args.table in ("1", "all"):
        reports.append(
            inspect_sprite_table(
                fw,
                SPRITE_TABLE1_DESC,
                SPRITE_TABLE1_COUNT,
                SPRITE_TABLE1_BLOB,
                id_base=SPRITE_TABLE1_ID_BASE,
                export_dir=args.dump_stage1,
                filter_ids=filter_ids,
            )
        )
    if args.json:
        print(json.dumps({"tables": reports}, indent=2))
    else:
        for rep in reports:
            print(
                f"Table desc={rep['desc_addr']} blob={rep['blob_addr']}: "
                f"count={rep['count']} nonzero={rep['nonzero']} "
                f"wh==dec={rep['exact_wh_eq_decoded']} "
                f"stage1_ok={rep['stage1_exact_len']} dfe0={rep['dfe0_headers']} "
                f"exported={rep['exported']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
