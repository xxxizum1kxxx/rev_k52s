"""Unit and gated integration tests for tools/inspect_custom_image.py & --filmsim-demo."""
from __future__ import annotations

import json
import pathlib
import struct
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import inspect_custom_image as ici  # noqa: E402

FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_BUILD = ROOT / "tools" / "fremu" / "build.sh"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"


def _make_synthetic_fw() -> bytes:
    """Build a minimal synthetic buffer containing valid Q13 matrices at 0x7AE890."""
    buf = bytearray(0x7B1000)
    struct.pack_into(">3h", buf, ici.BT601_OFF, 77, 150, 29)
    m0 = (12512, -4352, 32, -1728, 12832, -2912, 288, -3392, 11296)
    ident = (8192, 0, 0, 0, 8192, 0, 0, 0, 8192)
    struct.pack_into(">9h", buf, ici.MATRIX_TABLE_OFF, *m0)
    for slot in range(1, ici.MATRIX_COUNT):
        struct.pack_into(">9h", buf, ici.MATRIX_TABLE_OFF + slot * 18, *ident)
    # Neutral 0x80 region in HSV mid table
    buf[0x7AE570 : 0x7AE670] = b"\x80" * 256
    return bytes(buf)


def test_invalid_inputs_do_not_wrap_or_replace_preview(tmp_path):
    with pytest.raises(ValueError, match="bounds"):
        ici.read_matrix_q13(bytes(40), -24)
    with pytest.raises(ValueError, match="Truncated"):
        ici.build_summary(b"")
    preview = tmp_path / "preview.png"
    preview.write_bytes(b"previous")
    with pytest.raises(ValueError, match="RGB"):
        ici.write_png(preview, 10, 10, bytes(299))
    assert preview.read_bytes() == b"previous"


def test_all_film_profiles_preserve_white_point() -> None:
    assert len(ici.FILM_PROFILES) == 11
    for prof in ici.FILM_PROFILES:
        r_style = tuple(prof["r_style"])
        assert ici.row_sums(r_style) == (8192, 8192, 8192), prof["name"]
        ds = prof["default_sliders"]
        assert set(ds) == {
            "sat", "hue", "contrast", "sharp", "key",
            "sharp_mode", "hi_sh_en", "hi_cont", "sh_cont",
        }, prof["name"]
        if prof["id"] >= 8:
            assert ds == {
                "sat": 0, "hue": 0, "contrast": 0, "sharp": 0, "key": 0,
                "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0,
            }, f"{prof['name']} must stay neutral"
    by_id = {p["id"]: p["default_sliders"] for p in ici.FILM_PROFILES}
    assert by_id[1]["contrast"] == 2 and by_id[1]["hi_sh_en"] == 0   # SATOBI
    assert by_id[2]["contrast"] == -4 and by_id[2]["hi_sh_en"] == 0  # FLAT
    assert by_id[3]["sharp"] == -3 and by_id[3]["hi_sh_en"] == 0     # GOLD
    assert by_id[4] == {
        "sat": 0, "hue": 0, "contrast": 2, "sharp": -1, "key": 0,
        "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 0, "sh_cont": -2,
    }
    assert by_id[5] == {
        "sat": 0, "hue": 0, "contrast": 4, "sharp": 1, "key": 0,
        "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 3, "sh_cont": -3,
    }
    assert by_id[6] == {
        "sat": 0, "hue": 0, "contrast": 1, "sharp": 0, "key": -1,
        "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 0, "sh_cont": -1,
    }
    assert by_id[7] == {
        "sat": 0, "hue": 0, "contrast": 4, "sharp": 1, "key": 3,
        "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": -4, "sh_cont": 4,
    }


def test_synthetic_summary_profiles_fit_and_preview(tmp_path: pathlib.Path) -> None:
    fw = _make_synthetic_fw()
    summary = ici.build_summary(fw)
    assert summary["bt601_weights"] == [77, 150, 29]
    assert summary["film_profile_count"] == 11
    assert len(summary["stock_modes"]) == 9

    profs = ici.build_profiles(fw)
    assert len(profs["profiles"]) == 11
    for p in profs["profiles"]:
        assert p["row_sums"] == [8192, 8192, 8192]
        assert len(p["abs_021b_q13"]) == 9
        assert "default_sliders" in p

    fits = ici.build_fit_sliders(fw)
    assert len(fits["fits"]) == 11
    assert all("avg_delta_e" in f for f in fits["fits"])

    out_png = tmp_path / "preview.png"
    res = ici.render_preview_png(fw, out_png)
    assert res["tiles"] == 12
    raw = out_png.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(raw) > 2000


def test_cli_json_synthetic(tmp_path: pathlib.Path) -> None:
    fw_path = tmp_path / "syn.bin"
    fw_path.write_bytes(_make_synthetic_fw())
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "inspect_custom_image.py"), "profiles", str(fw_path), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert len(payload["profiles"]) == 11


@pytest.mark.skipif(not FW.exists(), reason="fw/fwdc218b_dec.bin not present")
def test_real_fw_matches_pdcu_mod_style_matrices() -> None:
    fw = FW.read_bytes()
    summary = ici.build_summary(fw)
    assert summary["base_matrix_q13"] == [12512, -4352, 32, -1728, 12832, -2912, 288, -3392, 11296]
    # Exact 0 LSB match vs KimHoLau/PDCU-MOD KF R_style on Landscape/Vibrant/Muted/Reversal/Bleach
    expected = {
        "Landscape": [9408, -288, -928, -256, 9632, -1184, -928, -1024, 10144],
        "Vibrant": [10496, -1120, -1184, -96, 10528, -2240, -416, 192, 8416],
        "Muted": [6016, 1760, 416, 192, 7296, 704, -32, 1568, 6656],
        "Reversal Film": [8384, -576, 384, 288, 8448, -544, -128, -800, 9120],
        "Bleach Bypass": [4896, 3360, -64, 512, 6368, 1312, 1312, 1984, 4896],
    }
    by_name = {s["name"]: s["r_style_q13"] for s in summary["stock_modes"]}
    for mode, want in expected.items():
        assert by_name[mode] == want, f"{mode} mismatch"


@pytest.mark.skipif(not FW.is_file() or not FREMU_DIR.is_dir(), reason="fw/ or FrEmulator missing")
def test_fremu_filmsim_demo_integration(tmp_path: pathlib.Path) -> None:
    proc = subprocess.run(
        [str(FREMU_BUILD), "--filmsim-demo", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "PASS: Full native call-chain FilmSim (9 hooks, 720x480, Photo 2 scoped, T0-T6)." in proc.stdout
    assert "infoCold=1 greenReset=1 openEraseR=0" in proc.stdout
    assert "modal=(0,0,0,0)" in proc.stdout
    assert "kyushuDiff=0 pdcuDiff=1" in proc.stdout
    assert "inval=1 redraw=1 relOk=(0,0)" in proc.stdout
    assert "badgePx=8486/8486 lcd640Ok=1 otherSlotPx=0 lvMoviePx=8486" in proc.stdout
    assert (
        "infoBadPx=0 pbEraseR=1 reenterPx=8486 reexitBad=0 sliderSyncOk=1 "
        "nvramSaves=3 ccmAfterExit=0x6A017040"
    ) in proc.stdout
    imgs = [
        tmp_path / "filmsim_page1_satobi.png",
        tmp_path / "filmsim_page2_kyushu.png",
        tmp_path / "filmsim_page3_chrome.png",
        tmp_path / "filmsim_photo2_badge.png",
    ]
    raws = [p.read_bytes() for p in imgs]
    assert all(r[:8] == b"\x89PNG\r\n\x1a\n" for r in raws)
    assert len(set(raws)) == 4
