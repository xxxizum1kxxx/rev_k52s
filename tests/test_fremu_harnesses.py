"""Gated integration tests for reverse-engineering FrEmulator probes (IMX071 & IQ/Video PoC)."""
from __future__ import annotations

import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
FR80_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools"


def test_fremu_imx071_probe_gated() -> None:
    if not (FR80_FW.exists() and FREMU_DIR.is_dir()):
        return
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


def test_fremu_iq_video_demo_gated(tmp_path: pathlib.Path) -> None:
    if not (FR80_FW.exists() and FREMU_DIR.is_dir()):
        return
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


def test_fremu_verify_video_mod_gated(tmp_path: pathlib.Path) -> None:
    """Run K5VideoModHarness (V0..V3) against an in-memory bugfix+video patched FR80 image."""
    if not (FR80_FW.exists() and FREMU_DIR.is_dir()):
        return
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
