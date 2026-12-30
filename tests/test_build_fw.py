"""Tests for modular firmware builder (mods/build_fw.py), safety gates, and dual-emulator verification."""
from __future__ import annotations

import hashlib
import importlib.util
import itertools
import pathlib
import struct

import dump_ui_assets as dua
import pentax_fw as pfw
import pytest

from mods import bugfix, build_fw, common, filmsim, tweaks, video

HAS_FW = common.STOCK_ENC.is_file() and common.STOCK_DEC.is_file()
HAS_FREMU = (common.ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator").is_dir()
needs_dual_emulators = pytest.mark.skipif(
    not HAS_FW or not HAS_FREMU or importlib.util.find_spec("unicorn") is None,
    reason="stock firmware, FrEmulator or Unicorn not present",
)


def test_normalize_enabled_modules_always_enables_bugfix_first() -> None:
    assert build_fw.normalize_enabled_modules(()) == ("bugfix",)
    assert build_fw.normalize_enabled_modules(("filmsim",)) == ("bugfix", "filmsim")
    assert build_fw.normalize_enabled_modules(("filmsim", "bugfix")) == ("bugfix", "filmsim")
    assert build_fw.normalize_enabled_modules(("bugfix,filmsim",)) == ("bugfix", "filmsim")
    assert build_fw.normalize_enabled_modules(("video", "filmsim")) == ("bugfix", "video", "filmsim")
    with pytest.raises(SystemExit, match="Unknown module"):
        build_fw.normalize_enabled_modules(("nonexistent_mod",))


def test_video_module_static_tables_and_flat_log_lut() -> None:
    modes = video.list_video_modes()
    assert [m["id"] for m in modes] == [0, 1, 2, 3]
    lut = video.build_flat_log_gamma_lut()
    assert len(lut) == 4096 and lut[0] == 0 and lut[-1] == 255
    assert all(b >= a for a, b in itertools.pairwise(lut))
    # Video caves must be byte-disjoint from bugfix (0x7D2000..0x7D27FF) and filmsim (0x7CD800..0x7CEFFF)
    assert video.CAVE_START >= filmsim.CAVE_END
    assert video.CAVE_END <= bugfix.FINAL_CAVE_START
    assert video.FLAT_LUT_START >= bugfix.FINAL_CAVE_END
    # Standalone CLI tweak sites must never be protected when `video` is disabled
    tweak_sites = (0x69F1D6, 0x62C028, 0x62C328, 0x40AC34, 0x40AD0E, 0x54AE58, 0x54DFA4, 0x54F8E2, 0x54F9C6)
    for lo, hi, desc in video.VIDEO_PROTECTED_WHEN_DISABLED:
        assert not any(lo <= s < hi for s in tweak_sites), desc
    # 25-minute timer patches must be sourced directly from EXPERIMENTAL_TWEAKS["no_25min"]
    for entry in tweaks.EXPERIMENTAL_TWEAKS["no_25min"]:
        assert entry in video.module.VIDEO_INPLACE_PATCHES


def test_refuses_writing_inside_fw_or_tracked_files() -> None:
    with pytest.raises(SystemExit, match="protected fw/"):
        common.check_safe_output_path(common.ROOT / "fw" / "test_out.bin")
    with pytest.raises(SystemExit, match="git-tracked"):
        common.check_safe_output_path(common.ROOT / "README.md")


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_stock_rollback_image_zero_diff() -> None:
    res = build_fw.build_stock_firmware()
    assert res["mode"] == "stock"
    assert res["diff_bytes"] == 0
    assert res["bytes"] == common.STOCK_ENC.read_bytes()
    assert pfw.cmd_checksum(res["bytes"])
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


@needs_dual_emulators
def test_default_bugfix_only_build_with_live_dual_emulator_gates() -> None:
    """Default build (no optional modules) must apply all 20 bugfixes and touch 0 FilmSim bytes."""
    res = build_fw.build_firmware(enable_modules=(), skip_emu=False)
    assert res["modules"] == ("bugfix",)
    assert res["tweaks"] == ()
    assert pfw.cmd_checksum(res["bytes"])

    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(common.STOCK_ENC.read_bytes())
    diffs = common.diff_offsets(stock_dec, dec)

    # Zero diffs in hardware-protected regions
    for lo, hi, desc in common.PROTECTED_RANGES:
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"

    # Zero diffs across EVERY FilmSim and Video region when optional modules are not enabled
    assert stock_dec[0x6F1D50:0x6F1E10] == dec[0x6F1D50:0x6F1E10]
    assert not any("Reserve SRAM" in note for note in res["applied_patches"])
    for lo, hi, desc in (*filmsim.FILMSIM_PROTECTED_WHEN_DISABLED, *video.VIDEO_PROTECTED_WHEN_DISABLED):
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"

    # Both main and sub zero word-sums must hold, and both FR80 cave & FM3 cave must be populated
    assert pfw.word_sum(dec, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec, 0xA80000, 0xAC0000) == 0
    assert any(bugfix.FINAL_CAVE_START <= o < bugfix.FINAL_CAVE_END for o in diffs)
    assert any(0xA80000 <= o < 0xAC0000 for o in diffs)
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


@needs_dual_emulators
def test_bugfix_plus_filmsim_build_with_live_dual_emulator_gates() -> None:
    """Enabling `filmsim` must layer 12-slot 20-lang FilmSim cleanly onto mandatory `bugfix`."""
    res = build_fw.build_firmware(enable_modules=("filmsim",), true_raw=True, skip_emu=False)
    assert res["modules"] == ("bugfix", "filmsim")
    assert res["tweaks"] == ("true_raw",)
    assert pfw.cmd_checksum(res["bytes"])

    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(common.STOCK_ENC.read_bytes())
    diffs = common.diff_offsets(stock_dec, dec)

    for lo, hi, desc in common.PROTECTED_RANGES:
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"

    assert pfw.word_sum(dec, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec, 0xA80000, 0xAC0000) == 0

    # Bugfix caves (FR80 0x7D2000 + FM3 Sub-CPU) AND FilmSim cave (0x7CD800) are all populated
    assert any(bugfix.FINAL_CAVE_START <= o < bugfix.FINAL_CAVE_END for o in diffs)
    assert any(0xA80000 <= o < 0xAC0000 for o in diffs)
    assert any(filmsim.CAVE_START <= o < filmsim.I18N_CAVE_OFF for o in diffs)

    fs_meta = res["module_meta"]["filmsim"]
    assert fs_meta["i18n_patched_cols"] == 20
    for col in dua.SINGLE_BYTE_LATIN_LANGS:
        ptr = struct.unpack_from(">I", dec, filmsim.STR_ROW_619_OFF + col * 4)[0]
        assert dua.decode_plus9_string(dec, ptr) == "Film"
    zh_ptr = struct.unpack_from(">I", dec, filmsim.STR_ROW_619_OFF + 12 * 4)[0]
    assert struct.unpack_from(">5H", dec, zh_ptr - common.BASE) == (
        0x00AE,
        0x01B8,
        0x01AB,
        0x006B,
        0x0000,
    )
    assert (
        struct.unpack_from(">I", dec, filmsim.STR_ROW_619_OFF + 9 * 4)[0]
        == struct.unpack_from(">I", stock_dec, filmsim.STR_ROW_619_OFF + 9 * 4)[0]
    )

    # Screen 0x0113 scoped vtable pointers + NVRAM save guard redirected; shared vtable sites remain stock
    ci_enter_ptr = struct.unpack_from(">I", dec, filmsim.HOOK_CI_ENTER_PTR_OFF)[0]
    ci_exit_ptr = struct.unpack_from(">I", dec, filmsim.HOOK_CI_EXIT_PTR_OFF)[0]
    nvram_save_ptr = struct.unpack_from(">I", dec, filmsim.HOOK_NVRAM_PTR_OFF)[0]
    assert common.BASE + filmsim.CAVE_START <= ci_enter_ptr < common.BASE + filmsim.I18N_CAVE_OFF
    assert common.BASE + filmsim.CAVE_START <= ci_exit_ptr < common.BASE + filmsim.I18N_CAVE_OFF
    assert common.BASE + filmsim.CAVE_START <= nvram_save_ptr < common.BASE + filmsim.I18N_CAVE_OFF
    assert struct.unpack_from(">I", dec, 0x70FF24)[0] == 0x10234392
    for lo, hi, desc in video.VIDEO_PROTECTED_WHEN_DISABLED:
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


def _assert_video_payload(
    dec: bytes,
    diffs: list[int],
    *,
    expect_422: bool = False,
    expect_1080p30: bool = False,
) -> None:
    assert any(video.CAVE_START <= o < video.CAVE_END for o in diffs)
    assert any(video.FLAT_LUT_START <= o < video.FLAT_LUT_END for o in diffs)
    assert dec[video.FLAT_LUT_START : video.FLAT_LUT_END] == video.build_flat_log_gamma_lut()
    # 2.0 MiB SD staging, Row 11 24.0002 fps, stock CIS 0x11 / AVI fps_enum=3 (48p removed), 24h cap
    assert dec[0x62BCE4:0x62BCE8] == bytes.fromhex("c026b546")
    assert dec[0x62C12E:0x62C132] == bytes.fromhex("c025b545")
    assert dec[0x62C150:0x62C154] == bytes.fromhex("c025b545")
    assert dec[0x62C18A:0x62C18E] == bytes.fromhex("c026b546")
    assert struct.unpack_from(">HH", dec, 0x7C54F0) == (17578, 0x0021)
    assert struct.unpack_from(">H", dec, 0x7C5562)[0] == 1081
    assert struct.unpack_from(">I", dec, 0x7C3338)[0] == 0x10697800
    assert struct.unpack_from(">I", dec, 0x7A2598)[0] == 0x0000411A
    assert struct.unpack_from(">I", dec, 0x7A25C0)[0] == 0x0000411A
    assert dec[0x54AE58:0x54AE5A] == (b"\xC0\x1C" if expect_422 else b"\xC0\x2C")
    assert dec[0x62C028:0x62C02E] == b"\x9F\x80\x05\x26\x5C\x00"
    assert dec[0x40AC34:0x40AC36] == (b"\xA8\x2C" if expect_1080p30 else b"\xA8\x1C")
    # Slot 6 3:2 PAR hook jump stub installed at 0x54DF3C
    par_tgt = struct.unpack_from(">I", dec, 0x54DF3E)[0]
    assert common.BASE + video.CAVE_START <= par_tgt < common.BASE + video.CAVE_END
    assert video.HOOK_S117_SHOW_PTR_OFF == 0x7592F4
    assert video.HOOK_S117_HIDE_PTR_OFF == 0x7592FC
    assert struct.unpack_from(">I", dec, 0x7592DC)[0] == 0x1023017E
    for off in (video.HOOK_S117_SHOW_PTR_OFF, video.HOOK_S117_HIDE_PTR_OFF):
        ptr = struct.unpack_from(">I", dec, off)[0]
        assert common.BASE + video.CAVE_START <= ptr < common.BASE + video.CAVE_END


@needs_dual_emulators
def test_bugfix_plus_video_build_with_live_emulator_gates() -> None:
    """Run FrEmulator V0..V3 with the three custom 24p modes and exposure lock."""
    res = build_fw.build_firmware(enable_modules=("video",), skip_emu=False)
    assert res["modules"] == ("bugfix", "video")
    assert res["tweaks"] == ()
    assert pfw.cmd_checksum(res["bytes"])
    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(common.STOCK_ENC.read_bytes())
    diffs = common.diff_offsets(stock_dec, dec)
    for lo, hi, desc in (*common.PROTECTED_RANGES, *filmsim.FILMSIM_PROTECTED_WHEN_DISABLED):
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"
    assert pfw.word_sum(dec, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec, 0xA80000, 0xAC0000) == 0
    _assert_video_payload(dec, diffs)
    assert res["module_meta"]["video"]["modes_added"] == 3
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


@needs_dual_emulators
def test_all_modules_bugfix_filmsim_video_combined_build() -> None:
    """Deduplicate built-in video tweaks while keeping true_raw and disjoint patch ranges."""
    res = build_fw.build_firmware(
        enable_modules=("filmsim", "video"),
        true_raw=True,
        clean_hdmi=True,
        no_25min=True,
        unlock_1080p30=True,
        enable_422=True,
        video_420=True,
        skip_emu=False,
    )
    assert res["modules"] == ("bugfix", "filmsim", "video")
    assert res["tweaks"] == ("true_raw", "unlock_1080p30", "enable_422")
    assert res["subsumed_tweaks"] == ("clean_hdmi", "no_25min")
    assert res["module_meta"]["video"]["force_420"] is False
    assert "video-420" not in build_fw._format_label(res)
    assert not any("kept stock YUV" in note for note in res["applied_patches"])
    assert sum("Reserve SRAM" in note for note in res["applied_patches"]) == 1
    assert pfw.cmd_checksum(res["bytes"])
    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(common.STOCK_ENC.read_bytes())
    diffs = common.diff_offsets(stock_dec, dec)
    for lo, hi, desc in common.PROTECTED_RANGES:
        assert not any(lo <= o < hi for o in diffs), f"unexpected diff in {desc}"
    assert any(filmsim.CAVE_START <= o < filmsim.I18N_CAVE_OFF for o in diffs)
    assert any(bugfix.FINAL_CAVE_START <= o < bugfix.FINAL_CAVE_END for o in diffs)
    _assert_video_payload(dec, diffs, expect_422=True, expect_1080p30=True)
    # Runtime Clean HDMI hook replaces the static --clean-hdmi 2-byte patch
    assert dec[0x69F1D6:0x69F1D8] != b"\x9F\xA0"
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
def test_experimental_opt_in_cli_tweaks_and_sd_write_readback(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert build_fw.main(["modules"]) == 0
    out_txt = capsys.readouterr().out
    assert "bugfix" in out_txt and "[ALWAYS ON]" in out_txt
    assert "filmsim" in out_txt and "[OPTIONAL]" in out_txt
    assert "video" in out_txt and "2.39:1 Widescreen" in out_txt and "3x3 Open-Gate" in out_txt

    base_res = build_fw.build_firmware(skip_emu=True)
    vid_res = build_fw.build_firmware(
        clean_hdmi=True,
        no_25min=True,
        unlock_1080p30=True,
        enable_422=True,
        skip_emu=True,
    )
    assert vid_res["tweaks"] == ("clean_hdmi", "no_25min", "unlock_1080p30", "enable_422")
    assert pfw.cmd_checksum(vid_res["bytes"])

    dec_base = pfw.transform(base_res["bytes"])
    dec_vid = pfw.transform(vid_res["bytes"])
    delta = [
        i
        for i, (a, b) in enumerate(zip(dec_base, dec_vid, strict=True))
        if a != b and not (common.COMP_WORD_OFF <= i < common.COMP_WORD_OFF + common.COMP_WORD_LEN)
    ]
    assert dec_vid[0x69F1D6:0x69F1D8] == b"\x9F\xA0"
    assert dec_vid[0x62C028:0x62C02E] == b"\x9F\x80\x05\x26\x5C\x00"
    assert dec_vid[0x62C328:0x62C32E] == b"\x9F\x80\x05\x26\x5C\x00"
    assert dec_vid[0x40AC34:0x40AC36] == b"\xA8\x2C"
    assert dec_vid[0x40AD0E:0x40AD10] == b"\xC0\x20"
    assert dec_vid[0x54AE58:0x54AE5A] == b"\xC0\x1C"
    assert len(delta) > 0

    # Verify write-sd cleans AppleDouble ._FWDC218B.BIN and passes read-back gate
    sd_dir = tmp_path / "sdcard_mock"
    sd_dir.mkdir()
    sidecar = sd_dir / "._FWDC218B.BIN"
    sidecar.write_bytes(b"appledouble")
    assert build_fw.main(["write-sd", "--sd-root", str(sd_dir), "--skip-emu"]) == 0
    assert not sidecar.exists()
    written = (sd_dir / "FWDC218B.BIN").read_bytes()
    assert written == base_res["bytes"]
    assert pfw.cmd_checksum(written)

    # Verify stock rollback subcommand
    stock_out = tmp_path / "stock_107.bin"
    assert build_fw.main(["stock", "--out", str(stock_out)]) == 0
    assert stock_out.read_bytes() == common.STOCK_ENC.read_bytes()


@needs_dual_emulators
def test_video_diag_d1_build_with_live_emulator_gate() -> None:
    """D1 diagnostic build keeps stock 4:2:0 + 879 KiB staging and enables VSYNC/ENC OSD probe."""
    with pytest.raises(SystemExit, match="require --enable video"):
        build_fw.build_firmware(video_420=True, skip_emu=True)

    res = build_fw.build_firmware(
        enable_modules=("filmsim", "video"),
        true_raw=True,
        video_420=True,
        video_stock_buf=True,
        video_diag=True,
        skip_emu=False,
    )
    assert res["modules"] == ("bugfix", "filmsim", "video")
    assert res["tweaks"] == ("true_raw",)
    assert res["module_meta"]["video"]["force_420"] is True
    assert res["module_meta"]["video"]["stock_staging_buf"] is True
    assert res["module_meta"]["video"]["enable_diag_osd"] is True
    assert pfw.cmd_checksum(res["bytes"])

    dec = pfw.transform(res["bytes"])
    stock_dec = pfw.transform(common.STOCK_ENC.read_bytes())
    # All 4 chroma sites (2 B each) and all 4 SD staging sites (4 B each) stay identical to stock
    for off in video.VIDEO_422_OFFSETS:
        assert dec[off : off + 2] == stock_dec[off : off + 2], f"expected stock 4:2:0 @ {off:#x}"
    for off in video.VIDEO_STAGING_2M_OFFSETS:
        assert dec[off : off + 4] == stock_dec[off : off + 4], f"expected stock 879KiB @ {off:#x}"
    assert pfw.word_sum(dec, 0x000000, 0xA00000) == 0
    assert pfw.word_sum(dec, 0xA80000, 0xAC0000) == 0
    assert hashlib.sha256(common.STOCK_DEC.read_bytes()).hexdigest() == common.STOCK_DEC_SHA256


def test_film_profiles_are_independent_and_tweak_sites_are_bounded():
    profiles = filmsim.list_film_profiles()
    profiles[0]["default_sliders"]["contrast"] = 999
    assert filmsim.list_film_profiles()[0]["default_sliders"]["contrast"] == 2
    assert video.build_flat_log_gamma_lut()[2048] == 203
    allowed = {
        i for patches in tweaks.EXPERIMENTAL_TWEAKS.values() for off, before, _, _ in patches
        for i in range(off, off + len(before))
    }
    protected = {i for lo, hi, _ in video.VIDEO_PROTECTED_WHEN_DISABLED for i in range(lo, hi)}
    assert not allowed & protected
    for off, before, _, _ in (*video.module.VIDEO_CAVE_HOOKS, *video.module.VIDEO_INPLACE_PATCHES):
        assert set(range(off, off + len(before))) <= allowed | protected


@pytest.mark.skipif(not HAS_FW, reason="stock firmware files not present in fw/")
@pytest.mark.parametrize("offset", [filmsim.HOOK_KEY_OFF, filmsim.HOOK_CCM_OFF, filmsim.I18N_CAVE_OFF])
def test_filmsim_preflight_preserves_input_on_bad_stock(offset):
    buf = bytearray(common.STOCK_DEC.read_bytes())
    buf[offset] ^= 1
    before = bytes(buf)
    with pytest.raises(SystemExit, match=r"prologue|i18n"):
        filmsim.apply_filmsim_module(buf, before)
    assert buf == before
