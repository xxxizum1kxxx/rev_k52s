"""Integration tests for the FR80 boot, imaging and UI probes."""
from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FR80_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"
needs_fremu = pytest.mark.skipif(
    not (FR80_FW.is_file() and FREMU_DIR.is_dir()), reason="decoded FR80 firmware or FrEmulator not present"
)


def test_build_cache_recovers_from_incomplete_compilation(tmp_path, monkeypatch):
    """Use a stub compiler to exercise the build without a JDK, firmware or network."""
    root = tmp_path / "checkout with spaces"
    tools = root / "tools"
    here = tools / "fremu"
    here.mkdir(parents=True)
    shutil.copy(ROOT / "tools/fremu/build.sh", here)
    for src in (ROOT / "tools/fremu").glob("*.java"):
        (here / src.name).touch()
    emu = tools / "nikon-firmware-tools/Java/Emulator"
    template = emu / "src/template/com/nikonhacker/ApplicationInfo.java"
    template.parent.mkdir(parents=True)
    template.touch()
    (emu / "src/main").mkdir()
    (emu / "src/main/FrEmulator.java").touch()
    (emu / "src/main/resource.txt").write_text("ok")
    (emu / "lib").mkdir()
    javac = root / "jdk/bin/javac"
    javac.parent.mkdir(parents=True)
    javac.write_text("""#!/bin/bash
set -eu
while [ "$1" != "-d" ]; do shift; done
out=$2
echo "${out##*/}" >> calls
if [[ "$out" == */classes ]]; then
    mkdir -p "$out/com/nikonhacker/emu"
    touch "$out/com/nikonhacker/emu/FrEmulator.class"
    if [ -f fail ]; then exit 1; fi
else
    touch "$out/K5EmuSupport.class" "$out/K5ParseHarness.class"
fi
""")
    javac.chmod(0o700)
    monkeypatch.setenv("JAVA_HOME", str(root / "jdk"))
    monkeypatch.setenv("FREMU_OUT", "out with spaces")
    command = ["bash", str(here / "build.sh")]
    (root / "fail").touch()
    assert subprocess.run(command, cwd=root, check=False).returncode == 1
    (root / "fail").unlink()
    for _ in range(2):
        subprocess.run(command, cwd=root, check=True)
    assert (root / "calls").read_text().splitlines() == ["classes", "classes", "harness"]
    assert (root / "out with spaces/classes/resource.txt").read_text() == "ok"
    (here / "K5ParseHarness.java").write_text("// changed source")
    subprocess.run(command, cwd=root, check=True)
    (root / "out with spaces/harness/K5ParseHarness.class").unlink()
    subprocess.run(command, cwd=root, check=True)
    assert (root / "calls").read_text().splitlines() == ["classes"] * 2 + ["harness"] * 3


@needs_fremu
@pytest.mark.parametrize("args", [("--autorun", "--run"), ("--sysparam", "--disasm", "0x10000000")])
def test_incomplete_harness_arguments_show_usage(args):
    proc = subprocess.run(
        [str(ROOT / "tools/fremu/build.sh"), *args], cwd=ROOT, text=True, capture_output=True, timeout=120
    )
    assert proc.returncode == 2 and "usage:" in proc.stderr
    assert "Exception" not in proc.stderr


@needs_fremu
def test_fremu_boot_and_scheduler() -> None:
    # Includes a possible cold Java build, the full RTC sweep and repeated
    # dual-CPU boots. Each individual firmware wait has its own cycle limit.
    proc = subprocess.run(
        [str(ROOT / "tools/fremu/build.sh"), "--boot-probe"],
        cwd=ROOT, capture_output=True, text=True, timeout=600, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "tbr=0x10001C00" in proc.stdout
    assert "CS0@0x00000600=0x10000165" in proc.stdout
    assert "PASS: FR80 reset 0x100F04AE executed" in proc.stdout
    assert "INT 18: alarm [3], periodic [4, 7, 10], 64-bit clock rollover [PASS]" in proc.stdout
    assert "Kernel objects: flags, semaphores, mutexes, pools, mailboxes and priorities [PASS]" in proc.stdout
    assert "Boot: task 1 created and started 60 tasks, 36 common mailbox loops [PASS]" in proc.stdout
    assert "Scheduler: 60 task entries, 24 alarms, 9 periodic handlers [PASS]" in proc.stdout
    assert "780 commands, 15 injected device IRQs, 2 controller replies [PASS]" in proc.stdout
    assert "INT 40: 50/50 kernel entries executed across isolated probes [PASS]" in proc.stdout
    assert "Pool 8: 393 units, base 6A017000, exhaustion and coalescing [PASS]" in proc.stdout
    assert "JPEG preview: 4 threshold pairs and 4 paired reference encodes [PASS]" in proc.stdout
    assert "USB startup: 45 pool requests, 65536-byte transfer, 22784 bytes free [PASS]" in proc.stdout
    assert "Services: 70 task entries, 33 flags, 36 mailboxes, 1 delay at idle [PASS]" in proc.stdout
    assert "512 boot cases, 37 bus errors, 109578 edits, 18 failed saves [PASS]" in proc.stdout
    assert "4800 month lengths, 1068 rollovers, 75 offset rows in both slots [PASS]" in proc.stdout
    assert "CPUCOM: serial error 5, timeout 6 after 51 ticks, bad sum 7 [PASS]" in proc.stdout
    if FR80_FW.with_name("bodycpu_fr.bin").is_file():
        assert "26 paired frames, 17 request IRQs, 8 Body IRQs, 6 settings segments [PASS]" in proc.stdout
        assert "30 serial IRQs, 91/26/26-byte lens records and both live buffers [PASS]" in proc.stdout
        assert "CPUCOM: 50 frames" in proc.stdout
        assert "68 clock cases, 4 menu starts, 2449 timer IRQs, 13 count reports [PASS]" in proc.stdout
        assert "256 counts, 57 events, 8 complete plans, 2 partial stops [PASS]" in proc.stdout
        assert "JPEG worker: capacity, sample cutoffs, quality wrap and 49 error IRQs [PASS]" in proc.stdout
        assert "Media: independent gates, JPG/PEF/DNG headers and two failed writes [PASS]" in proc.stdout
        assert "4 early stops, 6 files preserve the last 22-byte Body report [PASS]" in proc.stdout
        assert "ISO 3200 requested, mode 6 returned 100 via 1E and 3200 via 05 [PASS]" in proc.stdout
        assert "RAW IRQ, 780 lens commands, 17 device IRQs, 101 DNG MakerNote tags [PASS]" in proc.stdout
    else:
        assert "CPUCOM: missing bodycpu_fr.bin [SKIP]" in proc.stdout


@needs_fremu
def test_fremu_imx071_probe_gated() -> None:
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--imx071-probe"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Bug S1-B1 reproduced" in proc.stdout
    assert "IFDs: PEF 22, DNG 38 + 25, both MakerNote directories 101 tags [PASS]" in proc.stdout
    assert "Slice Bulb stores: 12-bit packed, 14-bit BE16" in proc.stdout
    assert "PRIME II: 15 code/length pairs" in proc.stdout
    assert "RAW: 128 cases, PEF/DNG tags, MakerNote 0220 and SOF3 framing [PASS]" in proc.stdout
    assert "Media gate: 128 flag combinations on each of two slots [PASS]" in proc.stdout
    assert "Stock slots 0/1: 4992x3284/3344, 14-bit." in proc.stdout
    assert "DNG crop: 4928x3264 at (22,10), stock PEF/DNG CFA BGGR [PASS]" in proc.stdout
    assert "DHT declares 15 symbols in 13 slots" in proc.stdout
    assert "Lens RX full/short, 256 flag bytes, 432 ISP/MakerNote combinations" in proc.stdout
    assert "Lens coefficients: 8192 vectors, 728 bit flips, 65536 IDs [PASS]" in proc.stdout
    assert "Lens geometry: 1874 lookup entries, 35 basis and 20000 radial cases [PASS]" in proc.stdout
    assert "AutoHorizontal: 768 raw byte vs job boolean checks [PASS]" in proc.stdout
    assert "Body IPC: 101 wrappers, 100 subcommands, 4 direct, 17 headers [PASS]" in proc.stdout
    assert "Body settings: 117 fields, 76 bytes, 768 axis values [PASS]" in proc.stdout
    assert "Settings: 1792 banked and 176 flat reads/writes, two-copy refresh [PASS]" in proc.stdout
    assert "Composition menu: 19825 in-range triples, 512 reverse lookups [PASS]" in proc.stdout
    assert "12000 count edits, 518400 period edits, 5760 start edits, 124 exits [PASS]" in proc.stdout
    assert "MakerNote 022B and 1024 TIFF orientations [PASS]" in proc.stdout
    assert "MakerNote 0207: 91 bytes after full and compact RX [PASS]" in proc.stdout
    assert "Lens grid: 780 commands at 4992x3284, all corners, 8 center states [PASS]" in proc.stdout
    assert "Lens driver: 40160000 register writes, IRQ gates and both callbacks [PASS]" in proc.stdout
    assert "404 serialized entries read back, PEF TIFF-relative and DNG block-relative [PASS]" in proc.stdout
    if FR80_FW.with_name("bodycpu_fr.bin").is_file():
        assert "Body dispatch: 92 pending bits, 8 group 88 stubs, 44 AF round trips [PASS]" in proc.stdout
        assert "Body 1E: 117 handlers x 256 values, including skips and paired writes [PASS]" in proc.stdout
        assert "Body 05: 272 profiles x 6 segments, 16 adjacent FF combinations [PASS]" in proc.stdout
        assert "Body 06: 512 short profiles including both defaults [PASS]" in proc.stdout
        assert "Body ISO: 38 values x 4 limit pairs x 4 routes, 4 notification states [PASS]" in proc.stdout
        assert "Body interval: 172802 timer plans, 320 start/repeat/cancel cycles [PASS]" in proc.stdout
        assert "Body FR to FR80: 4096 profile cases, 21/18 type codes, FD row invariant [PASS]" in proc.stdout
        assert "Body FR to FR80: serial input, full/compact RX and 5B centers [PASS]" in proc.stdout
        assert "18 bulk/single writes, conditional Body 05 and FM3 5B replay [PASS]" in proc.stdout
    else:
        assert "Body FR to FR80: missing bodycpu_fr.bin [SKIP]" in proc.stdout
    assert "PASS:" in proc.stdout


@needs_fremu
def test_fremu_iq_video_demo_gated(tmp_path: pathlib.Path) -> None:
    out_dir = tmp_path / "iq_video"
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--iq-video-demo", "--out-dir", str(out_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS:" in proc.stdout
    png = out_dir / "ml_iq_video_panel.png"
    assert png.exists() and png.stat().st_size > 4000


@needs_fremu
@pytest.mark.skipif(not (ROOT / "fw" / "fwdc218b.bin").is_file(), reason="stock firmware not present")
def test_fremu_verify_video_mod_gated(tmp_path: pathlib.Path) -> None:
    """Run K5VideoModHarness (V0..V3) against an in-memory bugfix+video patched FR80 image."""
    from mods.bugfix import apply_bugfix_module
    from mods.common import verify_stock_files
    from mods.video import apply_video_module

    _enc, stock = verify_stock_files()
    dec = bytearray(stock)
    apply_bugfix_module(dec, stock)
    apply_video_module(dec, stock)
    patched = tmp_path / "bugfix_video_fr80.bin"
    patched.write_bytes(bytes(dec[:0xA00000]))
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--verify-video", str(patched)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "480 shutter, 270 Auto ISO, 60 manual ISO at both hooks [PASS]" in proc.stdout
    assert "Movie gain: 864 SPI bursts and ISP updates [PASS]" in proc.stdout
    assert "PASS: K5VideoModHarness" in proc.stdout
