"""Gated integration tests for reverse-engineering FrEmulator probes (IMX071 & IQ/Video PoC)."""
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
    assert "PASS: K5VideoModHarness" in proc.stdout
