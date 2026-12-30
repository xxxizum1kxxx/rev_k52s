"""Unit tests for tools/inspect_imx071_modes.py (pure-stdlib checks + gated real-FW checks)."""
from __future__ import annotations

import pathlib

import inspect_imx071_modes as iim
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FR80_FW = ROOT / "fw" / "fwdc218b_dec.bin"
SUB_FW = ROOT / "fw" / "subcpu_arm.bin"


def test_pga_curve_formula():
    assert iim.calc_pga_code(0x2000) == 0       # 1x (ISO 100)
    assert iim.calc_pga_code(0x1000) == 0       # clamped >= 1x
    assert iim.calc_pga_code(0x4000) == 2048    # 2x (ISO 200)
    assert iim.calc_pga_code(0x8000) == 3071    # 4x (ISO 400)
    assert iim.calc_pga_code(0x10000) == 3583   # 8x (ISO 800)
    assert iim.calc_pga_code(0x20000) == 3839   # 16x (ISO 1600)


def test_confirmed_bugs_catalog():
    assert len(iim.CONFIRMED_BUGS) == 47
    ids = [b["id"] for b in iim.CONFIRMED_BUGS]
    assert len(ids) == len(set(ids))
    assert "S1-B1" in ids
    assert "S2-B1" in ids
    assert "S3-B1" in ids
    assert "S4-B2" in ids
    assert "W3C-B1" in ids
    assert "W3B-B1" in ids
    assert "W3B-B2" in ids
    assert "W3A-B5" in ids
    assert "W3A-B6" in ids
    counts: dict[str, int] = {}
    for b in iim.CONFIRMED_BUGS:
        assert b["status"] in ("FIXED", "WONTFIX", "FALSE_POSITIVE", "INFO")
        assert b["reason"].strip() != ""
        counts[b["status"]] = counts.get(b["status"], 0) + 1
    assert counts == {"FIXED": 20, "WONTFIX": 21, "FALSE_POSITIVE": 1, "INFO": 5}


def test_real_firmware_imx071_tables_gated():
    if not FR80_FW.exists():
        pytest.skip("fw/fwdc218b_dec.bin not present")
    fw = FR80_FW.read_bytes()

    spi = iim.parse_spi_defaults(fw)
    assert spi["spi_write_ldi32_xrefs"] == 72
    assert len(spi["defaults_hex"]) == 256
    assert spi["pga_samples"]["16x_iso1600"] == 3839

    tm = iim.parse_timing_table(fw)
    assert tm["count"] == 23
    assert tm["rows"][0]["hd"] == 1040
    assert tm["rows"][22]["hd"] == 520
    assert tm["rows"][22]["fps_hv"] > 200.0

    lv = iim.parse_lv_modes(fw)
    assert len(lv["descriptors"]) == 9
    assert len(lv["modes"]) == 18
    assert lv["descriptors"][7]["active"] == "4860x1072"
    assert lv["descriptors"][6]["active"] == "2432x912"
    assert lv["descriptors"][5]["active"] == "512x448"

    gn = iim.parse_gain_stages(fw)
    assert gn["count"] == 112
    assert gn["entries"][0x20]["total_gain"] == 1.0
    assert gn["entries"][0x40]["analog_pga"] == 16.0
    assert gn["entries"][0x48]["bayer_boost"] == 2.0

    cl = iim.parse_clamp_table(fw)
    assert set(cl["unique_values"]).issubset({64, 128, 256, 512, 1023})

    p2 = iim.parse_prime2_huffman(fw)
    assert p2["num_symbols"] == 15
    assert p2["verified_code_bytes_present"] == 15


def test_real_subcpu_sr_constants_gated():
    if not SUB_FW.exists():
        pytest.skip("fw/subcpu_arm.bin not present")
    sub = SUB_FW.read_bytes()
    sr = iim.parse_subcpu_sr(sub)
    assert abs(sr["x_um_per_lsb"] - 0.932) < 1e-5
    assert abs(sr["y_um_per_lsb"] - 0.921) < 1e-5
    assert sr["pixel_shift_q8_x"] == 1313
    assert sr["pixel_shift_q8_y"] == 1329
    assert sr["astro_drift_pct"] < -0.25


def test_static_reports_do_not_read_unused_firmware(tmp_path, capsys):
    import json

    missing = str(tmp_path / "missing.bin")
    for command in ("bayer-nr", "bugs-summary", "summary"):
        assert iim.main([command, "--image", missing, "--subcpu", missing, "--json"]) == 0
        assert json.loads(capsys.readouterr().out)


def test_truncated_tables_and_invalid_sr_constants():
    for parse in (
        iim.parse_spi_defaults, iim.parse_timing_table, iim.parse_lv_modes, iim.parse_gain_stages,
        iim.parse_clamp_table, iim.parse_subcpu_sr, iim.parse_prime2_huffman,
    ):
        with pytest.raises(ValueError, match="Truncated"):
            parse(b"")
    with pytest.raises(ValueError, match="Invalid"):
        iim.parse_subcpu_sr(bytes(0x40000))
