"""Unit tests for Unicorn ARM Cortex-M3 Sub-CPU emulator helper."""
import importlib
import pathlib

import pytest

pytest.importorskip("unicorn")
emulate_subcpu = importlib.import_module("emulate_subcpu")
SUBCPU_PATH = pathlib.Path(__file__).resolve().parent.parent / "fw" / "subcpu_arm.bin"


def test_call_thumb_synthetic_add():
    # Thumb: ADDS R0, R0, R1 (0x1840) ; BX LR (0x4770)
    img = bytearray(b"\x00" * 0x1000)
    img[0x200:0x204] = b"\x40\x18\x70\x47"
    mu = emulate_subcpu.make_emulator(bytes(img))
    assert emulate_subcpu.call_thumb(mu, 0x200, (17, 25)) == 42


def test_invalid_probes_fail_before_mutating_an_emulator():
    with pytest.raises(ValueError, match="at most 3"):
        emulate_subcpu.call_thumb(None, 0, (1, 2, 3, 4))
    with pytest.raises(ValueError, match="positive"):
        emulate_subcpu.call_thumb(None, 0, max_insns=0)
    with pytest.raises(ValueError, match="same length"):
        emulate_subcpu.probe_mfs4_txrx(None, b"abc", b"a")
    for size in (0, 257):
        with pytest.raises(ValueError, match="nonempty"):
            emulate_subcpu.probe_mfs4_txrx(None, bytes(size), bytes(size))


@pytest.mark.skipif(not SUBCPU_PATH.exists(), reason="fw/subcpu_arm.bin not present")
def test_emulate_real_subcpu_routines():
    mu = emulate_subcpu.make_emulator(SUBCPU_PATH.read_bytes())

    # Version matches main firmware header BCD 01 07 18 10
    assert emulate_subcpu.probe_version(mu) == (0x01, 0x07, 0x18, 0x10)

    # Calibration block table: 10 SRAM pointers + out-of-range NULL
    blocks = emulate_subcpu.probe_calib_blocks(mu)
    assert len(blocks) == 11
    assert blocks[0] == 0x1FFFD220
    assert blocks[9] == 0x1FFFD170
    assert blocks[10] == 0

    # T100 hardware revision bits (PDIR4 & 0x3C) >> 2
    assert emulate_subcpu.probe_t100_hw_ver(mu, 0b0010_1000) == 0b1010
    assert emulate_subcpu.probe_t100_hw_ver(mu, 0xFF) == 0x0F

    # 16-byte MFS4 full-phase Tx then Rx
    tx = bytes([0x4E, *range(1, 16)])
    rx = bytes([0x59] + [0xA0 + i for i in range(15)])
    got_tx, got_rx = emulate_subcpu.probe_mfs4_txrx(mu, tx, rx)
    assert got_tx == tx
    assert got_rx == rx

    # AstroTracer solar-day rate bug & IMX071 Hall/Pixel-Shift Q8 calibration
    astro = emulate_subcpu.probe_astro_constants(SUBCPU_PATH.read_bytes())
    assert abs(astro["x_um_per_lsb"] - 0.932) < 1e-5
    assert abs(astro["y_um_per_lsb"] - 0.921) < 1e-5
    assert astro["q8_px_x"] == 1313
    assert astro["q8_px_y"] == 1329
    assert astro["drift_pct"] < -0.25


@pytest.mark.skipif(not SUBCPU_PATH.exists(), reason="fw/subcpu_arm.bin not present")
def test_stock_subcpu_reproduces_astro_bugs_and_patched_passes():
    from mods.bugfix import apply_fm3_astro_patches

    stock = SUBCPU_PATH.read_bytes()
    # Stock image must fail verify_astro_patched (reproducing S4-B2 solar-day drift)
    with pytest.raises(AssertionError, match="S4-B2"):
        emulate_subcpu.verify_astro_patched(stock, stock_sub=stock)

    # Apply the exact FM3 AstroTracer S4-B1..B5 patchset to a copy of subcpu_arm.bin
    patched = bytearray(stock)
    apply_fm3_astro_patches(patched, base_offset=0)
    res = emulate_subcpu.verify_astro_patched(bytes(patched), stock_sub=stock)
    assert abs(float(res["drift_pct"])) < 1e-4
    assert res["q8_500ms"] != (0, 0, 0)
