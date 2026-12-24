#!/usr/bin/env python3
"""Read-only inspector for PENTAX K-5 IIs 1.07 video, JPEG, AVI, and audio tables.

All parsing is read-only against a decoded FR80 firmware image (default:
``fw/fwdc218b_dec.bin``, base ``0x10000000``).

Subcommands:
    summary         Print a concise summary of all anchored tables.
    resolutions     Dump the video/output resolution table (0x107813EC) and encoder dims (0x1078F844).
    qtables         Dump the IJG standard JPEG Luma/Chroma Q-tables and DHT AC table.
    avi-templates   Dump OpenDML AVI container header/FourCC templates.
    audio-regs      List verified Audio controller register offset writes and bit masks.
    bitrate-budget  Estimate M-JPEG frame sizes, bitrates, and 4 GiB / 25 min capacities.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
from typing import Any

BASE = 0x10000000

RES_TABLE_VA = 0x107813EC
RES_TABLE_COUNT = 12
ENCODER_DIMS_VA = 0x1078F844
LUMA_QTABLE_VA = 0x1078E2B8
CHROMA_QTABLE_VA = 0x1078E2F8
DHT_AC_VA = 0x1078E436
DHT_AC_LEN = 0xA2
AVI_HDR_VA = 0x107A232C
AVI_HDR_LEN = 0x20
AVI_FOURCC_VA = 0x107A25C8
AVI_FOURCC_LEN = 0x70
MOVIE_LIMIT_MS = 1_500_000  # 0x0016E360 (25 min 00 s)
MOVIE_LIMIT_4GB = 0xFCE00000  # 4 GiB - 50 MiB (4,242,538,496 B)
MOVIE_STAGING_ALLOC = 0x000DBC00  # 900,096 B

# Verified register-setter helper offsets relative to *(audio_obj + 0x10)
AUDIO_REG_HELPERS: list[tuple[int, str, int, str]] = [
    (0x10621B82, "audio_reg_set_00", 0x00, "STH R5, @(0x00, base)"),
    (0x10621B8A, "audio_reg_set_02", 0x02, "STH R5, @(0x02, base)"),
    (0x10621B9E, "audio_reg_set_04", 0x04, "STH R5, @(0x04, base)"),
    (0x10621B6E, "audio_reg_set_20", 0x20, "STH R5, @(0x20, base)"),
    (0x10621B78, "audio_reg_set_22", 0x22, "STH R5, @(0x22, base)"),
    (0x10621B94, "audio_reg_set_28", 0x28, "STH R5, @(0x28, base)"),
    (0x10621B32, "audio_reg_bit_a", 0xC0, "RMW clear 0x1001 / write 0x1001"),
    (0x10621B52, "audio_reg_bit_b", 0xC8, "RMW clear 0x0001 / write 0x0001"),
]

# Known firmware bit-clear masks observed in 0x10621B00..0x10622000
AUDIO_MASK_SCAN_START = 0x10621B00
AUDIO_MASK_SCAN_END = 0x10622000


def parse_resolutions(
    fw_bytes: bytes,
    table_va: int = RES_TABLE_VA,
    count: int = RES_TABLE_COUNT,
    enc_va: int = ENCODER_DIMS_VA,
    base: int = BASE,
) -> dict[str, Any]:
    off = table_va - base
    if off < 0 or off + count * 4 > len(fw_bytes):
        raise ValueError(f"resolution table out of bounds at 0x{table_va:08X}")
    entries = []
    for i in range(count):
        w, h = struct.unpack_from(">HH", fw_bytes, off + i * 4)
        entries.append({"index": i, "width": w, "height": h, "pixels": w * h})

    enc_entries = []
    eoff = enc_va - base
    if eoff >= 0 and eoff + 12 <= len(fw_bytes):
        for i in range(3):
            w, h = struct.unpack_from(">HH", fw_bytes, eoff + i * 4)
            enc_entries.append({"index": i, "width": w, "height": h})

    return {
        "table_va": f"0x{table_va:08X}",
        "count": count,
        "entries": entries,
        "encoder_dims_va": f"0x{enc_va:08X}",
        "encoder_dims": enc_entries,
    }


def scale_qtable(base_table: list[int], quality_x100: int) -> list[int]:
    """Replicate FR80 IJG scaling @ 0x105215B8..0x1052168E (quality_x100 in 1..10000)."""
    q = max(1, min(10000, quality_x100))
    scale = (10000 - q) // 50 if q > 5000 else 500000 // q
    return [max(1, min(255, (val * scale + 50) // 100)) for val in base_table]


def parse_qtables(
    fw_bytes: bytes,
    luma_va: int = LUMA_QTABLE_VA,
    chroma_va: int = CHROMA_QTABLE_VA,
    dht_va: int = DHT_AC_VA,
    base: int = BASE,
) -> dict[str, Any]:
    loff = luma_va - base
    coff = chroma_va - base
    doff = dht_va - base
    if min(loff, coff, doff) < 0 or max(loff + 64, coff + 64, doff + DHT_AC_LEN) > len(fw_bytes):
        raise ValueError("JPEG Q-table / DHT region out of bounds")
    luma = list(fw_bytes[loff : loff + 64])
    chroma = list(fw_bytes[coff : coff + 64])
    dht_ac = fw_bytes[doff : doff + DHT_AC_LEN]
    return {
        "luma_va": f"0x{luma_va:08X}",
        "luma": luma,
        "luma_dc": luma[0],
        "chroma_va": f"0x{chroma_va:08X}",
        "chroma": chroma,
        "chroma_dc": chroma[0],
        "dht_ac_va": f"0x{dht_va:08X}",
        "dht_ac_len": len(dht_ac),
        "dht_ac_head_hex": dht_ac[:16].hex(),
        "dht_ac_tail_hex": dht_ac[-8:].hex(),
        "sample_q90_luma_first8": scale_qtable(luma, 9000)[:8],
        "sample_q95_luma_first8": scale_qtable(luma, 9500)[:8],
    }


def parse_avi_templates(
    fw_bytes: bytes,
    hdr_va: int = AVI_HDR_VA,
    fourcc_va: int = AVI_FOURCC_VA,
    base: int = BASE,
) -> dict[str, Any]:
    hoff = hdr_va - base
    foff = fourcc_va - base
    if min(hoff, foff) < 0 or max(hoff + AVI_HDR_LEN, foff + AVI_FOURCC_LEN) > len(fw_bytes):
        raise ValueError("AVI template region out of bounds")
    hdr_raw = fw_bytes[hoff : hoff + AVI_HDR_LEN].split(b"\x00", 1)[0]
    fcc_raw = fw_bytes[foff : foff + AVI_FOURCC_LEN].split(b"\x00", 1)[0]
    fcc_str = fcc_raw.decode("ascii", "replace")
    fourccs = [fcc_str[i : i + 4] for i in range(0, len(fcc_str), 4) if len(fcc_str[i : i + 4]) == 4]
    return {
        "hdr_template_va": f"0x{hdr_va:08X}",
        "hdr_template": hdr_raw.decode("ascii", "replace"),
        "fourcc_table_va": f"0x{fourcc_va:08X}",
        "fourccs": fourccs,
        "has_opendml": all(tag in fourccs for tag in ("AVIX", "odml", "dmlh", "indx")),
        "has_mjpg": "MJPG" in fourccs and "mjpg" in fourccs,
        "has_audio": "auds" in fourccs and "01wb" in fourccs,
        "limit_ms": MOVIE_LIMIT_MS,
        "limit_minutes": MOVIE_LIMIT_MS // 60_000,
        "limit_4gb_bytes": MOVIE_LIMIT_4GB,
        "staging_alloc_bytes": MOVIE_STAGING_ALLOC,
    }


def parse_audio_regs(
    fw_bytes: bytes,
    scan_start_va: int = AUDIO_MASK_SCAN_START,
    scan_end_va: int = AUDIO_MASK_SCAN_END,
    base: int = BASE,
) -> dict[str, Any]:
    masks: list[dict[str, str]] = []
    start_off = max(0, scan_start_va - base)
    end_off = min(len(fw_bytes) - 6, scan_end_va - base)
    for off in range(start_off, end_off, 2):
        if fw_bytes[off] == 0x9F and (fw_bytes[off + 1] & 0xF0) == 0x80:
            val = struct.unpack_from(">I", fw_bytes, off + 2)[0]
            if 0xFFFF0000 <= val <= 0xFFFFFEFF:
                masks.append({"va": f"0x{base + off:08X}", "mask": f"0x{val:08X}"})
    return {
        "audio_ram_va": "0x5C009000",
        "helpers": [
            {
                "va": f"0x{va:08X}",
                "name": name,
                "reg_offset": f"0x{reg_off:02X}",
                "note": note,
            }
            for va, name, reg_off, note in AUDIO_REG_HELPERS
        ],
        "bit_clear_masks": masks,
    }


def estimate_bitrate_budget(
    audio_bytes_per_sec: int = 32_000 * 2 * 2,  # 32 kHz, 16-bit, stereo PCM
) -> dict[str, Any]:
    """Estimate M-JPEG recording capacities against the verified 25 min & 4 GiB-50 MiB limits."""
    modes = [
        {"mode": "1080p25", "width": 1920, "height": 1080, "fps": 25.0, "frame_ms": 40, "bpp_est": 0.65},
        {"mode": "1080p24_est", "width": 1920, "height": 1080, "fps": 24.0, "frame_ms": 41, "bpp_est": 0.65},
        {"mode": "720p30", "width": 1280, "height": 720, "fps": 30.0, "frame_ms": 33, "bpp_est": 0.70},
        {"mode": "720p25", "width": 1280, "height": 720, "fps": 25.0, "frame_ms": 40, "bpp_est": 0.70},
        {"mode": "vga30", "width": 640, "height": 480, "fps": 30.0, "frame_ms": 33, "bpp_est": 0.85},
    ]
    rows = []
    for m in modes:
        frame_bytes = int(m["width"] * m["height"] * m["bpp_est"] / 8)
        video_bps = frame_bytes * m["fps"]
        total_bps = video_bps + audio_bytes_per_sec
        max_frames_25m = MOVIE_LIMIT_MS // m["frame_ms"]
        max_sec_4gb = MOVIE_LIMIT_4GB / total_bps
        rows.append(
            {
                "mode": m["mode"],
                "fps": m["fps"],
                "est_frame_bytes": frame_bytes,
                "est_video_mbps": round(video_bps * 8 / 1_000_000, 2),
                "est_total_mb_per_s": round(total_bps / (1024 * 1024), 2),
                "max_frames_25min": max_frames_25m,
                "est_min_to_4gb": round(max_sec_4gb / 60.0, 1),
                "limiting_factor": "4GiB" if max_sec_4gb < (MOVIE_LIMIT_MS / 1000.0) else "25min",
            }
        )
    return {
        "limit_ms": MOVIE_LIMIT_MS,
        "limit_4gb_bytes": MOVIE_LIMIT_4GB,
        "audio_bytes_per_sec": audio_bytes_per_sec,
        "modes": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "command",
        nargs="?",
        default="summary",
        choices=("summary", "resolutions", "qtables", "avi-templates", "audio-regs", "bitrate-budget"),
    )
    ap.add_argument("--image", type=pathlib.Path, default=pathlib.Path("fw/fwdc218b_dec.bin"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.command == "bitrate-budget":
        data = estimate_bitrate_budget()
    else:
        fw_bytes = args.image.read_bytes()
        if args.command == "resolutions":
            data = parse_resolutions(fw_bytes)
        elif args.command == "qtables":
            data = parse_qtables(fw_bytes)
        elif args.command == "avi-templates":
            data = parse_avi_templates(fw_bytes)
        elif args.command == "audio-regs":
            data = parse_audio_regs(fw_bytes)
        else:
            data = {
                "resolutions": parse_resolutions(fw_bytes),
                "qtables": parse_qtables(fw_bytes),
                "avi_templates": parse_avi_templates(fw_bytes),
                "audio_regs": parse_audio_regs(fw_bytes),
                "bitrate_budget": estimate_bitrate_budget(),
            }

    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    if args.command == "resolutions":
        print(f"Resolution table @ {data['table_va']} ({data['count']} entries):")
        for e in data["entries"]:
            print(f"  [{e['index']:2d}] {e['width']}x{e['height']} ({e['pixels']:,} px)")
        print(f"Encoder dims @ {data['encoder_dims_va']}: {data['encoder_dims']}")
    elif args.command == "qtables":
        print(f"Luma Q-table @ {data['luma_va']} (DC={data['luma_dc']}): {data['luma'][:8]}...")
        print(f"Chroma Q-table @ {data['chroma_va']} (DC={data['chroma_dc']}): {data['chroma'][:8]}...")
        print(f"DHT AC @ {data['dht_ac_va']} ({data['dht_ac_len']} B): {data['dht_ac_head_hex']}...")
        print(f"IJG Q90 scaled luma[:8]: {data['sample_q90_luma_first8']}")
        print(f"IJG Q95 scaled luma[:8]: {data['sample_q95_luma_first8']}")
    elif args.command == "avi-templates":
        print(f"AVI hdr @ {data['hdr_template_va']}: {data['hdr_template']!r}")
        print(f"FourCCs ({len(data['fourccs'])}): {' '.join(data['fourccs'])}")
        print(
            f"OpenDML={data['has_opendml']} MJPG={data['has_mjpg']} Audio={data['has_audio']} "
            f"limit={data['limit_minutes']}min / {data['limit_4gb_bytes']:,}B"
        )
    elif args.command == "audio-regs":
        print(f"Audio RAM: {data['audio_ram_va']}, Helpers: {len(data['helpers'])}")
        for h in data["helpers"]:
            print(f"  {h['va']} {h['name']:20s} reg+{h['reg_offset']}  {h['note']}")
        print(f"Bit-clear masks found: {len(data['bit_clear_masks'])}")
        for m in data["bit_clear_masks"]:
            print(f"  {m['va']}: {m['mask']}")
    elif args.command == "bitrate-budget":
        print(f"Limits: {data['limit_ms']} ms / {data['limit_4gb_bytes']:,} B")
        for r in data["modes"]:
            print(
                f"  {r['mode']:12s} {r['est_video_mbps']:5.1f} Mbps  "
                f"{r['est_total_mb_per_s']:4.2f} MB/s  "
                f"25m={r['max_frames_25min']}f  4GiB~{r['est_min_to_4gb']}m  ({r['limiting_factor']})"
            )
    else:
        print(
            f"res={data['resolutions']['count']}  "
            f"luma_dc={data['qtables']['luma_dc']}  "
            f"dht_ac={data['qtables']['dht_ac_len']}B  "
            f"fourccs={len(data['avi_templates']['fourccs'])}  "
            f"audio_masks={len(data['audio_regs']['bit_clear_masks'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
