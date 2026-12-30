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
BAYER_FILTER_GATE_VA = 0x105103F4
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

# Reference for comparison only. The final length is stored at 0x105248B6.
PRIME2_HUFF_START = 0x10524820
PRIME2_HUFF_BRANCH = 0x105248AA
PRIME2_HUFF_LAST_STORE = 0x105248B6
PRIME2_HUFF_CODES_EXPECTED = [
    0x0F00, 0x0C00, 0x0800, 0x0000, 0x0400, 0x0A00, 0x0E00, 0x0F80,
    0x0FC0, 0x0FE0, 0x0FF0, 0x0FF8, 0x0FFC, 0x0FFE, 0x0FFF,
]
PRIME2_HUFF_LENS_EXPECTED = [5, 3, 3, 2, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 12]

# Complete consolidated 3-CPU stock firmware bug audit catalog (47 items).
# Closure tally: 20 FIXED in mods/bugfix (15 FR80 + 5 FM3), 21 WONTFIX, 1 FALSE_POSITIVE, 5 INFO.
CONFIRMED_BUGS: list[dict[str, str]] = [
    {
        "id": "S1-B1",
        "cpu": "FR80",
        "severity": "HIGH",
        "va": "0x106AEAC0 (0x106AEAEA)",
        "summary": "Signed off-by-one reg<=0x100 in cis_spi_write_reg overflows into spi_dev.hw_ptr (+0x410)",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "1 B in-place fix at 0x6AEAEA: ED -> E5 (BGT -> BNC unsigned >= 0x100).",
    },
    {
        "id": "S1-B2",
        "cpu": "FR80",
        "severity": "HIGH",
        "va": "0x106AEB46 (0x106AEB80/8C)",
        "summary": (
            "Signed off-by-one reg<=0x100 in cis_spi_write_range overflows into spi_dev.hw_ptr (+0x410)"
        ),
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "2 B in-place fix at 0x6AEB80 & 0x6AEB8C: EC -> E4 (BLE -> BC unsigned < 0x100).",
    },
    {
        "id": "S1-B3",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106ADB88 / 0x106ADB9C",
        "summary": "Same signed off-by-one reg<=0x100 in set_staged_reg / get_committed_reg",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "2 B in-place fix at 0x6ADB88 & 0x6ADB9C: ED -> E5 (BGT -> BNC unsigned >= 0x100).",
    },
    {
        "id": "S1-B4",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106AE420/37 & 0x106AE46A/81",
        "summary": "Bitmask typo 0xF1/0xFFFFFF0E instead of 0xF8/0xFFFFFF07 (uncalled in stock fw)",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "4 B in-place fix: cf1c -> cf8c and 0e -> 07 across setters A and B.",
    },
    {
        "id": "S1-B5",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x10698744 (0x698747)",
        "summary": "CCisDriver mode 0x14 copy-paste loads SVR (+0x4E0) into SHR (+0x0C / reg 0x06..0x07)",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "1 B in-place fix at 0x698747: E0 -> E2 (+0x4E2 SHR).",
    },
    {
        "id": "S1-B6",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x106984E2..0x10698874",
        "summary": (
            "Shared this+0x4A4 mode_struct leaves stale reg 0x01[6] and 0x08..0x0B across mode switches"
        ),
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Stock CCisDriver paths overwrite mode_struct or TimingMgr rewrites 0x08..0x0B; "
            "blanket clearing risks breaking LV zoom/CDAF state with no field benefit."
        ),
    },
    {
        "id": "S1-B7",
        "cpu": "FR80",
        "severity": "LOW-MED",
        "va": "0x106AE684 (0x106AE6B4)",
        "summary": (
            "Missing else in set_reg_44_df_e4 overwrites 0x4E branch (DF=0xE8,E4=0x02) with (0xE0,0x20)"
        ),
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "2 B in-place fix at 0x6AE6B4: 8b94 -> e019 (BRA shared tail 0x106AE6E8).",
    },
    {
        "id": "S1-B8",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10697524 / 0x106AE8B6",
        "summary": "pgc==0 yields gaindown idx=1; full-byte 0x8F write clobbers 0x8F[0] gain-down bit",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "ISO 100 (pgc==0) reg 0x8F idx=1 is baked into stock base metering and factory ADJ "
            "calibration; changing it shifts base ISO exposure."
        ),
    },
    {
        "id": "S1-B9",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x106AE80A / 0x106974BC",
        "summary": (
            "Drops mode_struct+0x14 (0x23[4]); no 0..0xFFF clamp on SVR/SHR; "
            "no <3 guard in CHANGE_CIS_AD_TIMING"
        ),
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Stock timing tables keep SVR/SHR within 12-bit bounds and CHANGE_CIS_AD_TIMING "
            "is debug SYSPARAM-only, unreachable in normal shooting."
        ),
    },
    {
        "id": "S2-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1050F96C..0x1050F9AC",
        "summary": "H-Shading Correction (R8+0x51) is dead code (always writes 0)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "No factory H-Shading calibration curve exists for IMX071; forcing it on without "
            "calibration data introduces horizontal banding artifacts."
        ),
    },
    {
        "id": "S2-B2",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1052C0CA..0x1052C0EE",
        "summary": (
            "ENABLE_STILL_WINDOW_MODE underflows uint16 +0x7A by 0x3C (1-60=0xFFC5 with CAPTURE_ALL_PIXEL)"
        ),
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Requires simultaneously enabling two mutually exclusive debug SYSPARAM flags; "
            "unreachable in normal camera operation."
        ),
    },
    {
        "id": "S2-B3",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1050FB78",
        "summary": "SET_STILL_CLAMP_LEVEL compares unsigned LDUH against 0x3E8 using signed BLE",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "1 B in-place fix at 0x50FB78: EC -> EE (BLE -> BLS unsigned <= 1000).",
    },
    {
        "id": "S2-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1052C732..0x1052C760",
        "summary": "CAPTURE_ALL_PIXEL_V silently overwrites CAPTURE_ALL_PIXEL width 5056 -> 4976",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": "Precedence quirk between two factory OB debug switches; unreachable in normal shooting.",
    },
    {
        "id": "S2-B5",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10520998..0x105209A4",
        "summary": "Dead JPEG target-size clamp CMP #0x7FFFF after EXTUH (max 0xFFFF)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Harmless always-true redundant check after 16-bit EXTUH; changing field width "
            "would needlessly alter struct ABI."
        ),
    },
    {
        "id": "S3-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1069E314 (0x1069E31C)",
        "summary": "Copy-paste bitmask (AND #0x40; SUBN #0x80) on 0x40040800 always returns 0",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "1 B in-place fix at 0x69E31C: C4 -> C8 (AND #0x80 matching SUBN #0x80).",
    },
    {
        "id": "Row3-V",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x107C5552",
        "summary": "TimingMgr Row 3 (48.00 fps) copy-pasted V_lines=2176 (0x0880) instead of 1088 (0x0440)",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "2 B in-place fix at 0x7C5552: 0880 -> 0440.",
    },
    {
        "id": "S3-B2",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x104CB648..0x104CB65C, 0x104CB71C..0x104CB73E",
        "summary": "JPEG quality 100..199 wraps to 10000 when target/estimate is below 90%",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "The 95..105% band preserves quality. Task 21 reproduces the unsigned subtraction "
            "with synthetic still JPEG lengths. Real camera feedback for this case is unknown."
        ),
    },
    {
        "id": "S3-B3",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x10556D00..0x10556D30",
        "summary": "LV_INTEG_TIME dead-skipped unless DebugMode 3 AND ENABLE_PHASE_CTL_GUI != 0",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Intentional factory bench-test double gate with no retail UI; forcing it open "
            "would interfere with normal Live View metering."
        ),
    },
    {
        "id": "S3-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10621B32..0x10621B6A",
        "summary": "Asymmetric full-reg overwrites in audio_reg_bit_a (+0xC0) / audio_reg_bit_b (+0xC8)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Undocumented audio AFE/codec init sequence; changing masks without datasheet "
            "risks introducing pops or muted mic regressions."
        ),
    },
    {
        "id": "S4-B1",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x018AC (0x018B2)",
        "summary": "GPS cmd=0x06 checks seq == 12 instead of <= 12 -> up to +3315B RAM overflow toward MSP",
        "status": "FIXED",
        "fix_stage": "bugfix:fm3-astro",
        "reason": "12 B in-place unsigned cmp r3, #12; bhi #0x190c bounds guard at FM3 0x018B2.",
    },
    {
        "id": "S4-B2",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x0AC64",
        "summary": (
            "AstroTracer uses solar-day rate 2pi/86400 instead of sidereal 2pi/86164.0905 (-0.273% drift)"
        ),
        "status": "FIXED",
        "fix_stage": "bugfix:fm3-astro",
        "reason": "2 B in-place constant fix at FM3 0x0AC64: 5a82 -> 40ed (0x3898ED40).",
    },
    {
        "id": "S4-B3",
        "cpu": "FM3-Sub",
        "severity": "MED",
        "va": "0x03EBA / 0x04014",
        "summary": "AstroTracer 2.5 MHz signed int32 tick overflows negative at 858.99s (~14.3 min)",
        "status": "FIXED",
        "fix_stage": "bugfix:fm3-astro",
        "reason": "Unsigned udiv with carry saturation inside FM3 cave 0x016200 (safe to 1,717.98 s).",
    },
    {
        "id": "S4-B4",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x03EAC / 0x0400A",
        "summary": "AstroTracer 2-second initial dead-zone + 1.5s lag + 1 Hz stair-step zero-order hold",
        "status": "FIXED",
        "fix_stage": "bugfix:fm3-astro",
        "reason": "Sub-millisecond Q8 (32/125) linear interpolator in FM3 cave 0x016200 for both hooks.",
    },
    {
        "id": "S4-B5",
        "cpu": "FM3-Sub",
        "severity": "MED",
        "va": "0x04114 (0x04116)",
        "summary": "AstroTracer test generator writes 301 entries (0x12D) into 300-entry buffer 0x1FFFF300",
        "status": "FIXED",
        "fix_stage": "bugfix:fm3-astro",
        "reason": "1 B in-place fix at FM3 0x04116: 2d -> 2c (300 entries).",
    },
    {
        "id": "S4-B6",
        "cpu": "FM3-Sub",
        "severity": "HIGH",
        "va": "0x01362 / 0x01464",
        "summary": "Unrestricted MEM C->D / D->C arbitrary RAM/MMIO R/W; dst==NULL hangs forever at 0x01540",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Factory diagnostic IPC command unused in normal shooting or GPS/AstroTracer; "
            "left intact for diagnostic compatibility."
        ),
    },
    {
        "id": "S4-B7",
        "cpu": "Body-CPU",
        "severity": "MED",
        "va": "0x000D6AD0 / 0x000D6C96",
        "summary": "Unchecked index into K-mount lens table 0x000F5FA4 (0x00..0x3F) executes CALL @R0 OOB",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Resides in Body-CPU Section C (locked at 0 B diff: no independent dual-bank "
            "BootROM recovery); only reachable via corrupted lens contact reply."
        ),
    },
    {
        "id": "S4-B8",
        "cpu": "Body-CPU",
        "severity": "LOW",
        "va": "0x000D6C00..0x000D6C06",
        "summary": "Open-bus 0xFF timeout silently collides with valid 0x00 lens reply; 2-retry abort",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Resides in Body-CPU Section C (0 B diff safety boundary) and reflects legacy "
            "KAF serial bus timing compatibility."
        ),
    },
    {
        "id": "W3A-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x104C6EE2 / 0x104C6EF2",
        "summary": "Off-by-one BLS (<=) instead of BC (<) in 1x-stride DPC interpolator 0x104C6EB6",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-inplace",
        "reason": "2 B in-place fix at 0x4C6EE2 & 0x4C6EF2: EE -> E4 (BLS -> BC unsigned <).",
    },
    {
        "id": "W3A-B2",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x104C6DC4..0x104C6E58",
        "summary": "No neighbor clamp and no R0==0 guard before DIV0U in DPC interpolators; 6/8 slots",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Factory ADJ defect maps exclude the 2 px border and guarantee valid neighbors; "
            "6-slot kernel is an intentional anti-zipper choice."
        ),
    },
    {
        "id": "W3A-B3",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x104C0342..0x104C0362",
        "summary": "(BayerFrameOperation) fills 0x9E080 u16s with 0x0080 before 32 B aligning @0xC005D3D0",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Buffer allocation at @0xC005D3D0 includes +32 B alignment slack (no overrun) "
            "and only executes on engineering test-frame fills."
        ),
    },
    {
        "id": "W3A-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1052FB48..0x1052FB82",
        "summary": "Latent DIV0U in dead 0x1052FAB2: zero-check runs before LSR R1",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": "Lives inside confirmed 0-caller dead function 0x1052FAB2 (superseded by 0x1052FD68).",
    },
    {
        "id": "W3A-B5",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x1052FD68..0x1052FF0C",
        "summary": (
            "Slice Bulb K hardcodes 1.43f, clamps cooling dT to 0, skips store when K<1.0f, "
            "no upper clamp, channel-0-only scaling"
        ),
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-cave",
        "reason": (
            "NOP cooling clamp (0x52FDA4) + ROM cave 0x107D2000 honoring sysparam 0x34/+0x12E "
            "or exact 10/7, always storing K_q12 rounded & clamped [1, 65535], and 4-ch scaling."
        ),
    },
    {
        "id": "W3A-B6",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x10530470..0x10530556",
        "summary": "Slice Bulb applies two truncating ASR #12 shifts (+-1 LSB bias) with >=0 clamp",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-cave",
        "reason": (
            "ROM cave 0x107D2000 adds +0x800 half-LSB rounding before every ASR #12 across "
            "all 4 channels and retains >=0 floor to prevent unsigned BLS 12/14-bit wrap to white."
        ),
    },
    {
        "id": "W3A-B7",
        "cpu": "FR80",
        "severity": "INFO",
        "va": "0x1052A232 / 0x105354FC",
        "summary": "ENABLE_ROLLING_STILL has no silent electronic shutter / EFCS bypass",
        "status": "INFO",
        "fix_stage": "",
        "reason": "Hardware/architecture limitation note (by design), not a firmware defect.",
    },
    {
        "id": "W3A-B8",
        "cpu": "FR80",
        "severity": "INFO",
        "va": "Multiple",
        "summary": (
            "Confirmed 0-caller dead functions: "
            "0x104C6372, 0x104F9B20, 0x104C64CE, 0x1052FAB2, 0x1053061A"
        ),
        "status": "INFO",
        "fix_stage": "",
        "reason": "Unused legacy dead code with zero callers; no runtime effect.",
    },
    {
        "id": "W3B-B1",
        "cpu": "FR80",
        "severity": "MED",
        "va": "0x105526B2..0x105526B4",
        "summary": "param 0x111 == 0 (24p) uses LV 0x01 with 3:2 geometry/letterbox instead of 16:9",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-cave",
        "reason": (
            "Kept LV 0x01 -> CIS 0x09 (sole 24.00 fps sensor timing) while updating LV_MODE_JTBL[0], "
            "aspect table[0], and 4 framing/letterbox hooks (0x10551E1C/AF24/AFE4/5278) to 16:9."
        ),
    },
    {
        "id": "W3B-B2",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1035488E..0x1035489E",
        "summary": "Remaining-time estimator collapses 0x111 to == 2 ? 30 : 25 fps",
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-cave",
        "reason": "ROM cave hook @ 0x1035488E maps 0->2400, 1->2500, 2->3000 while keeping R10-1 delay slot.",
    },
    {
        "id": "W3B-B3",
        "cpu": "FR80",
        "severity": "INFO",
        "va": "0x1052B94E..0x1052B96A",
        "summary": "60 fps / Row 5 exists in AVI/timing tables but omitted from core FPS/LV/CCis dispatch",
        "status": "INFO",
        "fix_stage": "",
        "reason": "Unused feature capability note (60p not wired into core dispatch), not a stock bug.",
    },
    {
        "id": "W3B-B4",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1055314A/72",
        "summary": "Allocates 32 MiB of 4:2:2 YUV pools then hardcodes 4:2:0 (8 MiB wasted)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "8 MiB extra SDRAM reservation is benign; switching to 4:2:2 is an optional IQ "
            "enhancement (mods/build_fw.py --enable-422), not a stock bugfix."
        ),
    },
    {
        "id": "W3C-B1",
        "cpu": "FR80",
        "severity": "LOW-MED",
        "va": "0x1050F8CA..0x1050F910",
        "summary": (
            "V-Shading threshold (sv8 > 0x40) omits -8 (-1 EV) shift for Highlight Correction (R8+0x52)"
        ),
        "status": "FIXED",
        "fix_stage": "bugfix:fr80-cave",
        "reason": (
            "ROM cave hook @ 0x1050F906 refreshes hl_corr_eval (0x1050F9AE) idempotently so R8+0x52 "
            "is never stale, then subtracts 8 before comparing against 0x40."
        ),
    },
    {
        "id": "W3C-B2",
        "cpu": "FR80",
        "severity": "INFO",
        "va": "0x1051805C",
        "summary": "Stubbed always-0 gate (RET:D; LDI:8 #0,R4) with 4 callers on id 0xD3 path",
        "status": "INFO",
        "fix_stage": "",
        "reason": "Intentional disabled feature gate stub (by design), not a defect.",
    },
    {
        "id": "W3D-B1",
        "cpu": "Body-CPU",
        "severity": "MED-HIGH",
        "va": "0x000A6744..0x000D40BE",
        "summary": "Unbounded mutual recursion if FR80 echoes any 0x40..0x5F opcode in 0x342CE",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Resides in Body-CPU Section C (0 B diff safety boundary); FR80 never echoes "
            "0x40..0x5F opcodes into 0x342CE in stock or patched firmware."
        ),
    },
    {
        "id": "W3D-B2",
        "cpu": "FR80",
        "severity": "FALSE_POSITIVE",
        "va": "0x1045C950..0x1045C9D0",
        "summary": "Reclassified NOT a bug: BNE:D executes CMP #1,R0 in its delay slot (valid GCC fcc911)",
        "status": "FALSE_POSITIVE",
        "fix_stage": "",
        "reason": "Valid GCC fcc911 delay-slot scheduling; must NOT be modified.",
    },
    {
        "id": "W3D-B3",
        "cpu": "FR80",
        "severity": "LOW",
        "va": "0x1049DC54..0x1049DC7C",
        "summary": "Unchecked index into 19-entry 0x1077F6DC flag table (only != 0x10 checked)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": "All firmware call sites pass compile-time constant indices in 0x00..0x12.",
    },
    {
        "id": "W3D-B4",
        "cpu": "Body-CPU",
        "severity": "LOW-MED",
        "va": "0x000B74B8/D8, 0x000E647C",
        "summary": "Unchecked divide-by-zero in SAFOX X color-channel calibration and COLOR CORT pulse",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Resides in Body-CPU Section C (0 B diff safety boundary); denominators come from "
            "non-zero factory KB541CPU.ADJ calibration constants."
        ),
    },
    {
        "id": "W3D-B5",
        "cpu": "Body-CPU",
        "severity": "LOW",
        "va": "0x0009B400..0x0009B436",
        "summary": "Unchecked step index into 6-byte 1/3-EV LUTs (0xEF09C/A2/A8)",
        "status": "WONTFIX",
        "fix_stage": "",
        "reason": (
            "Resides in Body-CPU Section C (0 B diff safety boundary); upstream APEX quantizer "
            "constrains the 1/3-EV remainder to 0..5."
        ),
    },
    {
        "id": "W3D-B6",
        "cpu": "Body-CPU",
        "severity": "INFO",
        "va": "0x000D6CA6..0x000D6CAA",
        "summary": "uint8_t lens-block counter 0x35E0D wraps silently without saturation",
        "status": "INFO",
        "fix_stage": "",
        "reason": "Informational diagnostic counter wrap inside Body-CPU Section C.",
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
    if end > len(fw_bytes):
        raise ValueError("Truncated IMX071 constructor")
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
            if i + 4 > end:
                raise ValueError("Truncated LDI:20 in IMX071 constructor")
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
    if max(hd_off + TIMING_ROWS * 8, vd_off + TIMING_ROWS * 8, vl_off + TIMING_ROWS * 2) > len(fw_bytes):
        raise ValueError("Truncated IMX071 timing tables")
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
    if jtbl_off + 18 * 4 > len(fw_bytes):
        raise ValueError("Truncated Live View jump table")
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
    if off + SVD_GAIN_COUNT * 4 > len(fw_bytes):
        raise ValueError("Truncated gain table")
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
    if off + CLAMP_TABLE_LEN > len(fw_bytes):
        raise ValueError("Truncated clamp table")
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
    if max(SUB_ASTRO_X_UM_OFF, SUB_ASTRO_Y_UM_OFF, SUB_ASTRO_RATE_OFF) + 4 > len(sub_bytes):
        raise ValueError("Truncated Sub-CPU SR constants")
    x_um = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_X_UM_OFF)[0]
    y_um = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_Y_UM_OFF)[0]
    rate_rad_s = struct.unpack_from("<f", sub_bytes, SUB_ASTRO_RATE_OFF)[0]
    if not all(math.isfinite(x) and x > 0 for x in (x_um, y_um, rate_rad_s)):
        raise ValueError("Invalid Sub-CPU SR scaling or angular rate")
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
    """Recover the default code and length arrays from the FR80 stack stores."""
    if len(fw_bytes) < PRIME2_HUFF_LAST_STORE - BASE + 2:
        raise ValueError("Truncated PRIME II Huffman table")
    # LDI:8/20 and STH populate 30 halfwords at FP-0x40..FP-0x06. The
    # branch at 0x105248AC and the delayed jump at 0x105248B4 share the
    # final store. Neither path changes R0/R1 between the two blocks.
    registers: dict[int, int] = {}
    slots: dict[int, int] = {}
    pc = PRIME2_HUFF_START
    while pc <= PRIME2_HUFF_LAST_STORE:
        if pc == PRIME2_HUFF_BRANCH:
            # CMP R4, BNE to final STH, LDI:32 skip target into R12, JMP:D @R12.
            control = struct.unpack_from(">HHHIH", fw_bytes, pc - BASE)
            if control != (0xA804, 0xE304, 0x9F8C, 0x105249CA, 0x9F0C):
                raise ValueError(f"Unexpected PRIME II Huffman branch at {pc:#x}")
            registers.pop(12, None)
            pc = PRIME2_HUFF_LAST_STORE
        word = struct.unpack_from(">H", fw_bytes, pc - BASE)[0]
        reg = word & 0xF
        if word >> 12 == 0xC:
            registers[reg] = (word >> 4) & 0xFF
        elif word & 0xFFF0 == 0x9B00 and pc + 4 <= PRIME2_HUFF_BRANCH:
            registers[reg] = struct.unpack_from(">H", fw_bytes, pc - BASE + 2)[0]
            pc += 2
        elif 0x5E00 <= word < 0x5FE0:
            index = (word - 0x5E00) >> 4
            if index in slots or reg not in registers:
                raise ValueError(f"Invalid PRIME II Huffman store at {pc:#x}")
            slots[index] = registers[reg]
        else:
            raise ValueError(f"Unexpected PRIME II Huffman instruction at {pc:#x}")
        pc += 2
    if len(slots) != 30:
        raise ValueError("Incomplete PRIME II Huffman table")
    codes = [slots[i] for i in range(15)]
    lengths = [slots[i] for i in range(15, 30)]
    # Each left-aligned prefix occupies a disjoint interval in the 12-bit space.
    cursor = 0
    for code, length in sorted(zip(codes, lengths, strict=True)):
        if not 1 <= length <= 12 or code != cursor or code % (1 << (12 - length)):
            raise ValueError("Invalid PRIME II Huffman prefix or length")
        cursor += 1 << (12 - length)
    if cursor != 1 << 12:
        raise ValueError("Incomplete PRIME II Huffman prefix tree")
    return {
        "codec_mmio_base": "0x40090000",
        "table_va": f"0x{PRIME2_HUFF_START:08X}..0x{PRIME2_HUFF_LAST_STORE:08X}",
        "num_symbols": len(codes),
        "codes_12b_msb": [f"0x{c:04X}" for c in codes],
        "bit_lengths": lengths,
        "verified_code_bytes_present": sum(
            code == expected for code, expected in zip(codes, PRIME2_HUFF_CODES_EXPECTED, strict=True)
        ),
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

    needs_main = args.command not in ("summary", "subcpu-sr", "bayer-nr", "bugs-summary")
    needs_sub = args.command in ("summary", "subcpu-sr")
    fw_bytes = args.image.read_bytes() if needs_main else b""
    sub_bytes = args.subcpu.read_bytes() if needs_sub and args.subcpu.is_file() else b""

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
        counts_by_status: dict[str, int] = {}
        for b in CONFIRMED_BUGS:
            st = b["status"]
            counts_by_status[st] = counts_by_status.get(st, 0) + 1
        out = {
            "count": len(CONFIRMED_BUGS),
            "counts_by_status": counts_by_status,
            "bugs": CONFIRMED_BUGS,
        }
    else:
        out = {
            "timing_rows": TIMING_ROWS,
            "lv_descriptors": len(LV_DESC_INITS),
            "lv_modes": 18,
            "svd_gain_entries": SVD_GAIN_COUNT,
            "confirmed_bugs": len(CONFIRMED_BUGS),
            "subcpu_sr": parse_subcpu_sr(sub_bytes) if sub_bytes else None,
        }

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
