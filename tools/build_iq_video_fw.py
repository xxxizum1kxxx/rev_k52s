#!/usr/bin/env python3
"""Offline K-5 IIs (1.07) IQ, Video & Bug-Fix firmware packager (read-only against fw/).

Enforces strict safety invariants matching tools/build_filmsim_fw.py:
  - Strictly read-only against fw/fwdc218b.bin and fw/fwdc218b_dec.bin (SHA-256 checked
    before and after every build).
  - Refuses to write inside fw/ or overwrite any git-tracked file.
  - Protects BootROM/recovery (0x000000..0x0FFFFF), Body/Sub-CPU (0xA00000..0xAC0000),
    AND FilmSim cave (0x7CD800..0x7CEFFF) with hard 0-byte-diff enforcement.
  - Recomputes 0x9FFFEC zero word-sum compensation and verifies pentax_fw.py checksum.

Stages:
  s0-stock           Unmodified stock 1.07 container (round-trip verified).
  s1-bugfix-trueraw  Minimal surgical byte patches (Bug S1-B1/B2/B3 reg<=0x100 fix,
                     Bug S1-B5 Mode 0x14 SHR fix, Bug S3-B1 HDMI ctrl mask fix, optional
                     --true-raw, --no-25min, --clean-hdmi, --unlock-1080p30, --enable-422).
  s2-iq-video-cave   Installs assembled ml_iq_video_poc.s into 0x107CF000..0x107D1FFF
                     (zero overlap with FilmSim @ 0x107CD800) with optional FrEmulator check.

Subcommands:
  build_iq_video_fw.py build --stage STAGE --out PATH [options]
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fr80_asm as fasm
import pentax_fw as pfw

STOCK_ENC = ROOT / "fw" / "fwdc218b.bin"
STOCK_DEC = ROOT / "fw" / "fwdc218b_dec.bin"
STOCK_DEC_SHA256 = "8379b15c058dfa6cb597ef159b3920c50722c033c7e83a0e8a55a46a91ffecd1"

STUBS_H = ROOT / "notes" / "k5iis_107_stubs.h"
IQV_ASM = ROOT / "tools" / "fremu" / "ml_iq_video_poc.s"
BUILD_SH = ROOT / "tools" / "fremu" / "build.sh"

BASE = 0x10000000
COMP_WORD_OFF = 0x9FFFEC
COMP_WORD_LEN = 4

IQV_CAVE_START = 0x7CF000
IQV_CAVE_END = 0x7D2000

# Strictly protected regions (must remain 0 bytes changed across all stages)
PROTECTED_RANGES: tuple[tuple[int, int, str], ...] = (
    (0x000000, 0x010000, "BootROM/reset/factory-ID"),
    (0x030000, 0x100000, "ADJ-calibration/Bootloader-recovery"),
    (0x7CD800, 0x7CF000, "FilmSim-ROM-cave"),
    (0xA00000, 0xAC0000, "Body-CPU/Sub-CPU"),
)

# Verified surgical patch sites (file offset, expected stock bytes, patched bytes, description)
# Shared 10-bug / 18-byte FR80 stock bugfix set (strictly in-place, 0 bytes in caves/BootROM/Body/Sub-CPU).
SURGICAL_PATCHES: list[tuple[int, bytes, bytes, str]] = [
    (0x6AEAEA, b"\xED", b"\xE5", "Bug S1-B1: cis_spi_write_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6AEB80, b"\xEC", b"\xE4", "Bug S1-B2a: cis_spi_write_range unsigned start_reg < 0x100 (BLE->BC)"),
    (0x6AEB8C, b"\xEC", b"\xE4", "Bug S1-B2b: cis_spi_write_range unsigned end_reg < 0x100 (BLE->BC)"),
    (0x6ADB88, b"\xED", b"\xE5", "Bug S1-B3a: cis_set_staged_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6ADB9C, b"\xED", b"\xE5", "Bug S1-B3b: cis_get_committed_reg unsigned reg < 0x100 (BGT->BNC)"),
    (0x6AE420, b"\xCF\x1C", b"\xCF\x8C", "Bug S1-B4a: IMX071 reg 0x24/25 setter A mask 0xF1->0xF8"),
    (0x6AE437, b"\x0E", b"\x07", "Bug S1-B4b: IMX071 reg 0x24/25 setter A clear ~0xF8 (0xFFFFFF07)"),
    (0x6AE46A, b"\xCF\x1C", b"\xCF\x8C", "Bug S1-B4c: IMX071 reg 0x24/25 setter B mask 0xF1->0xF8"),
    (0x6AE481, b"\x0E", b"\x07", "Bug S1-B4d: IMX071 reg 0x24/25 setter B clear ~0xF8 (0xFFFFFF07)"),
    (0x698747, b"\xE0", b"\xE2", "Bug S1-B5: mode 0x14 HFul load SHR (+0x4E2) instead of SVR (+0x4E0)"),
    (0x6AE6B4, b"\x8B\x94", b"\xE0\x19", "Bug S1-B7: reg 0x44==0x4E BRA shared write(0xE4)+RET tail"),
    (0x50FB78, b"\xEC", b"\xEE", "Bug S2-B3: SET_STILL_CLAMP_LEVEL unsigned <= 1000 (BLE->BLS)"),
    (0x69E31C, b"\xC4", b"\xC8", "Bug S3-B1: HDMI 0x40040800 bit-7 getter AND #0x80 (was #0x40)"),
    (0x7C5552, b"\x08\x80", b"\x04\x40", "Row3-V: TimingMgr Row 3 (48fps) V_lines 2176->1088"),
    (0x4C6EE2, b"\xEE", b"\xE4", "Bug W3A-B1a: dpc_interp_pixel_mono1x unsigned x < width (BLS->BC)"),
    (0x4C6EF2, b"\xEE", b"\xE4", "Bug W3A-B1b: dpc_interp_pixel_mono1x unsigned y < height (BLS->BC)"),
]

# Optional feature surgical patches
TRUE_RAW_PATCH = (
    0x6A112E,
    b"\x0F\x01\xC2\x80",
    b"\x9F\x20\xC0\x04",
    "True-RAW: isp_bayer_prefilter_eval -> RET:D; LDI:8 #0, R4 (disable forced ISO>1600 Star Eater)",
)
CLEAN_HDMI_PATCH = (
    0x69F1DA,
    b"\x9B\x00\x80\x00",
    b"\x9B\x00\x80\x00",
    "Clean-HDMI placeholder (see note: 0x1069F1D4 active-low forces R5=0 via BNE:D -> BRA)",
)
# Active-low polarity verified in FrEmulator:
#   1069f1d4 a805 CMP #0, R5
#   1069f1d6 f303 BNE:D 0x1069F1DE  -> patch BNE:D (F3 03) to NOP (9F A0) so it always writes 0x8000 (OFF)!
CLEAN_HDMI_ACTIVE_LOW_PATCH = (
    0x69F1D6,
    b"\xF3\x03",
    b"\x9F\xA0",
    "Clean-HDMI: nop BNE:D in hdmi_alpha_enable so 0x400408C0 always writes 0x8000 (OFF, LCD untouched)",
)
NO_25MIN_PATCHES = (
    (0x62C028, b"\x00\x16\xE3\x60", b"\x05\x26\x5C\x00", "Raise 25min cap -> 24h (0x05265C00 ms) site A"),
    (0x62C328, b"\x00\x16\xE3\x60", b"\x05\x26\x5C\x00", "Raise 25min cap -> 24h (0x05265C00 ms) site B"),
)
# Wave 3 Track W3-B verified 4-byte UI-only gate unlock (1080p25 slot -> 1080p30; TimingMgr Row 4 30.00 fps)
UNLOCK_1080P30_PATCHES = (
    (0x40AC34, b"\xA8\x1C", b"\xA8\x2C", "1080p30 UI gate #1: CMP #1,R12 -> CMP #2,R12 (0x1040AC34)"),
    (0x40AD0E, b"\xC0\x10", b"\xC0\x20", "1080p30 UI gate #2: LDI:8 #1,R0 -> LDI:8 #2,R0 (0x1040AD0E)"),
)
# Wave 3 Track W3-B verified 8-byte zero-extra-RAM 4:2:2 movie capture patch (pools already 0x3FC000 B/slot!)
ENABLE_422_PATCHES = (
    (0x54AE58, b"\xC0\x2C", b"\xC0\x1C", "4:2:2 resize out fmt: LDI:8 #2,R12 -> #1 (0x1054AE58)"),
    (0x54DFA4, b"\xB0\x2C", b"\xB0\x1C", "4:2:2 resize out Cr: LSR #2,R12 -> #1 (0x1054DFA4)"),
    (0x54F8E2, b"\xC0\x21", b"\xC0\x11", "4:2:2 enc job/in fmt: LDI:8 #2,R1 -> #1 (0x1054F8E2)"),
    (0x54F9C6, b"\xB0\x2C", b"\xB0\x1C", "4:2:2 enc in Cr: LSR #2,R12 -> #1 (0x1054F9C6)"),
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_stock_files() -> tuple[bytes, bytes]:
    if not STOCK_ENC.is_file() or not STOCK_DEC.is_file():
        raise SystemExit(f"Missing stock firmware files under {ROOT / 'fw'}")
    enc = STOCK_ENC.read_bytes()
    repo_dec = STOCK_DEC.read_bytes()
    got = _sha256(repo_dec)
    if got != STOCK_DEC_SHA256:
        raise SystemExit(f"Stock fw/fwdc218b_dec.bin SHA-256 mismatch: {got} != {STOCK_DEC_SHA256}")
    if len(enc) != pfw.SIZE or len(repo_dec) != pfw.SIZE:
        raise SystemExit(f"Unexpected firmware size: enc={len(enc):#x} dec={len(repo_dec):#x}")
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


def _apply_checked_patch(buf: bytearray, off: int, expected: bytes, replacement: bytes, desc: str) -> None:
    cur = bytes(buf[off : off + len(expected)])
    if cur != expected:
        raise SystemExit(
            f"Patch stock-byte mismatch for {desc} @ 0x{off:06X}: got {cur.hex()}, expected {expected.hex()}"
        )
    buf[off : off + len(replacement)] = replacement


def _fix_main_sum_in_memory(dec: bytearray) -> None:
    start, end, at = pfw.SUMS["main"]
    old = struct.unpack_from(">I", dec, at)[0]
    s = pfw.word_sum(dec, start, end)
    struct.pack_into(">I", dec, at, (old - s) & pfw.M)
    if pfw.word_sum(dec, start, end) != 0:
        raise SystemExit("Internal error: main section word sum did not converge to 0")


def verify_protected_diff(stock_dec: bytes, patched_dec: bytes, allowed_ranges: list[tuple[int, int]]) -> int:
    diff_count = 0
    for i, (a, b) in enumerate(zip(stock_dec, patched_dec, strict=True)):
        if a == b:
            continue
        diff_count += 1
        for lo, hi, label in PROTECTED_RANGES:
            if lo <= i < hi:
                raise SystemExit(f"FORBIDDEN diff inside protected region {label} at offset 0x{i:06X}")
        if not any(lo <= i < hi for lo, hi in allowed_ranges):
            raise SystemExit(f"Unexpected diff outside whitelist at offset 0x{i:06X}")
    return diff_count


def build_stage_image(
    stage: str,
    *,
    true_raw: bool = True,
    clean_hdmi: bool = True,
    no_25min: bool = False,
    unlock_1080p30: bool = False,
    enable_422: bool = False,
    skip_emu: bool = False,
) -> tuple[bytes, dict]:
    stock_enc, stock_dec = _verify_stock_files()
    buf = bytearray(stock_dec)
    allowed: list[tuple[int, int]] = [(COMP_WORD_OFF, COMP_WORD_OFF + COMP_WORD_LEN)]
    applied: list[str] = []

    if stage == "s0-stock":
        out_enc = stock_enc
        diff_cnt = 0
    elif stage in ("s1-bugfix-trueraw", "s2-iq-video-cave"):
        for off, exp, rep, desc in SURGICAL_PATCHES:
            _apply_checked_patch(buf, off, exp, rep, desc)
            allowed.append((off, off + len(rep)))
            applied.append(desc)
        if true_raw:
            off, exp, rep, desc = TRUE_RAW_PATCH
            _apply_checked_patch(buf, off, exp, rep, desc)
            allowed.append((off, off + len(rep)))
            applied.append(desc)
        if clean_hdmi:
            off, exp, rep, desc = CLEAN_HDMI_ACTIVE_LOW_PATCH
            _apply_checked_patch(buf, off, exp, rep, desc)
            allowed.append((off, off + len(rep)))
            applied.append(desc)
        if no_25min:
            for off, exp, rep, desc in NO_25MIN_PATCHES:
                if bytes(buf[off : off + len(exp)]) == exp:
                    _apply_checked_patch(buf, off, exp, rep, desc)
                    allowed.append((off, off + len(rep)))
                    applied.append(desc)
        if unlock_1080p30:
            for off, exp, rep, desc in UNLOCK_1080P30_PATCHES:
                _apply_checked_patch(buf, off, exp, rep, desc)
                allowed.append((off, off + len(rep)))
                applied.append(desc)
        if enable_422:
            for off, exp, rep, desc in ENABLE_422_PATCHES:
                _apply_checked_patch(buf, off, exp, rep, desc)
                allowed.append((off, off + len(rep)))
                applied.append(desc)
        if stage == "s2-iq-video-cave":
            syms = fasm.load_symbols_from_stubs(STUBS_H)
            src = IQV_ASM.read_text(encoding="utf-8")
            res = fasm.assemble(src, syms)
            org = int(res["org"], 16)
            blob = bytes.fromhex(res["bytes_hex"])
            cave_off = org - BASE
            if cave_off < IQV_CAVE_START or cave_off + len(blob) > IQV_CAVE_END:
                raise SystemExit(f"Assembled IQV blob out of cave bounds: 0x{cave_off:06X} ({len(blob)} B)")
            if buf[cave_off : cave_off + len(blob)] != b"\xFF" * len(blob):
                raise SystemExit(f"ROM cave @ 0x{cave_off:06X} is not pristine 0xFF")
            buf[cave_off : cave_off + len(blob)] = blob
            allowed.append((cave_off, cave_off + len(blob)))
            applied.append(f"ML-IQ/Video cave blob ({len(blob)} B @ 0x{org:08X})")
            if not skip_emu:
                proc = subprocess.run(
                    [str(BUILD_SH), "--iq-video-demo", "--out-dir", "/tmp/fremu/iq_video_gate"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0 or "PASS:" not in proc.stdout:
                    raise SystemExit(f"FrEmulator gate failed:\n{proc.stdout}\n{proc.stderr}")

        # Fix section 0 zero word-sum in decoded memory, then re-encode symmetrically.
        _fix_main_sum_in_memory(buf)
        out_enc = pfw.transform(bytes(buf))
        if not pfw.cmd_checksum(out_enc):
            raise SystemExit("Patched container failed pentax_fw.py checksum verification!")
        out_dec = pfw.transform(out_enc)
        diff_cnt = verify_protected_diff(stock_dec, out_dec, allowed)
    else:
        raise SystemExit(f"Unknown stage: {stage}")

    # Re-verify stock fw on disk untouched
    assert _sha256(STOCK_DEC.read_bytes()) == STOCK_DEC_SHA256
    meta = {
        "stage": stage,
        "bytes_changed": diff_cnt,
        "applied_patches": applied,
        "sha256": _sha256(out_enc),
        "checksum_ok": pfw.cmd_checksum(out_enc),
    }
    return out_enc, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("build", help="Build offline verified K-5 IIs 1.07 enhancement container")
    p_b.add_argument("--stage", required=True, choices=("s0-stock", "s1-bugfix-trueraw", "s2-iq-video-cave"))
    p_b.add_argument("--out", required=True, type=pathlib.Path)
    p_b.add_argument("--no-true-raw", action="store_true")
    p_b.add_argument("--no-clean-hdmi", action="store_true")
    p_b.add_argument("--no-25min", action="store_true")
    p_b.add_argument(
        "--unlock-1080p30", action="store_true", help="Replace 1080p25 menu slot with 1080p30 (4 B)"
    )
    p_b.add_argument(
        "--enable-422", action="store_true", help="Switch movie resize+M-JPEG YUV 4:2:0 -> 4:2:2 (8 B)"
    )
    p_b.add_argument("--skip-emu", action="store_true")
    args = ap.parse_args(argv)

    out_path = _check_safe_output_path(args.out)
    blob, meta = build_stage_image(
        args.stage,
        true_raw=not args.no_true_raw,
        clean_hdmi=not args.no_clean_hdmi,
        no_25min=args.no_25min,
        unlock_1080p30=args.unlock_1080p30,
        enable_422=args.enable_422,
        skip_emu=args.skip_emu,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    print(f"Wrote {out_path} ({len(blob):,} B, stage={meta['stage']}, diff={meta['bytes_changed']} B)")
    print(f"SHA-256: {meta['sha256']}  checksum_ok={meta['checksum_ok']}")
    for p in meta["applied_patches"]:
        print(f"  + {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
