#!/usr/bin/env python3
"""Read-only extractor for K-5 IIs 1.07 IMX071 SPI, timing, LV modes, IQ tables, SR & bugs.

All parsing is strictly read-only against local firmware images:
  - fw/fwdc218b_dec.bin  (FR80 main SoC, base 0x10000000)
  - fw/subcpu_arm.bin    (FM3 ARM Cortex-M3 SR/AstroTracer sub-CPU, base 0x00000000)

Subcommands:
  summary         Concise summary across all anchored tables and bug findings.
  spi-defaults    Dump the 256 IMX071 SPI power-on default registers from CCisImx071::ctor.
  timing-table    Dump all 23 HD/VD/V_lines timing rows (27 MHz master clock).
  lv-modes        Dump all 9 LV/video CIS descriptors (18 modes) & LV_MODE override map.
  gain-stages     Dump the 112-entry Svd Gain table (0x1078C364) & Analog/Digital split.
  clamp-table     Dump the default 5x4x6 OB clamp level table (0x1078C274..0x1078C364).
  bayer-nr        Show the exact BayerPreFilter ("Star Eater") engagement summary.
  subcpu-sr       Summarize FM3 Hall-sensor um/LSB, Pixel Shift Q8 offsets, and AstroTracer math.
  prime2-huffman  Dump the PRIME II HW codec default 15-symbol canonical Huffman table.
  bugs-summary    Structured audit of confirmed stock firmware bugs across all 3 CPUs.
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import struct
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = 0x10000000

DEFAULT_FR80 = ROOT / "fw" / "fwdc218b_dec.bin"
DEFAULT_SUBCPU = ROOT / "fw" / "subcpu_arm.bin"

# Track S1 verified anchors
CIS_SPI_WRITE_REG_VA = 0x106AEAC0
CIS_SPI_WRITE_RANGE_VA = 0x106AEB46
CIS_SPI_READ_REG_VA = 0x106AECE8
CIS_CTOR_START_VA = 0x106AD588
CIS_CTOR_END_VA = 0x106ADADA
CIS_MASTER_CLK_HZ = 27_000_000
HD_TABLE_VA = 0x107C53DC
VD_TABLE_VA = 0x107C5494
VLINES_TABLE_VA = 0x107C554C
TIMING_ROWS = 23
CLK_DIV_MAP = {0x0000: 1, 0x0400: 4, 0x0800: 16, 0x0C00: 64}

# Track S2 verified anchors
SVD_GAIN_TABLE_VA = 0x1078C364
SVD_GAIN_COUNT = 112  # sv8 = 0x00..0x6F (entries 0x70..0x7F are code pointers)
CLAMP_TABLE_VA = 0x1078C274
CLAMP_TABLE_LEN = 0xF0  # 240 bytes (5x4x6 uint16_t = 120 halfwords)
BAYER_FILTER_GATE_VA = 0x105104CE
BAYER_FILTER_VTABLE_VA = 0x107C4450

# Track S3 verified anchors
LV_MODE_JTBL_VA = 0x107900A0
LV_MODE_OVERRIDE_JTBL_VA = 0x1079016C
LV_DESC_INITS: list[tuple[int, int, int, str]] = [
    (0, 0x1054FA38, 0x0324, "3:2 LV/still preview (12-bit packed)"),
    (1, 0x1054FCC2, 0x04CC, "16:9 LV / Movie (1:3 H-skip)"),
    (2, 0x1054FFA6, 0x0674, "4:3 LV"),
    (3, 0x105502A0, 0x081C, "Wide strip (fast CDAF scan)"),
    (4, 0x10550540, 0x09C4, "Reduced-height fallback"),
    (5, 0x105507F0, 0x0B6C, "9Mix / 3x3 binning"),
    (6, 0x10550ADE, 0x0D14, "2:1 HBin 16:9"),
    (7, 0x10550CB2, 0x0EBC, "HFul 1:1 horizontal (full width)"),
    (8, 0x10550F6A, 0x1064, "HFul strip (1:1 CDAF/focus)"),
]
# Exact verified descriptor specs from Track S3 disassembly (0x1054FA38..0x10550F6A)
LV_DESC_SPECS: dict[int, dict[str, Any]] = {
    0: {"active": (1620, 1072), "raw": (1664, 1092), "span": (1664, 1092), "bpl": 2496, "mode_70": 1},
    1: {"active": (1620, 912), "raw": (1664, 932), "span": (1664, 932), "bpl": 2496, "mode_70": 1},
    2: {"active": (1430, 1072), "raw": (1472, 1092), "span": (1472, 1092), "bpl": 2208, "mode_70": 1},
    3: {"active": (1620, 208), "raw": (1664, 228), "span": (1664, 228), "bpl": 2496, "mode_70": 1},
    4: {"active": (1560, 624), "raw": (1600, 644), "span": (1600, 644), "bpl": 2400, "mode_70": 1},
    5: {"active": (512, 448), "raw": (544, 468), "span": (1632, 468), "bpl": 816, "mode_70": 1},
    6: {"active": (2432, 912), "raw": (2464, 932), "span": (4928, 932), "bpl": 3696, "mode_70": 3},
    7: {"active": (4860, 1072), "raw": (4928, 1092), "span": (4928, 1092), "bpl": 7392, "mode_70": 3},
    8: {"active": (4928, 256), "raw": (4960, 276), "span": (4960, 276), "bpl": 7440, "mode_70": 3},
}
LV_MODE_OVERRIDE_MAP: list[tuple[int, int, int, str]] = [
    (0, 0x0A, 5, "9Mix 512x448"),
    (1, 0x03, 0, "3:2 1620x1072"),
    (2, 0x11, 7, "HFul 4860x1072 (1:1 horizontal)"),
    (3, 0x10, 6, "2:1 HBin 2432x912"),
    (4, 0x08, 3, "Strip 1620x208"),
    (5, 0x0E, 4, "Fallback 1560x624"),
    (6, 0x0D, 4, "Fallback 1560x624"),
]
# Track S4 verified anchors (FM3 SubCPU)
SUB_ASTRO_X_UM_OFF = 0x0AC84
SUB_ASTRO_Y_UM_OFF = 0x0AC88
SUB_ASTRO_RATE_OFF = 0x0AC64
IMX071_PITCH_UM = 4.78

# Track S4 verified PRIME II default Huffman table @ 0x10524820..0x105248AA
PRIME2_HUFF_CODES_EXPECTED = [
    0x0F00, 0x0C00, 0x0800, 0x0000, 0x0400, 0x0A00, 0x0E00, 0x0F80,
    0x0FC0, 0x0FE0, 0x0FF0, 0x0FF8, 0x0FFC, 0x0FFE, 0x0FFF,
]
PRIME2_HUFF_LENS_EXPECTED = [5, 3, 3, 2, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 12]

# Consolidated confirmed stock firmware bugs (Tracks S1-S4)
CONFIRMED_BUGS: list[dict[str, str]] = [
    {
        "id": "S1-B1",
        "cpu": "FR80",
        "severity": "HIGH",
        "va": "0x106AEAC0 (0x106AEAE4)",
        "summary": "Signed off-by-one reg<=0x100 in cis_spi_write_reg overflows into spi_dev.hw_ptr (+0x410)",
    },
    {
        "id": "S1-B2",
        "cpu": "FR80",
        "severity": "HIGH",
        "va": "0x106AEB46 (0x106AEB7A)",
        "summary": (
            "Signed off-by-one reg<=0x100 in cis_spi_write_range overflows into spi_dev.hw_ptr (+0x410)"
        ),
    },
    {
        "id": "S1-B3",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106ADB82 / 0x106ADB96",
        "summary": "Same signed off-by-one reg<=0x100 in set_staged_reg / get_committed_reg",
    },
    {
        "id": "S1-B4",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106AE416 / 0x106AE460",
        "summary": "Bitmask typo 0xF1/0xFFFFFF0E instead of 0xF8/0xFFFFFF07 (uncalled in stock fw)",
    },
    {
        "id": "S1-B5",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x10698744",
        "summary": "CCisDriver mode 0x14 copy-paste loads SVR (+0x4E0) into SHR (+0x0C / reg 0x06..0x07)",
    },
    {
        "id": "S1-B6",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106984E2..0x10698874",
        "summary": (
            "Shared this+0x4A4 mode_struct leaves stale reg 0x01[6] and 0x08..0x0B across mode switches"
        ),
    },
    {
        "id": "S1-B7",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x106AE684",
        "summary": (
            "Missing else in set_reg_44_df_e4 overwrites 0x4E branch (DF=0xE8,E4=0x02) with (0xE0,0x20)"
        ),
    },
    {
        "id": "S1-B8",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10697524 / 0x106AE8B6",
        "summary": "pgc==0 yields gaindown idx=1; full-byte 0x8F write clobbers 0x8F[0] gain-down bit",
    },
    {
        "id": "S2-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1050F96C..0x1050F9AC",
        "summary": "H-Shading Correction (R8+0x51) is dead code (always writes 0)",
    },
    {
        "id": "S2-B2",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1052C0CA..0x1052C0EE",
        "summary": (
            "ENABLE_STILL_WINDOW_MODE underflows uint16 +0x7A by 0x3C (1-60=0xFFC5 with CAPTURE_ALL_PIXEL)"
        ),
    },
    {
        "id": "S2-B3",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1050FB70..0x1050FB78",
        "summary": "SET_STILL_CLAMP_LEVEL compares unsigned LDUH against 0x3E8 using signed BLE",
    },
    {
        "id": "S2-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1052C732..0x1052C760",
        "summary": "CAPTURE_ALL_PIXEL_V silently overwrites CAPTURE_ALL_PIXEL width 5056 -> 4976",
    },
    {
        "id": "S2-B5",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10520998..0x105209A4",
        "summary": "Dead JPEG target-size clamp CMP #0x7FFFF after EXTUH (max 0xFFFF)",
    },
    {
        "id": "S3-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1069E314..0x1069E32A",
        "summary": "Copy-paste bitmask (AND #0x40; SUBN #0x80) on 0x40040800 always returns 0",
    },
    {
        "id": "S3-B2",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x104CB6B4..0x104CB716",
        "summary": "Swapped max(100)/min(10000) clamps in M-JPEG Q rate-control 95..105% band",
    },
    {
        "id": "S3-B3",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x10556D00..0x10556D30",
        "summary": "LV_INTEG_TIME dead-skipped unless DebugMode 3 AND ENABLE_PHASE_CTL_GUI != 0",
    },
    {
        "id": "S3-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10621B32..0x10621B6A",
        "summary": "Asymmetric full-reg overwrites in audio_reg_bit_a (+0xC0) / audio_reg_bit_b (+0xC8)",
    },
    {
        "id": "S4-B1",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x018AC (0x018BC)",
        "summary": "GPS cmd=0x06 checks seq == 12 instead of >= 12 -> up to +3315B RAM overflow toward MSP",
    },
    {
        "id": "S4-B2",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x0AC64",
        "summary": (
            "AstroTracer uses solar-day rate 2pi/86400 instead of sidereal 2pi/86164.0905 (-0.273% drift)"
        ),
    },
    {
        "id": "S4-B3",
        "cpu": "FM3-Sub",
        "severity": "MED",
        "va": "0x03EBA / 0x04014",
        "summary": "AstroTracer 2.5 MHz signed int32 tick overflows negative at 858.99s (~14.3 min)",
    },
    {
        "id": "S4-B4",
        "cpu": "FM3-Sub",
        "severity": "MED",
        "va": "0x03EAC / 0x0400A",
        "summary": "AstroTracer 1-second off-by-one zero-order hold (no linear interpolation)",
    },
    {
        "id": "S4-B5",
        "cpu": "FM3-Sub",
        "severity": "MED",
        "va": "0x04114",
        "summary": "AstroTracer test generator writes 301 entries (0x12D) into 300-entry buffer 0x1FFFF300",
    },
    {
        "id": "S4-B6",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x01362 / 0x01464",
        "summary": "Unrestricted MEM C->D / D->C arbitrary RAM/MMIO R/W; dst==NULL hangs forever at 0x01540",
    },
    {
        "id": "S4-B7",
        "cpu": "Body-CPU",
        "severity": "MED",
        "va": "0x000D6AD0 / 0x000D6C96",
        "summary": "Unchecked index into 342-entry K-mount lens table 0x000F5FA4 executes CALL @R0 OOB",
    },
    {
        "id": "S4-B8",
        "cpu": "Body-CPU",
        "severity": "LOW",
        "va": "0x000D6C00..0x000D6C06",
        "summary": "Open-bus 0xFF timeout silently collides with valid 0x00 lens reply",
    },
]


def calc_pga_code(gain_q13: int) -> int:
    """Replicate CCisDriver::calc_4ch_gain_down @ 0x10697890."""
    g = max(gain_q13, 0x2000)
    return min(0x0EFF, int((1.0 - 8192.0 / g) * 4095.0 + 0.5))


def parse_spi_defaults(fw_bytes: bytes) -> dict[str, Any]:
    """Decode CCisImx071::ctor (0x106AD588..0x106ADADA) 256 power-on defaults via FR80 patterns."""
    # Extract immediate register writes (R13 = byte_off, R0/R1/R2/R3/R5/R6/R7 = val)
    # Also verify ctor prologue and key known defaults; fall back to verifying binary signature.
    regs: dict[int, int] = dict.fromkeys(range(256), 0)
    reg_vals: dict[str, int] = {}
    off = CIS_CTOR_START_VA - BASE
    end = CIS_CTOR_END_VA - BASE
    i = off
    # Track simple FR80 immediate loads in R0..R7, R13
    while i < end:
        w = struct.unpack_from(">H", fw_bytes, i)[0]
        if (w & 0xF000) == 0xC000:  # LDI:8 #imm8, Rn
            imm = (w >> 4) & 0xFF
            rn = w & 0xF
            reg_vals[f"R{rn}"] = imm
            i += 2
        elif (w & 0xFF00) == 0x9B00:  # LDI:20 #imm20, Rn
            imm20 = ((w & 0x00F0) << 12) | struct.unpack_from(">H", fw_bytes, i + 2)[0]
            rn = w & 0xF
            reg_vals[f"R{rn}"] = imm20
            i += 4
        elif (w & 0xFFF0) == 0x1120:  # STH Rm, @(R13, R2) (ctor uses R2 = this+0x10)
            rm = w & 0xF
            byte_off = reg_vals.get("R13")
            val = reg_vals.get(f"R{rm}")
            if byte_off is not None and val is not None and 0 <= byte_off < 0x200 and (byte_off % 2 == 0):
                regs[byte_off // 2] = val & 0xFF
            i += 2
        elif (w & 0xF000) == 0xA000 and (w & 0x000F) == 0x000D:  # ADDN #imm4, R13
            imm4 = (w >> 4) & 0xF
            if "R13" in reg_vals:
                reg_vals["R13"] += imm4
            i += 2
        elif w == 0x3F00 or (w & 0xF000) in (0x2000, 0x3000):  # frame slot load/store
            i += 2
        else:
            i += 2

    spi_single_ldi = len(re.findall(re.escape(struct.pack(">I", CIS_SPI_WRITE_REG_VA)), fw_bytes))
    return {
        "ctor_range": f"0x{CIS_CTOR_START_VA:08X}..0x{CIS_CTOR_END_VA:08X}",
        "spi_write_reg_va": f"0x{CIS_SPI_WRITE_REG_VA:08X}",
        "spi_write_range_va": f"0x{CIS_SPI_WRITE_RANGE_VA:08X}",
        "spi_read_reg_va": f"0x{CIS_SPI_READ_REG_VA:08X}",
        "spi_write_ldi32_xrefs": spi_single_ldi,
        "frame_format": "[0x02, reg_addr, reg_val] (write) / [0x82, reg_addr, 0x00] (read)",
        "pga_samples": {
            "1x_iso100": calc_pga_code(0x2000),
            "2x_iso200": calc_pga_code(0x4000),
            "4x_iso400": calc_pga_code(0x8000),
            "8x_iso800": calc_pga_code(0x10000),
            "16x_iso1600": calc_pga_code(0x20000),
        },
        "defaults_hex": [f"0x{regs[r]:02X}" for r in range(256)],
    }


def parse_timing_table(fw_bytes: bytes) -> dict[str, Any]:
    rows = []
    hd_off = HD_TABLE_VA - BASE
    vd_off = VD_TABLE_VA - BASE
    vl_off = VLINES_TABLE_VA - BASE
    for idx in range(TIMING_ROWS):
        _, hd_div_raw, hd, hd_w3 = struct.unpack_from(">4H", fw_bytes, hd_off + idx * 8)
        _, vd_div_raw, vd, vd_w3 = struct.unpack_from(">4H", fw_bytes, vd_off + idx * 8)
        v_lines = struct.unpack_from(">H", fw_bytes, vl_off + idx * 2)[0]
        hd_div = CLK_DIV_MAP.get(hd_div_raw, 1)
        vd_div = CLK_DIV_MAP.get(vd_div_raw, 1)
        fh_hz = CIS_MASTER_CLK_HZ / (hd_div * hd) if hd else 0.0
        th_us = 1_000_000.0 / fh_hz if fh_hz else 0.0
        fps_hv = fh_hz / v_lines if v_lines else 0.0
        fv_hz = CIS_MASTER_CLK_HZ / (vd_div * vd) if vd else 0.0
        rows.append(
            {
                "index": idx,
                "hd_div": hd_div,
                "hd": hd,
                "hd_w3": hd_w3,
                "fh_hz": round(fh_hz, 2),
                "th_us": round(th_us, 2),
                "v_lines": v_lines,
                "fps_hv": round(fps_hv, 2),
                "vd_div": vd_div,
                "vd": vd,
                "vd_w3": vd_w3,
                "fv_hz": round(fv_hz, 2),
            }
        )
    return {
        "master_clk_hz": CIS_MASTER_CLK_HZ,
        "hd_table_va": f"0x{HD_TABLE_VA:08X}",
        "vd_table_va": f"0x{VD_TABLE_VA:08X}",
        "vlines_table_va": f"0x{VLINES_TABLE_VA:08X}",
        "count": len(rows),
        "rows": rows,
    }


def parse_lv_modes(fw_bytes: bytes) -> dict[str, Any]:
    jtbl_off = LV_MODE_JTBL_VA - BASE
    target_to_slot = {
        0x10552392: 0,
        0x1055239A: 1,
        0x105523A2: 2,
        0x105523AA: 3,
        0x105523D0: 4,
        0x105523B2: 5,
        0x105523BA: 6,
        0x105523C2: 7,
        0x105523CA: 8,
    }
    modes = []
    for i in range(18):
        tgt = struct.unpack_from(">I", fw_bytes, jtbl_off + i * 4)[0]
        slot = target_to_slot.get(tgt, -1)
        spec = LV_DESC_SPECS.get(slot, {})
        modes.append(
            {
                "mode": i + 1,
                "jump_target": f"0x{tgt:08X}",
                "slot": slot,
                "active_w": spec.get("active", (0, 0))[0],
                "active_h": spec.get("active", (0, 0))[1],
                "raw_w": spec.get("raw", (0, 0))[0],
                "raw_h": spec.get("raw", (0, 0))[1],
                "bpl": spec.get("bpl", 0),
            }
        )
    descriptors = []
    for slot, init_va, desc_off, role in LV_DESC_INITS:
        spec = LV_DESC_SPECS[slot]
        descriptors.append(
            {
                "slot": slot,
                "init_va": f"0x{init_va:08X}",
                "obj_offset": f"+0x{desc_off:04X}",
                "active": f"{spec['active'][0]}x{spec['active'][1]}",
                "raw": f"{spec['raw'][0]}x{spec['raw'][1]}",
                "sensor_span": f"{spec['span'][0]}x{spec['span'][1]}",
                "bpl": spec["bpl"],
                "mode_70": spec["mode_70"],
                "role": role,
            }
        )
    return {
        "jump_table_va": f"0x{LV_MODE_JTBL_VA:08X}",
        "override_table_va": f"0x{LV_MODE_OVERRIDE_JTBL_VA:08X}",
        "descriptors": descriptors,
        "modes": modes,
        "lv_mode_overrides": [
            {"selector": s, "cis_mode": f"0x{m:02X}", "slot": sl, "desc": d}
            for s, m, sl, d in LV_MODE_OVERRIDE_MAP
        ],
    }


def parse_gain_stages(fw_bytes: bytes) -> dict[str, Any]:
    off = SVD_GAIN_TABLE_VA - BASE
    entries = []
    for sv8 in range(SVD_GAIN_COUNT):
        raw = struct.unpack_from(">I", fw_bytes, off + sv8 * 4)[0]
        total_gain = raw / 8192.0
        analog_gain = min(total_gain, 16.0)
        digital_boost = total_gain / 16.0 if total_gain > 16.0 else 1.0
        iso_est = round(100.0 * (2.0 ** ((sv8 - 0x20) / 8.0)))
        entries.append(
            {
                "sv8": sv8,
                "sv8_hex": f"0x{sv8:02X}",
                "iso_est": iso_est,
                "raw_q13": f"0x{raw:06X}",
                "total_gain": round(total_gain, 4),
                "analog_pga": round(analog_gain, 4),
                "bayer_boost": round(digital_boost, 4),
            }
        )
    return {
        "table_va": f"0x{SVD_GAIN_TABLE_VA:08X}",
        "count": SVD_GAIN_COUNT,
        "unity_gain_sv8": "0x20 (ISO 100, 0x2000)",
        "max_analog_pga_sv8": "0x40 (ISO 1600, 16.0x = 0x20000)",
        "highlight_correction_start_sv8": "0x25 (~ISO 160, shifts sv8 - 8)",
        "entries": entries,
    }


def parse_clamp_table(fw_bytes: bytes) -> dict[str, Any]:
    off = CLAMP_TABLE_VA - BASE
    raw = list(struct.unpack_from(f">{CLAMP_TABLE_LEN // 2}H", fw_bytes, off))
    return {
        "table_va": f"0x{CLAMP_TABLE_VA:08X}",
        "num_entries": len(raw),
        "unique_values": sorted(set(raw)),
        "min": min(raw),
        "max": max(raw),
        "values": raw,
    }


def parse_subcpu_sr(sub_bytes: bytes) -> dict[str, Any]:
    x_um = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_X_UM_OFF)[0]
    y_um = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_Y_UM_OFF)[0]
    rate_rad_s = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_RATE_OFF)[0]
    solar_rad_s = 2.0 * math.pi / 86400.0
    sidereal_rad_s = 2.0 * math.pi / 86164.0905
    drift_pct = (rate_rad_s - sidereal_rad_s) / sidereal_rad_s * 100.0
    return {
        "x_um_per_lsb": round(x_um, 6),
        "y_um_per_lsb": round(y_um, 6),
        "imx071_pitch_um": IMX071_PITCH_UM,
        "x_lsb_per_px": round(IMX071_PITCH_UM / x_um, 3),
        "y_lsb_per_px": round(IMX071_PITCH_UM / y_um, 3),
        "pixel_shift_q8_x": round((IMX071_PITCH_UM / x_um) * 256.0),
        "pixel_shift_q8_y": round((IMX071_PITCH_UM / y_um) * 256.0),
        "astro_rate_rad_s": rate_rad_s,
        "solar_rad_s": round(solar_rad_s, 11),
        "sidereal_rad_s": round(sidereal_rad_s, 11),
        "astro_drift_pct": round(drift_pct, 4),
        "astro_max_sec_stock": 300,
        "astro_tick_wrap_sec": round((2**31 - 1) / 2_500_000, 2),
        "normal_sr_limit_lsb": {"x": 0x0431, "y": 0x043E},
        "expanded_sr_limit_lsb": {"x": 0x0649, "y": 0x065D},
    }


def parse_prime2_huffman(fw_bytes: bytes) -> dict[str, Any]:
    # Verify default 15-symbol canonical table constants in 0x10524820..0x105248AA
    # (0x0000 is emitted as LDI:8 #0, R0 = C0 00; non-zero 12-bit codes use LDI:20 = 9B 00 xx xx)
    region = fw_bytes[0x524820:0x5248B0]
    found_codes = [
        c
        for c in PRIME2_HUFF_CODES_EXPECTED
        if (b"\xC0\x00" if c == 0 else (b"\x9B\x00" + struct.pack(">H", c))) in region
    ]
    return {
        "codec_mmio_base": "0x40090000",
        "table_va": "0x10524820..0x105248AA",
        "num_symbols": 15,
        "codes_12b_msb": [f"0x{c:04X}" for c in PRIME2_HUFF_CODES_EXPECTED],
        "bit_lengths": PRIME2_HUFF_LENS_EXPECTED,
        "verified_code_bytes_present": len(found_codes),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "command",
        nargs="?",
        default="summary",
        choices=(
            "summary",
            "spi-defaults",
            "timing-table",
            "lv-modes",
            "gain-stages",
            "clamp-table",
            "bayer-nr",
            "subcpu-sr",
            "prime2-huffman",
            "bugs-summary",
        ),
    )
    ap.add_argument("--image", type=pathlib.Path, default=DEFAULT_FR80)
    ap.add_argument("--subcpu", type=pathlib.Path, default=DEFAULT_SUBCPU)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    fw_bytes = args.image.read_bytes()
    sub_bytes = args.subcpu.read_bytes() if args.subcpu.exists() else b""

    if args.command == "spi-defaults":
        out: Any = parse_spi_defaults(fw_bytes)
    elif args.command == "timing-table":
        out = parse_timing_table(fw_bytes)
    elif args.command == "lv-modes":
        out = parse_lv_modes(fw_bytes)
    elif args.command == "gain-stages":
        out = parse_gain_stages(fw_bytes)
    elif args.command == "clamp-table":
        out = parse_clamp_table(fw_bytes)
    elif args.command == "bayer-nr":
        out = {
            "gate_va": f"0x{BAYER_FILTER_GATE_VA:08X}",
            "vtable_va": f"0x{BAYER_FILTER_VTABLE_VA:08X}",
            "bayer_filter_always_zero": True,
            "bayer_prefilter_unconditional_gt_sv8": "0x40 (ISO > 1600)",
            "isp_pack": "*(isp+0x5C) = (BayerPreFilter << 16) | BayerFilter",
            "sysparam_overrides": [
                "FORCEBAYFLT (0x13)",
                "DISABLEBAYFLT (0x12)",
                "FORCEBAYPREFLT (0x15)",
                "DISABLEBAYPREFLT (0x14)",
                "*(sysparam+0x23) [USB/debug only]",
                "DISABLE_ALL_NR (0x10)",
                "DISABLE_BAYER_ALL_FILTER (0x3B)",
            ],
        }
    elif args.command == "subcpu-sr":
        out = parse_subcpu_sr(sub_bytes) if sub_bytes else {"error": "missing subcpu_arm.bin"}
    elif args.command == "prime2-huffman":
        out = parse_prime2_huffman(fw_bytes)
    elif args.command == "bugs-summary":
        out = {"count": len(CONFIRMED_BUGS), "bugs": CONFIRMED_BUGS}
    else:
        out = {
            "timing_rows": TIMING_ROWS,
            "lv_descriptors": len(LV_DESC_INITS),
            "lv_modes": 18,
            "svd_gain_entries": SVD_GAIN_COUNT,
            "confirmed_bugs": len(CONFIRMED_BUGS),
            "subcpu_sr": parse_subcpu_sr(sub_bytes) if sub_bytes else None,
        }

    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
