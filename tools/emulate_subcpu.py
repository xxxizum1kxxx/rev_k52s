#!/usr/bin/env python3
"""Emulate verified pure/IPC routines from K-5 IIs Sub-CPU (ARM Cortex-M3) in Unicorn.

Usage:
    .venv/bin/python tools/emulate_subcpu.py [fw/subcpu_arm.bin]
    .venv/bin/python tools/emulate_subcpu.py --verify-astro-patched <subcpu_or_fwdc218b.bin>
"""
from __future__ import annotations

import math
import pathlib
import struct
import sys

from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)

DEFAULT_IMAGE = pathlib.Path(__file__).resolve().parent.parent / "fw" / "subcpu_arm.bin"

FLASH_BASE = 0x00000000
FLASH_SIZE = 0x00040000  # 256 KiB
SRAM_BASE = 0x1FFF0000
SRAM_SIZE = 0x00020000   # covers 0x1FFFC000..0x2000FFFF alias boundary
MMIO_BASE = 0x40000000
MMIO_SIZE = 0x00040000
BITBAND_BASE = 0x42000000
BITBAND_SIZE = 0x00800000

STACK_TOP = 0x200037B8
STOP_ADDR = 0x0003FF00

# Sub-CPU function entry addresses (Thumb bit stripped for clarity; OR with 1 when branching)
FN_VER_MAJOR = 0x00012BDC
FN_VER_MINOR = 0x00012BE0
FN_VER_BUILD = 0x00012BE4
FN_VER_REV = 0x00012BE8
FN_CALIB_BLOCK = 0x000086BC
FN_T100_HW_VER = 0x0000E820
FN_MFS4_TXRX = 0x000009E2
FN_DEBUG_PRINTF = 0x00000840
FN_IPC_CMD06_GPS = 0x000018AC
FN_ASTRO_PLAYBACK_A = 0x00003EAC
FN_ASTRO_PLAYBACK_B_OUTER = 0x00003F0C
FN_ASTRO_TEST_GEN = 0x00004106
FN_ASTRO_CALC = 0x0000AA0C

SRAM_ASTRO_STATE_B = 0x1FFFC038
SRAM_ASTRO_MODE_FLAG = 0x1FFFCF78
SRAM_ASTRO_CFG_FLAG = 0x1FFFCFCE
SRAM_ASTRO_Q8_X = 0x1FFFCFF0
SRAM_ASTRO_Q8_Y = 0x1FFFCFF4
SRAM_ASTRO_Q8_THETA = 0x1FFFD070
SRAM_ASTRO_TICKS = 0x1FFFD134
SRAM_ASTRO_FOCAL_X8 = 0x1FFFD166
SRAM_ASTRO_TABLE = 0x1FFFF300
SRAM_GPS_BUF = 0x20002700
SRAM_MAG_ACC_PARSED = 0x200027A0

# FM3 peripheral addresses used by emulated routines
REG_GPIO_PDIR4 = 0x40033310
REG_MFS4_DATA = 0x40038408
BB_MFS4_TX_READY = 0x427082A8  # bit-band for 0x40038415 bit 2
BB_MFS4_RX_READY = 0x427080A8  # bit-band for 0x40038405 bit 2


def make_emulator(image_bytes: bytes) -> Uc:
    """Create a Unicorn ARM Cortex-M3/Thumb instance loaded with Sub-CPU flash."""
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(FLASH_BASE, FLASH_SIZE)
    mu.mem_write(FLASH_BASE, image_bytes)
    mu.mem_map(SRAM_BASE, SRAM_SIZE)
    mu.mem_map(MMIO_BASE, MMIO_SIZE)
    mu.mem_map(BITBAND_BASE, BITBAND_SIZE)
    # Place a Thumb NOP+BKPT trap at STOP_ADDR if needed; stop via uc_emu_start(until=...)
    mu.mem_write(STOP_ADDR, b"\x00\xbf\x00\xbe")
    return mu


def call_thumb(mu: Uc, func_addr: int, args: tuple[int, ...] = (), max_insns: int = 50_000) -> int:
    """Call a Thumb function with up to 3 integer args and return R0."""
    if len(args) > 3:
        raise ValueError("call_thumb accepts at most 3 register arguments")
    if max_insns < 1:
        raise ValueError("max_insns must be positive")
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)
    regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
    for reg, val in zip(regs, args, strict=False):
        mu.reg_write(reg, val & 0xFFFFFFFF)
    mu.emu_start(func_addr | 1, STOP_ADDR, count=max_insns)
    if mu.reg_read(UC_ARM_REG_PC) & ~1 != STOP_ADDR:
        raise RuntimeError(f"emulation of 0x{func_addr:05X} did not return cleanly")
    return mu.reg_read(UC_ARM_REG_R0)


def probe_version(mu: Uc) -> tuple[int, int, int, int]:
    return (
        call_thumb(mu, FN_VER_MAJOR),
        call_thumb(mu, FN_VER_MINOR),
        call_thumb(mu, FN_VER_BUILD),
        call_thumb(mu, FN_VER_REV),
    )


def probe_calib_blocks(mu: Uc) -> list[int]:
    return [call_thumb(mu, FN_CALIB_BLOCK, (i,)) for i in range(11)]


def probe_t100_hw_ver(mu: Uc, raw_pdir4: int) -> int:
    mu.mem_write(REG_GPIO_PDIR4, struct.pack("<I", raw_pdir4))
    return call_thumb(mu, FN_T100_HW_VER)


def probe_mfs4_txrx(mu: Uc, tx_payload: bytes, rx_reply: bytes) -> tuple[bytes, bytes]:
    """Emulate FUN_000009E2 (16-byte MFS4 full-phase Tx then Rx) and capture wire bytes."""
    if len(tx_payload) != len(rx_reply):
        raise ValueError("MFS4 transmit and receive buffers must have the same length")
    n = len(tx_payload)
    tx_buf = 0x20001000
    rx_buf = 0x20001100
    if not 0 < n <= rx_buf - tx_buf:
        raise ValueError("MFS4 buffers must be nonempty and must not overlap")
    mu.mem_write(tx_buf, tx_payload)
    mu.mem_write(rx_buf, b"\x00" * n)
    # Mark both TX-ready and RX-ready bit-band flags high
    mu.mem_write(BB_MFS4_TX_READY, struct.pack("<I", 1))
    mu.mem_write(BB_MFS4_RX_READY, struct.pack("<I", 1))

    captured_tx = bytearray()
    rx_idx = 0

    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

    def on_write(_uc, _access, address, _size, value, _user):
        if address == REG_MFS4_DATA:
            captured_tx.append(value & 0xFF)

    def on_read(uc, _access, address, _size, _value, _user):
        nonlocal rx_idx
        if address == REG_MFS4_DATA and rx_idx < len(rx_reply):
            uc.mem_write(REG_MFS4_DATA, struct.pack("<H", rx_reply[rx_idx]))
            rx_idx += 1

    hw = mu.hook_add(UC_HOOK_MEM_WRITE, on_write, begin=REG_MFS4_DATA, end=REG_MFS4_DATA + 3)
    hr = mu.hook_add(UC_HOOK_MEM_READ, on_read, begin=REG_MFS4_DATA, end=REG_MFS4_DATA + 3)
    try:
        call_thumb(mu, FN_MFS4_TXRX, (tx_buf, rx_buf, n))
    finally:
        mu.hook_del(hw)
        mu.hook_del(hr)

    rx_out = bytes(mu.mem_read(rx_buf, n))
    return bytes(captured_tx), rx_out


def probe_astro_constants(image_bytes: bytes) -> dict[str, float | int]:
    """Read & verify FM3 Hall-sensor um/LSB, Pixel Shift Q8 offsets, and AstroTracer rotation rate."""
    x_um = struct.unpack_from("<f", image_bytes, 0x0AC84)[0]
    y_um = struct.unpack_from("<f", image_bytes, 0x0AC88)[0]
    rate = struct.unpack_from("<f", image_bytes, 0x0AC64)[0]
    sidereal = 2.0 * math.pi / 86164.0905
    solar = 2.0 * math.pi / 86400.0
    pitch = 4.78
    return {
        "x_um_per_lsb": x_um,
        "y_um_per_lsb": y_um,
        "x_lsb_per_px": pitch / x_um,
        "y_lsb_per_px": pitch / y_um,
        "q8_px_x": round((pitch / x_um) * 256.0),
        "q8_px_y": round((pitch / y_um) * 256.0),
        "rate_rad_s": rate,
        "solar_rad_s": solar,
        "sidereal_rad_s": sidereal,
        "drift_pct": (rate - sidereal) / sidereal * 100.0,
    }


def extract_subcpu_image(raw: bytes) -> bytes:
    """Accept either a 256 KiB raw subcpu_arm.bin or a 0xAC0000 FWDC218B container."""
    if len(raw) == FLASH_SIZE:
        return raw
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import pentax_fw as pfw

    if len(raw) == pfw.SIZE:
        dec = raw if pfw.is_decoded(raw) else pfw.transform(raw)
        return dec[0xA80000:0xAC0000]
    raise ValueError(f"Unsupported image size {len(raw):#x}; expected 0x40000 or 0xAC0000")


def _seed_astro_scene(mu: Uc, focal_mm: float = 200.0) -> None:
    """Seed deterministic O-GPS1 telemetry (35N, 180S, mag/accel) and focal length in FM3 SRAM."""
    # Stub debug UART printf (0x00840 -> BX LR) so headless Unicorn never spins on UART TX-ready.
    mu.mem_write(FN_DEBUG_PRINTF, b"\x70\x47")
    mu.mem_write(SRAM_ASTRO_FOCAL_X8, struct.pack("<H", round(focal_mm * 8.0)))
    buf = bytearray(0xA0)
    struct.pack_into(">I", buf, 0x00, 35_000_000)   # 35.0 deg N
    struct.pack_into(">I", buf, 0x88, 180_000_000)  # 180.0 deg S
    struct.pack_into(">h", buf, 0x8F, 100)
    struct.pack_into(">h", buf, 0x91, 500)
    struct.pack_into(">h", buf, 0x93, 200)
    struct.pack_into(">h", buf, 0x95, 50)
    struct.pack_into(">h", buf, 0x97, -800)
    struct.pack_into(">h", buf, 0x99, 600)
    mu.mem_write(SRAM_GPS_BUF, bytes(buf))


def _read_q8_targets(mu: Uc) -> tuple[int, int, int]:
    qx, qy = struct.unpack("<2i", mu.mem_read(SRAM_ASTRO_Q8_X, 8))
    qt = struct.unpack("<i", mu.mem_read(SRAM_ASTRO_Q8_THETA, 4))[0]
    return qx, qy, qt


def verify_astro_patched(
    patched_sub: bytes,
    stock_sub: bytes | None = None,
) -> dict[str, object]:
    """Live Unicorn verification of all 5 FM3 AstroTracer & O-GPS1 bug fixes (S4-B1..B5)."""
    if len(patched_sub) != FLASH_SIZE:
        raise ValueError(f"Expected 256 KiB Sub-CPU image, got {len(patched_sub):#x}")
    if stock_sub is None and DEFAULT_IMAGE.is_file():
        stock_sub = DEFAULT_IMAGE.read_bytes()

    # 0. Regression check on core Sub-CPU functions
    mu = make_emulator(patched_sub)
    ver = probe_version(mu)
    if ver != (0x01, 0x07, 0x18, 0x10):
        raise AssertionError(f"Unexpected Sub-CPU version: {ver}")
    blocks = probe_calib_blocks(mu)
    if blocks[0] != 0x1FFFD220 or blocks[9] != 0x1FFFD170 or blocks[10] != 0:
        raise AssertionError(f"Calibration block table regression: {blocks}")
    tx = bytes([0x4E, *range(1, 16)])
    rx = bytes([0x59] + [0xA0 + i for i in range(15)])
    if probe_mfs4_txrx(mu, tx, rx) != (tx, rx):
        raise AssertionError("MFS4 16B TxRx regression")

    # 1. S4-B2: Sidereal angular rate constant & full 300-point spherical-trig trajectory (0x0AA0C)
    astro = probe_astro_constants(patched_sub)
    if abs(float(astro["drift_pct"])) > 1e-4:
        raise AssertionError(f"S4-B2 sidereal rate drift too large: {astro['drift_pct']:.6f}%")

    _seed_astro_scene(mu, focal_mm=200.0)
    call_thumb(mu, FN_ASTRO_CALC, (SRAM_ASTRO_TABLE,), max_insns=20_000_000)
    tbl = [
        struct.unpack_from("<3h", mu.mem_read(SRAM_ASTRO_TABLE + k * 6, 6))
        for k in range(300)
    ]
    if tbl[0] != (0, 0, 0):
        raise AssertionError(f"Expected table[0] == (0, 0, 0), got {tbl[0]}")
    if stock_sub is not None:
        mu_stock = make_emulator(stock_sub)
        _seed_astro_scene(mu_stock, focal_mm=200.0)
        call_thumb(mu_stock, FN_ASTRO_CALC, (SRAM_ASTRO_TABLE,), max_insns=20_000_000)
        stock_299 = struct.unpack_from("<3h", mu_stock.mem_read(SRAM_ASTRO_TABLE + 299 * 6, 6))
        # Sidereal rate (+0.2738%) increases 299s magnitude vs solar day across active axes
        if abs(tbl[299][1]) <= abs(stock_299[1]) or abs(tbl[299][2]) <= abs(stock_299[2]):
            raise AssertionError(
                f"S4-B2 trajectory did not scale up vs solar day: patched={tbl[299]} stock={stock_299}"
            )

    # 2. S4-B4 + S4-B3: Sub-second Q8 linear interpolation on BOTH playback paths (0x03EAC & 0x03F0C)
    # Check dead-zone elimination at t = 500 ms and t = 1500 ms (stock returns 0 at both!)
    mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", 500 * 2500))
    call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
    q_500 = _read_q8_targets(mu)
    expected_500 = tuple((tbl[1][c] * 128) for c in range(3))
    if q_500 != expected_500 or q_500 == (0, 0, 0):
        raise AssertionError(f"S4-B4 500ms dead-zone not fixed: got {q_500}, expected {expected_500}")

    # Check exact table alignment at integer seconds (t = 0, 1s, 2s, 150s, 298s, 299s)
    for sec in (0, 1, 2, 150, 298, 299):
        mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", sec * 1000 * 2500))
        call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
        got_q8 = _read_q8_targets(mu)
        want_q8 = tuple(v << 8 for v in tbl[sec])
        if got_q8 != want_q8:
            raise AssertionError(f"S4-B4 integer second {sec}s mismatch: got {got_q8} != {want_q8}")

    # Check monotonic sub-second smoothness every 100 ms across 0..5000 ms and 298000..300000 ms
    prev_y = None
    for t_ms in (*range(0, 5100, 100), *range(298_000, 300_100, 100)):
        if t_ms == 298_000:
            prev_y = None
        mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", t_ms * 2500))
        call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
        _, qy, _ = _read_q8_targets(mu)
        if prev_y is not None and qy < prev_y:
            raise AssertionError(f"S4-B4 non-monotonic Y step at {t_ms}ms: {qy} < {prev_y}")
        prev_y = qy

    # Check Playback Path B (0x03F0C -> 0x0400A) produces identical Q8 output at t = 1500 ms!
    mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", 1500 * 2500))
    call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
    q_1500_a = _read_q8_targets(mu)
    mu.mem_write(SRAM_ASTRO_Q8_X, b"\x00" * 8)
    mu.mem_write(SRAM_ASTRO_Q8_THETA, b"\x00" * 4)
    mu.mem_write(SRAM_ASTRO_CFG_FLAG, b"\x04")
    mu.mem_write(SRAM_ASTRO_MODE_FLAG, b"\x10")
    mu.mem_write(SRAM_ASTRO_STATE_B + 3, b"\xA2")
    call_thumb(mu, FN_ASTRO_PLAYBACK_B_OUTER, (1, 0, 0), max_insns=10_000)
    q_1500_b = _read_q8_targets(mu)
    if q_1500_b != q_1500_a or q_1500_b == (0, 0, 0):
        raise AssertionError(f"S4-B4 Path B mismatch @ 1500ms: B={q_1500_b} vs A={q_1500_a}")

    # 3. S4-B3: Unsigned 2.5 MHz tick counter past 858.99s (0x80000000) and near 0xFFFFFFFF
    q_300s = None
    mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", 300_000 * 2500))
    call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
    q_300s = _read_q8_targets(mu)
    for high_ticks in (900_000 * 2500, 0x8000_0000, 0xFFFF_FB1E, 0xFFFF_FFFF):
        mu.mem_write(SRAM_ASTRO_TICKS, struct.pack("<I", high_ticks))
        call_thumb(mu, FN_ASTRO_PLAYBACK_A, (), max_insns=10_000)
        if _read_q8_targets(mu) != q_300s:
            raise AssertionError(f"S4-B3 unsigned tick overflow at ticks={high_ticks:#x}")

    # 4. S4-B1: O-GPS1 cmd=0x06 packet bounds check (seq > 12 must write 0 bytes & preserve flag)
    pkt_buf = 0x20001000
    mu.mem_write(SRAM_MAG_ACC_PARSED, b"\xAA" * 64)
    mu.mem_write(SRAM_ASTRO_MODE_FLAG, b"\x04")
    for bad_seq in (13, 14, 64, 128, 255):
        mu.mem_write(pkt_buf, bytes([0x06, bad_seq]) + b"\x55" * 14)
        call_thumb(mu, FN_IPC_CMD06_GPS, (pkt_buf,), max_insns=10_000)
    if mu.mem_read(SRAM_MAG_ACC_PARSED, 64) != b"\xAA" * 64:
        raise AssertionError("S4-B1 failed: seq > 12 overflowed past 0x2000279F into 0x200027A0!")
    if mu.mem_read(SRAM_ASTRO_MODE_FLAG, 1) != b"\x04":
        raise AssertionError("S4-B1 failed: seq > 12 clobbered 0x1FFFCF78 flag!")
    # Verify valid seq=0 (13 B) and seq=12 (4 B) still work identically to stock
    mu.mem_write(pkt_buf, bytes([0x06, 0, *range(1, 14), 0x99]))
    call_thumb(mu, FN_IPC_CMD06_GPS, (pkt_buf,), max_insns=10_000)
    if mu.mem_read(SRAM_GPS_BUF, 13) != bytes(range(1, 14)):
        raise AssertionError("S4-B1 regression on valid seq=0")
    mu.mem_write(pkt_buf, bytes([0x06, 12, 0xDE, 0xAD, 0xBE, 0xEF]) + b"\x99" * 10)
    call_thumb(mu, FN_IPC_CMD06_GPS, (pkt_buf,), max_insns=10_000)
    if mu.mem_read(SRAM_GPS_BUF + 156, 4) != b"\xDE\xAD\xBE\xEF":
        raise AssertionError("S4-B1 regression on valid seq=12")
    if mu.mem_read(SRAM_MAG_ACC_PARSED, 64) != b"\xAA" * 64:
        raise AssertionError("S4-B1 seq=12 overflowed into 0x200027A0")
    if mu.mem_read(SRAM_ASTRO_MODE_FLAG, 1) != b"\x00":
        raise AssertionError("S4-B1 seq=12 did not clear bit 2 of 0x1FFFCF78")

    # 5. S4-B5: AstroTracer test generator (0x04106) writes 300 entries, NOT 301
    mu.mem_write(SRAM_ASTRO_TABLE + 299 * 6, b"\xCC" * 18)
    call_thumb(mu, FN_ASTRO_TEST_GEN, (), max_insns=50_000)
    if mu.mem_read(SRAM_ASTRO_TABLE + 299 * 6, 6) == b"\xCC" * 6:
        raise AssertionError("S4-B5 regression: entry 299 was not written")
    if mu.mem_read(SRAM_ASTRO_TABLE + 300 * 6, 12) != b"\xCC" * 12:
        raise AssertionError("S4-B5 failed: entry 300 (301st item) overflowed 0x1FFFFA08!")

    return {
        "rate_rad_s": astro["rate_rad_s"],
        "drift_pct": astro["drift_pct"],
        "table_1": tbl[1],
        "table_299": tbl[299],
        "q8_500ms": q_500,
        "q8_1500ms": q_1500_a,
        "q8_300s": q_300s,
    }


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "--verify-astro-patched":
        if len(argv) < 3:
            print("usage: emulate_subcpu.py --verify-astro-patched <subcpu_or_fwdc218b.bin>", file=sys.stderr)
            return 2
        target_path = pathlib.Path(argv[2])
        if not target_path.is_file():
            print(f"error: missing {target_path}", file=sys.stderr)
            return 1
        sub_bytes = extract_subcpu_image(target_path.read_bytes())
        res = verify_astro_patched(sub_bytes)
        print(
            f"OK  FM3 AstroTracer S4-B1..B5 verified in Unicorn: "
            f"rate={res['rate_rad_s']:.8e} rad/s (drift={res['drift_pct']:+.6f}%), "
            f"q8@500ms={res['q8_500ms']}, q8@1500ms={res['q8_1500ms']}, tbl[299]={res['table_299']}"
        )
        return 0

    img_path = pathlib.Path(argv[1]) if len(argv) > 1 else DEFAULT_IMAGE
    if not img_path.exists():
        print(f"error: missing {img_path}", file=sys.stderr)
        return 1
    data = extract_subcpu_image(img_path.read_bytes())
    mu = make_emulator(data)

    ver = probe_version(mu)
    print(f"Sub-CPU FW version: {ver[0]:02d}.{ver[1]:02d}.{ver[2]:02d}.{ver[3]:02d} "
          f"(hex BCD: {ver[0]:02X} {ver[1]:02X} {ver[2]:02X} {ver[3]:02X})")

    blocks = probe_calib_blocks(mu)
    print("Calibration block pointers (FUN_000086bc):")
    for i, ptr in enumerate(blocks):
        print(f"  block[{i:2d}] = 0x{ptr:08X}")

    t100 = [probe_t100_hw_ver(mu, v << 2) for v in (0, 5, 0xF)]
    print(f"T100 hw rev probe (0, 5, 15): {t100}")

    tx = bytes([0x4E, *range(1, 16)])
    rx = bytes([0x59] + [0xA0 + i for i in range(15)])
    got_tx, got_rx = probe_mfs4_txrx(mu, tx, rx)
    print(f"MFS4 TxRx 16B: tx_match={got_tx == tx} rx_match={got_rx == rx}")
    if got_tx != tx or got_rx != rx:
        return 1
    astro = probe_astro_constants(data)
    print(
        f"SR/Astro: X={astro['x_um_per_lsb']:.3f}um/LSB ({astro['x_lsb_per_px']:.3f} LSB/px, "
        f"Q8={astro['q8_px_x']}), Y={astro['y_um_per_lsb']:.3f}um/LSB "
        f"({astro['y_lsb_per_px']:.3f} LSB/px, Q8={astro['q8_px_y']}), "
        f"drift={astro['drift_pct']:.4f}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
