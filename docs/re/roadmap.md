English | [简体中文](roadmap.zh-CN.md)

# PENTAX K-5 IIs 1.07 Reverse-Engineering Roadmap & Status

> Tracks reverse-engineering milestones across the triple-CPU architecture of the PENTAX K-5 IIs (v1.07): FR80 main SoC (`1402` verified symbols), Fujitsu FR `MB91Fxxx` Body-CPU (`260` named addresses), and Fujitsu FM3 ARM Cortex-M3 SR Sub-CPU (`63` named addresses) — **`1725` named addresses in total**. For modular firmware improvements built upon this research, see [../mods/README.md](../mods/README.md).

---

## 1. Phase 5: IMX071 Sensor Modes, Still/Video IQ Pipeline & 3-CPU Bug Audit (Completed)

| ID | Topic | Status | Key Deliverables & Verification |
| --- | --- | --- | --- |
| **S1** | IMX071 256-register SPI, 4-ch PGA, 23-row timing & CIS bugs | **Done** | [../../notes/imx071-sensor-modes.md](../../notes/imx071-sensor-modes.md), `tools/inspect_imx071_modes.py`, `--imx071-probe` |
| **S2** | `BayerPreFilter` (Star Eater), 7-stage gain chain, OB clamp, overscan & Bulb/DFS | **Done** | [../../notes/still-iq-and-raw-pipeline.md](../../notes/still-iq-and-raw-pipeline.md), `tools/analyze_imx071_raw.py`, 11 zero-flash `SYSPARAM.TXT` presets ([sysparam-and-raw-diagnostics.md](sysparam-and-raw-diagnostics.md)) |
| **S3** | 18 LV/video readout modes, `LV_MODE` overrides, active-low Clean HDMI | **Done** | [../../notes/imx071-sensor-modes.md](../../notes/imx071-sensor-modes.md), `tools/inspect_video_tables.py` (`fps-table`/`hdmi-regs`/`exp-luts`) |
| **S4** | FM3 Hall resolution, RRS, AstroTracer bugs, 100 Body-CPU subcommands & PRIME II Huffman | **Done** | [../../notes/subcpu-arm.md](../../notes/subcpu-arm.md), [../../notes/firmware-bugs-and-audit.md](../../notes/firmware-bugs-and-audit.md), `tools/emulate_subcpu.py` |
| **Wave 2.5–3** | `WM8978` codec, exact M-JPEG/Gamma/`SVR-SHR`, DPC/Slice Bulb, SAFOX X `COLOR CORT` & 47-item bug audit closure | **Done** | [../../notes/firmware-bugs-and-audit.md](../../notes/firmware-bugs-and-audit.md) (20 `FIXED` in `mods/bugfix`, 21 `WONTFIX`, 1 `FALSE_POSITIVE`, 5 `INFO`), `--iq-video-demo` |

---

## 2. Phase 4: Custom Image 3-Layer ISP & Color Matrices (F1–F5, Completed)

| ID | Topic | Status | Key Deliverables & Verification |
| --- | --- | --- | --- |
| **F1** | Custom Image 3-layer ISP, MakerNote `0x021A`/`0x021B` & `PDCU-MOD` 0-LSB match | **Done** | [../../notes/custom-image-and-filmsim.md](../../notes/custom-image-and-filmsim.md) (`0x107AE890` `M[5/6/9/10/11]` verified at 0 LSB vs `PDCU-MOD`) |
| **F2** | Q13 matrix extractor, stock slider fitter & 12-tile PNG previewer | **Done** | [../../tools/inspect_custom_image.py](../../tools/inspect_custom_image.py) (`summary`/`matrices`/`curves`/`profiles`/`fit-sliders`/`preview`) |
| **F3** | FrEmulator 12-slot Virtual Film Magazine full native-call-chain harness | **Done** | [../../mods/filmsim/filmsim.s](../../mods/filmsim/filmsim.s), [../../tools/fremu/K5FilmSimHarness.java](../../tools/fremu/K5FilmSimHarness.java) (`--filmsim-demo`) |
| **F4** | Recovery updater, same-version reflash gate & UI OSD DMA commit audit | **Done** | [../../notes/code-exec-and-patching.md](../../notes/code-exec-and-patching.md) (`0x100F0CA4`, `0x101F7280`, `0x104AF650`) |
| **F5** | Automated tests & visual verification | **Done** | [../../tests/test_inspect_custom_image.py](../../tests/test_inspect_custom_image.py), [../../tests/test_build_fw.py](../../tests/test_build_fw.py) |

---

## 3. Phase 3: Video Recording & Display Pipeline Reverse Engineering (V1–V7, Completed)

| ID | Topic | Status | Key Deliverables |
| --- | --- | --- | --- |
| **V1** | PRIME II M-JPEG HW encoder, IJG Q-table scaling (`0x10521328`) & 12-entry resolution table | **Done** | [../../notes/video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md), `tools/inspect_video_tables.py` |
| **V2** | `25 min` (`0x0016E360` ms) timer cap & `4 GiB - 50 MiB` (`0xFCE00000`) boundary (`0x10629B06`) | **Done** | [../../notes/video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md) |
| **V3** | LiveView CMOS modes, `lv_raw_dump_movie` (`C:\MOV%04d.RAW`) & `C:\Pch%04d.raw` | **Done** | [../../notes/video-sensor-and-raw.md](../../notes/video-sensor-and-raw.md) |
| **V4–V6** | Audio DMA (`0x5C009000`), separated LCD/HDMI DMA (`0x40040000..0x40040C00`) & `(MovieDigitalFilterParamServer)` | **Done** | [../../notes/video-audio-hdmi-isp.md](../../notes/video-audio-hdmi-isp.md) |
| **V7** | FrEmulator Video Assist HUD PoC (2.35:1 cropmarks, Zebra, Focus Peaking, L/R VU) | **Done** | `tools/fremu/ml_video_hud_poc.s`, `tools/fremu/K5VideoHudHarness.java` (`--video-hud`) |

---

## 4. Phase 1 & Phase 2 Core Reverse-Engineering Foundation (Completed, except P2-6 sample)

- **T1–T6 (Phase 2)**: `BOARD TEST` (10–38) MMIO map & 50 μITRON `INT #0x40` syscalls ([../../notes/board-test-and-mmio.md](../../notes/board-test-and-mmio.md)), 64 C++ services & 55 `(DebugMapper)` fields ([../../notes/telemetry-and-services.md](../../notes/telemetry-and-services.md)), Body-CPU dispatch tables & `KB541ADJ.CSV`/`LENSEEP.LNS` ([../../notes/lens-and-body-ipc.md](../../notes/lens-and-body-ipc.md)), USB `LMTPClassDriver`/`PtpFileService` & `AUTORUN` `0x82` root cause ([../../notes/usb-vendor-protocol.md](../../notes/usb-vendor-protocol.md), [../../notes/autorun.md](../../notes/autorun.md)), `903×21` UI string table & `955/955` Stage-1 Zero-RLE sprites ([../../notes/ui-assets-and-strings.md](../../notes/ui-assets-and-strings.md), `tools/dump_ui_assets.py`), and symbolic FR80 micro-assembler (`tools/fr80_asm.py`, `--menu-demo`).
- [Main CPU scheduling](../../notes/rtos-scheduling.md) follows 60 workers from reset and checks mailbox, event and interrupt handling for a lens job.
- [Still capture](../../notes/still-capture.md) checks when settings and reports enter a frame, the RAW completion IRQ and all 162 PEF or 204 DNG header entries.
- [Interval shooting](../../notes/interval-shooting.md) and [clock tests](../../notes/rtc-calendar.md) cover day rollover, count reports and failed date saves.
- [Multiple exposure](../../notes/multi-exposure.md) follows the menu count, Body countdown, RAW blend coefficients and development after an early stop.
- [JPEG feedback](../../notes/jpeg-feedback.md) checks quantization on both units, quality underflow, retries and the media gate.
- **P0-1..P2-5 (Phase 1)**: Body-CPU Ghidra/FrEmulator reset (`--body-cpu`), OSD `24×48` font engine (`--osd-demo`), `TBR @ 0x10001C00` (`--boot-probe`), `0x10100000` UI asset header (`tools/inspect_blob_101.py`), and USB `PC VENDOR` table.
- **P2-6 (Blocked on external archive)**: K-5 v1.16 (`k5_v116m.zip`) cross-generation symbol porting via `tools/port_names.py` (awaiting local `k5_v116m.zip`).

---

## 5. Remaining Open Reverse-Engineering Leads

1. **K-5 1.16 symbol porting (P2-6)**: Import `k5_v116m.zip` locally and run `tools/port_names.py`.
2. **Hardware bench measurements**: `WM8978` slave 48 kHz divider bits at `0x5C009000/04` (requires oscilloscope/logic analyzer; `1080p30 / YUV 4:2:2 / 48p` PRIME II & SDHC throughput limits, `WM8978` manual PGA + `R0x2F/30=0x100` ALC-OFF, `LV_SVR_SHR_SETTING` IMX071 silicon boundaries, and `AUTORUN.541` non-cable `boot_class` paths are now **hardware-verified** — see [video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md), [video-audio-hdmi-isp.md](../../notes/video-audio-hdmi-isp.md), [video-sensor-and-raw.md](../../notes/video-sensor-and-raw.md), and [autorun.md](../../notes/autorun.md)).
3. **Body-CPU drivers**. Verify screw-drive, SDM, aperture and shutter waveforms and trace how the physical shutter triggers the interval and multiple-exposure counters.
4. [Still RAW storage](../../notes/still-raw-storage.md) verifies PEF/DNG directories, the status 1 fallback and MakerNote offsets. [Lens correction](../../notes/lens-correction.md) follows Body profiles through grid generation and interrupt callbacks. Compare camera-produced strips and profiles, determine the hardware fallback trigger and measure interpolation on real pixels.
