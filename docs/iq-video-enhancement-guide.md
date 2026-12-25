English | [简体中文](iq-video-enhancement-guide.zh-CN.md)

# Single-Frame IQ, Video IQ & Stock Bug-Fix Enhancement Guide (K-5 IIs 1.07)

> **Safety notice:** All Wave 1 `SYSPARAM.TXT` presets are **zero-flash** (delete the file or pull the card to return 100% to stock). All `tools/build_iq_video_fw.py` outputs are strictly offline and read-only against `fw/`. Never flash modified images without full S0 backups (`KB541CPU.BIN`, `KB541DSP.BIN`, `KB541.ADJ`, `KB541CPU.ADJ`, `KB541CAM.LOG`) and a charged battery.

## 1. Zero-Flash `SYSPARAM.TXT` Presets (11 FrEmulator-Verified Presets)

All 11 presets in [../tools/make_sysparam.py](../tools/make_sysparam.py) passed real FR80 `SysParam_load` (`0x104A5ED2`) emulation inside Nikon FrEmulator (`ret=1`). **Zero `calib-dangerous` keys** and **no `LIVEVIEW_TEMPERATURE_FREE`** are included.

| Preset | Keys Emitted | Primary Benefit / Use Case |
| --- | --- | --- |
| `laptime` | `[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@` | Display-safe burst release lap-time diagnostic |
| `true-raw-astro` | `DISABLE_BAYER_ALL_FILTER=1`, `DISABLE_CIS_GAIN_DOWN=1`, `DISABLE_BULB_ALG=1` | Disables forced ISO > 1600 RAW "Star Eater" (`BayerPreFilter`), disables thermal gain step-down, ensures linear Bulb |
| `pure-diag-raw` | `DISABLE_BAYER_ALL_FILTER=1`, `DISABLE_V_SHADING_CORR=1`, `DISABLE_CIS_GAIN_DOWN=1`, `ENABLE_SET_FLAVOR_OFFSET=1,0`, `ENABLE_SET_ADDTIONAL_OB=1,0`, `SET_STILL_CLAMP_LEVEL=1,64` | Cleanest diagnostic RAW baseline (fixed 64 ADU clamp) |
| `overscan-full` | `CAPTURE_ALL_PIXEL=1` | Expands capture geometry to **`5056 × 3346`** (Virtual Dummy + Optical Black + Active). *Do NOT combine with `CAPTURE_ALL_PIXEL_V` or `ENABLE_STILL_WINDOW_MODE` (Bugs S2-B2/B4).* |
| `dfs-fast-50` | `ENABLE_DARK_FRAME_TV_RATIO=1,50` | Dark-frame subtraction duration set to **50%** (vs stock **70%**) |
| `fine-sharpness` | `FORCE_FINE_SHARPNESS=1` | Forces JPEG Fine Sharpness mode (`R8+0x48 = 1`) |
| `analog-pure-iso` | `DIS_ISO_ADJ_GAIN=1`, `DIS_RGB_ADJ_GAIN=1`, `DISABLE_BAYER_ALL_FILTER=1` | Strips digital ISO/RGB adjustment scaling (eliminates histogram combing) |
| `lv-hful-1to1` | `LV_MODE=1,2` | Forces **`0x11` (`HFul 4860×1072`)** 1:1 horizontal readout in LiveView |
| `lv-hbin-2to1` | `LV_MODE=1,3` | Forces **`0x10` (`2:1 HBin 2432×912`)** readout (higher H-res than stock `1620×912`) |
| `lv-9mix-night` | `LV_MODE=1,0` | Forces **`0x0A` (`9Mix 512×448`)** 3×3 binning high-sensitivity night framing |
| `lv-manual-phase` | `ENABLE_PHASE_CTL_GUI=1`, `KILL_LV_AE=1,10000,8192`, `LV_INTEG_TIME=1,40000` | Locks LV AE and requests 1/25 s (`40000 µs`) integration (requires DebugMode slot 3) |

Write & emulate any preset:
```bash
python3 tools/make_sysparam.py write "<SD_ROOT>" --preset true-raw-astro
python3 tools/make_sysparam.py check "<SD_ROOT>/SYSPARAM.TXT" --emulate
```

## 2. Offline DNG / RAW / VFPND Verification (`tools/analyze_imx071_raw.py`)

Compare stock vs tuned dark frames / high-ISO shots (pure Python stdlib — zero dependencies):
```bash
python3 tools/analyze_imx071_raw.py analyze baseline.dng
python3 tools/analyze_imx071_raw.py compare baseline.dng tuned.dng
python3 tools/analyze_imx071_raw.py vfpn VFPND.csv
```

What to look for:
- `bayer_nr_suspected` flips `True -> False` (`lag2_corr` drops toward `0.00`) when `BayerPreFilter` ("Star Eater") is eliminated.
- `black_clipping_suspected` flips `True -> False` (`zero_clip` drops to `0.00%`) when positive OB pedestal is active.
- `combing_suspected` flips `True -> False` (`hist_gap_ratio` drops near `0.00`) when `DIS_ISO_ADJ_GAIN` strips digital pre-scaling.
- `overscan_unlocked == True` confirms `5056 × 3346` readout with separate `virtual_dummy_top` and `optical_black_top` zones.

## 3. Offline Staged Firmware Packager (`tools/build_iq_video_fw.py`)

Coexists cleanly with `FilmSim` (`0x107CD800..0x107CEFFF` is **strictly protected** at 0 bytes diff; IQ/Video cave sits at **`0x107CF000..0x107D1FFF`**, SRAM **`0x6A017900`**):

```bash
python3 tools/build_iq_video_fw.py build --stage s0-stock --out /tmp/iqv_s0.bin
python3 tools/build_iq_video_fw.py build --stage s1-bugfix-trueraw --out /tmp/iqv_s1.bin
python3 tools/build_iq_video_fw.py build --stage s1-bugfix-trueraw --unlock-1080p30 --enable-422 --out /tmp/iqv_s1_vid.bin
python3 tools/build_iq_video_fw.py build --stage s2-iq-video-cave --out /tmp/iqv_s2.bin
```

`s1-bugfix-trueraw` applies only **20 B** of surgical changes (Bugs S1-B1/B2/B3/B5, S3-B1, True-RAW `BayerPreFilter` bypass, active-low Clean HDMI `0x400408C0`, plus `0x9FFFEC` zero word-sum compensation) and passes `pentax_fw.py checksum`. Adding **`--unlock-1080p30`** (+4 B, replaces `1080p25` slot with native `TimingMgr` Row 4 `30.00 fps`) and **`--enable-422`** (+8 B, switches already-allocated `4:2:2` YUV pools & HW resize/JPEG from `4:2:0` to `4:2:2`) adds only **12 bytes**.

## 4. Technical Deep Dives

- [../notes/imx071-sensor-modes.md](../notes/imx071-sensor-modes.md) — SPI 256-reg map, PGA formula, 23-row timing & 18 LV modes
- [../notes/still-iq-and-raw-pipeline.md](../notes/still-iq-and-raw-pipeline.md) — BayerPreFilter matrix, 7-stage gain chain, OB clamp, overscan, Bulb/DFS & JPEG
- [../notes/firmware-bugs-and-audit.md](../notes/firmware-bugs-and-audit.md) — Complete 3-CPU catalog of 25+ confirmed stock bugs & surgical fixes
- [../notes/subcpu-arm.md](../notes/subcpu-arm.md) — FM3 Hall `0.932/0.921 µm/LSB`, Pixel Shift RRS (`Q8 = 1313/1329`), & AstroTracer `-0.2731%` solar-day bug
- [../notes/video-mjpeg-and-limits.md](../notes/video-mjpeg-and-limits.md) — Exact M-JPEG target/max byte tables (`1080p25 ★★★ = 82.46 Mbps`), 4:2:0 hardcode, and 1D Gamma/Tone-Curve banks
- [../notes/video-audio-hdmi-isp.md](../notes/video-audio-hdmi-isp.md) — Wolfson `WM8978`-family audio codec (`R0x20` ALC, `R0x2D/2E` manual PGA, `48 kHz` `R0x07=0x001`) & active-low Clean HDMI
- [../notes/video-sensor-and-raw.md](../notes/video-sensor-and-raw.md) — Exact IMX071 `SVR`/`SHR` formula & shutter-angle tables (`1080p25 1/50s = (0,1000)`)
