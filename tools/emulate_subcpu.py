#!/usr/bin/env python3
"""Emulate verified pure/IPC routines from K-5 IIs Sub-CPU (ARM Cortex-M3) in Unicorn.

Usage:
    python3 tools/emulate_subcpu.py [fw/subcpu_arm.bin]
"""
from __future__ import annotations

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
    assert len(tx_payload) == len(rx_reply)
    n = len(tx_payload)
    tx_buf = 0x20001000
    rx_buf = 0x20001100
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
    """Read & verify FM3 Hall-sensor um/LSB, Pixel Shift Q8 offsets, and AstroTracer solar-day bug."""
    import math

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


def main(argv: list[str]) -> int:
    img_path = pathlib.Path(argv[1]) if len(argv) > 1 else DEFAULT_IMAGE
    if not img_path.exists():
        print(f"error: missing {img_path}", file=sys.stderr)
        return 1
    data = img_path.read_bytes()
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
