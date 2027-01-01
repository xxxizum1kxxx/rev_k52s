English | [简体中文](filmsim.zh-CN.md)

# Module 2: 12-Slot Virtual Film Magazine (`mods/filmsim` — Optional)

Enable this module on top of the mandatory `bugfix` base by passing `--enable filmsim` to [`mods/build_fw.py`](../../mods/build_fw.py):

```bash
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_bugfix_filmsim.bin
python3 mods/build_fw.py write-sd --enable filmsim --sd-root "/Volumes/K-5 II s"
```

> Reverse-engineering proof of the Custom Image 3-layer Q13 ISP pipeline, MakerNote `0x021A`/`0x021B`, and `PDCU-MOD` 0-LSB equivalence is documented in [../../notes/custom-image-and-filmsim.md](../../notes/custom-image-and-filmsim.md).

Enabling either optional module reserves 512 bytes at the low end of SRAM pool 8 once. Capacity falls from 393 units to 391. A bugfix-only build leaves the pool table unchanged. The new layout passed [allocator stress and boot emulation](../../notes/rtos-scheduling.md). Hardware observations and samples predate this change. The new layout has no camera validation.

## 1. Architecture & Zero Side-Effect Scoping

- **ROM & SRAM Isolation**: Assembles [`mods/filmsim/filmsim.s`](../../mods/filmsim/filmsim.s) into `0x107CD800..0x107CE7FF`, stores 20-language `"Film"`/`"FILM"` strings for `ID=619` (`Muted` carrier rename) in `0x107CE800..0x107CEFFF`, and keeps mutable state at `0x6A017000..0x6A0170FF` (zero overlap with `mods/bugfix` @ `0x107D2000`).
- **Strictly Scoped to Custom Image (`Screen 0x0113`)**:
  - Hooks `Screen 0x0113` primary vtable `onShow` (`0x1070FE6C`) and `onHide` (`0x1070FE74`), the 4 `key_is_*` functions (polling strictly inside UI-thread `key_is_rising` `0x104B744E`), `custom_image_get_ccm_desc` (`0x104F04F8`), the 4-byte `osd_dma_commit` pointer (`0x104AF652`), and the 4-byte `UserSettings::saveToNvram` pointer (`0x1048B4F6` → `filmsim_nvram_save_hook`, temporarily restoring clean `Muted` slot-5 sliders during NOR flash writes to `0x10004000` so powering off in any film `01..11` never pollutes NVRAM).
  - **INFO Home Screen / Playback / LiveView / Menus are 100% untouched**: zero badge pixels outside `Screen 0x0113`, zero screen wipes on exit, `ERASE` deletes photos normally in Playback, and `GREEN` resets sliders normally whenever the FilmSim modal menu is closed.
  - **`MENU + Power-ON` recovery bypass**: Cold-boot lazy sentinels (`FLM1` / `CISC`) and a `MENU` kill-switch ensure holding `MENU` at power-on enters the official firmware updater cleanly.

## 2. Included 12 Slots (3 Pages)

Every simulated profile preserves exact D65 white-point neutrality (`row_sums == (8192, 8192, 8192)` in Q13) and multiplies cleanly with stock Pentax Saturation / Hue / Contrast / Sharpness sliders via `0x104EAE70`. Switching rolls (including returning to `00 NATIVE` / `Muted`) synchronizes slot `5` sliders in both per-client `uset + 0x14` and shared master SDRAM `*(uset + 0x0C)` (so `0x1048D0DC` preserves preset defaults and subsequent manual tweaks across `Screen 0x0113` exit/re-entry, still capture, and previews), updates `ModeParam[5]` default tick markers (`0xC005D464`) & `GREEN` reset targets, and requests real-time OVF last-photo preview re-development (`0x10237818` → `0x01120052` `cmd=0x1C` → `0x10502B84`):

| Page | Slot | Name | Badge | Default Sliders (Con / Shrp / Key / Hi / Sh) | Character |
| --- | --- | --- | --- | --- | --- |
| **1/3 `PENTAX EXT`** | `00` | `NATIVE` (`MUTED`) | *(hidden)* | `-3 / -2 / +4 / 0 / 0` (stock `Muted` defaults) | Unmodified stock Pentax Custom Image matrix |
| **1/3 `PENTAX EXT`** | `01` | `SATOBI` (里び) | `[SATOBI]` | `+2 / 0 / 0 / 0 / 0` | Nostalgic muted earth tones, olive greens & warm cyan-shifted skies |
| **1/3 `PENTAX EXT`** | `02` | `FLAT` | `[FLAT]` | `-4 / 0 / 0 / 0 / 0` | Low-saturation grading baseline preserving skin & shadow detail |
| **1/3 `PENTAX EXT`** | `03` | `GOLD` | `[GOLD]` | `0 / -3 / 0 / 0 / 0` | Warm golden-hour amber/skin response |
| **2/3 `4-SEASONS`** | `04` | `HARUBENI` (春紅) | `[HARUBENI]` | `+2 / -1 / 0 / 0 / -2` (Hi/Sh on) | Pentax Four-Seasons spring cherry-blossom warmth & soft cyan skies |
| **2/3 `4-SEASONS`** | `05` | `KATEN` (夏茜) | `[KATEN]` | `+4 / +1 / 0 / +3 / -3` (Hi/Sh on) | Deep summer crimson/amber sunset separation |
| **2/3 `4-SEASONS`** | `06` | `KYUSHU` (九秋) | `[KYUSHU]` | `+1 / 0 / -1 / 0 / -1` (Hi/Sh on) | Golden autumn foliage & rich cobalt blues (`PDCU-MOD` verified) |
| **2/3 `4-SEASONS`** | `07` | `FUYUNO` (冬野) | `[FUYUNO]` | `+4 / +1 / +3 / -4 / +4` (Hi/Sh on) | Crisp winter air, subdued warm casts & clean shadow separation |
| **3/3 `FILM SIM`** | `08` | `CLASSIC CHROME` | `[C-CHROME]` | `0 / 0 / 0 / 0 / 0` (neutral) | Documentary desaturated reds/yellows with deep teal-cyan skies |
| **3/3 `FILM SIM`** | `09` | `VELVIA 50` | `[VELVIA50]` | `0 / 0 / 0 / 0 / 0` (neutral) | High-chroma slide transparency punch across greens, blues & reds |
| **3/3 `FILM SIM`** | `10` | `KODACHROME 64` | `[KODACH64]` | `0 / 0 / 0 / 0 / 0` (neutral) | Archival Kodachrome warm reds, restrained greens & classic blue |
| **3/3 `FILM SIM`** | `11` | `PORTRA 400` | `[PORTRA]` | `0 / 0 / 0 / 0 / 0` (neutral) | Smooth portrait skin transitions & pastel highlight roll-off |

## 3. On-Camera Controls

1. **Enter Custom Image (`Screen 0x0113`)**: Press right `►` on the 4-way pad (or `INFO` → Custom Image) and select the **`Film` / `FILM`** slot (renamed across 20 UI languages from stock `Muted`).
   - When an active roll (`01..11`) is mounted, its badge (e.g. `[KYUSHU]`) appears centered directly above `Check` (`x_center = live_w/2 + 4`, `y = 352`) across **OVF, LiveView, and Movie (`-MV`)** modes.
2. **Open Virtual Film Magazine**: Single-press **`ERASE` (🗑️)** inside `Screen 0x0113` (a NO-OP key in stock `Screen 0x0113`).
3. **Navigate Inside Modal Menu**:
   - `▲` / `▼` (`4WU` / `4WD`): Select film roll (all 4 key hooks are isolated — underlying screen never scrolls).
   - `◄` / `►` (`4WL` / `4WR`): Switch pages (`1/3 PENTAX EXT`, `2/3 4-SEASONS`, `3/3 FILM SIM`).
   - `INFO`: Toggle carrier mount mode between **`MUTED`** (applies only to the `Film`/Muted slot) and **`GLOBAL`** (overrides all color Custom Image slots while leaving Monochrome untouched).
   - `GREEN`: Instant A/B comparison toggle (`selected roll ↔ NATIVE`).
   - `OK` / `MENU` / `ERASE`: Close modal menu and trigger native `Screen 0x0113` redraw (`widget_invalidate_all`, `ci_update_radar_polygon` `0x1023D4F8`, `ci_request_still_preview` `0x10237818`, and `ui_screen_request_redraw`) so Pentax sliders, the 6-axis color hexagon, and OVF last-photo preview update immediately (two-phase `swallow_grace` blocks same-frame key-release leaks).
   - **Half-press shutter (`SWS`) / `LV` / `DISP` / Optical/Digital Preview (`PRV`)**: Immediately closes the modal menu and forwards the action cleanly without wiping the next screen.
