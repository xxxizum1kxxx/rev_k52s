"""Unit tests for Unicorn ARM Cortex-M3 Sub-CPU emulator helper."""
import importlib
import pathlib
import struct

import pytest

pytest.importorskip("unicorn")
emulate_subcpu = importlib.import_module("emulate_subcpu")
SUBCPU_PATH = pathlib.Path(__file__).resolve().parent.parent / "fw" / "subcpu_arm.bin"
COMPOSITION = SUBCPU_PATH.parents[1] / "tools" / "fremu" / "fixtures" / "composition.tsv"


def test_call_thumb_synthetic_add():
    # Thumb: ADDS R0, R0, R1 (0x1840) ; BX LR (0x4770)
    img = bytearray(b"\x00" * 0x1000)
    img[0x200:0x204] = b"\x40\x18\x70\x47"
    mu = emulate_subcpu.make_emulator(bytes(img))
    assert emulate_subcpu.call_thumb(mu, 0x200, (17, 25)) == 42


@pytest.mark.skipif(not SUBCPU_PATH.exists(), reason="fw/subcpu_arm.bin not present")
def test_fm3_reset_and_command_symbols_match_thumb_pointers():
    from fr80_asm import load_symbols_from_tsv

    image = SUBCPU_PATH.read_bytes()
    names = load_symbols_from_tsv(SUBCPU_PATH.parents[1] / "notes/subcpu-names.tsv")
    assert struct.unpack_from("<II", image) == (emulate_subcpu.STACK_TOP, names["Reset_entry"] | 1)
    entries = {}
    for off in range(0x14BD4, 0x14BD4 + 24 * 8, 8):
        command, pointer = struct.unpack_from("<iI", image, off)
        if command == -1:
            assert pointer == 0
            break
        assert command not in entries and pointer & 1
        entries[command] = pointer - 1
    assert len(entries) == 23
    covered = set()
    for name, address in names.items():
        if name.startswith("ipc_cmd_"):
            command = int(name.split("_")[2], 16)
            assert address == entries[command], name
            covered.add(command)
    assert covered == entries.keys()


@pytest.mark.skipif(not SUBCPU_PATH.exists(), reason="fw/subcpu_arm.bin not present")
def test_fm3_reset_scatter_loads_ram_before_c_runtime():
    image = SUBCPU_PATH.read_bytes()
    table, end = (0x160 + v for v in struct.unpack_from("<II", image, 0x160))
    assert list(struct.iter_unpack("<4I", image[table:end])) == [
        (0x15AE4, 0x1FFFC000, 0x1184, 0x168),
        (0x30000, 0x20003800, 0x050C, 0x1C4),
        (0x16150, 0x1FFFD184, 0x6634, 0x1E0),
    ]
    assert all(v == 0xFF for v in image[0x16150:0x30000] + image[0x3050C:0x3FF80])
    outputs = []
    for pattern in (b"\xA5", b"\x5A"):
        mu = emulate_subcpu.make_emulator(image)
        mu.mem_write(0x1FFFBFFC, pattern * (0x20003D10 - 0x1FFFBFFC))
        mu.mem_write(0x40010004, b"\x52")
        sp, entry = struct.unpack_from("<II", image)
        mu.reg_write(emulate_subcpu.UC_ARM_REG_SP, sp)
        mu.emu_start(entry, 0x210, count=85_000)
        assert mu.reg_read(emulate_subcpu.UC_ARM_REG_PC) == 0x210
        assert mu.reg_read(emulate_subcpu.UC_ARM_REG_SP) == sp
        outputs.append(mu.mem_read(0x1FFFC000, 0x1184))
        assert mu.mem_read(0x1FFFD184, 0x6634) == bytes(0x6634)
        assert mu.mem_read(0x20003800, 0x50C) == image[0x30000:0x3050C]
        for addr, size in ((0x1FFFBFFC, 4), (sp, 0x20003800 - sp), (0x20003D0C, 4)):
            assert mu.mem_read(addr, size) == pattern * size
    assert outputs[0] == outputs[1]
    assert struct.unpack_from("<I", outputs[0], 0xD98)[0] == 0x12A2F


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
def test_composition_packets_match_the_body_and_fr80_vectors():
    """Run the FM3 half of the shared 05/5B cases, with zero calibration and sensor state."""
    image = SUBCPU_PATH.read_bytes()
    seen = set()
    addr = 0x20002000
    for line in COMPOSITION.read_text(encoding="ascii").splitlines():
        if line.startswith("#"):
            continue
        x, y, rotation, tx, rx = line.split("\t")
        axes = int(x), int(y), int(rotation)
        seen.add(axes)
        command, expected = bytes.fromhex(tx), bytes.fromhex(rx)
        assert command[:6] == bytes([5, 0, 7]) + struct.pack("bbb", *axes)
        assert len(command) == 16 and command[15] == sum(command[:15]) & 255
        mu = emulate_subcpu.make_emulator(image)
        mu.mem_write(addr, command)
        emulate_subcpu.call_thumb(mu, 0xDE7C, (addr,))  # command 05, all three axes
        assert mu.mem_read(0x1FFFC16C, 3) == command[3:6]
        emulate_subcpu.call_thumb(mu, 0xC7A8)
        emulate_subcpu.call_thumb(mu, 0xD5DA)  # apply composition or neutral branch
        applied = struct.unpack("bbb", mu.mem_read(0x1FFFC12A, 3))
        limit = 16 if axes[2] else 24
        assert applied == tuple(max(-n, min(n, a)) for n, a in zip((limit, limit, 8), axes, strict=True))
        emulate_subcpu.call_thumb(mu, 0xB480)  # update the status cache
        mu.mem_write(addr + 32, bytes([0xA5]) * 16)
        emulate_subcpu.call_thumb(mu, 0xF0A, (addr + 32,))  # build a later 5B report
        report = bytes(mu.mem_read(addr + 32, 16))
        assert report == expected, axes
        assert report[15] == sum(report[:15]) & 255
        assert struct.unpack_from("bbb", report, 7) == (applied[0], applied[1], 2 * applied[2])
        assert emulate_subcpu.probe_mfs4_txrx(mu, report, command) == (report, command)
    assert len(seen) == 18


@pytest.mark.skipif(not SUBCPU_PATH.exists(), reason="fw/subcpu_arm.bin not present")
def test_composition_partial_updates_axis_sign_and_saturation():
    mu = emulate_subcpu.make_emulator(SUBCPU_PATH.read_bytes())
    request = 0x20002000
    for mask in range(8):
        mu.mem_write(0x1FFFC16C, bytes([11, 12, 13]))
        mu.mem_write(request, bytes([5, 0, mask, 1, 2, 3]) + bytes(10))
        emulate_subcpu.call_thumb(mu, 0xDE7C, (request,))
        assert mu.mem_read(0x1FFFC16C, 3) == bytes(i + (1 if mask & (1 << i) else 11) for i in range(3))

    # The sign flags in calibration block zero apply before the signed clamps.
    # Arm's byte store wraps -(-128) back to -128.
    cal = emulate_subcpu.call_thumb(mu, 0x86BC, (0,))
    for flags in range(8):
        mu.mem_write(cal + 4, struct.pack("<H", flags << 8))
        for axis in range(3):
            for value in range(-128, 128):
                raw = [22, -23, 0]
                raw[axis] = value
                mu.mem_write(0x1FFFC12A, struct.pack("bbb", *raw))
                emulate_subcpu.call_thumb(mu, 0xD42C)
                signed = [-a if flags & (1 << i) and a != -128 else a for i, a in enumerate(raw)]
                limit = 16 if signed[2] else 24
                expected = tuple(max(-n, min(n, a)) for n, a in zip((limit, limit, 8), signed, strict=True))
                assert struct.unpack("bbb", mu.mem_read(0x1FFFC12A, 3)) == expected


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
