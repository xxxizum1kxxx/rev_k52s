#!/usr/bin/env python3
"""Read-only structural inspector for PENTAX K-5 IIs camera logs and ADJ dumps.

Validates file sizes, page/partition layouts, occupancy statistics, and CPU.ADJ
containment without printing or modifying camera-unique calibration data or
serial numbers.

Usage:
    python3 tools/parse_cam_log.py inspect-log backups/k5iis-107/KB541CAM.LOG
    python3 tools/parse_cam_log.py inspect-adj backups/k5iis-107/KB541.ADJ
    python3 tools/parse_cam_log.py inspect-cpu-adj backups/k5iis-107/KB541CPU.ADJ
"""
from __future__ import annotations

import argparse
import json
import pathlib
from typing import Any

CAM_LOG_SIZE = 0x2000      # 8 KiB = 0x1000 halfwords (Flash partition 0x01)
DSP_ADJ_SIZE = 0xC0000     # 768 KiB = 12 x 64 KiB partitions
CPU_ADJ_SIZE = 0x4000      # 16 KiB = KB541CPU.BIN[0x78000..0x7BFFF]
CPU_BIN_SIZE = 0x80000     # 512 KiB Body Control CPU (Section C)

# Exact concatenation order read by DSP_ADJ_DAT_READ (0x10618D80..0x10618FA0).
DSP_ADJ_PARTITIONS: tuple[tuple[int, int, int], ...] = (
    (0x0E, 0x00000, 0x10000),
    (0x0F, 0x10000, 0x10000),
    (0x10, 0x20000, 0x10000),
    (0x11, 0x30000, 0x10000),
    (0x12, 0x40000, 0x10000),
    (0x13, 0x50000, 0x10000),
    (0x14, 0x60000, 0x10000),
    (0x15, 0x70000, 0x10000),
    (0x0C, 0x80000, 0x10000),
    (0x0D, 0x90000, 0x10000),
    (0x0A, 0xA0000, 0x10000),
    (0x0B, 0xB0000, 0x10000),
)


def _chunk_stats(buf: bytes) -> dict[str, int]:
    ff = buf.count(0xFF)
    zz = buf.count(0x00)
    return {
        "size": len(buf),
        "ff_bytes": ff,
        "zero_bytes": zz,
        "active_bytes": len(buf) - ff - zz,
    }


def inspect_cam_log(data: bytes) -> dict[str, Any]:
    """Return non-identifying structural summary for KB541CAM.LOG (8 KiB)."""
    if len(data) != CAM_LOG_SIZE:
        raise ValueError(f"expected {CAM_LOG_SIZE} bytes for KB541CAM.LOG, got {len(data)}")
    pages = []
    for idx in range(2):
        start = idx * 0x1000
        stats = _chunk_stats(data[start : start + 0x1000])
        subblocks = []
        for s in range(0, 0x1000, 0x200):
            st = _chunk_stats(data[start + s : start + s + 0x200])
            if st["active_bytes"] > 0:
                subblocks.append({"offset": f"0x{start + s:04X}", **st})
        pages.append({
            "page": idx,
            "offset": f"0x{start:04X}",
            **stats,
            "active_512b_blocks": subblocks,
        })
    return {
        "kind": "KB541CAM.LOG",
        "flash_partition": "0x01",
        "size": len(data),
        "pages": pages,
    }


def inspect_dsp_adj(data: bytes) -> dict[str, Any]:
    """Return non-identifying partition occupancy for KB541.ADJ (768 KiB)."""
    if len(data) != DSP_ADJ_SIZE:
        raise ValueError(f"expected {DSP_ADJ_SIZE} bytes for KB541.ADJ, got {len(data)}")
    parts = []
    for pid, off, length in DSP_ADJ_PARTITIONS:
        stats = _chunk_stats(data[off : off + length])
        parts.append({
            "partition_id": f"0x{pid:02X}",
            "offset": f"0x{off:05X}",
            **stats,
        })
    return {
        "kind": "KB541.ADJ",
        "size": len(data),
        "partition_count": len(parts),
        "partitions": parts,
    }


def inspect_cpu_adj(data: bytes, cpu_bin: bytes | None = None) -> dict[str, Any]:
    """Return non-identifying block occupancy for KB541CPU.ADJ (16 KiB)."""
    if len(data) != CPU_ADJ_SIZE:
        raise ValueError(f"expected {CPU_ADJ_SIZE} bytes for KB541CPU.ADJ, got {len(data)}")
    blocks = []
    for off in range(0, CPU_ADJ_SIZE, 0x800):
        stats = _chunk_stats(data[off : off + 0x800])
        blocks.append({"offset": f"0x{off:04X}", **stats})
    result: dict[str, Any] = {
        "kind": "KB541CPU.ADJ",
        "size": len(data),
        "blocks_2k": blocks,
    }
    if cpu_bin is not None:
        if len(cpu_bin) != CPU_BIN_SIZE:
            raise ValueError(f"expected {CPU_BIN_SIZE} bytes for KB541CPU.BIN, got {len(cpu_bin)}")
        result["matches_cpu_bin_0x78000"] = cpu_bin[0x78000 : 0x78000 + CPU_ADJ_SIZE] == data
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only K-5 IIs log and ADJ structural inspector")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_log = sub.add_parser("inspect-log", help="inspect KB541CAM.LOG (8 KiB)")
    p_log.add_argument("path", type=pathlib.Path)
    p_log.add_argument("--json", action="store_true")

    p_adj = sub.add_parser("inspect-adj", help="inspect KB541.ADJ (768 KiB)")
    p_adj.add_argument("path", type=pathlib.Path)
    p_adj.add_argument("--json", action="store_true")

    p_cadj = sub.add_parser("inspect-cpu-adj", help="inspect KB541CPU.ADJ (16 KiB)")
    p_cadj.add_argument("path", type=pathlib.Path)
    p_cadj.add_argument("--cpu-bin", type=pathlib.Path, default=None)
    p_cadj.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "inspect-log":
        report = inspect_cam_log(args.path.read_bytes())
    elif args.cmd == "inspect-adj":
        report = inspect_dsp_adj(args.path.read_bytes())
    else:
        cpu_bytes = args.cpu_bin.read_bytes() if args.cpu_bin is not None else None
        report = inspect_cpu_adj(args.path.read_bytes(), cpu_bytes)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{report['kind']} size={report['size']} bytes (0x{report['size']:X})")
        if args.cmd == "inspect-log":
            for p in report["pages"]:
                print(
                    f"  page {p['page']} @ {p['offset']}: active={p['active_bytes']} "
                    f"zero={p['zero_bytes']} ff={p['ff_bytes']}"
                )
        elif args.cmd == "inspect-adj":
            for p in report["partitions"]:
                print(
                    f"  part {p['partition_id']} @ {p['offset']}: active={p['active_bytes']} "
                    f"zero={p['zero_bytes']} ff={p['ff_bytes']}"
                )
        else:
            for b in report["blocks_2k"]:
                print(
                    f"  blk @ {b['offset']}: active={b['active_bytes']} "
                    f"zero={b['zero_bytes']} ff={b['ff_bytes']}"
                )
            if "matches_cpu_bin_0x78000" in report:
                print(f"  matches_cpu_bin_0x78000={report['matches_cpu_bin_0x78000']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
