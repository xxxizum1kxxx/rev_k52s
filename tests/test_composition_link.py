"""K-5 IIs 1.07 live FR80 / Body FR / FM3 composition transactions."""

import importlib
import os
import pathlib
import select
import struct
import subprocess

import pytest

uc = pytest.importorskip("unicorn")
arm = importlib.import_module("emulate_subcpu")
ROOT = pathlib.Path(__file__).resolve().parents[1]
FREMU = ROOT / "tools/fremu"
EMU = ROOT / "tools/nikon-firmware-tools/Java/Emulator"
FW = ROOT / "fw"
LOOP = 0x1336C
REQUEST = 0x42666298
READY = 0x4266803C
ZERO = bytes(16)
pytestmark = pytest.mark.skipif(
    not EMU.is_dir()
    or not all(
        (FW / name).is_file()
        for name in (
            "fwdc218b_dec.bin",
            "bodycpu_fr.bin",
            "subcpu_arm.bin",
        )
    ),
    reason="requires all three decoded stock images and FrEmulator",
)


@pytest.fixture(scope="module")
def java_peer(tmp_path_factory):
    out = pathlib.Path(os.environ.get("FREMU_OUT") or "/tmp/fremu")
    java = pathlib.Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else pathlib.Path()
    classes = tmp_path_factory.mktemp("composition")
    paths = (classes, out / "harness", out / "classes", EMU / "lib/*", FREMU / "fixtures")
    cp = os.pathsep.join(map(str, paths))
    subprocess.run([FREMU / "build.sh"], cwd=ROOT, check=True, timeout=120)
    subprocess.run(
        [java / "javac", "-cp", cp, "-d", classes, ROOT / "tests/fremu/K5CompositionProbe.java"],
        cwd=ROOT,
        check=True,
        timeout=60,
    )
    return [java / "java", "-cp", cp, "K5CompositionProbe"]


def calibration_groups(marked):
    # Body directory ID, wire length before padding, FM3 fields in SRAM order.
    layouts = (
        (0x01, 48, "I22H"),
        (0x11, 24, "I4H4B4H"),
        (0x12, 14, "I5H"),
        (0x13, 28, "I8H8B"),
        (0x14, 24, "I7H6B"),
        (0x15, 24, "I9H"),
        (0x16, 22, "I9H"),
        (0x1A, 18, "I7H"),
        (0x1B, 10, "I3H"),
        (0x1C, 6, "I2B"),
    )
    body = (FW / "bodycpu_fr.bin").read_bytes()
    table = body[0x78000:]
    count = struct.unpack_from(">H", table, 4)[0]
    records = {k: table[p : p + n] for k, p, n in struct.iter_unpack(">3H", table[6 : 6 + 6 * count])}
    cursor = 1
    for key, size, fmt in layouts:
        src = records[key]
        if marked:
            src = bytes(range(cursor, cursor + len(src)))
        cursor += len(src)
        wire = src[:size]
        if key == 0x11:
            wire = src[:20] + src[21::2]  # low bytes of four big-endian halfwords
            src = wire
        elif key == 0x1A:
            wire = src[:10] + src[12:14] + src[10:12] + src[16:18] + src[14:16]
        assert len(wire) == size
        # The receiver undoes group 7's permutation. It never stores the last
        # two bytes transmitted for group 5 (ID 15).
        decoded = struct.pack("<" + fmt, *struct.unpack_from(">" + fmt, src))
        yield wire, decoded
    assert cursor == 233
    yield b"", bytes(4)  # group 10 has no directory record


class Link:
    """Run the ARM until the next GPIO transition. Only FIFO bytes cross the pipe."""

    def __init__(self, peer):
        self.peer = peer
        self.mu = arm.make_emulator((FW / "subcpu_arm.bin").read_bytes())
        self.mu.mem_map(0xE000E000, 0x1000)
        self.tx = bytearray()
        self.rx = bytearray()
        self.events = []
        self.frames = 0
        for pc in (0x1A9C, 0xE052, 0xE666, 0xD65A, 0xC7A8, 0xB480, 0xD42C):
            self.mu.hook_add(uc.UC_HOOK_CODE, self.record, begin=pc, end=pc)
        self.mu.hook_add(
            uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE,
            self.serial,
            begin=arm.REG_MFS4_DATA,
            end=arm.REG_MFS4_DATA + 1,
        )

    def line(self):
        # Unbuffered binary pipes so a second line cannot hide in a text decoder.
        assert select.select([self.peer.stdout], [], [], 15)[0], "Timed out waiting for Body FR"
        line = self.peer.stdout.readline()
        assert line, "FR peer stopped early"
        return line.decode("ascii").strip()

    def send(self, text):
        self.peer.stdin.write(text.encode("ascii") + b"\n")

    def serial(self, mu, access, address, size, value, _):
        assert size == 2 and address == arm.REG_MFS4_DATA
        if access == uc.UC_MEM_WRITE:
            assert not self.rx
            self.tx.append(value)
        else:
            assert len(self.tx) == 16
            mu.mem_write(address, struct.pack("<H", self.rx.pop(0)))

    def record(self, _mu, pc, _size, _):
        self.events.append(pc)

    def read(self, address, size=4):
        return int.from_bytes(self.mu.mem_read(address, size), "little")

    def pin(self, address, value):
        self.mu.mem_write(address, struct.pack("<I", value))

    def run_to(self, end):
        # Explicit breakpoints also work inside previously translated Thumb blocks.
        def stop(mu, _pc, _size, _):
            mu.emu_stop()

        h = self.mu.hook_add(uc.UC_HOOK_CODE, stop, begin=end, end=end)
        try:
            start = self.mu.reg_read(arm.UC_ARM_REG_PC)
            self.mu.emu_start(start | 1, arm.STOP_ADDR, count=150_000)
            pc = self.mu.reg_read(arm.UC_ARM_REG_PC)
            assert pc == end, f"{start:05X} did not reach {end:05X}, PC={pc:05X}"
        finally:
            self.mu.hook_del(h)

    def exchange(self, header, end, *, irq=False):
        assert self.line() == ("IRQ" if irq else "REQUEST")
        if not irq:
            self.pin(REQUEST, 1)
        self.tx.clear()
        self.run_to(0xA4A)  # 09E2 queued all sixteen halfword writes, E82E(1)
        assert self.read(READY) == 1 and len(self.tx) == 16
        assert sum(self.tx[:15]) & 255 == self.tx[15]
        self.send(self.tx.hex())
        if irq:
            self.pin(REQUEST, 1)  # Body IRQ 12 has a pending empty reply
        tag, data = self.line().split()
        packet = bytes.fromhex(data)
        assert tag == "DATA" and len(packet) == 16
        assert packet[0] == header and sum(packet[:15]) & 255 == packet[15]
        self.rx.extend(packet)
        self.run_to(0xA68)  # all reads done
        assert not self.rx
        self.pin(REQUEST, 0)
        self.run_to(0xE832)
        assert self.read(READY) == 0
        self.send("LOW")
        self.run_to(end)
        assert self.read(0x1FFFC020) == 0  # no handshake timeout
        self.frames += 1
        return packet, bytes(self.tx)

    def boot(self, marked=False):
        self.mu.reg_write(arm.UC_ARM_REG_SP, self.read(0))
        self.mu.reg_write(arm.UC_ARM_REG_PC, self.read(4))
        self.pin(0x40010004, 0x52)  # clocks ready
        for base in (0x424E0000, 0x424E2000, 0x424E4000):
            self.pin(base + 0x784, 1)
            self.pin(base + 0x3C, 1)
        self.run_to(0x13118)
        assert self.read(0x1FFFCD98) == 0x12A2F  # runtime decompressed the timer methods
        self.run_to(0x1303C)
        self.pin(0x42666288, 1)
        self.pin(REQUEST, 1)
        self.run_to(0x1319E)
        self.pin(0x42666288, 0)
        self.run_to(0x1000)
        self.pin(arm.BB_MFS4_TX_READY, 1)
        self.pin(arm.BB_MFS4_RX_READY, 1)
        version, reply = self.exchange(4, 0x131D4)
        assert version[2:8] == bytes.fromhex("010718100600") and reply == ZERO
        assert self.mu.mem_read(0x1FFFCF48, 4) == version[2:6]

        # Each group sets a bit only on its last segment. No generated frames
        # or forced completion flags, and no timer ticks during the startup wait.
        mask = transmitted = stored = 0
        lengths = (4, 2, 2, 3, 2, 2, 2, 2, 1, 1, 1)
        groups = zip(lengths, calibration_groups(marked), strict=True)
        for group, (count, (wire, decoded)) in enumerate(groups):
            dest = self.read(0x159E4 + 4 * group) if group < 10 else 0x1FFFD178
            if marked:
                self.mu.mem_write(dest, b"\xa5" * (len(decoded) + 2))
            for part in range(count):
                command, reply = self.exchange(0x1F, 0x9A22)
                assert command[1:3] == bytes((part, group)) and reply == ZERO
                assert command[3:15] == wire[12 * part : 12 * (part + 1)].ljust(12, b"\0")
                if part == count - 1:
                    mask |= 1 << group
                assert self.read(0x1FFFC0A2, 2) == mask
            assert self.mu.mem_read(dest, len(decoded)) == decoded, group
            if marked:
                assert self.mu.mem_read(dest + len(decoded), 2) == b"\xa5\xa5"
            transmitted += len(wire)
            if group < 10:
                stored += len(decoded)
        assert (mask, transmitted, stored) == (0x7FF, 218, 216)
        if marked:
            return
        self.run_to(0x131EA)
        command, reply = self.exchange(2, LOOP)
        assert command[3] == 0 and reply[:8] == bytes.fromhex("4e00010718100102")
        assert self.read(0x1FFFCDCC) == 0x1A9D
        self.pin(0x42666228, 1)

    def poll(self, enabled, axes):
        request, reply = self.exchange(0x5B, 0xFBE)
        assert request[1:15] == bytes(14) and reply == ZERO
        empty, report = self.exchange(0, LOOP, irq=True)
        assert empty == ZERO and report[0] == 0x5B
        assert struct.unpack_from("bbb", report, 7) == axes
        # 34588 is 1 in this boot profile. The Body recomputes bits 7 and 5
        # before the FR80 receives 5B, even when the FM3 is still reporting zero.
        tag, data = self.line().split()
        assert tag == "READ"
        expected = bytes([(report[2] & 0x5F) | (0x20 if enabled else 0)]) + report[3:10]
        assert bytes.fromhex(data) == expected
        return report

    def tick(self, count):
        # Model the Cortex-M exception frame with a saved register context and
        # reserved stack space. Execute the real IRQ 31 vector and both dispatches.
        self.events.clear()
        self.pin(0x40031090, 4)
        self.pin(0x40025050, self.read(0x40025050) | 1)
        ctx = self.mu.context_save()
        self.mu.reg_write(arm.UC_ARM_REG_SP, self.mu.reg_read(arm.UC_ARM_REG_SP) - 32)
        self.mu.reg_write(arm.UC_ARM_REG_LR, arm.STOP_ADDR | 1)
        vector = self.read(4 * (16 + 31))
        assert vector == 0x11741
        self.mu.emu_start(vector, arm.STOP_ADDR, count=50_000)
        assert self.mu.reg_read(arm.UC_ARM_REG_PC) == arm.STOP_ADDR
        self.mu.context_restore(ctx)
        self.pin(0x40031090, 0)
        assert self.read(0x1FFFC030) == count
        assert self.read(0x40025050, 1) & 1 == 0
        assert self.events[0] == 0x1A9C

    def sample_input(self, level):
        self.pin(0x42666220, level)
        self.run_to(0x13396)
        self.run_to(LOOP)
        assert self.read(0x1FFFCF5D, 1) == level
        assert self.read(0x1FFFD16C, 1) & 1 == level

    def run(self, axes):
        self.boot()
        active = any(axes)
        zero = (0, 0, 0)
        first = self.poll(active, zero)
        assert first[2] == 1
        flags, reply = self.exchange(2, LOOP)
        assert flags[3] == 2 * active and reply == ZERO
        if active:
            setting, reply = self.exchange(5, LOOP)
            assert setting[1:6] == b"\x00\x07" + struct.pack("bbb", *axes) and reply == ZERO
            assert self.read(0x1FFFC170, 1) == 7
            assert self.read(0x1FFFD16C, 1) & 3 == 2
        assert self.mu.mem_read(0x1FFFC16C, 3) == struct.pack("bbb", *axes)
        # Identical IRQs with the input held low do not advance the phase.
        for i in range(1, 13):
            self.tick(i)
            assert self.read(0x1FFFC028) == 0 and 0xC7A8 not in self.events
        self.poll(active, zero)
        self.sample_input(1)
        x, y, theta = axes
        cached = (x, y, max(-128, min(127, 2 * theta)))
        limit = 16 if theta else 24
        clamped = tuple(max(-n, min(n, a)) for n, a in zip((limit, limit, 8), axes, strict=True))
        for tick in range(1, 25):
            self.tick(12 + tick)
            refresh = tick in (10, 14, 18, 22)
            assert self.read(0x1FFFC028) == (tick if tick <= 22 else 0x10000)
            assert (0xE052 in self.events) == (tick == 4)
            assert (0xE666 in self.events) == (tick == 7)
            assert (0xD65A in self.events) == (tick == 10)
            assert (0xC7A8 in self.events) == refresh
            if refresh:
                assert self.events[-2:] == [0xC7A8, 0xB480]
            if active and tick > 10:
                assert 0xD42C in self.events
            current = zero if tick < 10 else axes if refresh else clamped
            assert self.mu.mem_read(0x1FFFC12A, 3) == struct.pack("bbb", *current)
            status = zero if tick < 10 else cached
            assert self.mu.mem_read(0x1FFFC169, 3) == struct.pack("bbb", *status)
            if tick in (9, 10, 11, 23):
                self.poll(active, status)

    def inactive_ticks(self, first, pending):
        # The input has not changed since the first rising edge. Command 02
        # cleared the enable bit, and receiving 05 alone cannot restart phase 1.
        assert self.read(0x1FFFCF5D, 1) == 1
        assert self.read(0x1FFFD16C, 1) & 1 == 0
        for i in range(first, first + 24):
            self.tick(i)
            assert self.read(0x1FFFC028) == 0 and 0xC7A8 not in self.events
            assert self.mu.mem_read(0x1FFFC16C, 3) == pending
            assert self.mu.mem_read(0x1FFFC12A, 3) == bytes.fromhex("0cf701")
            assert self.mu.mem_read(0x1FFFC169, 3) == bytes.fromhex("0cf702")

    def reset(self, snapshot):
        cached = (12, -9, 2)
        # Reset in state 00. The Body clears bit 5 in the forwarded report.
        assert self.poll(False, cached)[2] == 0x21
        command, reply = self.exchange(2, LOOP)
        assert command[3] == 0 and reply == ZERO
        self.inactive_ticks(37, bytes.fromhex("0cf701"))
        assert self.poll(False, cached)[2] == 0x21
        if snapshot == "CLEARED":
            return

        # Same zero settings, now with FR80 state 19. The Body sends 05.
        self.poll(True, cached)
        command, reply = self.exchange(2, LOOP)
        assert command[3] == 2 and reply == ZERO
        assert self.read(0x1FFFD16C, 1) & 3 == 2
        setting, reply = self.exchange(5, LOOP)
        assert setting[1:6] == b"\x00\x07\x00\x00\x00" and reply == ZERO
        assert self.read(0x1FFFC170, 1) == 7
        assert self.read(0x1FFFD16C, 1) & 3 == 0
        self.inactive_ticks(61, bytes(3))
        self.poll(True, cached)
        if snapshot == "QUEUED":
            return
        assert snapshot == "REFRESHED"
        self.sample_input(0)
        self.sample_input(1)
        for i in range(85, 95):
            self.tick(i)
            assert (0xC7A8 in self.events) == (i == 94)
            if i == 93:
                self.poll(True, cached)
        assert self.mu.mem_read(0x1FFFC12A, 3) == bytes(3)
        assert self.mu.mem_read(0x1FFFC169, 3) == bytes(3)
        assert self.poll(True, (0, 0, 0))[2] == 1


# Cross both capture presets, both formats and all four decoded codec results.
# Each format sees all eight combinations of nonzero X/Y/theta. Include two
# out-of-menu vectors. The reset cases below test each remaining three-bit
# hardware input and take the second snapshot at three points during reset.
CAPTURES = (
    (0, "PEF", 0, 3, (0, 0, 0)),
    (0, "PEF", 1, 1, (12, 0, 0)),
    (0, "PEF", 2, 2, (0, -12, 0)),
    (0, "PEF", 3, 3, (-24, 24, 0)),
    (1, "PEF", 0, 1, (0, 0, 1)),
    (1, "PEF", 1, 2, (-12, 0, 1)),
    (1, "PEF", 2, 3, (0, -12, -1)),
    (1, "PEF", 3, 1, (127, -128, 127)),
    (0, "DNG", 0, 3, (-128, 127, -128)),
    (0, "DNG", 1, 2, (0, 12, 1)),
    (0, "DNG", 2, 1, (12, 0, -1)),
    (0, "DNG", 3, 3, (0, 0, -1)),
    (1, "DNG", 0, 2, (24, -24, 0)),
    (1, "DNG", 1, 1, (0, 12, 0)),
    (1, "DNG", 2, 3, (-12, 0, 0)),
    (1, "DNG", 3, 2, (0, 0, 0)),
)


@pytest.mark.parametrize(
    "capture,snapshot",
    [
        pytest.param(None, "KEEP", id="marked-calibration"),
        pytest.param((0, "PEF", 4, 3, (12, -9, 1)), "CLEARED", id="cleared-PEF"),
        pytest.param((1, "DNG", 5, 3, (12, -9, 1)), "CLEARED", id="cleared-DNG"),
        pytest.param((1, "PEF", 6, 3, (12, -9, 1)), "QUEUED", id="queued-PEF"),
        pytest.param((0, "DNG", 7, 3, (12, -9, 1)), "QUEUED", id="queued-DNG"),
        pytest.param((0, "DNG", 0, 3, (12, -9, 1)), "REFRESHED", id="menu-reset"),
        *(pytest.param(c, "KEEP", id=f"{c[1]}-slot{c[0]}-status{c[2]}") for c in CAPTURES),
    ],
)
def test_composition_link(java_peer, capture, snapshot):
    """Check each handshake, then feed the live reports through to the in-memory TIFF."""
    args = list(java_peer)
    if capture is not None:
        slot, fmt, status, mode, axes = capture
        args.extend(
            [
                struct.pack("bbb", *axes).hex(),
                str(slot),
                fmt,
                str(mode),
                str(status),
                snapshot,
            ]
        )
    with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as peer:
        try:
            link = Link(peer)
            if capture is None:
                link.boot(marked=True)
                assert link.frames == 23
            else:
                link.run(axes)
                assert link.frames == 37 + any(axes)
                if snapshot != "KEEP":
                    link.reset(snapshot)
                    assert link.frames == {"CLEARED": 43, "QUEUED": 49, "REFRESHED": 53}[snapshot]
            assert link.line() == "DONE"
            assert peer.wait(timeout=15) == 0
        finally:
            if peer.poll() is None:
                peer.kill()
