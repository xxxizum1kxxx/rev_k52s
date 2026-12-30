English | [简体中文](sysparam-and-raw-diagnostics.zh-CN.md)

# Zero-Flash `SYSPARAM.TXT` Presets & Offline RAW Diagnostics (K-5 IIs 1.07)

> **Zero-Flash Guarantee:** Every preset in this guide runs strictly via `SYSPARAM.TXT` on the SD card while `DEBUG_MODE` is enabled (see [debug-mode-guide.md](debug-mode-guide.md)). Deleting `SYSPARAM.TXT` or removing the SD card returns the camera 100% to stock behavior with zero firmware changes.

## 1. Emulation-Verified `SYSPARAM.TXT` Presets (11 Presets)

All 11 presets in [../../tools/make_sysparam.py](../../tools/make_sysparam.py) have been verified through real FR80 `SysParam_load` (`0x104A5ED2`) execution inside Nikon FrEmulator (`ret=1`). **Zero `calib-dangerous` keys** and **no `LIVEVIEW_TEMPERATURE_FREE`** are included.

| Preset | Keys Emitted | Primary Diagnostic / Pipeline Effect |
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

Write and verify any preset via FrEmulator:

```bash
python3 tools/make_sysparam.py write "<SD_ROOT>" --preset true-raw-astro
python3 tools/make_sysparam.py check "<SD_ROOT>/SYSPARAM.TXT" --emulate
```

## 2. Offline DNG / RAW / VFPND Diagnostics (`tools/analyze_imx071_raw.py`)

Compare stock vs `SYSPARAM.TXT`-tuned dark frames and high-ISO captures using only the Python standard library:

```bash
python3 tools/analyze_imx071_raw.py analyze baseline.dng
python3 tools/analyze_imx071_raw.py compare baseline.dng tuned.dng
python3 tools/analyze_imx071_raw.py vfpn VFPND.csv
```

The analyzer reads uncompressed data stored in 16-bit words. Convert compressed DNG losslessly first. A single-channel CFA directory takes priority over a preview. `white_sat_pct` uses a valid scalar `WhiteLevel` and falls back to the bit-depth limit when absent or invalid. The stock fallback DNG can store 14-bit samples in 16-bit words. [File tests](../../notes/still-raw-storage.md) show BGGR tags for both initialized still slots. Check the origin of a bare dump independently before specifying `--cfa BGGR`. Both `4992 × 3284` and `4992 × 3344` bare frames are recognized by byte count.

Treat the following diagnostics as indicators. Compare frames at matched exposure, temperature and lighting.

- `bayer_nr_suspected` uses same-color neighbor correlation as a sign of smoothing.
- `black_clipping_suspected` measures the fraction of zero-valued samples.
- `combing_suspected` uses gaps in the histogram.
- `overscan_unlocked` indicates that only the second frame meets the geometry threshold of width ≥ 5056 and height ≥ 3340. Check the virtual and optical black regions against the actual mode.

## 3. Reverse-Engineering Reference Notes

- [../../notes/sysparam.md](../../notes/sysparam.md) — All 93 `SYSPARAM.TXT` keys, getter jump table, and pipeline consumers
- [../../notes/imx071-sensor-modes.md](../../notes/imx071-sensor-modes.md) — IMX071 256-register SPI map, 4-ch PGA formula, 23-row timing & 18 LV modes
- [../../notes/still-iq-and-raw-pipeline.md](../../notes/still-iq-and-raw-pipeline.md) — `BayerPreFilter` matrix, 7-stage gain chain, OB clamp, overscan, Bulb/DFS & JPEG
- [../../notes/video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md) — M-JPEG bitrate/Q tables (`1080p25 ★★★ = 82.46 Mbps`), `4:2:0` vs `4:2:2` pools, and 1D Gamma/Tone-Curve banks
- [../../notes/video-audio-hdmi-isp.md](../../notes/video-audio-hdmi-isp.md) — Wolfson `WM8978` audio codec & active-low Clean HDMI DMA registers
- [../../notes/video-sensor-and-raw.md](../../notes/video-sensor-and-raw.md) — IMX071 `SVR`/`SHR` formula, shutter-angle tables & `C:\MOV%04d.RAW`
