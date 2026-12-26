"""Module 3: Optional Video Enhancement Suite (`video`) for PENTAX K-5 IIs (1.07).

Features:
  1. 3-axis independent Movie exposure lock & live -MV control:
     - Auto (P), Fixed Av, Cinema TAv (Fixed Av + 180-degree shutter + compensated Auto-ISO),
       and Full Manual (M), plus live mid-recording AE-L freeze and woken ISO / ERASE buttons.
  2. 3 custom high-IQ oversampled / open-gate video modes (on top of stock menu):
     - Mode 1: 16:9 24p HQ  (2432x912 2:1 HBin -> 1920x1080 @ 24.00 fps, YUV 4:2:0)
     - Mode 2: 3x3 OpenGate (1620x1072 full 3:2 APS-C 3x3 -> 1616x1072 @ 24.00 fps, YUV 4:2:0)
     - Mode 3: 2.39:1 Wide  (2432x912 2:1 HBin -> 2176x912 @ 24.00 fps 1:1 vertical, YUV 4:2:0)
  3. Default underlying upgrades: stock YUV 4:2:0 for full-rate headroom, ~51-84 Mbps M-JPEG
     rate budget, 879 KiB -> 2.0 MiB SD write staging buffer, 25-minute cap raised to 24h.
  4. Seamless `Movie 2/2` second page inside native Screen 0x0117 (`Movie Settings`) with
     4 GiB auto-continue rollover, Flat-Lift / Flat-Log high-DR gamma, WM8978 manual mic gain
     (ALC OFF), Clean HDMI toggle, and lightweight -MV OSD status badge.

Memory & Hook Isolation:
  - Code & tables: FR80 ROM cave 0x107CF000..0x107D1FFF (file 0x7CF000..0x7D1FFF)
  - Flat-Log 4 KiB 12b->8b LUT: FR80 ROM cave 0x107D2800..0x107D37FF (file 0x7D2800..0x7D37FF)
  - Runtime state: SRAM 0x6A017900..0x6A0179FF
  - Strictly 0 overlapping bytes with mandatory `mods/bugfix` and optional `mods/filmsim`.
"""
from __future__ import annotations

import math
import pathlib
import struct
import subprocess
from typing import Any

import fr80_asm as fasm

from mods.common import (
    BASE,
    BUILD_SH,
    ROOT,
    STUBS_H,
    PatchArtifact,
    apply_checked_patch,
    jump_stub,
)

VIDEO_ASM = pathlib.Path(__file__).resolve().parent / "video.s"

CAVE_START = 0x7CF000
CAVE_END = 0x7D2000

FLAT_LUT_START = 0x7D2800
FLAT_LUT_LEN = 0x1000
FLAT_LUT_END = FLAT_LUT_START + FLAT_LUT_LEN

HOOK_S117_SHOW_PTR_OFF = 0x7592F4
EXPECTED_S117_SHOW_PTR = 0x104084A6
HOOK_S117_HIDE_PTR_OFF = 0x7592FC
EXPECTED_S117_HIDE_PTR = 0x1022FF60

VIDEO_MODES: tuple[dict[str, Any], ...] = (
    {
        "id": 0,
        "name": "Stock Menu",
        "short": "STOCK",
        "sensor_readout": "Stock menu selection (1080p24/25, 720p24/25/30, VGA)",
        "output": "1920x1080@24/25p / 1280x720 / 640x480 (YUV 4:2:0)",
        "target_mbps": 82.5,
    },
    {
        "id": 1,
        "name": "16:9 24p HQ",
        "short": "24pHQ",
        "sensor_readout": "Slot 6 2432x912 (full-width 4928 2:1 HBin, 3:2 PAR fix)",
        "output": "1920x1080 @ 24.00 fps (YUV 4:2:0)",
        "target_mbps": 51.3,
    },
    {
        "id": 2,
        "name": "3x3 Open-Gate",
        "short": "3x3OG",
        "sensor_readout": "Slot 0 1620x1072 (full 4860x3216 3:2 APS-C 3x3 readout)",
        "output": "1616x1072 @ 24.00 fps 3:2 Open-Gate (YUV 4:2:0)",
        "target_mbps": 82.1,
    },
    {
        "id": 3,
        "name": "2.39:1 Widescreen",
        "short": "2.39W",
        "sensor_readout": "Slot 6 2432x912 (2:1 HBin, 3:2 PAR fix, 2.39:1 crop)",
        "output": "2176x912 @ 24.00 fps 2.2K CinemaScope (YUV 4:2:0)",
        "target_mbps": 83.6,
    },
)

# In-place constant, instruction, and table patches (all outside bugfix & filmsim).
VIDEO_422_OFFSETS: frozenset[int] = frozenset({0x54AE58, 0x54DFA4, 0x54F8E2, 0x54F9C6})
VIDEO_STAGING_2M_OFFSETS: frozenset[int] = frozenset({0x62BCE4, 0x62C12E, 0x62C150, 0x62C18A})

VIDEO_INPLACE_PATCHES: tuple[tuple[int, bytes, bytes, str], ...] = (
    # Remove redundant res_idx==1 -> 1088 clamp in movie_setup_enc_planes so custom modes never overflow
    (
        0x54F996,
        bytes.fromhex("a818e3029b040440"),
        bytes.fromhex("9fa09fa09fa09fa0"),
        "Video: honor exact MCU-aligned height from lv_get_movie_out_height in enc planes",
    ),
    # Upgrade 4 movie SD write staging chunk immediates 0xDBC00 (879 KiB) -> 0x200000 (2.0 MiB)
    (
        0x62BCE4,
        bytes.fromhex("9bd6bc00"),
        bytes.fromhex("c026b546"),
        "Video: SD write chunk limit 879 KiB -> 2.0 MiB (0x200000)",
    ),
    (
        0x62C12E,
        bytes.fromhex("9bd5bc00"),
        bytes.fromhex("c025b545"),
        "Video: SD staging buffer primary alloc 879 KiB -> 2.0 MiB",
    ),
    (
        0x62C150,
        bytes.fromhex("9bd5bc00"),
        bytes.fromhex("c025b545"),
        "Video: SD staging buffer retry alloc 879 KiB -> 2.0 MiB",
    ),
    (
        0x62C18A,
        bytes.fromhex("9bd6bc00"),
        bytes.fromhex("c026b546"),
        "Video: SD staging buffer stream init 879 KiB -> 2.0 MiB",
    ),
    # Raise 25-minute single-clip duration ceiling to 24 hours
    (
        0x62C028,
        bytes.fromhex("9f800016e360"),
        bytes.fromhex("9f8005265c00"),
        "Video: raise 25-minute clip timer cap -> 24h (site A)",
    ),
    (
        0x62C328,
        bytes.fromhex("9f800016e360"),
        bytes.fromhex("9f8005265c00"),
        "Video: raise 25-minute clip timer cap -> 24h (site B)",
    ),
    # Configure Slot 6 (LV 0x10 / CIS 0x15 2432x912 2:1 HBin) for 16:9 aspect & exact 24.0002 fps
    (
        0x78FF80,
        bytes.fromhex("1054b2a6"),
        bytes.fromhex("1054b296"),
        "Video: LV aspect table[15] (LV 0x10 2:1 HBin) -> 16:9 aspect 2",
    ),
    (
        0x7C54F0,
        bytes.fromhex("5266"),
        bytes.fromhex("44aa"),
        "Video: TimingMgr Row 11 (CIS 0x15 HBin) VD 21094 -> 17578 (24.0002 fps @ div=64)",
    ),
    (
        0x7C5562,
        bytes.fromhex("0512"),
        bytes.fromhex("0439"),
        "Video: TimingMgr Row 11 (CIS 0x15 HBin) V_lines 1298 -> 1081 (<= 1,124,992 clks)",
    ),
)

# Instruction-aligned jump hooks into 0x107CF000 cave (8B, 10B, or 12B padded cleanly with NOPs).
VIDEO_CAVE_HOOKS: tuple[tuple[int, bytes, str, str], ...] = (
    (
        0x40EF9E,
        bytes.fromhex("c14caac4f302c011"),
        "video_lv_grid_3_2_hook",
        "Video: Screen 0x1D Rear LCD full 3:2 composition grid in 3x3 Open-Gate mode",
    ),
    (
        0x4B73AA,
        bytes.fromhex("c36caac9fb20c004"),
        "video_key_pressed_body",
        "Video: key_is_pressed+8 swallow hook (disjoint from filmsim)",
    ),
    (
        0x4B7456,
        bytes.fromhex("fb0e8b48df3e8b54"),
        "video_key_rising_body",
        "Video: key_is_rising+8 UI poller & 4GB SWR restart hook",
    ),
    (
        0x4B7484,
        bytes.fromhex("fb0e8b48df278b54"),
        "video_key_falling_body",
        "Video: key_is_falling+8 swallow hook",
    ),
    (
        0x4B74B2,
        bytes.fromhex("fb0e8b48df108b54"),
        "video_key_repeat_body",
        "Video: key_is_repeat+8 swallow hook",
    ),
    (
        0x4B74D8,
        bytes.fromhex("17818fc08b488b59"),
        "video_key_get_value_hook",
        "Video: key_get_value Front Dial swallow hook (Rear Dial left for Aperture)",
    ),
    (
        0x4EE238,
        bytes.fromhex("c6fd02b29f8dfffffc7010e2"),
        "video_isp_neutral_gamma_hook",
        "Video: neutralize Custom Image sliders/S-curves when Shadow-Lift / Flat-Log active",
    ),
    (
        0x4EFBF2,
        bytes.fromhex("9f8dfffffc7000e2"),
        "video_gamma_lut_hook",
        "Video: ISP 12b->8b Gamma LUT selector (Standard / Shadow-Lift / Flat-Log)",
    ),
    (
        0x4F0402,
        bytes.fromhex("c20d1084c7bd0290"),
        "video_isp_ccm_neutral_hook",
        "Video: bypass FilmSim CCM/HSV to Natural when Shadow-Lift / Flat-Log active",
    ),
    (
        0x4FAC3E,
        bytes.fromhex("17819b05010c9f8c104fbe8a"),
        "video_movie_res_ui_hook",
        "Video: Screen 0x1D full 3:2 LiveView framing in 3x3 Open-Gate mode",
    ),
    (
        0x4FBE8A,
        bytes.fromhex("1781c10d00449f8c1048e68a"),
        "video_cam_param_get_hook",
        "Video: cam_param_get (Mode 0 1080p30->25p self-heal + Av lock 0x010F + DF 0x0113 lockout on Log gamma)",
    ),
    (
        0x4FF9EA,
        bytes.fromhex("a1f5c3dcaac5e404"),
        "video_res_enum_to_wh_hook",
        "Video: movie res_enum -> custom (W, H) dimensions",
    ),
    (
        0x4FFDEC,
        bytes.fromhex("17810f038fc0a835"),
        "video_calc_target_bytes_hook",
        "Video: per-frame M-JPEG target byte budget (~51-84 Mbps)",
    ),
    (
        0x52B96A,
        bytes.fromhex("3fc02b903ffa3fd0"),
        "video_start_cfg_fps_hook",
        "Video: CaptureController::start_movie fps_int (24 fps)",
    ),
    (
        0x5440A2,
        bytes.fromhex("9f8c1055281a9f1c8b84"),
        "video_stop_done_rollover_hook",
        "Video: 4 GiB segment close callback -> arm seamless auto-continue",
    ),
    (
        0x54755E,
        bytes.fromhex("018da280b42d0000"),
        "video_vsync_gain_hook",
        "Video: per-VSYNC WYSIWYG LiveView / Histogram & Movie gain commit lock",
    ),
    (
        0x54AF8A,
        bytes.fromhex("8b10b430a050b350"),
        "video_lv10_16_9_af8a",
        "Video: LV 0x10 (2:1 HBin) 16:9 95% scale framing",
    ),
    (
        0x54AFFA,
        bytes.fromhex("004ca8dce203004c"),
        "video_lv10_16_9_affa",
        "Video: LV 0x10 (2:1 HBin) 16:9 vertical height=0x195",
    ),
    (
        0x54DC80,
        bytes.fromhex("61f7c006a807e229"),
        "video_lv_letterbox_shift_hook",
        "Video: Mode 2 Open-Gate zero-letterbox YUV DMA top offset (matches Still 3:2 LV)",
    ),
    (
        0x54DF3C,
        bytes.fromhex("9b010100c0ad1101"),
        "video_slot6_par_hook",
        "Video: Slot 6 (LV 0x10) 3:2 anisotropic pixel aspect +0x178=0x0180 (fixes 1.5x stretch)",
    ),
    (
        0x54DF62,
        bytes.fromhex("2fa0a810e3049b000438"),
        "video_resize_active_h_hook",
        "Video: movie resize active height (1088->1080, else exact MCU height)",
    ),
    (
        0x54F93C,
        bytes.fromhex("2fd0c38caac0f204c001"),
        "video_jpeg_crop_h_hook",
        "Video: HW M-JPEG SOF0 1088->1080 crop gate",
    ),
    (
        0x551A62,
        bytes.fromhex("a800e3049f8c10551b8e970c"),
        "video_standby_ae_gate_hook",
        "Video: Standby -MV LiveView WYSIWYG gain & unity 0x400 display scale gate",
    ),
    (
        0x551A6E,
        bytes.fromhex("9b0d355000809b0d42ac"),
        "video_gain_commit_hook",
        "Video: -MV ISO lock, AE-L gain freeze & Cinema TAv Auto-ISO compensation",
    ),
    (
        0x5524A2,
        bytes.fromhex("0f012010c001a800"),
        "video_lv_disp_height_hook",
        "Video: lv_get_disp_height Mode 2 Open-Gate full 3:2 height (424 px on Rear LCD)",
    ),
    (
        0x5525C0,
        bytes.fromhex("a845e50c9f8d10790118"),
        "video_out_width_hook",
        "Video: lv_get_movie_out_width (1920 / 1616 / 2176)",
    ),
    (
        0x5525E2,
        bytes.fromhex("a845e50f9f8d10790128"),
        "video_out_height_hook",
        "Video: lv_get_movie_out_height (1088 / 1072 / 912)",
    ),
    (
        0x552664,
        bytes.fromhex("17818fc08b48a806"),
        "video_cis_lookup_hook",
        "Video: lv_cis_config_lookup custom sensor slot routing",
    ),
    (
        0x55528C,
        bytes.fromhex("c10d0161c12d0160"),
        "video_lv10_16_9_528c",
        "Video: LV 0x10 (2:1 HBin) LCD 16:9 letterbox framing",
    ),
    (
        0x556CB0,
        bytes.fromhex("17810f028ff08b48"),
        "video_shutter_calc_hook",
        "Video: -MV shutter (Tv) lock, 180-degree sync & live AE us capture",
    ),
    (
        0x627FE6,
        bytes.fromhex("9f8c10629b069f1c8ba4"),
        "video_check_4gb_hook",
        "Video: 4 GiB boundary detector -> increment seg_count & arm rollover",
    ),
    (
        0x628308,
        bytes.fromhex("040c8b4804cac04d00c9"),
        "video_avi_hdr_on_hook",
        "Video: OpenDML AVI (Sound=ON) custom (W, H) header injection",
    ),
    (
        0x6289C8,
        bytes.fromhex("04c0c4993f20c0408b0d00ca"),
        "video_avi_hdr_off_hook",
        "Video: OpenDML AVI (Sound=OFF) custom (W, H) header injection",
    ),
    (
        0x629B6C,
        bytes.fromhex("1781c04d0040c10d"),
        "video_avi_fps_enum_hook",
        "Video: OpenDML AVI fps_enum (24.00 fps for custom modes, Mode 0 30p->25p self-heal)",
    ),
    (
        0x697396,
        bytes.fromhex("1781a1f5c12caac5"),
        "video_set_lv_mode_hook",
        "Video: CCisDriver::set_lv_mode Open-Gate 24p (CIS 0x09)",
    ),
    (
        0x69D482,
        bytes.fromhex("9f8c3ffffff0825c"),
        "video_osd_addr_hook",
        "Video: Movie 2/2 page renderer, -MV status badge & 2.39:1 guide lines",
    ),
    (
        0x69F1D4,
        bytes.fromhex("a805f303c0009b008000"),
        "video_hdmi_alpha_hook",
        "Video: runtime Clean HDMI toggle (0x400408C0=0x8000, LCD untouched)",
    ),
    (
        0x6AA9F8,
        bytes.fromhex("17818fc09b0c01ff"),
        "video_wm8978_reg_hook",
        "Video: WM8978 ALC OFF (R0x20=0x038), manual 0..+30 dB PGA & R0x2F/30=0x100 boost",
    ),
)

# Enforced at 0 byte diffs whenever `video` is NOT enabled (excluding standalone CLI tweak sites).
VIDEO_PROTECTED_WHEN_DISABLED: tuple[tuple[int, int, str], ...] = (
    (CAVE_START, CAVE_END, "Video ROM cave 0x7CF000..0x7D1FFF (video disabled)"),
    (FLAT_LUT_START, FLAT_LUT_END, "Video Flat-Log 4K LUT cave 0x7D2800..0x7D37FF (video disabled)"),
    (HOOK_S117_SHOW_PTR_OFF, HOOK_S117_SHOW_PTR_OFF + 4, "Screen 0x0117 onShow (video disabled)"),
    (HOOK_S117_HIDE_PTR_OFF, HOOK_S117_HIDE_PTR_OFF + 4, "Screen 0x0117 onHide (video disabled)"),
    (0x54F996, 0x54F99E, "Movie enc plane redundant 1088 clamp (video disabled)"),
    (0x62BCE4, 0x62BCE8, "Movie SD write chunk size (video disabled)"),
    (0x62C12E, 0x62C132, "Movie SD staging alloc #1 (video disabled)"),
    (0x62C150, 0x62C154, "Movie SD staging alloc #2 (video disabled)"),
    (0x62C18A, 0x62C18E, "Movie SD staging stream init (video disabled)"),
    (0x78FF80, 0x78FF84, "LV aspect table[15] (video disabled)"),
    (0x7C54F0, 0x7C54F2, "TimingMgr Row 11 VD (video disabled)"),
    (0x7C5562, 0x7C5564, "TimingMgr Row 11 V_lines (video disabled)"),
    (0x7C3338, 0x7C333C, "CIS 0x11 Row 3 route (video disabled)"),
    (0x7A2598, 0x7A259C, "AVI dwScale[3] (video disabled)"),
    (0x7A25C0, 0x7A25C4, "AVI dwMicroSecPerFrame[3] (video disabled)"),
    *(
        (off, off + len(exp), f"{desc} (video disabled)")
        for off, exp, _lbl, desc in VIDEO_CAVE_HOOKS
        if off != 0x69F1D4  # 0x69F1D6 is shared with standalone --clean-hdmi tweak when video disabled
    ),
)


def list_video_modes() -> list[dict[str, Any]]:
    return [dict(m) for m in VIDEO_MODES]


def build_flat_log_gamma_lut() -> bytes:
    """Build monotonic 4096-entry 12-bit -> 8-bit Flat-Log high-DR grading curve.

    Lifts deep shadows cleanly (pedestal-aware log2 knee) while preserving smooth
    highlight rolloff up to 4095 without S-curve midtone clipping (`mid_2048 = 198`).
    """
    k = 24.0
    denom = math.log2(1.0 + k)
    out = bytearray(FLAT_LUT_LEN)
    for x in range(FLAT_LUT_LEN):
        t = x / 4095.0
        y = round(255.0 * (math.log2(1.0 + k * t) / denom))
        out[x] = max(0, min(255, y))
    return bytes(out)


def _padded_jump_stub(target: int, length: int) -> bytes:
    if length < 8 or (length % 2) != 0:
        raise SystemExit(f"Invalid hook window length {length} for target {target:#x}")
    nops = b"\x9f\xa0" * ((length - 8) // 2)
    return jump_stub(target) + nops


def apply_video_module(
    dec: bytearray,
    stock_dec: bytes,
    *,
    force_420: bool = False,
    stock_staging_buf: bool = False,
    enable_diag_osd: bool = False,
) -> PatchArtifact:
    """Assemble and install `mods/video` into decoded FR80+Sub firmware buffer `dec`."""
    syms = fasm.load_symbols_from_stubs(STUBS_H)
    bundle = fasm.assemble(VIDEO_ASM.read_text(encoding="utf-8"), syms)
    org = int(bundle["org"], 16)
    blob = bytes.fromhex(bundle["bytes_hex"])
    cave_off = org - BASE
    cave_end = cave_off + len(blob)
    if cave_off != CAVE_START or cave_end > CAVE_END:
        raise SystemExit(
            f"Video blob [{cave_off:#x}, {cave_end:#x}) outside cave [{CAVE_START:#x}, {CAVE_END:#x})"
        )
    if not all(b == 0xFF for b in stock_dec[cave_off:cave_end]):
        raise SystemExit("Video ROM cave slice is not all 0xFF in stock firmware")

    flat_lut = build_flat_log_gamma_lut()
    if not all(b == 0xFF for b in stock_dec[FLAT_LUT_START:FLAT_LUT_END]):
        raise SystemExit("Video Flat-Log LUT cave slice is not all 0xFF in stock firmware")

    orig_show = struct.unpack_from(">I", stock_dec, HOOK_S117_SHOW_PTR_OFF)[0]
    if orig_show != EXPECTED_S117_SHOW_PTR:
        raise SystemExit(
            f"Unexpected Screen 0x0117 onShow ptr @ {BASE + HOOK_S117_SHOW_PTR_OFF:#x}: "
            f"{orig_show:#x} != {EXPECTED_S117_SHOW_PTR:#x}"
        )
    orig_hide = struct.unpack_from(">I", stock_dec, HOOK_S117_HIDE_PTR_OFF)[0]
    if orig_hide != EXPECTED_S117_HIDE_PTR:
        raise SystemExit(
            f"Unexpected Screen 0x0117 onHide ptr @ {BASE + HOOK_S117_HIDE_PTR_OFF:#x}: "
            f"{orig_hide:#x} != {EXPECTED_S117_HIDE_PTR:#x}"
        )

    dec[cave_off:cave_end] = blob
    dec[FLAT_LUT_START:FLAT_LUT_END] = flat_lut

    ranges: list[tuple[int, int]] = [
        (cave_off, cave_end),
        (FLAT_LUT_START, FLAT_LUT_END),
    ]
    notes: list[str] = [
        f"Video enhancement code/table cave @ 0x{org:08X} ({len(blob)} B)",
        f"Video Flat-Log 4096-entry 12b->8b Gamma LUT @ 0x{BASE + FLAT_LUT_START:08X} ({len(flat_lut)} B)",
    ]

    for off, exp, rep, desc in VIDEO_INPLACE_PATCHES:
        if force_420 and off in VIDEO_422_OFFSETS:
            continue
        if stock_staging_buf and off in VIDEO_STAGING_2M_OFFSETS:
            continue
        ranges.append(apply_checked_patch(dec, off, exp, rep, desc))
        notes.append(desc)
    if force_420:
        notes.append("Video [DIAG]: kept stock YUV 4:2:0 (--video-420)")
    if stock_staging_buf:
        notes.append("Video [DIAG]: kept stock 879 KiB SD staging (--video-stock-buf)")

    labels = bundle["labels"]
    if enable_diag_osd:
        if "diag_osd_enable" not in labels:
            raise SystemExit(f"Missing label 'diag_osd_enable' in {VIDEO_ASM}")
        diag_off = int(labels["diag_osd_enable"], 16) - BASE
        ranges.append(
            apply_checked_patch(
                dec,
                diag_off,
                struct.pack(">I", 0),
                struct.pack(">I", 1),
                "Video [DIAG]: enabled VSYNC/ENC OSD telemetry (DIAG V:x E:x)",
            )
        )
        notes.append("Video [DIAG]: enabled VSYNC/ENC OSD telemetry (DIAG V:x E:x)")
    s117_enter = int(labels["video_s117_enter_hook"], 16)
    s117_exit = int(labels["video_s117_exit_hook"], 16)
    ranges.append(
        apply_checked_patch(
            dec,
            HOOK_S117_SHOW_PTR_OFF,
            struct.pack(">I", EXPECTED_S117_SHOW_PTR),
            struct.pack(">I", s117_enter),
            "Video: Screen 0x0117 onShow vtable hook",
        )
    )
    notes.append("Video: Screen 0x0117 onShow vtable hook")
    ranges.append(
        apply_checked_patch(
            dec,
            HOOK_S117_HIDE_PTR_OFF,
            struct.pack(">I", EXPECTED_S117_HIDE_PTR),
            struct.pack(">I", s117_exit),
            "Video: Screen 0x0117 onHide vtable hook",
        )
    )
    notes.append("Video: Screen 0x0117 onHide vtable hook")

    hook_addrs: dict[str, str] = {
        "s117_enter": hex(s117_enter),
        "s117_exit": hex(s117_exit),
    }
    for off, exp, label, desc in VIDEO_CAVE_HOOKS:
        if label not in labels:
            raise SystemExit(f"Missing label {label!r} in {VIDEO_ASM}")
        target = int(labels[label], 16)
        rep = _padded_jump_stub(target, len(exp))
        ranges.append(apply_checked_patch(dec, off, exp, rep, desc))
        notes.append(desc)
        hook_addrs[label] = hex(target)

    return PatchArtifact(
        name="video",
        ranges=ranges,
        notes=notes,
        touches_sub=False,
        meta={
            "blob_size": len(blob),
            "flat_lut_size": len(flat_lut),
            "modes_added": 3,
            "force_420": force_420,
            "stock_staging_buf": stock_staging_buf,
            "enable_diag_osd": enable_diag_osd,
            "hooks": hook_addrs,
        },
    )


def verify_video_emulator(patched_fr80: pathlib.Path) -> None:
    """Execute live FrEmulator dynamic instruction verification for `mods/video`."""
    r = subprocess.run(
        ["bash", str(BUILD_SH), "--verify-video", str(patched_fr80)],
        cwd=str(ROOT),
        check=False,
    )
    if r.returncode != 0:
        raise SystemExit("FrEmulator Video Enhancement (`mods/video`) verification gate FAILED")
