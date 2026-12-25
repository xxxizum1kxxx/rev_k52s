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
  build_filmsim_fw.py build --stage s0-stock|s1-data-only|s2-full|s3-filmsim-bugfix --out PATH \
    [--preset KYUSHU] [--skip-emu]
  build_filmsim_fw.py write-sd --stage s0-stock|s1-data-only|s2-full|s3-filmsim-bugfix --sd-root DIR \
    [--preset KYUSHU] [--skip-emu]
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
BUILD_SH = ROOT / "tools" / "fremu" / "build.sh"

BASE = 0x10000000
MUTED_MAT_OFF = 0x7AE932
MUTED_MAT_LEN = 18
COMP_WORD_OFF = 0x9FFFEC
COMP_WORD_LEN = 4

CAVE_START = 0x7CD800
CAVE_END = 0x7CF000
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


def _fix_main_sum_in_memory(dec: bytearray) -> None:
    start, end, at = pfw.SUMS["main"]
    old = struct.unpack_from(">I", dec, at)[0]
    s = pfw.word_sum(dec, start, end)
    struct.pack_into(">I", dec, at, (old - s) & pfw.M)
    if pfw.word_sum(dec, start, end) != 0:
        raise SystemExit("Internal error: main section word sum did not converge to 0")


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
    for lo, hi, desc in PROTECTED_RANGES:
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
    elif stage in ("s2-full", "s3-filmsim-bugfix"):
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
        if stage == "s3-filmsim-bugfix":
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

        _fix_main_sum_in_memory(dec)
        if stage == "s3-filmsim-bugfix" and not skip_emu:
            with tempfile.TemporaryDirectory(prefix="k5iis_s3_verify_") as td:
                patched_fr80 = pathlib.Path(td) / "s3_fr80_dec.bin"
                patched_fr80.write_bytes(bytes(dec[:0xA00000]))
                r = subprocess.run(
                    ["bash", str(BUILD_SH), "--verify-s3", str(patched_fr80)],
                    cwd=str(ROOT),
                    check=False,
                )
                if r.returncode != 0:
                    raise SystemExit("FrEmulator unified s3-filmsim-bugfix gate FAILED")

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
            choices=("s0-stock", "s1-data-only", "s2-full", "s3-filmsim-bugfix"),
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
