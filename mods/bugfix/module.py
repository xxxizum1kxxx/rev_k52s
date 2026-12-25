"""Module 1: Mandatory stock firmware bugfixes (15 FR80 + 5 FM3 Sub-CPU = 20 verified fixes).

Always enabled in every custom K-5 IIs (1.07) firmware build. Zero overlap with FilmSim
(0x107CD800..0x107CEFFF) and zero bytes changed in BootROM, Body-CPU, or FM3 self-flasher.
"""
from __future__ import annotations

import pathlib
import struct
import subprocess

import fr80_asm as fasm

from mods.common import (
    BASE,
    BUILD_SH,
    EMULATE_SUBCPU,
    ROOT,
    STUBS_H,
    SUB_BASE_OFF,
    PatchArtifact,
    apply_checked_patch,
    jump_stub,
    resolve_python,
)

BUGFIX_CAVE_ASM = pathlib.Path(__file__).resolve().parent / "fr80_cave.s"

FINAL_CAVE_START = 0x7D2000
FINAL_CAVE_END = 0x7D2800
FM3_ASTRO_CAVE_RVA = 0x016200

# 10 instruction-verified, in-place FR80 stock firmware bug fixes (18 changed bytes across 16 sites).
FR80_INPLACE_BUGFIXES: tuple[tuple[int, bytes, bytes, str], ...] = (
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

# 5 FR80 cave-assisted stock bugfixes (W3C-B1, W3B-B2, W3B-B1, W3A-B5, W3A-B6):
# 3 accompanying in-place table/instruction edits + 11 jump hooks into 0x107D2000.
FR80_CAVE_INPLACE_BUGFIXES: tuple[tuple[int, bytes, bytes, str], ...] = (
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

FR80_CAVE_HOOKS: tuple[tuple[int, bytes, str, str], ...] = (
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
        wl.append(apply_checked_patch(buf, off, exp, rep, desc))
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


def apply_fr80_cave_bugfixes(
    dec: bytearray, stock_dec: bytes
) -> tuple[list[tuple[int, int]], list[str]]:
    """Apply the 5 cave-assisted FR80 stock fixes (W3C-B1, W3B-B2, W3B-B1, W3A-B5, W3A-B6)."""
    syms = fasm.load_symbols_from_stubs(STUBS_H)
    bundle = fasm.assemble(BUGFIX_CAVE_ASM.read_text(encoding="utf-8"), syms)
    org = int(bundle["org"], 16)
    blob = bytes.fromhex(bundle["bytes_hex"])
    cave_off = org - BASE
    cave_end = cave_off + len(blob)
    if cave_off != FINAL_CAVE_START or cave_end > FINAL_CAVE_END:
        raise SystemExit(
            f"FR80 bugfix blob [{cave_off:#x}, {cave_end:#x}) outside cave "
            f"[{FINAL_CAVE_START:#x}, {FINAL_CAVE_END:#x})"
        )
    if not all(b == 0xFF for b in stock_dec[cave_off:cave_end]):
        raise SystemExit(
            f"FR80 bugfix cave [{cave_off:#x}, {cave_end:#x}) is not all 0xFF in stock image"
        )
    dec[cave_off:cave_end] = blob
    wl: list[tuple[int, int]] = [(cave_off, cave_end)]
    notes: list[str] = [f"FR80 bugfix cave @ 0x{org:08X} ({len(blob)} B)"]

    for off, exp, rep, desc in FR80_CAVE_INPLACE_BUGFIXES:
        wl.append(apply_checked_patch(dec, off, exp, rep, desc))
        notes.append(desc)

    labels = bundle["labels"]
    for off, exp, label, desc in FR80_CAVE_HOOKS:
        if label not in labels:
            raise SystemExit(f"Missing label {label!r} in {BUGFIX_CAVE_ASM}")
        target = int(labels[label], 16)
        rep = jump_stub(target)
        wl.append(apply_checked_patch(dec, off, exp, rep, desc))
        notes.append(desc)

    return wl, notes


def apply_bugfix_module(dec: bytearray, stock_dec: bytes) -> PatchArtifact:
    """Apply all 20 verified stock firmware bugfixes (15 FR80 + 5 FM3 Sub-CPU)."""
    ranges: list[tuple[int, int]] = []
    notes: list[str] = []

    for off, exp, rep, desc in FR80_INPLACE_BUGFIXES:
        ranges.append(apply_checked_patch(dec, off, exp, rep, desc))
        notes.append(desc)

    cave_wl, cave_notes = apply_fr80_cave_bugfixes(dec, stock_dec)
    ranges.extend(cave_wl)
    notes.extend(cave_notes)

    fm3_wl, fm3_notes = apply_fm3_astro_patches(dec, base_offset=SUB_BASE_OFF)
    ranges.extend(fm3_wl)
    notes.extend(fm3_notes)

    return PatchArtifact(
        name="bugfix",
        ranges=ranges,
        notes=notes,
        touches_sub=True,
        meta={
            "bugs_fixed": 20,
            "fr80_inplace_sites": len(FR80_INPLACE_BUGFIXES),
            "fr80_cave_hooks": len(FR80_CAVE_HOOKS),
            "fm3_astro_bugs_fixed": 5,
        },
    )


def verify_bugfix_emulators(
    patched_fr80: pathlib.Path,
    patched_sub: pathlib.Path,
    *,
    true_raw: bool = False,
) -> None:
    """Execute live FrEmulator (15 FR80 fixes) and Unicorn Cortex-M3 (5 FM3 fixes) gates."""
    fremu_cmd = ["bash", str(BUILD_SH), "--verify-bugfix", str(patched_fr80)]
    if true_raw:
        fremu_cmd.append("--verify-true-raw")
    r_fr = subprocess.run(fremu_cmd, cwd=str(ROOT), check=False)
    if r_fr.returncode != 0:
        raise SystemExit("FrEmulator FR80 bugfix verification gate FAILED")

    r_sub = subprocess.run(
        [resolve_python(), str(EMULATE_SUBCPU), "--verify-astro-patched", str(patched_sub)],
        cwd=str(ROOT),
        check=False,
    )
    if r_sub.returncode != 0:
        raise SystemExit("Unicorn FM3 Sub-CPU AstroTracer S4-B1..B5 verification gate FAILED")
