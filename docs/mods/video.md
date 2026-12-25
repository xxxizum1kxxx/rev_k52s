English | [简体中文](video.zh-CN.md)

# Module 3: Video Enhancement Suite (`mods/video` — Optional)

Enable this module on top of the mandatory `bugfix` base by passing `--enable video` to [`mods/build_fw.py`](../../mods/build_fw.py). It can be combined freely with `filmsim` and `--true-raw`:

```bash
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_bugfix_video.bin
python3 mods/build_fw.py build --enable filmsim --enable video --true-raw --out /tmp/k5iis_all.bin
python3 mods/build_fw.py write-sd --enable video --sd-root "/Volumes/K-5 II s"
```

> Background on the M-JPEG pipeline, bitrate tables, `4:2:2` pools, and `TimingMgr` rows is documented in [../../notes/video-mjpeg-and-limits.md](../../notes/video-mjpeg-and-limits.md) and [../../notes/imx071-sensor-modes.md](../../notes/imx071-sensor-modes.md).

> [!WARNING]
> Every feature below is verified by executing the patched FR80 code in Nikon FrEmulator (`tools/fremu/K5VideoModHarness.java`), but **not yet on real hardware**. The new sensor timing (`TimingMgr` Row 11 `24.0002 fps`, `48.00 fps` routing), sustained SD throughput, and heat behavior must be confirmed on camera. Keep a `stock` rollback image ready (`MENU + Power-ON`).

## 1. Architecture & Isolation

- **ROM & SRAM**: Assembles [`mods/video/video.s`](../../mods/video/video.s) into `0x107CF000..0x107D1FFF`, stores the Flat-Log 4 KiB gamma LUT at `0x107D2800..0x107D37FF`, and keeps runtime state at `0x6A017900..0x6A0179FF`. Zero byte overlap with `bugfix` (`0x107D2000..0x107D27FF`) and `filmsim` (`0x107CD800..0x107CEFFF`, `0x6A017800`).
- **Hooks**: 28 instruction-aligned cave hooks, 18 in-place constant/table patches, and the 2 `Screen 0x0117` (Movie Settings) vtable slots `onShow` / `onHide`. The 4 key hooks sit at the `+0x08` body offsets of `key_is_*`, so they chain cleanly behind `filmsim`'s prologue hooks.
- **Still photography is untouched**: Still LiveView (`R6 = 0`), still resolutions, and the Custom Image `Screen 0x0113` (`CISC` sentinel) are explicitly passed through. Driver-level hooks only read the state block and never initialize it, so a cold boot behaves exactly like stock until you open the Movie menu.
- **Disabled = stock**: When `--enable video` is omitted, the builder enforces 0 byte diffs over every video cave, table, and hook site (`VIDEO_PROTECTED_WHEN_DISABLED`).

## 2. Built-In Upgrades (Always Active With `video`)

| Upgrade | Detail |
| --- | --- |
| `YUV 4:2:2` M-JPEG | Uses the stock pre-allocated `0x3FC000` pools — zero extra RAM |
| `2.0 MiB` SD write staging | 4 immediates `0xDBC00 (879 KiB) -> 0x200000` via `LDI:8 #2; LSL2 #4` |
| 24 h clip timer | 25-minute cap raised to 24 hours (FAT32 4 GiB limit handled by rollover below) |
| Stock `1080p30` unlocked | Movie menu `1080p25` slot replaced by native `TimingMgr` Row 4 `30.00 fps` |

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

- The K-mount aperture is a mechanical stop-down lever: set it before recording; it cannot move silently mid-take.
- `Cinema TAv` Auto-ISO: `gain = AE_gain × AE_exposure / locked_shutter` (clamped `ISO 100..12800`), e.g. AE asking `~1/25 s @ ISO 200` with a locked `1/100 s` yields `~ISO 800`.
- The shutter is clamped to `frame period − 64 µs` so it can never exceed the frame time.

## 5. Movie 2/2 Page (Inside Movie Settings `Screen 0x0117`)

Open the stock Movie settings menu, then press **`ERASE`**, scroll **`▼` past the last row**, or **`▲` above the first row** to flip to `Movie 2/2`:

| Row | Options |
| --- | --- |
| `Mode` | `Stock (422)` / `16:9 24p HQ` / `16:9 48p HQ` / `3x3 Open-Gate` / `2.39:1 Wide` |
| `Exposure` | `Auto (P)` / `Fixed Av` / `Cinema TAv` / `Manual (M)` |
| `Shutter` | `AUTO` / `180°` / `1/24 .. 1/4000` |
| `ISO` | `AUTO` / `100 .. 12800` |
| `Gamma` | `Standard` / `Shadow-Lift` (stock `0x107B4EF2`) / `Flat-Log` (custom `0x107D2800`) |
| `MicGain` | `Auto AGC` / manual `-6 / 0 / +6 / +12 / +20 dB` (WM8978 ALC off) |
| `4GB/HDMI` | 4 GiB auto-continue `ON/OFF` × HDMI `OSD/Clean` |

`▲/▼` select a row, `◀/▶` or either e-dial change the value, `GREEN` resets the row, and `OK` / `MENU` / `ERASE` return to `Movie 1/2`.

## 6. Live `-MV` Shortcuts (Standby & While Recording)

| Button | Action |
| --- | --- |
| `ISO` | Arm ISO tuning; turn either dial to step `AUTO / 100 .. 12800`; `OK` exits |
| `ERASE` | Arm shutter tuning (`AUTO / 180° / 1/24 .. 1/4000`); promotes `P`/`Av` to `Cinema TAv` |
| `AE-L` | Instantly freeze / unfreeze the live shutter + ISO (zero-jump) |
| `GREEN` | Reset the axis being tuned |

A compact one-line badge at the top of the LiveView shows mode, exposure mode, shutter, and ISO (yellow while tuning or locked). In `2.39:1 Wide`, 1-px framing guides are drawn at `y = 106` and `y = 374`.

## 7. Companion Features

- **4 GiB seamless rollover**: near the FAT32 limit (`0xFCE00000`) the clip closes and recording restarts automatically with a one-shot `SWR` pulse (brief gap at the boundary).
- **WM8978 manual mic gain**: ALC is switched off (`R0x20 = 0x038`) and the input PGA is fixed (`0.75 dB/step`, `+20 dB` uses the ADC boost stage).
- **Clean HDMI toggle**: drives only `0x400408C0 = 0x8000` (active-low HDMI OSD alpha); the rear LCD OSD (`0x400400C0`) stays on.

## 8. Verification

Each build with `--enable video` runs [`K5VideoModHarness`](../../tools/fremu/K5VideoModHarness.java) on the exact output image:

- **V0** cold-boot isolation, Still pass-through, coexistence with `filmsim` `Screen 0x0113`.
- **V1** all 4 modes end-to-end: LV slot / CIS routing, output size, resize height, JPEG crop, `4:2:2` plane layout, frame budget, `fps_int`, and real OpenDML AVI headers (Sound ON & OFF); LV `0x10` 16:9 framing alongside `bugfix` `W3B-B1`.
- **V2** `P` / `Av` / `TAv` / `M`, `180°` at 24p and 48p, TAv Auto-ISO compensation, and AE-L freeze.
- **V3** `Movie 1/2 ↔ 2/2` page flip and full-screen render, `-MV` ISO/shutter shortcuts, `2.39:1` guides, gamma LUTs, WM8978 SPI words, Clean HDMI, and the 4 GiB rollover pulse.

Run it standalone with `tools/fremu/build.sh --verify-video <patched_fr80_dec.bin>`.
