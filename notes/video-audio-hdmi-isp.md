English | [简体中文](video-audio-hdmi-isp.zh-CN.md)

# Audio Controller, LCD/HDMI DMA (Clean HDMI), Video ISP & ML Video HUD PoC (V4–V7)

> Provenance: static disassembly of `fw/fwdc218b_dec.bin` plus live FR80 execution of `tools/fremu/ml_video_hud_poc.s` inside Nikon FrEmulator (`tools/fremu/build.sh --video-hud`). No firmware bytes modified on disk.

## 1. Audio Subsystem & Register Map (V4)

- **`audio_mgr_ctor`** (`0x106217F8`): initializes the audio manager object, attaches a `0x14`-byte DMA descriptor (`*(desc+0x04)=0x107A1F88`, `*(desc+0x08)=0x107A1FB0`, `*(desc+0x10)=0x5C009000` **Audio RAM**) at `*(audio_obj+0x08)`, and invokes `0x106A7E32` to bind the memory-mapped on-chip audio controller pointer `*(audio_obj+0x10)`.
- **`(AudioService)`** (`0x1063E852` / `0x1063E880`): interacts with MMIO `0xFFFFFCE8`, `0xFFFFFCFC`, `0xFFFFFE00..0xFFFFFE10`, `0xFFFFFEE8`, and factory tests `audio_ic_test1/2/ctrl` (`0x1063EB5A/6C/7E` → `audio_drv_open` `0x106213E6`).
- **On-chip Audio Register Setters** (relative to `*(audio_obj+0x10)`):

| Function | VA | Offset | Operation |
| --- | --- | --- | --- |
| `audio_reg_set_00` | `0x10621B82` | `+0x00` | `STH R5, @(0x00, base)` (PC-rel callers `0x10621C30`, `0x10621C68`) |
| `audio_reg_set_02` | `0x10621B8A` | `+0x02` | `STH R5, @(0x02, base)` |
| `audio_reg_set_04` | `0x10621B9E` | `+0x04` | `STH R5, @(0x04, base)` (PC-rel callers `0x10621BBA`, `0x10621BD8`, `0x10621BF8`) |
| `audio_reg_set_20` | `0x10621B6E` | `+0x20` | `STH R5, @(0x20, base)` |
| `audio_reg_set_22` | `0x10621B78` | `+0x22` | `STH R5, @(0x22, base)` |
| `audio_reg_set_28` | `0x10621B94` | `+0x28` | `STH R5, @(0x28, base)` |
| `audio_reg_bit_a` | `0x10621B32` | `+0xC0` | RMW clear `0x1001` (`& 0xFFFFEFFE`) / write `0x1001` |
| `audio_reg_bit_b` | `0x10621B52` | `+0xC8` | RMW clear `0x0001` (`& 0xFFFFFFFE`) / write `0x0001` |

`0x10621B00..0x10622000` contains **12** 16-bit RMW clear masks (`0xFFFFEFFE`, `0xFFFF3FFF`, `0xFFFF7FFF`, `0xFFFF8FFF`, `0xFFFFFBFF`, `0xFFFFFCFF`, `0xFFFFF7FF`, `0xFFFFEFFF`, `0xFFFFBFFF`, etc.) used for gain/routing/enable control bits. The PCM stream is muxed into AVI as `01wb` (`auds`), making `0x5C009000` / DMA descriptor `+0x10` the primary candidate for zero-overhead live VU metering.

## 2. LCD & HDMI Display DMA Map (`0x40040000..0x40040C00`, V5)

Three diagnostic methods expose **127 unique registers** split cleanly between the rear LCD compositor and external Video/HDMI compositor:

| Driver | Function VA | Register Range | Key Finding |
| --- | --- | --- | --- |
| `CLcdDmaDriver::CheckRegister()` | `0x1069C0F4` | `0x40040000..0x400400C8` (32 regs) | 4-layer DMA banks matching `[Y]` (`0x40040010..24`), `[Cb]` (`0x40040040..58`), `[Cr]` (`0x40040080..98`), and **`[Ab]` Alpha/OSD** (`0x400400C0..C8`) |
| `CVideoCoreDriver::CheckRegister()` | `0x1069DF14` | `0x40040000..0x400400FC` & `0x40040800..0x40040B06` (55 regs) | Shared core timing + separate HDMI/AV output control banks |
| `CVideoDmaDriver::CheckRegister()` | `0x1069EDAE` | `0x40040810..0x40040C00` (31 regs) | Independent external video DMA channels (`0x40040810..24`, `0x400408C0..C8`, `0x40040906..3A`, `0x40040A12..AC2`, `0x40040B07..B3A`, latch `0x40040C00`) |

**Clean HDMI Feasibility**: Because the rear LCD compositor (`0x40040010..0x400400FC`) and external Video/HDMI DMA compositor (`0x40040800..0x40040C00`) occupy **separate hardware register banks**, Clean HDMI (suppressing OSD Alpha on the HDMI output while retaining full menus/HUD on the rear LCD) is **architecturally feasible** pending live register dump verification on hardware.

## 3. Video Color Pipeline & Filter Server (V6)

- **`(MovieDigitalFilterParamServer)`** (`0x106BAB54`): allocates a `0x12FC`-byte parameter table (`obj+0x320`) and a `0x430`-byte auxiliary block (`obj+0x324`) via `mem_alloc_named`, feeding movie-mode digital filters alongside the 20+ `(DigitalFilter*)` services (`0x1064A29A..0x106B7E10`).
- **Noise reduction & gain knobs**: `SYSPARAM` `DISABLE_ALL_NR` (`idx 0x10`, `+0x016`, 12 callers), `DIS_ISO_ADJ_GAIN` (`idx 0x52`, `+0x176`, 3 callers), `DIS_RGB_ADJ_GAIN` (`idx 0x53`, `+0x177`, 2 callers), `ISO_NR` (`0x10780B12`), `ISO_ADJ_GAIN` (`0x10780D98`), `[AWB] GainR / GainB` (`0x107844D0`), and `[LogCompY]` (`0x107845F4`).

## 4. FrEmulator Video Assist HUD PoC & Rack Focus Feasibility (V7)

`tools/fremu/ml_video_hud_poc.s` (`596 B` assembled by `tools/fr80_asm.py` into ROM cave `0x107CD400`, strictly in emulator RAM) executes on `fw/fwdc218b_dec.bin` via `tools/fremu/K5VideoHudHarness.java`:

```bash
tools/fremu/build.sh --video-hud --out-dir /tmp/fremu/video_hud
```

Verified output (`1,700,083` FR80 steps):
```text
VideoHUD patch=596B@0x107CD400 steps=1700083 cropPx=2560 zebraRedPx=2864 peakGreenPx=2208 vuGreenPx=3612 textPx=14494
PASS: FR80 Video Assist HUD rendered cropmarks, zebra, peaking, VU bars, and text.
```

Rendered overlays verified visually in PNG:
- **2.35:1 cinema cropmarks** at `y = 104` and `y = 376` (`2,560 px`, amber).
- **Zebra overexposure hatching** (`Y >= 235`) locked accurately onto the clipped highlight patch.
- **Focus peaking** (`|Gx| + |Gy| >= 48`) locked accurately onto every sharp edge of the central focus target.
- **L/R stereo audio VU bars** computed from 64 interleaved big-endian `int16_t` PCM frames (`L` peaks into hot-red `> 192 px`, `R` stays green).
- **Firmware text rendering** via real `sprintf` (`0x106EEA1A`) + `osd_draw_string` (`0x1048354A`): `"REC 1080p25 MJPG 2.35"`, `"ZEB:235 PEAK:48 VU:LR"`, `"AUDIO:L/R  HDMI:DMA"`.

*(Note on FR80 assembly gotcha discovered during V7: `ADDN` / `ADDN2` do **not** update condition codes `Z/N/C/V`; explicit `CMP #0x0, Rx` is required before `BNE`.)*

### Rack Focus (A → B) Feasibility

`(ContrastAfService)` (`0x106389E2..0x10638CA2`), `(ContrastAfDetection)` (`0x1063DBA2`), `(TrackObjectPipeService)` (`0x106378BC`), and `(FaceDetectPipeService)` (`0x106406C6`) already provide Live View contrast-AF metrics and ROI tracking, while lens focus drive commands cross the FR80 → Body-CPU IPC boundary ([lens-and-body-ipc.md](lens-and-body-ipc.md)). Implementing smooth A → B Rack Focus requires further naming of the focus-motor command opcodes inside Body-CPU dispatch table `0x000F5FA4` (64 lens entries at the start of a 342-pointer run).

## 5. Wave 2.5 Update: Wolfson `WM8978` Audio Codec & Active-Low Clean HDMI

- **External Audio Codec IC cracked (`0x106A7E32`, vtable `0x107C4CE0`)**: 58 shadow regs (`0x00..0x39`), 16-bit serial frame `(reg << 9) | (val & 0x1FF)` (`0x106AA9F8`), matching **Wolfson `WM8978`-family** bit-for-bit:
  - **AGC/ALC (`R0x20`)**: `b[8:7]` = `ALCSEL` (`0x038` = **OFF / manual**, `0x138` = L-only, `0x1B8` = L+R).
  - **Manual Mic PGA (`R0x2D`/`R0x2E`)**: `-12..+35.25 dB` (`0.75 dB/LSB`; stock rec `0x198` = `+6 dB`, test `0x1B3` = `+26.25 dB`). **Hardware-verified boost mixer requirement (`R0x2F`/`R0x30`)**: `PGABOOSTL/R` (`0x100`) **must stay enabled** across all manual gain steps (matching stock init `0x106A9CA6`); clearing `R0x2F`/`R0x30` to `0x000` physically disconnects the mic PGA from the ADC Boost Mixer (measured `-91.2..-60.9 dBFS`). With `R0x20 = 0x038` (ALC OFF) + `R0x2F/30 = 0x100` + manual `R0x2D/2E` (`0x190..0x1B8`), live recordings measured clean pump-free 32 kHz PCM at **`-17.99 dBFS RMS` (`-3.11 dBFS` peak)** and **`-28.32 dBFS RMS` (`-51.84 dBFS` floor)** with `0.0 ms` A/V drift.
  - **HPF / Wind-Cut (`R0x0E`)**: stock rec RMW `|= 0x1D0` (`HPFEN=1, HPFAPP=1, HPFCUT=101`).
  - **48 kHz IS supported on the codec IC (`0x106A812A`, jtbl `0x107C4DC0`)**: `idx 0 = 48 kHz (R0x07=0x001)`, `idx 1 = 32 kHz (0x003, stock default)`. Codec runs in slave mode (`R0x06=0x000`), so full 48 kHz movie audio also requires matching SoC I2S MCLK/BCLK (`12.288 MHz`).
- **Clean HDMI Polarity Correction (FrEmulator-verified)**: Both `lcd_dma_enable_osd` (`0x1069CA0E` → `0x400400C0`) and `hdmi_alpha_enable` (`0x1069F1D4` → `0x400408C0`) are **ACTIVE-LOW** (`R5=1` writes **`0x0000` = ON**; `R5=0` writes **`0x8000` = OFF / Clean HDMI**). Four exact callers: `0x104A9620, 0x104ABC72, 0x104AEE12, 0x104AF078`. See `tools/inspect_video_tables.py hdmi-regs` / `wm8978-audio`.

## 6. Wave 3 SoC I2S Clock Tree & Dynamic AVI `auds`/`strf`

- **Zero `0x4000xxxx` audio clock regs**: `AudioMgr`, `AudioService`, and `WM8978` reference only the on-chip peripheral at **`0x5C009000`** (`audio_mgr_ctor @ 0x10621814`, IRQ `0x106833DC`). Candidate clock/format init regs: `0x5C009000 = 0x4600` (`0x106214CE` + `0x106214DE`) and `0x5C009004 = 0x0005` (`0x106214BC → 0x10621BE2`). Exact `8.192 → 12.288 MHz` divider bits (or switching `WM8978` to internal PLL master mode `R0x06/R0x24..27`) require hardware oscilloscope probing.
- **AVI `auds`/`strf` writers are 100% dynamic** (`0x1062874C..D2`, `0x10628D00..DB0`). Hardcoded `32 kHz` (`0x7D00`) / `64 kB/s` (`0xFA00`) / `128 kB/s` (`0x1F400`) sites to bump for `48 kHz` include `0x1063E978`, `0x1063EA04`, and the `AudioService` ring buffer `0x1F400 B` (`0x1063E856`, `0x1063EC34`, `0x1063F516`, `0x1063F534`; `1.0 s @ 32 kHz` → `0.667 s @ 48 kHz`).
