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
> Verified in Nikon FrEmulator (`tools/fremu/K5VideoModHarness.java`) and on **real PENTAX K-5 IIs (1.07) hardware** across all 5 modes (`1080p30`, `16:9 24p HQ`, `16:9 48p HQ` with synced audio, `3x3 Open-Gate 1616×1072`, `2.39:1 Wide 2176×912`), `100 %` `YUV 4:2:2`, `0` dropped frames up to `85.9 Mbps` (`10.3 MB/s`), and `Shadow-Lift` / `Flat-Log` grading curves. Always keep a `stock` rollback image ready (`MENU + Power-ON`).

## 1. Architecture & Isolation

- **ROM & SRAM**: Assembles [`mods/video/video.s`](../../mods/video/video.s) into `0x107CF000..0x107D1FFF`, stores the Flat-Log 4 KiB gamma LUT at `0x107D2800..0x107D37FF`, and keeps runtime state at `0x6A017900..0x6A0179FF`. Zero byte overlap with `bugfix` (`0x107D2000..0x107D27FF`) and `filmsim` (`0x107CD800..0x107CEFFF`, `0x6A017800`).
- **Hooks**: 35 instruction-aligned cave hooks, 18 in-place constant/table patches, and the 2 `Screen 0x0117` (Movie Settings, primary vtable `0x10759280`) vtable slots `onShow` (`0x107592F4`) / `onHide` (`0x107592FC`). The 4 `key_is_*` hooks sit at `+0x08` body offsets (chaining cleanly behind `filmsim`), and `key_get_value` (`0x104B74D8`) swallows only Front Dial (`0x2A`) during `-MV` tuning so Rear Dial (`0x2B`) remains dedicated to Aperture.
- **Still photography & Playback are untouched**: Still LiveView (`R6 = 0`), still resolutions, the Custom Image `Screen 0x0113` (`CISC` sentinel), Playback (`DISP`), and `MENU`/`INFO` overlays are strictly isolated via `cam_mode_get` (`0x104F5C2C == 0x1E`) and `UiController` (`0xC006A8E0`, active LV + viewfinder screen `0x1D`). Driver-level hooks only read the state block and never initialize it.
- **Disabled = stock**: When `--enable video` is omitted, the builder enforces 0 byte diffs over every video cave, table, and hook site (`VIDEO_PROTECTED_WHEN_DISABLED`).

## 2. Built-In Upgrades (Always Active With `video`)

| Upgrade | Detail |
| --- | --- |
| `YUV 4:2:2` M-JPEG | Uses the stock pre-allocated `0x3FC000` pools — zero extra RAM |
| `2.0 MiB` SD write staging | 4 immediates `0xDBC00 (879 KiB) -> 0x200000` via `LDI:8 #2; LSL2 #4` |
| 24 h clip timer | 25-minute cap raised to 24 hours (FAT32 4 GiB limit handled by rollover below) |
| Stock `1080p30` unlocked | Movie menu `1080p25` slot replaced by native `TimingMgr` Row 4 `30.00 fps` (and stale NVRAM `1080p25` auto-upgrades to `30.00 fps` in `Mode 0`) |

The CLI tweaks `--clean-hdmi`, `--no-25min`, `--unlock-1080p30`, and `--enable-422` are automatically deduplicated when `--enable video` is active (the build log notes this); `--true-raw` stays independent.

## 3. Four New Video Modes

| # | Name | Sensor Readout | Output | Target (★★★) |
| --- | --- | --- | --- | --- |
| 0 | Stock Menu | Stock selection | `1080p24/25/30`, `720p`, `VGA` (now 4:2:2) | stock |
| 1 | `16:9 24p HQ` | Slot 6 `2432×912` (full 4928 width, 2:1 analog binning) @ Row 11 `24.0002 fps` | `1920×1080 @ 24.00 fps` | `415,744 B/f` ≈ `80.9 Mbps` |
| 2 | `16:9 48p HQ` | Slot 1 `1620×912` @ `CIS 0x10` Row 3 `48.00 fps` | `1280×720 @ 48.00 fps`, synced PCM audio | `245,760 B/f` ≈ `95.4 Mbps` |
| 3 | `3x3 Open-Gate` | Slot 0 `1620×1072` full 3:2 APS-C 3×3 | `1616×1072 @ 24.00 fps` | `421,888 B/f` ≈ `82.1 Mbps` |
| 4 | `2.39:1 Widescreen` | Slot 6 `2432×912` (1:1 vertical) | `2176×912 @ 24.00 fps` (2.2K CinemaScope) | `430,080 B/f` ≈ `83.6 Mbps` |

- Bitrates include ~1 Mbps PCM audio. `★★` uses 75 % and `★` uses 53 % of the target.
- All buffers fit the stock `0x3FC000` pool (largest: `2176×912×2 = 3,969,024 B`). The redundant `res_idx == 1 -> 1088` clamp in `movie_setup_enc_planes` is removed so custom heights are honored.
- OpenDML AVI headers (`avih`, `strh`, `strf`) carry the exact width/height and `dwMicroSecPerFrame` (`41666` for 24p, `20833` for 48p — the unused 60p slot is repurposed) for both Sound ON and OFF.
- **SD card**: mode 2 at `★★★` needs ~`11.9 MB/s` sustained; use a fast UHS-I card and fall back to `★★` if frames drop. Modes 1/3/4 need ~`10.1–10.5 MB/s`.

## 4. 3-Axis Exposure Lock

| Exposure Mode | Aperture | Shutter | ISO |
| --- | --- | --- | --- |
| `Auto (P)` | stock | auto | auto |
| `Fixed Av` | locked (`cam_param 0x010F = Fixed`) | auto | auto |
| `Cinema TAv` | locked | `180°` (= frame period / 2: `1/48` @ 24p, `1/96` @ 48p) or manual | auto, compensated for the locked shutter |
| `Manual (M)` | locked | manual `1/24 .. 1/4000 s` | manual `ISO 100 .. 12800` |

- The K-mount aperture is a mechanical stop-down lever: set it before recording via Rear Dial; it cannot move silently mid-take.
- **True WYSIWYG LiveView & Histogram**: Both Standby `-MV` LiveView (`0x10551A62`, unity `0x0400` display scale) and the per-VSYNC hardware gain loop (`0x1054755E`) lock sensor 4-channel PGA + ISP digital gain on every frame, so rear LCD brightness, LiveView Histogram, and recorded `.AVI` frames all reflect actual manual exposure (immune to auto-metering and `±EV`).
- `Cinema TAv` Auto-ISO: `gain = AE_gain × AE_exposure / locked_shutter` (clamped `ISO 100..12800`), e.g. AE asking `~1/25 s @ ISO 200` with a locked `1/100 s` yields `~ISO 800`.
- The shutter is clamped to `frame period − 64 µs` so it can never exceed the frame time.

## 5. Movie 2/2 Page (Inside Movie Settings `Screen 0x0117`)

Open the stock Movie settings sub-screen (`Screen 0x0117` — shows `[ERS:30p422]` at top-right) and press **`ERASE`** (when no stock sub-dropdown is open) to summon the full-screen `Movie 2/2` modal (same single-button UX as `filmsim`):

| Row | Options |
| --- | --- |
| `Mode` | `Stock 30p/422` / `16:9 24p HQ` / `16:9 48p HQ` / `3x3 Open-Gate` / `2.39:1 Wide` |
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

- **Framing & LiveView aspect**: `3x3 Open-Gate` (`Mode 3`) switches `lv_get_disp_height` (`0x105524A2`) to Still 3:2 height (`424 px` on the `640×480` rear LCD), removes the 64-row 16:9 YUV DMA top shift (`0x1054DC80`), and updates Screen `0x1D` framing & 3:2 grid (`0x104FAC3E -> 0x01`, `0x1040EF9E`) so LiveView fills the full 3:2 frame without pillarbox or 16:9 crop. `2.39:1 Wide` (`Mode 4`) replaces transparent `0x7F` and semi-transparent composition-grid `0x10` OSD pixels in `y = 0..105` and `y = 375..479` with steady non-blinking 100% opaque pure black (`CLUT 0xC1` @ `0x107C0E62`, `b3=0, b4=0`) while preserving native opaque OSD icons, histogram curve, and level gauge, framed by 1-px yellow borders at `y = 106` and `y = 374`.
- **Log / Lift color protection**: In PRIME II hardware ISP, `Custom Image` / `FilmSim` and `Movie Digital Filter` (`param 0x0113`) affect both LiveView and M-JPEG `.AVI` output. Whenever `Shadow-Lift` or `Flat-Log` is selected in `-MV`, `Movie Digital Filter` is forced `OFF`, per-frame `Custom Image` sliders/S-curves/Key shifts are neutralized (`0x104EE238`), and `FilmSim` CCM is bypassed to `Natural` (`0x104F0402 -> 0xC006CAF8`) without altering Still photography settings.

## 7. Companion Features

- **4 GiB seamless rollover**: near the FAT32 limit (`0xFCE00000`) the clip closes and recording restarts automatically with a one-shot `SWR` pulse (brief gap at the boundary).
- **WM8978 manual mic gain**: ALC is switched off (`R0x20 = 0x038`), `PGABOOSTL/R` (`R0x2F/R0x30 = 0x100`, +20 dB boost mixer path) stays connected as in stock init, and the input PGA (`R0x2D/R0x2E`) steps `0 / +6 / +12 / +20 / +30 dB` (`0x190..0x1B8`).
- **Clean HDMI toggle**: drives only `0x400408C0 = 0x8000` (active-low HDMI OSD alpha); the rear LCD OSD (`0x400400C0`) stays on.

## 8. Verification

Each build with `--enable video` runs [`K5VideoModHarness`](../../tools/fremu/K5VideoModHarness.java) on the exact output image:

- **V0** cold-boot isolation, Still pass-through, coexistence with `filmsim` `Screen 0x0113`.
- **V1** all 4 modes end-to-end: LV slot / CIS routing, output size, resize height, JPEG crop, `4:2:2` plane layout, frame budget, `fps_int`, and real OpenDML AVI headers (Sound ON & OFF); LV `0x10` 16:9 framing alongside `bugfix` `W3B-B1`.
- **V2** `P` / `Av` / `TAv` / `M`, `180°` at 24p and 48p, TAv Auto-ISO compensation, and AE-L freeze.
- **V3** `Movie 1/2 ↔ 2/2` page flip and full-screen render, `-MV` ISO/shutter shortcuts, `2.39:1` guides, gamma LUTs, WM8978 SPI words, Clean HDMI, and the 4 GiB rollover pulse.

Run it standalone with `tools/fremu/build.sh --verify-video <patched_fr80_dec.bin>`.
