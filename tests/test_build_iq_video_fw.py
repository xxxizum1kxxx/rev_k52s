"""Tests for tools/build_iq_video_fw.py and FrEmulator IMX071/IQ-Video harnesses."""
from __future__ import annotations

import pathlib
import subprocess

import build_iq_video_fw as biqv
import pentax_fw as pfw
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FR80_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools"


def test_refuses_writing_inside_fw_dir():
    with pytest.raises(SystemExit, match="protected fw/"):
        biqv._check_safe_output_path(ROOT / "fw" / "should_fail.bin")


def test_build_stages_gated():
    if not FR80_FW.exists():
        return
    s0, m0 = biqv.build_stage_image("s0-stock", skip_emu=True)
    assert m0["bytes_changed"] == 0
    assert m0["checksum_ok"] is True
    assert pfw.cmd_checksum(s0)

    s1, m1 = biqv.build_stage_image("s1-bugfix-trueraw", skip_emu=True)
    assert m1["checksum_ok"] is True
    assert 0 < m1["bytes_changed"] <= 32
    assert pfw.cmd_checksum(s1)

    s2, m2 = biqv.build_stage_image("s2-iq-video-cave", skip_emu=True)
    assert m2["checksum_ok"] is True
    assert m2["bytes_changed"] > 600
    assert pfw.cmd_checksum(s2)

    s1_vid, mv = biqv.build_stage_image(
        "s1-bugfix-trueraw",
        unlock_1080p30=True,
        enable_422=True,
        skip_emu=True,
    )
    assert mv["checksum_ok"] is True
    # Exact byte-diff delta outside 0x9FFFEC: 2 B (1080p30) + 4 B (4:2:2) = 6 changed bytes
    dec_s1 = pfw.transform(s1)
    dec_vid = pfw.transform(s1_vid)
    non_sum_diffs = [
        i
        for i, (a, b) in enumerate(zip(dec_s1, dec_vid, strict=True))
        if a != b and not (biqv.COMP_WORD_OFF <= i < biqv.COMP_WORD_OFF + biqv.COMP_WORD_LEN)
    ]
    assert non_sum_diffs == [0x40AC35, 0x40AD0F, 0x54AE59, 0x54DFA5, 0x54F8E3, 0x54F9C7]
    assert pfw.cmd_checksum(s1_vid)
    assert dec_vid[0x40AC34:0x40AC36] == b"\xA8\x2C"
    assert dec_vid[0x40AD0E:0x40AD10] == b"\xC0\x20"
    assert dec_vid[0x54AE58:0x54AE5A] == b"\xC0\x1C"
    assert dec_vid[0x54DFA4:0x54DFA6] == b"\xB0\x1C"
    assert dec_vid[0x54F8E2:0x54F8E4] == b"\xC0\x11"
    assert dec_vid[0x54F9C6:0x54F9C8] == b"\xB0\x1C"

    # Stock fw must remain bit-exact
    assert biqv._sha256(FR80_FW.read_bytes()) == biqv.STOCK_DEC_SHA256


def test_fremu_imx071_probe_gated():
    if not (FR80_FW.exists() and FREMU_DIR.is_dir()):
        return
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--imx071-probe"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Bug S1-B1 reproduced" in proc.stdout
    assert "PASS:" in proc.stdout


def test_fremu_iq_video_demo_gated(tmp_path: pathlib.Path):
    if not (FR80_FW.exists() and FREMU_DIR.is_dir()):
        return
    out_dir = tmp_path / "iq_video"
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--iq-video-demo", "--out-dir", str(out_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS:" in proc.stdout
    png = out_dir / "ml_iq_video_panel.png"
    assert png.exists() and png.stat().st_size > 4000
