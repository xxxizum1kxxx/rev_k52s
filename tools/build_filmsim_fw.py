#!/usr/bin/env python3
"""Offline K-5 IIs (1.07) FilmSim firmware packager and safe SD-card writer.

Strictly read-only against fw/fwdc218b.bin and fw/fwdc218b_dec.bin:
  - Refuses to write inside fw/ or overwrite any git-tracked file.
  - Verifies stock fw/fwdc218b_dec.bin SHA-256 before and after every operation.
  - Enforces exact byte-diff whitelists (0 diffs in BootROM/recovery 0x000000..0x0FFFFF
    and Body/Sub-CPU 0xA00000..0xAC0000).
  - Recomputes 0x9FFFEC zero word-sum compensation and verifies pentax_fw.py checksum.
  - For s2-full, optionally runs the FrEmulator full native-call-chain check before writing.
  - For write-sd, writes only <sd_root>/FWDC218B.BIN, removes ._FWDC218B.BIN, and reads back
    the entire file to verify SHA-256 + container checksum.

Subcommands:
  build_filmsim_fw.py presets
  build_filmsim_fw.py build --stage s0-stock|s1-data-only|s2-full|s3-filmsim-bugfix|s4-filmsim-astro|\
s5-filmsim-final --out PATH [--preset KYUSHU] [--true-raw] [--skip-emu]
  build_filmsim_fw.py write-sd --stage s0-stock|s1-data-only|s2-full|s3-filmsim-bugfix|s4-filmsim-astro|\
s5-filmsim-final --sd-root DIR [--preset KYUSHU] [--true-raw] [--skip-emu]
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import dump_ui_assets as dua
import fr80_asm as fasm
import inspect_custom_image as ici
import pentax_fw as pfw

STOCK_ENC = ROOT / "fw" / "fwdc218b.bin"
STOCK_DEC = ROOT / "fw" / "fwdc218b_dec.bin"
STOCK_DEC_SHA256 = "8379b15c058dfa6cb597ef159b3920c50722c033c7e83a0e8a55a46a91ffecd1"

STUBS_H = ROOT / "notes" / "k5iis_107_stubs.h"
FILMSIM_ASM = ROOT / "tools" / "fremu" / "ml_filmsim_poc.s"
FINAL_BUGFIX_ASM = ROOT / "tools" / "fremu" / "ml_final_bugfix.s"
BUILD_SH = ROOT / "tools" / "fremu" / "build.sh"
EMULATE_SUBCPU = ROOT / "tools" / "emulate_subcpu.py"

BASE = 0x10000000
MUTED_MAT_OFF = 0x7AE932
MUTED_MAT_LEN = 18
COMP_WORD_OFF = 0x9FFFEC
COMP_WORD_LEN = 4

SUB_BASE_OFF = 0xA80000
SUB_END_OFF = 0xAC0000
SUB_COMP_WORD_OFF = 0xABFFFC
SUB_COMP_WORD_LEN = 4
FM3_ASTRO_CAVE_RVA = 0x016200

CAVE_START = 0x7CD800
CAVE_END = 0x7CF000
FINAL_CAVE_START = 0x7D2000
FINAL_CAVE_END = 0x7D2800
I18N_CAVE_OFF = 0x7CE800
STR_ROW_619_OFF = (dua.STR_TABLE_ADDR - BASE) + 619 * dua.NUM_LANGS * 4  # 0x025C78
STR_ROW_619_LEN = dua.NUM_LANGS * 4  # 84 bytes
EXPECTED_ID619_EN_PTR = 0x10013121
EXPECTED_ID619_ZH_CN_PTR = 0x109AD73A

# Verified "Film" (14 Latin +9 langs) / "FILM" (custom 1B & 16B CJK glyph indices)
I18N_FILM_STRINGS: dict[str, tuple[tuple[int, ...], bytes]] = {
    "latin": (
        tuple(sorted(dua.SINGLE_BYTE_LATIN_LANGS)),
        bytes((ord(c) - 9) & 0xFF for c in "Film") + b"\x00",
    ),
    "ru_col8": ((8,), bytes([0x43, 0x5A, 0x60, 0x4F, 0x00])),
    "el_col20": ((20,), bytes([0x59, 0x70, 0x8C, 0x61, 0x00])),
    "ja_col10": ((10,), struct.pack(">5H", 0x00B8, 0x00A8, 0x016E, 0x006D, 0x0000)),
    "zh_tw_col11": ((11,), struct.pack(">5H", 0x00AE, 0x01BA, 0x01AC, 0x006D, 0x0000)),
    "zh_cn_col12": ((12,), struct.pack(">5H", 0x00AE, 0x01B8, 0x01AB, 0x006B, 0x0000)),
    "ko_col13": ((13,), struct.pack(">5H", 0x00C0, 0x00EC, 0x014D, 0x0076, 0x0000)),
}

HOOK_KEY_OFF = 0x4B73A2
HOOK_RISING_OFF = 0x4B744E
HOOK_FALLING_OFF = 0x4B747C
HOOK_REPEAT_OFF = 0x4B74AA
EXPECTED_KEY_PROLOGUE = bytes.fromhex("17811708c36caac5")
HOOK_CCM_OFF = 0x4F04F8
HOOK_OSD_PTR_OFF = 0x4AF652
EXPECTED_OSD_PTR = 0x1069D482
HOOK_CI_ENTER_PTR_OFF = 0x70FE6C
EXPECTED_CI_ENTER_PTR = 0x1023382A
HOOK_CI_EXIT_PTR_OFF = 0x70FE74
EXPECTED_CI_EXIT_PTR = 0x10233DEA

PROTECTED_RANGES = (
    (0x000000, 0x010000, "BootROM/reset/factory-ID"),
    (0x030000, 0x100000, "ADJ-calibration/Bootloader-recovery"),
    (0xA00000, 0xAC0000, "Body-CPU/Sub-CPU"),
)

# Stage s4-filmsim-astro modifies verified AstroTracer/GPS sites inside Section S [0xA80000, 0xAC0000),
# while keeping Body-CPU Section C, FM3 vector table, FM3 0x30000 self-flasher, IV, and markers at 0 B diff.
PROTECTED_RANGES_S4 = (
    (0x000000, 0x010000, "BootROM/reset/factory-ID"),
    (0x030000, 0x100000, "ADJ-calibration/Bootloader-recovery"),
    (0xA00000, 0xA80000, "Body-CPU Section C & KB541CPU.ADJ"),
    (0xA80000, 0xA80200, "FM3 vector table & Section S header/marker"),
    (0xAB0000, 0xAB050C, "FM3 self-programming flash stub 0x30000..0x3050B"),
    (0xABFF80, 0xABFFF8, "FM3 Section S XOR IV, copyright trailer & end marker"),
)

# 10 instruction-verified, in-place FR80 stock firmware bug fixes (18 changed bytes across 16 sites).
# Zero bytes in BootROM/recovery (0x000000..0x0FFFFF), FilmSim cave (0x7CD800..0x7CEFFF), or Body/Sub-CPU.
FR80_STOCK_BUGFIXES: tuple[tuple[int, bytes, bytes, str], ...] = (
    (0x6AEAEA, b"\xED", b"\xE5", "S1-B1: cis_spi_write_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6AEB80, b"\xEC", b"\xE4", "S1-B2a: cis_spi_write_range unsigned start_reg < 0x100 (BLE->BC)"),
    (0x6AEB8C, b"\xEC", b"\xE4", "S1-B2b: cis_spi_write_range unsigned end_reg < 0x100 (BLE->BC)"),
    (0x6ADB88, b"\xED", b"\xE5", "S1-B3a: cis_set_staged_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6ADB9C, b"\xED", b"\xE5", "S1-B3b: cis_get_committed_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6AE420, b"\xCF\x1C", b"\xCF\x8C", "S1-B4a: IMX071 reg 0x24/25 setter A mask 0xF1->0xF8"),
    (0x6AE437, b"\x0E", b"\x07", "S1-B4b: IMX071 reg 0x24/25 setter A clear ~0xF8 (0xFFFFFF07)"),
    (0x6AE46A, b"\xCF\x1C", b"\xCF\x8C", "S1-B4c: IMX071 reg 0x24/25 setter B mask 0xF1->0xF8"),
    (0x6AE481, b"\x0E", b"\x07", "S1-B4d: IMX071 reg 0x24/25 setter B clear ~0xF8 (0xFFFFFF07)"),
    (0x698747, b"\xE0", b"\xE2", "S1-B5: mode 0x14 HFul load SHR (+0x4E2) instead of SVR (+0x4E0)"),
    (0x6AE6B4, b"\x8B\x94", b"\xE0\x19", "S1-B7: reg 0x44==0x4E BRA shared write(0xE4)+RET tail"),
    (0x50FB78, b"\xEC", b"\xEE", "S2-B3: SET_STILL_CLAMP_LEVEL unsigned <= 1000 (BLE->BLS)"),
    (0x69E31C, b"\xC4", b"\xC8", "S3-B1: HDMI 0x40040800 bit-7 getter AND #0x80 (was #0x40)"),
    (0x7C5552, b"\x08\x80", b"\x04\x40", "Row3-V: TimingMgr Row 3 (48fps) V_lines 2176->1088"),
    (0x4C6EE2, b"\xEE", b"\xE4", "W3A-B1a: dpc_interp_pixel_mono1x unsigned x < width (BLS->BC)"),
    (0x4C6EF2, b"\xEE", b"\xE4", "W3A-B1b: dpc_interp_pixel_mono1x unsigned y < height (BLS->BC)"),
)

# 5 final FR80 stock bugfixes (s5-filmsim-final): W3C-B1, W3B-B2, W3B-B1, W3A-B5, W3A-B6.
FR80_FINAL_INPLACE_BUGFIXES: tuple[tuple[int, bytes, bytes, str], ...] = (
    (
        0x7900A0,
        bytes.fromhex("10552392"),
        bytes.fromhex("1055239A"),
        "W3B-B1a: LV_MODE_JTBL[0] (LV 0x01 24p) -> slot 1 1620x912 16:9",
    ),
    (
        0x78FF44,
        bytes.fromhex("1054B290"),
        bytes.fromhex("1054B296"),
        "W3B-B1b: LV aspect table[0] (LV 0x01 24p) -> aspect 2 (16:9)",
    ),
    (
        0x52FDA4,
        bytes.fromhex("C009"),
        bytes.fromhex("9FA0"),
        "W3A-B5a: slice_bulb_calc_k allow cooling dt_mid < 0 (NOP clamp)",
    ),
)

FR80_FINAL_HOOKS: tuple[tuple[int, bytes, str, str], ...] = (
    (
        0x50F906,
        bytes.fromhex("c40caacaec03c010"),
        "cave_w3c_b1",
        "W3C-B1: V-Shading refresh hl_corr R8+0x52 & apply -8 (-1 EV) shift",
    ),
    (
        0x35488E,
        bytes.fromhex("a824f304a1fa9b09"),
        "cave_w3b_b2",
        "W3B-B2: Movie remaining-time estimator exact 24p=2400 / 25p=2500 / 30p=3000",
    ),
    (
        0x551E1C,
        bytes.fromhex("0090a1c0a8f0e51f"),
        "cave_w3b_b1_1e1c",
        "W3B-B1c: LV pipeline config route mode 0x01 (24p) to 16:9 branch",
    ),
    (
        0x54AF24,
        bytes.fromhex("004ca84ce203004c"),
        "cave_w3b_b1_af24",
        "W3B-B1d: LV 95% 16:9 scale include mode 0x01 (24p) + delay slot",
    ),
    (
        0x54AFE4,
        bytes.fromhex("004c9b0001e0a84c"),
        "cave_w3b_b1_afe4",
        "W3B-B1e: LV 16:9 vertical framing height=0x195 include mode 0x01 (24p)",
    ),
    (
        0x555278,
        bytes.fromhex("008cc004a84ce203"),
        "cave_w3b_b1_5278",
        "W3B-B1f: LCD 16:9 letterbox (405px, y=37) include mode 0x01 (24p)",
    ),
    (
        0x52FDD4,
        bytes.fromhex("9f843ff6e147ca05"),
        "cave_w3a_b5_ratio",
        "W3A-B5b: slice_bulb_calc_k honor ENABLE_DARK_FRAME_TV_RATIO (0x34/+0x12E) & exact 10/7",
    ),
    (
        0x52FED6,
        bytes.fromhex("8ba4cfe59f8c106e"),
        "cave_w3a_b5_store",
        "W3A-B5c: slice_bulb_calc_k always store K_q12 (<1.0f fix), +0.5f round, [1, 65535] clamp",
    ),
    (
        0x5303FA,
        bytes.fromhex("2f8c2f4bafcab75c"),
        "cave_w3a_b6_ob_offsets",
        "W3A-B5d/B6a: Slice Bulb per-channel K_q12 + rounded (+0x800)>>12 OB offsets",
    ),
    (
        0x5304EA,
        bytes.fromhex("049c0480afacb75c"),
        "cave_w3a_b6_bayer_loop",
        "W3A-B5d/B6b: Slice Bulb per-channel K_q12 + rounded (+0x800)>>12 Bayer loop (>=0 floor)",
    ),
    (
        0x5309C0,
        bytes.fromhex("2f062f8c2f49afc6"),
        "cave_w3a_b6_block_stats",
        "W3A-B5d/B6c: Slice Bulb per-channel K_q12 + rounded OB block stats & BT.601 luma K",
    ),
)

OPTIONAL_FEATURE_PATCHES: dict[str, tuple[tuple[int, bytes, bytes, str], ...]] = {
    "true_raw": (
        (
            0x6A112E,
            b"\x0F\x01\xC2\x80",
            b"\x9F\x20\xC0\x04",
            "True-RAW: isp_bayer_prefilter_eval -> RET:D; LDI:8 #0, R4",
        ),
    ),
    "clean_hdmi": (
        (
            0x69F1D6,
            b"\xF3\x03",
            b"\x9F\xA0",
            "Clean-HDMI: nop BNE:D in hdmi_alpha_enable -> 0x400408C0=0x8000 (OFF)",
        ),
    ),
    "no_25min": (
        (0x62C028, b"\x00\x16\xE3\x60", b"\x05\x26\x5C\x00", "Raise 25min cap -> 24h site A"),
        (0x62C328, b"\x00\x16\xE3\x60", b"\x05\x26\x5C\x00", "Raise 25min cap -> 24h site B"),
    ),
    "unlock_1080p30": (
        (0x40AC34, b"\xA8\x1C", b"\xA8\x2C", "1080p30 UI gate #1: CMP #1,R12 -> CMP #2,R12"),
        (0x40AD0E, b"\xC0\x10", b"\xC0\x20", "1080p30 UI gate #2: LDI:8 #1,R0 -> LDI:8 #2,R0"),
    ),
    "enable_422": (
        (0x54AE58, b"\xC0\x2C", b"\xC0\x1C", "4:2:2 resize out fmt: LDI:8 #2,R12 -> #1"),
        (0x54DFA4, b"\xB0\x2C", b"\xB0\x1C", "4:2:2 resize out Cr: LSR #2,R12 -> #1"),
        (0x54F8E2, b"\xC0\x21", b"\xC0\x11", "4:2:2 enc job/in fmt: LDI:8 #2,R1 -> #1"),
        (0x54F9C6, b"\xB0\x2C", b"\xB0\x1C", "4:2:2 enc in Cr: LSR #2,R12 -> #1"),
    ),
}

SD_FW_NAME = "FWDC218B.BIN"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_stock_files() -> tuple[bytes, bytes]:
    if not STOCK_ENC.is_file() or not STOCK_DEC.is_file():
        raise SystemExit(f"Missing stock firmware files under {ROOT / 'fw'}")
    enc = STOCK_ENC.read_bytes()
    repo_dec = STOCK_DEC.read_bytes()
    got = _sha256(repo_dec)
    if got != STOCK_DEC_SHA256:
        raise SystemExit(
            f"Stock fw/fwdc218b_dec.bin SHA-256 mismatch: got {got}, expected {STOCK_DEC_SHA256}"
        )
    if len(enc) != pfw.SIZE or len(repo_dec) != pfw.SIZE:
        raise SystemExit(
            f"Unexpected firmware container size: enc={len(enc):#x} dec={len(repo_dec):#x}"
        )
    # Decode all 3 sections (main, sec2, sub) directly from fw/fwdc218b.bin;
    # fw/fwdc218b_dec.bin (pfwtool legacy) leaves sub [0xA80000, 0xABFF80) encoded.
    full_dec = pfw.transform(enc)
    if not pfw.cmd_checksum(enc):
        raise SystemExit("Stock fw/fwdc218b.bin failed pentax_fw.py checksum")
    return enc, full_dec


def _check_safe_output_path(out_path: pathlib.Path) -> pathlib.Path:
    resolved = out_path.resolve()
    fw_dir = (ROOT / "fw").resolve()
    if resolved == fw_dir or fw_dir in resolved.parents:
        raise SystemExit(f"Refusing to write inside protected fw/ directory: {resolved}")
    if (ROOT / ".git").exists():
        try:
            rel = resolved.relative_to(ROOT.resolve())
        except ValueError:
            rel = None
        if rel is not None:
            r = subprocess.run(
                ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", str(rel)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if r.returncode == 0:
                raise SystemExit(f"Refusing to overwrite git-tracked file: {rel}")
    return resolved


def get_profile_map() -> dict[str, dict]:
    return {p["name"].upper(): p for p in ici.FILM_PROFILES}


def _jump_stub(target: int) -> bytes:
    # FR80: LDI:32 #target, R12 (9F 8C xx xx xx xx); JMP @R12 (97 0C)
    return b"\x9f\x8c" + struct.pack(">I", target) + b"\x97\x0c"


def _diff_offsets(stock_dec: bytes, patched_dec: bytes) -> list[int]:
    if len(stock_dec) != len(patched_dec):
        raise SystemExit(
            f"Decoded length mismatch: stock={len(stock_dec):#x} patched={len(patched_dec):#x}"
        )
    return [i for i, (a, b) in enumerate(zip(stock_dec, patched_dec, strict=True)) if a != b]


def _in_ranges(off: int, ranges: list[tuple[int, int]]) -> bool:
    return any(lo <= off < hi for lo, hi in ranges)


def _fix_section_sum_in_memory(dec: bytearray, section: str) -> None:
    start, end, at = pfw.SUMS[section]
    old = struct.unpack_from(">I", dec, at)[0]
    s = pfw.word_sum(dec, start, end)
    struct.pack_into(">I", dec, at, (old - s) & pfw.M)
    if pfw.word_sum(dec, start, end) != 0:
        raise SystemExit(f"Internal error: {section} section word sum did not converge to 0")


def _fix_main_sum_in_memory(dec: bytearray) -> None:
    _fix_section_sum_in_memory(dec, "main")


def _thumb2_movw(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack("<2H", 0xF240 | (i << 10) | imm4, (imm3 << 12) | (rd << 8) | imm8)


def _thumb2_branch32(src: int, dst: int, *, is_bl: bool) -> bytes:
    imm = dst - (src + 4)
    s = 1 if imm < 0 else 0
    u = imm & 0x1FFFFFF
    i1 = (u >> 23) & 1
    i2 = (u >> 22) & 1
    j1 = (~i1 ^ s) & 1
    j2 = (~i2 ^ s) & 1
    hi = 0xF000 | (s << 10) | ((u >> 12) & 0x3FF)
    lo = (0xD000 if is_bl else 0x9000) | (j1 << 13) | (j2 << 11) | ((u >> 1) & 0x7FF)
    return struct.pack("<2H", hi, lo)


def assemble_fm3_astro_q8_cave(cave_rva: int = FM3_ASTRO_CAVE_RVA) -> bytes:
    """Assemble Thumb-2 astro_interp_q8_update(void) for FM3 Sub-CPU flash cave (S4-B3 + S4-B4).

    Eliminates the 2-second initial tracking dead-zone, 1.5-second lag, 1 Hz stair-step jitter,
    and 858.99s signed int32 2.5 MHz tick overflow using exact Q8 (32/125) sub-millisecond
    linear interpolation across table[0..299].
    """
    code = bytearray()
    lit_loads: list[tuple[int, int, str]] = []

    def emit(raw: bytes) -> None:
        code.extend(raw)

    def emit_u16(hw: int) -> None:
        code.extend(struct.pack("<H", hw))

    def emit_ldr_lit(rt: int, name: str) -> None:
        lit_loads.append((len(code), rt, name))
        emit_u16(0x4800 | (rt << 8))

    def udiv(rd: int, rn: int, rm: int) -> bytes:
        return struct.pack("<2H", 0xFBB0 | rn, 0xF0F0 | (rd << 8) | rm)

    def sdiv(rd: int, rn: int, rm: int) -> bytes:
        return struct.pack("<2H", 0xFB90 | rn, 0xF0F0 | (rd << 8) | rm)

    def mls(rd: int, rn: int, rm: int, ra: int) -> bytes:
        return struct.pack("<2H", 0xFB00 | rn, (ra << 12) | (rd << 8) | 0x0010 | rm)

    def mul(rd: int, rn: int, rm: int) -> bytes:
        return struct.pack("<2H", 0xFB00 | rn, 0xF000 | (rd << 8) | rm)

    emit_u16(0xB5F0)                                # push {r4, r5, r6, r7, lr}
    emit_ldr_lit(0, "TICKS_PTR")                    # r0 = 0x1FFFD134 (&ticks)
    emit_u16(0x6801)                                # ldr r1, [r0]
    emit(_thumb2_movw(2, 1250))                     # movw r2, #1250 (+0.5 ms rounding)
    emit_u16(0x1889)                                # adds r1, r1, r2
    emit_u16(0xBF28)                                # it cs (unsigned carry saturate)
    emit(struct.pack("<2H", 0xF04F, 0x31FF))        # movcs.w r1, #0xFFFFFFFF
    emit(_thumb2_movw(2, 2500))                     # movw r2, #2500 (2.5 MHz -> 1 ms)
    emit(udiv(1, 1, 2))                             # r1 = elapsed_ms = udiv(r1, 2500)
    emit(_thumb2_movw(3, 1000))                     # movw r3, #1000
    emit(udiv(2, 1, 3))                             # r2 = sec = udiv(elapsed_ms, 1000)
    emit(mls(1, 2, 3, 1))                           # r1 = rem_ms = elapsed_ms - sec * 1000

    emit(_thumb2_movw(4, 299))                      # movw r4, #299
    emit_u16(0x42A2)                                # cmp r2, r4
    blo_pos = len(code)
    emit_u16(0xD300)                                # blo .in_range
    emit_u16(0xBF0C)                                # ite eq
    emit_u16(0x18C9)                                # addeq r1, r1, r3 (sec==299: rem = 1000 + rem_ms)
    emit(_thumb2_movw(1, 2000))                     # movwne r1, #2000 (sec>=300: clamp at t=300.0s)
    emit(_thumb2_movw(2, 298))                      # movw r2, #298 (extrapolate from table[298..299])
    in_range_pos = len(code)
    struct.pack_into("<H", code, blo_pos, 0xD300 | ((in_range_pos - (blo_pos + 4)) >> 1))

    emit_u16(0x0149)                                # lsls r1, r1, #5 (r1 = 32 * rem)
    emit_ldr_lit(0, "TABLE_PTR")                    # r0 = 0x1FFFF300 (&table[0])
    emit(struct.pack("<2H", 0xEB02, 0x0242))        # add.w r2, r2, r2, lsl #1
    emit(struct.pack("<2H", 0xEB00, 0x0042))        # add.w r0, r0, r2, lsl #1 (&table[sec])
    emit_u16(0x257D)                                # movs r5, #125 (256/1000 == 32/125)

    for ch_off, lit_name in ((0, "OUT_X"), (2, "OUT_Y"), (4, "OUT_T")):
        emit(struct.pack("<2H", 0xF9B0, (3 << 12) | ch_off))        # ldrsh.w r3, [r0, #ch]
        emit(struct.pack("<2H", 0xF9B0, (4 << 12) | (ch_off + 6)))  # ldrsh.w r4, [r0, #ch+6]
        emit_u16(0x1AE4)                            # subs r4, r4, r3 (dv = v1 - v0)
        emit(mul(4, 4, 1))                          # mul r4, r4, r1 (dv * 32 * rem)
        emit_u16(0x2C00)                            # cmp r4, #0
        emit_u16(0xBFAC)                            # ite ge
        emit_u16(0x343E)                            # addge r4, #62
        emit_u16(0x3C3E)                            # sublt r4, #62
        emit(sdiv(4, 4, 5))                         # sdiv r4, r4, r5 (/ 125)
        emit(struct.pack("<2H", 0xEB04, 0x2403))    # add.w r4, r4, r3, lsl #8
        emit_ldr_lit(6, lit_name)
        emit_u16(0x6034)                            # str r4, [r6]

    emit_u16(0xBDF0)                                # pop {r4, r5, r6, r7, pc}
    if len(code) % 4:
        emit_u16(0xBF00)

    lit_vals = {
        "TICKS_PTR": 0x1FFFD134,
        "TABLE_PTR": 0x1FFFF300,
        "OUT_X": 0x1FFFCFF0,
        "OUT_Y": 0x1FFFCFF4,
        "OUT_T": 0x1FFFD070,
    }
    lit_offs: dict[str, int] = {}
    for name, val in lit_vals.items():
        lit_offs[name] = len(code)
        emit(struct.pack("<I", val))

    for insn_off, rt, name in lit_loads:
        pc_aligned = (cave_rva + insn_off + 4) & ~3
        imm = ((cave_rva + lit_offs[name]) - pc_aligned) >> 2
        if not 0 <= imm <= 255:
            raise SystemExit(f"FM3 cave literal offset out of range: {imm}")
        struct.pack_into("<H", code, insn_off, 0x4800 | (rt << 8) | imm)

    return bytes(code)


def apply_fm3_astro_patches(
    buf: bytearray, base_offset: int = SUB_BASE_OFF
) -> tuple[list[tuple[int, int]], list[str]]:
    """Apply all 5 verified FM3 AstroTracer & O-GPS1 fixes (S4-B1..B5) to Sub-CPU image."""
    wl: list[tuple[int, int]] = []
    notes: list[str] = []

    in_place_patches = (
        (
            0x018B2,
            bytes.fromhex("03eb830202ebc30211440c2b"),
            bytes.fromhex("0d225a4311440c2b27d800bf"),
            "FM3 S4-B1: ipc_cmd_06_gps_upload unsigned seq <= 12 bounds guard",
        ),
        (
            0x0AC64,
            bytes.fromhex("5a829838"),
            bytes.fromhex("40ed9838"),
            "FM3 S4-B2: AstroTracer Earth sidereal rotation rate 2pi/86164.0905",
        ),
        (
            0x04114,
            bytes.fromhex("40f22d12"),
            bytes.fromhex("40f22c12"),
            "FM3 S4-B5: astro_test_gen count 301 -> 300 buffer overflow fix",
        ),
        (
            0x03EAC,
            bytes.fromhex("10b504f0"),
            _thumb2_branch32(0x03EAC, FM3_ASTRO_CAVE_RVA, is_bl=False),
            "FM3 S4-B3/B4a: astro_playback_step_a -> Q8 sub-second linear interpolator",
        ),
        (
            0x0400A,
            bytes.fromhex("04f063fb6249"),
            _thumb2_branch32(0x0400A, FM3_ASTRO_CAVE_RVA, is_bl=True) + struct.pack("<H", 0xE023),
            "FM3 S4-B3/B4b: astro_playback_step_b -> Q8 sub-second linear interpolator",
        ),
    )
    for rva, exp, rep, desc in in_place_patches:
        off = base_offset + rva
        _apply_checked_patch(buf, off, exp, rep, desc)
        wl.append((off, off + len(rep)))
        notes.append(desc)

    cave_blob = assemble_fm3_astro_q8_cave(FM3_ASTRO_CAVE_RVA)
    cave_off = base_offset + FM3_ASTRO_CAVE_RVA
    cave_end = cave_off + len(cave_blob)
    if not all(b == 0xFF for b in buf[cave_off:cave_end]):
        raise SystemExit(
            f"FM3 Sub-CPU flash cave [{cave_off:#x}, {cave_end:#x}) is not all 0xFF in stock image"
        )
    buf[cave_off:cave_end] = cave_blob
    wl.append((cave_off, cave_end))
    notes.append(
        f"FM3 S4-B3/B4 cave: astro_interp_q8_update @ 0x{FM3_ASTRO_CAVE_RVA:05X} ({len(cave_blob)} B)"
    )
    return wl, notes


def apply_fr80_final_bugfix_patches(
    dec: bytearray, stock_dec: bytes
) -> tuple[list[tuple[int, int]], list[str]]:
    """Apply s5-filmsim-final FR80 fixes (W3C-B1, W3B-B2, W3B-B1, W3A-B5, W3A-B6)."""
    syms = fasm.load_symbols_from_stubs(STUBS_H)
    bundle = fasm.assemble(FINAL_BUGFIX_ASM.read_text(encoding="utf-8"), syms)
    org = int(bundle["org"], 16)
    blob = bytes.fromhex(bundle["bytes_hex"])
    cave_off = org - BASE
    cave_end = cave_off + len(blob)
    if cave_off != FINAL_CAVE_START or cave_end > FINAL_CAVE_END:
        raise SystemExit(
            f"Final bugfix blob [{cave_off:#x}, {cave_end:#x}) outside cave "
            f"[{FINAL_CAVE_START:#x}, {FINAL_CAVE_END:#x})"
        )
    if not all(b == 0xFF for b in stock_dec[cave_off:cave_end]):
        raise SystemExit(
            f"FR80 final bugfix cave [{cave_off:#x}, {cave_end:#x}) is not all 0xFF in stock image"
        )
    dec[cave_off:cave_end] = blob
    wl: list[tuple[int, int]] = [(cave_off, cave_end)]
    notes: list[str] = [f"FR80 final bugfix cave @ 0x{org:08X} ({len(blob)} B)"]

    for off, exp, rep, desc in FR80_FINAL_INPLACE_BUGFIXES:
        _apply_checked_patch(dec, off, exp, rep, desc)
        wl.append((off, off + len(rep)))
        notes.append(desc)

    labels = bundle["labels"]
    for off, exp, label, desc in FR80_FINAL_HOOKS:
        if label not in labels:
            raise SystemExit(f"Missing label {label!r} in {FINAL_BUGFIX_ASM}")
        target = int(labels[label], 16)
        rep = _jump_stub(target)
        _apply_checked_patch(dec, off, exp, rep, desc)
        wl.append((off, off + len(rep)))
        notes.append(desc)

    return wl, notes


def _resolve_unicorn_python() -> str:
    venv_py = ROOT / ".venv" / "bin" / "python"
    if venv_py.is_file():
        return str(venv_py)
    return sys.executable


def _verify_container_checksum(enc: bytes) -> None:
    if not pfw.cmd_checksum(enc):
        raise SystemExit("pentax_fw.py checksum gate FAILED")


def _verify_whitelist_and_protected(
    stage: str,
    stock_dec: bytes,
    patched_dec: bytes,
    whitelist: list[tuple[int, int]],
) -> list[int]:
    diffs = _diff_offsets(stock_dec, patched_dec)
    protected = (
        PROTECTED_RANGES_S4
        if stage in ("s4-filmsim-astro", "s5-filmsim-final")
        else PROTECTED_RANGES
    )
    for lo, hi, desc in protected:
        bad = [o for o in diffs if lo <= o < hi]
        if bad:
            raise SystemExit(
                f"SAFETY GATE FAILED ({stage}): {len(bad)} bytes modified in protected {desc} "
                f"[{lo:#x}, {hi:#x}), first={bad[0]:#x}"
            )
    outside = [o for o in diffs if not _in_ranges(o, whitelist)]
    if outside:
        raise SystemExit(
            f"SAFETY GATE FAILED ({stage}): {len(outside)} bytes modified outside whitelist, "
            f"first={outside[0]:#x}"
        )
    if stage == "s0-stock" and diffs:
        raise SystemExit(f"SAFETY GATE FAILED (s0-stock): expected 0 diffs, got {len(diffs)}")
    if stage == "s1-data-only" and len(diffs) > MUTED_MAT_LEN + COMP_WORD_LEN:
        raise SystemExit(
            f"SAFETY GATE FAILED (s1-data-only): expected <= 22 byte diffs, got {len(diffs)}"
        )
    return diffs


def _apply_checked_patch(
    dec: bytearray, off: int, expected: bytes, replacement: bytes, desc: str
) -> None:
    cur = bytes(dec[off : off + len(expected)])
    if cur != expected:
        raise SystemExit(
            f"Patch stock-byte mismatch for {desc} @ {off:#x}: "
            f"got {cur.hex()}, expected {expected.hex()}"
        )
    dec[off : off + len(replacement)] = replacement


def build_stage_bytes(
    stage: str,
    preset: str = "KYUSHU",
    skip_emu: bool = False,
    *,
    true_raw: bool = False,
    clean_hdmi: bool = False,
    no_25min: bool = False,
    unlock_1080p30: bool = False,
    enable_422: bool = False,
) -> dict:
    stock_enc, stock_dec = _verify_stock_files()
    whitelist: list[tuple[int, int]] = []
    meta: dict = {"stage": stage}

    if stage == "s0-stock":
        out_enc = stock_enc
        whitelist = []
        meta["preset"] = "STOCK"
    elif stage == "s1-data-only":
        profiles = get_profile_map()
        key = preset.strip().upper()
        if key not in profiles:
            raise SystemExit(
                f"Unknown preset {preset!r}; choose one of: {', '.join(profiles)}"
            )
        prof = profiles[key]
        r_style = prof["r_style"]
        for row_i in range(3):
            rsum = sum(r_style[row_i * 3 : row_i * 3 + 3])
            if rsum != ici.Q13:
                raise SystemExit(f"Preset {key} row {row_i} sum={rsum} != {ici.Q13}")
        dec = bytearray(stock_dec)
        mat_bytes = struct.pack(">9h", *r_style)
        dec[MUTED_MAT_OFF : MUTED_MAT_OFF + MUTED_MAT_LEN] = mat_bytes
        _fix_main_sum_in_memory(dec)
        out_enc = pfw.transform(bytes(dec))
        whitelist = [
            (MUTED_MAT_OFF, MUTED_MAT_OFF + MUTED_MAT_LEN),
            (COMP_WORD_OFF, COMP_WORD_OFF + COMP_WORD_LEN),
        ]
        meta["preset"] = prof["name"]
        meta["r_style"] = list(r_style)
    elif stage in ("s2-full", "s3-filmsim-bugfix", "s4-filmsim-astro", "s5-filmsim-final"):
        syms = fasm.load_symbols_from_stubs(STUBS_H)
        bundle = fasm.assemble(FILMSIM_ASM.read_text(encoding="utf-8"), syms)
        org = int(bundle["org"], 16)
        blob = bytes.fromhex(bundle["bytes_hex"])
        cave_off = org - BASE
        if cave_off != CAVE_START or cave_off + len(blob) > CAVE_END:
            raise SystemExit(
                f"FilmSim blob [{cave_off:#x}, {cave_off + len(blob):#x}) outside cave "
                f"[{CAVE_START:#x}, {CAVE_END:#x})"
            )
        if not all(b == 0xFF for b in stock_dec[cave_off : cave_off + len(blob)]):
            raise SystemExit("ROM cave slice is not all 0xFF in stock firmware")
        if cave_off + len(blob) > I18N_CAVE_OFF:
            raise SystemExit(
                f"FilmSim blob end {cave_off + len(blob):#x} overlaps i18n cave {I18N_CAVE_OFF:#x}"
            )
        orig_en_ptr = struct.unpack_from(">I", stock_dec, STR_ROW_619_OFF + 0 * 4)[0]
        orig_zh_ptr = struct.unpack_from(">I", stock_dec, STR_ROW_619_OFF + 12 * 4)[0]
        if orig_en_ptr != EXPECTED_ID619_EN_PTR or orig_zh_ptr != EXPECTED_ID619_ZH_CN_PTR:
            raise SystemExit(
                f"Unexpected ID=619 pointers: en={orig_en_ptr:#x} zh_cn={orig_zh_ptr:#x}"
            )
        orig_ptr = struct.unpack_from(">I", stock_dec, HOOK_OSD_PTR_OFF)[0]
        if orig_ptr != EXPECTED_OSD_PTR:
            raise SystemExit(
                f"Unexpected pointer at {BASE + HOOK_OSD_PTR_OFF:#x}: "
                f"{orig_ptr:#x} != {EXPECTED_OSD_PTR:#x}"
            )
        orig_ci_enter = struct.unpack_from(">I", stock_dec, HOOK_CI_ENTER_PTR_OFF)[0]
        if orig_ci_enter != EXPECTED_CI_ENTER_PTR:
            raise SystemExit(
                f"Unexpected vtable pointer at {BASE + HOOK_CI_ENTER_PTR_OFF:#x}: "
                f"{orig_ci_enter:#x} != {EXPECTED_CI_ENTER_PTR:#x}"
            )
        orig_ci_exit = struct.unpack_from(">I", stock_dec, HOOK_CI_EXIT_PTR_OFF)[0]
        if orig_ci_exit != EXPECTED_CI_EXIT_PTR:
            raise SystemExit(
                f"Unexpected vtable pointer at {BASE + HOOK_CI_EXIT_PTR_OFF:#x}: "
                f"{orig_ci_exit:#x} != {EXPECTED_CI_EXIT_PTR:#x}"
            )
        for off, label in (
            (HOOK_RISING_OFF, "key_is_rising"),
            (HOOK_FALLING_OFF, "key_is_falling"),
            (HOOK_REPEAT_OFF, "key_is_repeat"),
        ):
            if stock_dec[off : off + 8] != EXPECTED_KEY_PROLOGUE:
                raise SystemExit(
                    f"Unexpected prologue at {label} ({BASE + off:#x}): "
                    f"{stock_dec[off : off + 8].hex()}"
                )
        labels = bundle["labels"]
        ci_enter_hook = int(labels["filmsim_ci_enter_hook"], 16)
        ci_exit_hook = int(labels["filmsim_ci_exit_hook"], 16)
        key_hook = int(labels["filmsim_key_hook"], 16)
        rising_hook = int(labels["filmsim_rising_hook"], 16)
        falling_hook = int(labels["filmsim_falling_hook"], 16)
        repeat_hook = int(labels["filmsim_repeat_hook"], 16)
        ccm_hook = int(labels["filmsim_ccm_hook"], 16)
        osd_hook = int(labels["filmsim_osd_commit_hook"], 16)

        if stage == "s2-full" and not skip_emu:
            r = subprocess.run(["bash", str(BUILD_SH), "--filmsim-demo"], cwd=str(ROOT), check=False)
            if r.returncode != 0:
                raise SystemExit("FrEmulator full native-call-chain gate FAILED")

        dec = bytearray(stock_dec)
        dec[cave_off : cave_off + len(blob)] = blob
        # Write 20-language "Film"/"FILM" strings into I18N_CAVE_OFF and redirect ID=619 pointers
        i18n_cur = I18N_CAVE_OFF
        i18n_ptrs: dict[int, int] = {}
        for _tag, (cols, raw) in I18N_FILM_STRINGS.items():
            end_cur = i18n_cur + len(raw)
            if end_cur > CAVE_END or not all(b == 0xFF for b in stock_dec[i18n_cur:end_cur]):
                raise SystemExit(f"i18n cave slice [{i18n_cur:#x}, {end_cur:#x}) not empty 0xFF")
            dec[i18n_cur:end_cur] = raw
            for col in cols:
                i18n_ptrs[col] = BASE + i18n_cur
            i18n_cur = (end_cur + 3) & ~3
        for col, ptr in i18n_ptrs.items():
            struct.pack_into(">I", dec, STR_ROW_619_OFF + col * 4, ptr)
        dec[HOOK_KEY_OFF : HOOK_KEY_OFF + 8] = _jump_stub(key_hook)
        dec[HOOK_RISING_OFF : HOOK_RISING_OFF + 8] = _jump_stub(rising_hook)
        dec[HOOK_FALLING_OFF : HOOK_FALLING_OFF + 8] = _jump_stub(falling_hook)
        dec[HOOK_REPEAT_OFF : HOOK_REPEAT_OFF + 8] = _jump_stub(repeat_hook)
        dec[HOOK_CCM_OFF : HOOK_CCM_OFF + 8] = _jump_stub(ccm_hook)
        struct.pack_into(">I", dec, HOOK_OSD_PTR_OFF, osd_hook)
        struct.pack_into(">I", dec, HOOK_CI_ENTER_PTR_OFF, ci_enter_hook)
        struct.pack_into(">I", dec, HOOK_CI_EXIT_PTR_OFF, ci_exit_hook)
        whitelist = [
            (STR_ROW_619_OFF, STR_ROW_619_OFF + STR_ROW_619_LEN),
            (HOOK_KEY_OFF, HOOK_KEY_OFF + 8),
            (HOOK_RISING_OFF, HOOK_RISING_OFF + 8),
            (HOOK_FALLING_OFF, HOOK_FALLING_OFF + 8),
            (HOOK_REPEAT_OFF, HOOK_REPEAT_OFF + 8),
            (HOOK_CCM_OFF, HOOK_CCM_OFF + 8),
            (HOOK_OSD_PTR_OFF, HOOK_OSD_PTR_OFF + 4),
            (HOOK_CI_ENTER_PTR_OFF, HOOK_CI_ENTER_PTR_OFF + 4),
            (HOOK_CI_EXIT_PTR_OFF, HOOK_CI_EXIT_PTR_OFF + 4),
            (cave_off, cave_off + len(blob)),
            (I18N_CAVE_OFF, i18n_cur),
            (COMP_WORD_OFF, COMP_WORD_OFF + COMP_WORD_LEN),
        ]

        applied_bugfixes: list[str] = []
        if stage in ("s3-filmsim-bugfix", "s4-filmsim-astro", "s5-filmsim-final"):
            for off, exp, rep, desc in FR80_STOCK_BUGFIXES:
                _apply_checked_patch(dec, off, exp, rep, desc)
                whitelist.append((off, off + len(rep)))
                applied_bugfixes.append(desc)
            opt_flags = {
                "true_raw": true_raw,
                "clean_hdmi": clean_hdmi,
                "no_25min": no_25min,
                "unlock_1080p30": unlock_1080p30,
                "enable_422": enable_422,
            }
            for opt_name, enabled in opt_flags.items():
                if not enabled:
                    continue
                for off, exp, rep, desc in OPTIONAL_FEATURE_PATCHES[opt_name]:
                    _apply_checked_patch(dec, off, exp, rep, desc)
                    whitelist.append((off, off + len(rep)))
                    applied_bugfixes.append(desc)

        if stage in ("s4-filmsim-astro", "s5-filmsim-final"):
            fm3_wl, fm3_notes = apply_fm3_astro_patches(dec, base_offset=SUB_BASE_OFF)
            whitelist.extend(fm3_wl)
            whitelist.append((SUB_COMP_WORD_OFF, SUB_COMP_WORD_OFF + SUB_COMP_WORD_LEN))
            applied_bugfixes.extend(fm3_notes)
            _fix_section_sum_in_memory(dec, "sub")

        if stage == "s5-filmsim-final":
            s5_wl, s5_notes = apply_fr80_final_bugfix_patches(dec, stock_dec)
            whitelist.extend(s5_wl)
            applied_bugfixes.extend(s5_notes)

        _fix_main_sum_in_memory(dec)
        if stage in ("s3-filmsim-bugfix", "s4-filmsim-astro", "s5-filmsim-final") and not skip_emu:
            with tempfile.TemporaryDirectory(prefix=f"k5iis_{stage}_verify_") as td:
                patched_fr80 = pathlib.Path(td) / "patched_fr80_dec.bin"
                patched_fr80.write_bytes(bytes(dec[:0xA00000]))
                mode_flag = "--verify-s5" if stage == "s5-filmsim-final" else "--verify-s3"
                fremu_cmd = ["bash", str(BUILD_SH), mode_flag, str(patched_fr80)]
                if true_raw:
                    fremu_cmd.append("--verify-true-raw")
                r = subprocess.run(fremu_cmd, cwd=str(ROOT), check=False)
                if r.returncode != 0:
                    raise SystemExit(f"FrEmulator unified {stage} gate FAILED")
                if stage in ("s4-filmsim-astro", "s5-filmsim-final"):
                    patched_sub = pathlib.Path(td) / "patched_subcpu.bin"
                    patched_sub.write_bytes(bytes(dec[SUB_BASE_OFF:SUB_END_OFF]))
                    ru = subprocess.run(
                        [
                            _resolve_unicorn_python(),
                            str(EMULATE_SUBCPU),
                            "--verify-astro-patched",
                            str(patched_sub),
                        ],
                        cwd=str(ROOT),
                        check=False,
                    )
                    if ru.returncode != 0:
                        raise SystemExit("Unicorn FM3 Sub-CPU AstroTracer S4-B1..B5 gate FAILED")

        out_enc = pfw.transform(bytes(dec))
        meta["blob_size"] = len(blob)
        meta["i18n_patched_cols"] = len(i18n_ptrs)
        meta["applied_bugfixes"] = applied_bugfixes
        meta["hooks"] = {
            "ci_enter": hex(ci_enter_hook),
            "ci_exit": hex(ci_exit_hook),
            "key": hex(key_hook),
            "rising": hex(rising_hook),
            "falling": hex(falling_hook),
            "repeat": hex(repeat_hook),
            "ccm": hex(ccm_hook),
            "osd_commit": hex(osd_hook),
        }
    else:
        raise SystemExit(f"Unknown stage {stage!r}")

    # Mandatory round-trip decode + whitelist + checksum gates
    rt_dec = pfw.transform(out_enc)
    diffs = _verify_whitelist_and_protected(stage, stock_dec, rt_dec, whitelist)
    _verify_container_checksum(out_enc)

    # Re-verify stock file untouched
    _verify_stock_files()

    meta["diff_bytes"] = len(diffs)
    meta["sha256"] = _sha256(out_enc)
    meta["bytes"] = out_enc
    return meta


def cmd_presets(_args: argparse.Namespace) -> None:
    for p in ici.FILM_PROFILES:
        print(f"{p['id']:02d}  {p['name']:<16}  {p['group']:<11}  r_style={p['r_style']}")


def _stage_opts(args: argparse.Namespace) -> dict:
    return {
        "preset": args.preset,
        "skip_emu": args.skip_emu,
        "true_raw": args.true_raw,
        "clean_hdmi": args.clean_hdmi,
        "no_25min": args.no_25min,
        "unlock_1080p30": args.unlock_1080p30,
        "enable_422": args.enable_422,
    }


def cmd_build(args: argparse.Namespace) -> None:
    out_path = _check_safe_output_path(pathlib.Path(args.out))
    res = build_stage_bytes(args.stage, **_stage_opts(args))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(res["bytes"])
    print(
        f"BUILT {args.stage} -> {out_path} ({len(res['bytes'])} B, "
        f"diff={res['diff_bytes']} B, sha256={res['sha256']})"
    )


def cmd_write_sd(args: argparse.Namespace) -> None:
    sd_root = pathlib.Path(args.sd_root)
    if not sd_root.is_dir():
        raise SystemExit(f"SD card root not found: {sd_root}")
    target = _check_safe_output_path(sd_root / SD_FW_NAME)
    res = build_stage_bytes(args.stage, **_stage_opts(args))
    target.write_bytes(res["bytes"])
    # Clean macOS AppleDouble sidecar if created
    sidecar = sd_root / f"._{SD_FW_NAME}"
    if sidecar.exists() or sidecar.is_symlink():
        sidecar.unlink()
    # Read-back verification directly from SD card
    readback = target.read_bytes()
    rb_sha = _sha256(readback)
    if rb_sha != res["sha256"]:
        raise SystemExit(
            f"SD READ-BACK SHA-256 MISMATCH: wrote {res['sha256']}, read {rb_sha}"
        )
    _verify_container_checksum(readback)
    print(
        f"WROTE SD {args.stage} -> {target} ({len(readback)} B, "
        f"diff={res['diff_bytes']} B, sha256={rb_sha}, readback=OK)"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("presets", help="List available Stage S1 film presets")
    p_pre.set_defaults(func=cmd_presets)

    for name, fn in (("build", cmd_build), ("write-sd", cmd_write_sd)):
        p = sub.add_parser(name)
        p.add_argument(
            "--stage",
            choices=(
                "s0-stock",
                "s1-data-only",
                "s2-full",
                "s3-filmsim-bugfix",
                "s4-filmsim-astro",
                "s5-filmsim-final",
            ),
            required=True,
        )
        p.add_argument("--preset", default="KYUSHU")
        p.add_argument("--skip-emu", action="store_true")
        p.add_argument(
            "--true-raw", action="store_true", help="Opt-in: disable forced ISO>1600 BayerPreFilter"
        )
        p.add_argument("--clean-hdmi", action="store_true", help="Opt-in: force HDMI OSD alpha OFF (0x8000)")
        p.add_argument("--no-25min", action="store_true", help="Opt-in: raise 25-min movie cap to 24h")
        p.add_argument("--unlock-1080p30", action="store_true", help="Opt-in: unlock 1080p30 in Movie menu")
        p.add_argument("--enable-422", action="store_true", help="Opt-in: enable zero-alloc 4:2:2 movie YUV")
        if name == "build":
            p.add_argument("--out", required=True)
        else:
            p.add_argument("--sd-root", required=True)
        p.set_defaults(func=fn)

    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
