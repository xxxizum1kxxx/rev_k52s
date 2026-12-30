English | [简体中文](video.zh-CN.md)

# Module 3: Video Enhancement Suite (`mods/video` — Optional)

Enable this module on top of the mandatory `bugfix` base by passing `--enable video` to [`mods/build_fw.py`](../../mods/build_fw.py). It can be combined freely with `filmsim` and `--true-raw`:

```bash
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_bugfix_video.bin
python3 mods/build_fw.py build --enable filmsim --enable video --true-raw --out /tmp/k5iis_all.bin
python3 mods/build_fw.py write-sd --enable video --sd-root "/Volumes/K-5 II s"
```

> Background on the M-JPEG pipeline, bitrate tables, `4:2:2` pools, and `TimingMgr` rows is documented in [../../notes/video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md) and [../../notes/imx071-sensor-modes.md](../../notes/imx071-sensor-modes.md).

> [!NOTE]
> The frame-rate measurements below come from clips recorded on a **PENTAX K-5 IIs (1.07)** with an earlier version of the module. The duplicate-frame check uses sampled pixel comparisons (`tools/verify_video_clips.py`). `Mode 0 1080p25` (`0.0%` dup), `Mode 0 720p30` (`0.3%` dup), `Mode 2 3x3 Open-Gate 1616×1072` (`0.0%` dup, 408/408), and `Mode 3 2.39:1 Wide 2176×912` (`0.7%` real dup, `CLEAN`) pass cleanly with `PAR ≈ 1.00`. See **Section 8** below for exact measured limits (`YUV 4:2:0` default, `1080p30` and `48p` hardware walls). Always keep a `stock` rollback image ready (`MENU + Power-ON`).

Enabling either optional module reserves 512 bytes at the low end of SRAM pool 8 once. Capacity falls from 393 units to 391. A bugfix-only build leaves the pool table unchanged. The new layout passed [allocator stress and boot emulation](../../notes/rtos-scheduling.md). The new layout and both exposure corrections below have only been tested in emulation.

## 1. Architecture & Isolation

- **ROM & SRAM**: Assembles [`mods/video/video.s`](../../mods/video/video.s) into `0x107CF000..0x107D1FFF`, stores the Flat-Log 4 KiB gamma LUT at `0x107D2800..0x107D37FF`, and keeps runtime state at `0x6A017100..0x6A0171FF`. Zero byte overlap with `bugfix` (`0x107D2000..0x107D27FF`) and `filmsim` (`0x107CD800..0x107CEFFF`, `0x6A017000`).
- **Hooks**: 38 instruction-aligned cave hooks, 10 in-place constant/table patches, and the 2 `Screen 0x0117` (Movie Settings, primary vtable `0x10759280`) vtable slots `onShow` (`0x107592F4`) / `onHide` (`0x107592FC`). The 4 `key_is_*` hooks sit at `+0x08` body offsets (chaining cleanly behind `filmsim`), and `key_get_value` (`0x104B74D8`) swallows only Front Dial (`0x2A`) during `-MV` tuning so Rear Dial (`0x2B`) remains dedicated to Aperture.
- **Still photography & Playback are untouched**: Still LiveView (`R6 = 0`), still resolutions, the Custom Image `Screen 0x0113` (`CISC` sentinel), Playback (`DISP`), and `MENU`/`INFO` overlays are strictly isolated via `cam_mode_get` (`0x104F5C2C == 0x1E`) and `UiController` (`0xC006A8E0`, active LV + viewfinder screen `0x1D`). Driver-level hooks only read the state block and never initialize it.
- **Disabled = stock**: When `--enable video` is omitted, the builder enforces 0 byte diffs over every video cave, table, and hook site (`VIDEO_PROTECTED_WHEN_DISABLED`).

## 2. Built-In Upgrades (Always Active With `video`)

| Upgrade | Detail |
| --- | --- |
| Default `YUV 4:2:0` | Keeps stock `4:2:0` chroma subsampling to stay under the PRIME II `~1.22–1.25 Mblk/s` real-time ceiling (avoiding 20–50% duplicate frames) |
| `2.0 MiB` SD write staging | 4 immediates `0xDBC00 (879 KiB) -> 0x200000` via `LDI:8 #2; LSL2 #4` (proven to reduce 1 Hz flush stalls vs `879 KiB`) |
| 24 h clip timer | 25-minute cap raised to 24 hours (FAT32 4 GiB limit handled by rollover below) |
| Slot 6 `3:2` PAR fix | Hook @ `0x1054DF3C` sets `*(lv_obj + 0x178) = 0x0180` (`3/2`) for `LV 0x10` (`2432×912`), curing the `1.489×` horizontal stretch in `24p HQ` and `2.39:1 Wide` |
| Mode 0 stale `1080p30` self-heal | Automatically maps stale NVRAM FullHD `30p` back to stable `1080p25` when `--unlock-1080p30` is not enabled |

The CLI tweaks `--clean-hdmi` and `--no-25min` are automatically deduplicated when `--enable video` is active (the build log notes this); `--true-raw`, `--enable-422`, and `--unlock-1080p30` remain independent opt-in experimental tweaks.

## 3. Three Custom Video Modes (+ Stock Menu)

| # | Name | Sensor Readout | Output | Target (★★★) |
| --- | --- | --- | --- | --- |
| 0 | Stock Menu | Stock selection | `1080p24/25`, `720p24/25/30`, `VGA` (`YUV 4:2:0`, stale `1080p30→25p` self-heal) | stock |
| 1 | `16:9 24p HQ` | Slot 6 `2432×912` (full 4928 width, 2:1 analog binning, `3:2` PAR fix) @ Row 11 `24.0002 fps` | `1920×1080 @ 24.00 fps` | `262,144 B/f` ≈ `51.3 Mbps` |
| 2 | `3x3 Open-Gate` | Slot 0 `1620×1072` full 3:2 APS-C 3×3 | `1616×1072 @ 24.00 fps` | `421,888 B/f` ≈ `82.1 Mbps` |
| 3 | `2.39:1 Widescreen` | Slot 6 `2432×912` (`3:2` PAR fix, 1:1 vertical) | `2176×912 @ 24.00 fps` (2.2K CinemaScope) | `430,080 B/f` ≈ `83.6 Mbps` |

- Bitrates include ~1 Mbps PCM audio. `★★` uses 75 % and `★` uses 53 % of the target.
- All buffers fit the stock `0x3FC000` pool (largest: `2176×912×2 = 3,969,024 B`). The redundant `res_idx == 1 -> 1088` clamp in `movie_setup_enc_planes` is removed so custom heights are honored.
- OpenDML AVI headers (`avih`, `strh`, `strf`) carry the exact width/height and `dwMicroSecPerFrame` (`41666` for 24p) for both Sound ON and OFF.
- **SD card**: Modes 2/3 at `★★★` need ~`10.1–10.5 MB/s` sustained; use a fast UHS-I card. Mode 1 (`24p HQ`) is tuned to `256 KiB/f` (`~51.3 Mbps`) to minimize 1 Hz SD-flush contention on Slot 6; use `Mode 0 1080p24`/`1080p25` when strict `0.0%` duplicate frames are required.
- **`48p` removed**: `16:9 48p HQ` was dropped after real-camera testing confirmed it cannot sustain stutter-free `48.00 fps` on K-5 IIs hardware (see Section 8).

## 4. 3-Axis Exposure Lock

| Exposure Mode | Aperture | Shutter | ISO |
| --- | --- | --- | --- |
| `Auto (P)` | stock | auto | auto or manual |
| `Fixed Av` | locked (`cam_param 0x010F = Fixed`) | auto | auto or manual |
| `Cinema TAv` | locked | starts at `180°`, adjustable to auto or manual | starts at auto, allows manual selection |
| `Manual (M)` | locked | auto, `180°` or manual | starts at ISO 200 if previously auto, adjustable |

- `180°` uses half the frame period, about `1/48`, `1/50` and `1/60 s` at 24p, 25p and 30p respectively. Manual shutter selections span `1/24 .. 1/4000 s`. A locked exposure leaves at least 64 µs within the frame.
- `AE-L` takes priority over manual ISO, which takes priority over compensation. With Auto ISO and a locked shutter in TAv or M, the module uses the full product in `metered gain × metered time / applied shutter time`. A scene metered at `1/25 s, ISO 200` calls for about ISO 800 at `1/100 s`. Automatic shutter timing skips compensation.
- **The maximum output depends on mode and calibration.** The menu retains `ISO 100 .. 12800`. When a request exceeds the combined range of the stock analog stage and the 11-bit digital gain, output saturates. Several high selections can produce the same level. See section 3 of the [emulated gain trace](../../notes/imx071-sensor-modes.md).
- Use the rear dial to set the mechanical K-mount aperture before recording. It cannot move silently during a take.
- Standby LiveView and per-frame processing share the gain calculation. Emulation checks sensor commands and ISP registers. Comparing the revised LCD preview, histogram and recorded AVI still requires camera footage.

## 5. Movie 2/2 Page (Inside Movie Settings `Screen 0x0117`)

Open the stock Movie settings sub-screen (`Screen 0x0117` — shows `[ERS:STOCK]` at top-right) and press **`ERASE`** (when no stock sub-dropdown is open) to summon the full-screen `Movie 2/2` modal (same single-button UX as `filmsim`):

| Row | Options |
| --- | --- |
| `Mode` | `Stock Menu` / `16:9 24p HQ` / `3x3 Open-Gate` / `2.39:1 Wide` |
| `Exposure` | `Auto (P)` / `Fixed Av` / `Cinema TAv` / `Manual (M)` |
| `Shutter` | `AUTO` / `180°` / `1/24 .. 1/4000` |
| `ISO` | `AUTO` / `100 .. 12800` |
| `Gamma` | `Standard` / `Shadow-Lift` (stock `0x107B4EF2`) / `Flat-Log` (custom `0x107D2800`) |
| `MicGain` | `Auto AGC` / manual `0 / +6 / +12 / +20 / +30 dB` (WM8978 ALC off, +20 dB boost on) |
| `4GB/HDMI` | 4 GiB auto-continue `ON/OFF` × HDMI `OSD/Clean` |

`▲/▼` cycle rows `0..6`, `◀/▶` or either e-dial (signed clockwise `+1` / counter-clockwise `−1`) change the value, `GREEN` resets the row, and `OK` / `MENU` / `ERASE` close `Movie 2/2` and redraw `Movie 1/2`.

## 6. Live `-MV` Shortcuts & Framing (Standby & While Recording)

| Button | Action |
| --- | --- |
| `ISO` | Arm ISO tuning; turn **Front Dial** (`▶` clockwise = higher, `◀` counter-clockwise = lower) across `AUTO / 100 .. 12800`; Rear Dial stays dedicated to Aperture; `OK` exits |
| `ERASE` | Arm shutter tuning via **Front Dial** (`AUTO / 180° / 1/24 .. 1/4000`); promotes `P`/`Av` to `Cinema TAv` |
| `AE-L` | Instantly freeze / unfreeze the live shutter + ISO (zero-jump) |
| `GREEN` | Reset the axis being tuned |

- **Framing & LiveView aspect**: `3x3 Open-Gate` (`Mode 2`) switches `lv_get_disp_height` (`0x105524A2`) to Still 3:2 height (`424 px` on the `640×480` rear LCD), removes the 64-row 16:9 YUV DMA top shift (`0x1054DC80`), and updates Screen `0x1D` framing & 3:2 grid (`0x104FAC3E -> 0x01`, `0x1040EF9E`) so LiveView fills the full 3:2 frame without pillarbox or 16:9 crop. `2.39:1 Wide` (`Mode 3`) replaces transparent `0x7F` and semi-transparent composition-grid `0x10` OSD pixels in `y = 0..105` and `y = 375..479` with steady non-blinking 100% opaque pure black (`CLUT 0xC1` @ `0x107C0E62`, `b3=0, b4=0`) while preserving native opaque OSD icons, histogram curve, and level gauge, framed by 1-px yellow borders at `y = 106` and `y = 374`.
- **Log / Lift color protection**: In PRIME II hardware ISP, `Custom Image` / `FilmSim` and `Movie Digital Filter` (`param 0x0113`) affect both LiveView and M-JPEG `.AVI` output. Whenever `Shadow-Lift` or `Flat-Log` is selected in `-MV`, `Movie Digital Filter` is forced `OFF`, per-frame `Custom Image` sliders/S-curves/Key shifts are neutralized (`0x104EE238`), and `FilmSim` CCM is bypassed to `Natural` (`0x104F0402 -> 0xC006CAF8`) without altering Still photography settings.

## 7. Companion Features

- **4 GiB seamless rollover**: near the FAT32 limit (`0xFCE00000`) the clip closes and recording restarts automatically with a one-shot `SWR` pulse (brief gap at the boundary).
- **WM8978 manual mic gain**: ALC is switched off (`R0x20 = 0x038`), `PGABOOSTL/R` (`R0x2F/R0x30 = 0x100`, +20 dB boost mixer path) stays connected as in stock init, and the input PGA (`R0x2D/R0x2E`) steps `0 / +6 / +12 / +20 / +30 dB` (`0x190..0x1B8`).
- **Clean HDMI toggle**: drives only `0x400408C0 = 0x8000` (active-low HDMI OSD alpha); the rear LCD OSD (`0x400400C0`) stays on.

## 8. Real-Hardware Verification & K-5 IIs Body Limitations

The table records measurements from K-5 IIs (1.07) clips. The [clip verifier](../../tools/verify_video_clips.py) counts adjacent video packets of equal size as suspected duplicates and divides by the number of adjacent frame pairs. `--strict` returns 1 when the unrounded rate reaches 1%. By default the tool samples up to three pairs. A zero MAD means their downscaled grayscale images match. Full-resolution color differences and unsampled pairs remain unchecked.

### Verified Mode Results (`YUV 4:2:0`, `2.0 MiB` staging)

| Mode | Resolution / FPS | Real Dup% | Geometry / Sync | Status |
| --- | --- | ---: | --- | --- |
| `Mode 0 Stock 1080p25` | `1920×1080 @ 25.00` | **`0.0%`** (350 f) | `1:1`, `Δt = 0.0 ms` | **PASS** |
| `Mode 0 Stock 720p30` | `1280×720 @ 30.00` | **`0.3%`** (330 f) | `1:1`, `Δt = -0.1 ms` | **PASS** |
| `Mode 1 16:9 24p HQ` | `1920×1080 @ 24.00` | `2.4–3.2%` rare 1 Hz dup* | Full width, `PAR ≈ 0.994×` | **PASS** (1.5× H-bin detail) |
| `Mode 2 3x3 Open-Gate` | `1616×1072 @ 24.00` | **`0.0%`** (408/408) | Full 3:2, `PAR ≈ 0.994×` | **PASS** |
| `Mode 3 2.39:1 Wide` | `2176×912 @ 24.00` | **`0.7%`** (408 f, `CLEAN`) | Full width, `PAR ≈ 0.973×` | **PASS** |

*\*Slot 6 (`2432×912`) reads 50% more pixels than Slot 1 and upscales vertically to `1080`, so rare 1 Hz SD-flush duplicates remain: `3.2%` (10/312, slots `1..10`, `23.23 fps` effective) on the final release at `★★★` (`262 KB/f`, `2.0 MiB` staging) and `2.4%` at `★` (`186 KB/f`). Use `Mode 0 1080p24`/`1080p25` if strict `0.0%` duplicate frames are required.*

### Confirmed K-5 IIs Hardware Limitations

1. **PRIME II M-JPEG throughput ceiling (`~1.22–1.25 Mblk/s`)**: Enabling `YUV 4:2:2` adds `+33.3%` 8×8 DCT/Huffman blocks and DRAM traffic, pushing every high-resolution mode over the hardware wall (`20–50%` pixel-identical duplicate frames: `3x3OG` `20–36%` 1 Hz bursts, `24p HQ`/`2.39W`/`1080p25` strictly `50%` `.D.D.D`). Even in `YUV 4:2:0`, `1080p30` (`1.47 Mblk/s`) drops `24.5–26.5%` (`22.1–22.7 fps` effective) — which is why Pentax gated `1080p30` in stock firmware. Both `--enable-422` and `--unlock-1080p30` therefore remain opt-in experimental CLI tweaks only.
2. **No `48p` / `> 30 fps` mode**:
   - `Slot 1` (`1620×912`, 932 raw rows, `drive_mode=2`) produces black LiveView if `HD` is shortened to `400 clks` and slips to `24.00 Hz` at stock `HD=517`.
   - `Slot 4` (`1560×624`, 644 raw rows, `drive_mode=3`) outputs true `48.00 Hz` on stock `Row 3`, but PRIME II has an empirical per-frame encode floor of `~12.8 ms + 0.40 µs/block`: `1280×720 @ 48p` (`~21.4 ms > 20.83 ms`) drops `47.5–49.2%` (`~24.4–25.2 fps` effective regardless of bitrate/star quality).
   - Lowering `48p` to `1024×576` clears the encode floor (clean `48.00 fps` during non-flush slots `29..47`), **but** the K-5 IIs 1 Hz SDHC write flush (`~10–11 MB/s`) stalls the `20.83 ms` frame budget for `0.44–0.54 s/s`, causing `23.5–29.9%` 1 Hz burst drops (`33.7–36.7 fps` effective) even at `4.2 MB/s` (`87.6 KB/f`). Consequently, `48p` was removed.
3. **2.0 MiB vs 879 KiB SD write staging**: Direct A/B hardware tests on `24p HQ` (`~345 KB/f`) confirmed `2.0 MiB` staging (`5.4%` dup, slots `0..14`) strictly outperforms stock `879 KiB` (`8.9%` dup, slots `1..17`) by halving flush frequency and shortening the DRAM contention window.

## 9. Emulator Verification

Each build with `--enable video` runs [`K5VideoModHarness`](../../tools/fremu/K5VideoModHarness.java) on the exact output image:

- **V0** cold-boot isolation, Still pass-through, coexistence with `filmsim` `Screen 0x0113`, and Mode 0 stale `1080p30→25p` self-heal.
- **V1** all 3 custom modes end-to-end: LV slot / CIS routing, `3:2` PAR fix (`0x1054DF3C`), output size, resize height, JPEG crop, `4:2:0` plane layout, frame budget, `fps_int`, and real OpenDML AVI headers (Sound ON & OFF); LV `0x10` 16:9 framing alongside `bugfix` `W3B-B1`; dropped `48p` sites untouched.
- **V2** covers 480 shutter cases across 24p, 25p and 30p, 270 Auto ISO inputs, 60 manual ISO settings and saturation boundaries. The [driver check](../../tools/fremu/K5MovieGainChecks.java) also checks 864 simulated SPI bursts and ISP updates.
- **V3** `Movie 1/2 ↔ 2/2` page flip and full-screen render, `-MV` ISO/shutter shortcuts, `2.39:1` guides, gamma LUTs, WM8978 SPI words, Clean HDMI, and the 4 GiB rollover pulse.

Run it standalone with `tools/fremu/build.sh --verify-video <patched_fr80_dec.bin>`.
