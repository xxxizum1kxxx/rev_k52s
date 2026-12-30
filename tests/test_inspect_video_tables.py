"""Unit tests for tools/inspect_video_tables.py (synthetic fixtures + gated FW checks)."""
from __future__ import annotations

import pathlib
import struct
import subprocess

import callers
import gen_stubs
import inspect_video_tables as ivt
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FW_PATH = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"


def test_parse_resolutions_synthetic():
    buf = bytearray(0x200)
    struct.pack_into(">HH", buf, 0x10, 640, 480)
    struct.pack_into(">HH", buf, 0x14, 1280, 720)
    struct.pack_into(">HH", buf, 0x18, 1920, 1080)
    struct.pack_into(">HH", buf, 0x40, 1920, 1080)
    struct.pack_into(">HH", buf, 0x44, 1920, 1088)
    struct.pack_into(">HH", buf, 0x48, 640, 480)
    res = ivt.parse_resolutions(bytes(buf), table_va=0x10, count=3, enc_va=0x40, base=0)
    assert res["count"] == 3
    assert (res["entries"][2]["width"], res["entries"][2]["height"]) == (1920, 1080)
    assert res["encoder_dims"][1]["height"] == 1088


def test_scale_qtable_matches_ijg_formula():
    base = [16, 11, 10, 255] + [50] * 60
    assert ivt.scale_qtable(base, 5000)[:4] == [16, 11, 10, 255]
    assert ivt.scale_qtable(base, 9000)[:4] == [3, 2, 2, 51]
    assert ivt.scale_qtable(base, 10000)[:4] == [1, 1, 1, 1]
    assert ivt.scale_qtable(base, 100)[:4] == [255, 255, 255, 255]
    assert ivt.scale_qtable(base, 9495) == ivt.scale_qtable(base, 9500)


def test_parse_qtables_synthetic():
    buf = bytearray(0x300)
    buf[0x10 : 0x10 + 64] = bytes([16] * 64)
    buf[0x60 : 0x60 + 64] = bytes([17] * 64)
    buf[0xC0 : 0xC0 + ivt.DHT_AC_LEN] = bytes(range(ivt.DHT_AC_LEN))
    q = ivt.parse_qtables(bytes(buf), luma_va=0x10, chroma_va=0x60, dht_va=0xC0, base=0)
    assert q["luma_dc"] == 16
    assert q["chroma_dc"] == 17
    assert q["dht_ac_len"] == ivt.DHT_AC_LEN


def test_parse_avi_templates_synthetic():
    buf = bytearray(0x200)
    hdr = b"AVI hdrlINFO"
    fcc = b"00dc01wbRIFFAVI AVIXodmldmlhindxMJPGmjpgauds"
    buf[0x10 : 0x10 + len(hdr)] = hdr
    buf[0x60 : 0x60 + len(fcc)] = fcc
    avi = ivt.parse_avi_templates(bytes(buf), hdr_va=0x10, fourcc_va=0x60, base=0)
    assert avi["has_opendml"] is True
    assert avi["has_mjpg"] is True
    assert avi["has_audio"] is True
    assert avi["limit_minutes"] == 25


def test_parse_audio_regs_synthetic():
    buf = bytearray(0x40)
    # LDI:32 #0xFFFFEFFE, R12 (9F 8C FF FF EF FE)
    buf[0x10:0x16] = b"\x9f\x8c\xff\xff\xef\xfe"
    aud = ivt.parse_audio_regs(bytes(buf), scan_start_va=0x00, scan_end_va=0x30, base=0)
    assert aud["audio_ram_va"] == "0x5C009000"
    assert len(aud["bit_clear_masks"]) == 1
    assert aud["bit_clear_masks"][0]["mask"] == "0xFFFFEFFE"
    end = bytes(buf[0x10:0x16])
    assert ivt.parse_audio_regs(end, 0, 6, 0)["bit_clear_masks"] == [
        {"va": "0x00000000", "mask": "0xFFFFEFFE"}
    ]
    assert ivt.parse_audio_regs(end[:-1], 0, 6, 0)["bit_clear_masks"] == []


def test_malformed_video_banks_do_not_read_from_other_tables():
    with pytest.raises(ValueError, match="bounds"):
        ivt.parse_resolutions(b"", table_va=0, count=-1, base=0)
    for start, end in ((0, 255), (0, 257), (-256, 0), (256, 0)):
        with pytest.raises(ValueError, match="LUT"):
            ivt.parse_exp_luts(bytes(256), start, end, 0)
    with pytest.raises(ValueError, match="divisor"):
        ivt.parse_movie_rate_tables(bytes(48), base=ivt.MOVIE_RATE_1080P_VA)
    with pytest.raises(ValueError, match="bounds"):
        ivt.parse_movie_rate_tables(bytes(48), base=ivt.MOVIE_RATE_1080P_VA + 16)
    with pytest.raises(ValueError, match="Gamma LUT"):
        ivt.parse_gamma_tone_luts(bytes(4095), base=ivt.ISP_GAMMA_LUTS_4K[0][1])


def test_estimate_bitrate_budget():
    budget = ivt.estimate_bitrate_budget()
    modes = {m["mode"]: m for m in budget["modes"]}
    assert modes["1080p25"]["max_frames_25min"] == 37500
    assert modes["720p30"]["max_frames_25min"] == 45454
    assert modes["1080p25"]["limiting_factor"] in ("4GiB", "25min")


def test_real_firmware_video_tables_gated():
    if not FW_PATH.exists():
        pytest.skip("fw/fwdc218b_dec.bin not present")
    fw = FW_PATH.read_bytes()
    res = ivt.parse_resolutions(fw)
    assert res["count"] == 12
    assert (res["entries"][3]["width"], res["entries"][3]["height"]) == (1920, 1080)
    assert res["encoder_dims"][1] == {"index": 1, "width": 1920, "height": 1088}

    q = ivt.parse_qtables(fw)
    assert q["luma"][:8] == [16, 11, 10, 16, 24, 40, 51, 61]
    assert q["chroma"][:4] == [17, 18, 24, 47]
    assert q["dht_ac_len"] == 0xA2

    table = gen_stubs.load_names(ROOT / "tools/names.tsv")
    names = {name: va for va, name in table}
    luma, chroma = names["jpeg_still_luma_qtable"], names["jpeg_still_chroma_qtable"]
    assert {luma, chroma} <= table.data
    assert luma % 2 == chroma % 2 == 1
    still = ivt.parse_qtables(fw, luma_va=luma, chroma_va=chroma)
    assert still["luma"] == q["luma"] and still["chroma"] == q["chroma"]
    assert callers.find_callers(fw, names["jpeg_rate_control_pass2"]) == ([], ["0x104cd022"])
    assert callers.find_callers(fw, 0x104CD650) == ([], [])

    avi = ivt.parse_avi_templates(fw)
    assert avi["has_opendml"] is True
    assert avi["has_mjpg"] is True
    assert avi["has_audio"] is True

    aud = ivt.parse_audio_regs(fw)
    assert len(aud["helpers"]) == 8
    assert len(aud["bit_clear_masks"]) >= 10

    fps = ivt.parse_fps_table(fw)
    assert [e["fps"] for e in fps["entries"]] == [24.0, 25.0, 30.0, 60.0, 100.0]

    hdmi = ivt.parse_hdmi_regs(fw)
    assert hdmi["hdmi_alpha_reg"] == "0x400408C0"
    assert "active-low" in hdmi["hdmi_alpha_enable_bit"]
    assert len(hdmi["output_modes"]) == 6
    assert hdmi["output_modes"][0]["width"] == 1920

    rates = ivt.parse_movie_rate_tables(fw)
    m_1080 = next(m for m in rates["modes"] if m["mode"] == "1080p25")
    assert m_1080["stars"]["3star"]["target_bytes"] == 412304
    assert m_1080["stars"]["3star"]["target_mbps"] == 82.46

    gluts = ivt.parse_gamma_tone_luts(fw)
    assert len(gluts["gamma_luts_4k"]) == 4
    assert gluts["tonecurve_count"] == 22
    assert gluts["tonecurve_max_val"] == 16294

    wm = ivt.parse_wm8978_codec()
    assert wm["sample_rates"]["0"].startswith("48 kHz")


def test_video_hud_fremu_poc_gated(tmp_path: pathlib.Path):
    if not (FW_PATH.exists() and FREMU_DIR.is_dir()):
        pytest.skip("decoded FR80 firmware or FrEmulator not present")
    out_dir = tmp_path / "video_hud"
    proc = subprocess.run(
        [str(ROOT / "tools" / "fremu" / "build.sh"), "--video-hud", "--out-dir", str(out_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS:" in proc.stdout
    png = out_dir / "ml_video_hud.png"
    assert png.exists() and png.stat().st_size > 4000
