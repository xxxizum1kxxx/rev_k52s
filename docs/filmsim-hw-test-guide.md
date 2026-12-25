# K-5 IIs (1.07) FilmSim Real-Hardware SD Card Test Guide

[简体中文](filmsim-hw-test-guide.zh-CN.md)

This guide covers the safe, staged flashing and testing workflow for the K-5 IIs (1.07) Virtual Film Magazine built by `tools/build_filmsim_fw.py`. Stock firmware files under `fw/` are never modified.

## Safety Rules

1. **Full battery required** — charge to 100% before every flash. Never power off or eject the SD card while the progress bar is visible.
2. **Keep Stage S0 backups safe** — ensure `KB541CPU.BIN`, `KB541DSP.BIN`, `KB541.ADJ`, `KB541CPU.ADJ`, and `KB541CAM.LOG` are archived in your local `backups/` directory (git-ignored).
3. **Never touch BootROM, Body-CPU, or FM3 self-flasher** — `s0-stock..s3-filmsim-bugfix` enforce 0 byte diffs in `0x000000..0x0FFFFF` and `0xA00000..0xAC0000`; `s4-filmsim-astro` strictly locks FR80 BootROM (`0x000000..0x0FFFFF`), Body-CPU Section C (`0xA00000..0xA7FFFF`, preserving `KB541CPU.ADJ`), FM3 vector table (`0xA80000..0xA801FF`), and FM3 `0x30000` self-programming stub (`0xAB0000..0xAB050B`) at **0 byte diffs**, verifying both `main` and `sub` zero word-sums.
4. **Always clean `FWDC218B.BIN`** from the SD card after flashing completes.
5. **Instant recovery escape** — if anything behaves unexpectedly in Stage S2, power off, hold **`MENU`**, and power on to enter the official updater and re-flash stock 1.07 (`s0-stock`). Because Stage S2 uses lazy cold-boot activation and a `MENU + Power-ON` kill-switch, hooks stay completely bypassed.

## Three-Stage Workflow

### Stage S0 — Zero-Flash Pre-Check & Stock 1.07 Rollback

1. Archive your camera's ROM/ADJ/LOG backups via `tools/hw_test.py` (`6a..6d`).
2. (Recommended once) Stage unmodified stock 1.07 to confirm `MENU + Power-ON` shows `Ver:1.07 -> Ver:1.07`:
   ```bash
   python3 tools/build_filmsim_fw.py write-sd --stage s0-stock --sd-root "/Volumes/K-5 II s"
   ```

### Stage S1 — Zero-Code 18-Byte Data-Only Test (Lowest Flash Risk)

Replaces **only** the 18-byte `Muted` Q13 style matrix at `0x107AE932` (plus the 4-byte zero word-sum compensation word at `0x9FFFEC`) — **zero executable instructions modified**.

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s1-data-only --preset KYUSHU --sd-root "/Volumes/K-5 II s"
```

Available `--preset` names (`python3 tools/build_filmsim_fw.py presets`): `HARUBENI`, `KATEN`, `KYUSHU`, `FUYUNO`, `SATOBI`, `FLAT`, `GOLD`, `CLASSIC CHROME`, `VELVIA 50`, `KODACHROME 64`, `PORTRA 400`.

Test on camera:
1. Hold **`MENU`** and power on, confirm `COMPLETE`, power off, remove `FWDC218B.BIN`.
2. Power on normally, select Custom Image → **Muted**, and shoot JPEG / DNG or inspect Live View against Natural/Bright.

### Stage S2 — Full 12-Slot Interactive Virtual Film Magazine

After Stage S1 succeeds, stage the full hardened build (runs FrEmulator native call-chain gate + whitelist diff + checksum + SD read-back automatically):

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s2-full --sd-root "/Volumes/K-5 II s"
```

Controls on camera (8-hook build, strictly scoped to the Custom Image screen `Screen 0x0113`):
- **INFO Home Screen / Playback / LiveView / Menus**: **100% untouched** — zero badge pixels drawn, zero screen wipes on exit, `ERASE` deletes photos in Playback normally, and `GREEN` works normally everywhere.
- **Enter Custom Image (`FILM` / Muted slot, `Screen 0x0113`)**: press `►` or INFO → Custom Image.
  - Standby badge (e.g. `[HARUBENI]`, `[KATEN]`, `[C-CHROME]`, `[VELVIA50]`, `[KODACH64]`, `[PORTRA]`) is dynamically pixel-centered in the empty space directly above `Check` (`x_center = live_w/2 + 4`, `y = 352` — `x = 204..444, y = 352..399` for 10-char badges on the real `640×480` LCD), **only** when a simulated roll (`active_id != 0`) is selected on the `FILM` slot (`MUTED` mode) or any non-Monochrome slot (`GLOBAL` mode), works identically across repeated entries/exits in **OVF, LiveView, and Movie (`-MV`)** modes, and exits cleanly during OVF Digital Preview (`Check` triggers `onHide` `0x1070FE74`).
  - **`GREEN`**: remains stock Pentax slider reset when the FilmSim menu is closed.
  - **Single-press `ERASE` (🗑️)**: opens/closes the full-screen `720×480` Virtual Film Magazine menu (NO-OP in stock `Screen 0x0113`).
- **Navigate inside menu**:
  - `▲` / `▼` (`4WU` / `4WD`): select film roll (all 4 key hooks isolated — underlying screen never moves).
  - `◄` / `►` (`4WL` / `4WR`): switch pages (`1/3 4-SEASONS`, `2/3 PENTAX EXT`, `3/3 FILM SIM`).
  - `INFO`: toggle mount mode (`MUTED` carrier slot vs `GLOBAL` override).
  - `GREEN`: instant A/B compare toggle (`active roll ↔ NATIVE`).
  - `OK` / `MENU` / `ERASE`: close menu and trigger native `Screen 0x0113` full-screen redraw (`widget_invalidate_all` + `ui_screen_request_redraw`) so sliders & hexagon return immediately (2-phase `swallow_grace` blocks same-tick falling-edge leaks).
  - **Half-press shutter (`SWS`) / `LV` / `DISP` / `PRV`**: immediately closes menu and exits cleanly without wiping the next screen.
- **Emergency rollback**: power off → hold **`MENU`** + power on with stock `FWDC218B.BIN` (`s0-stock`).

### Stage S3 — Unified 12-Slot FilmSim + 10 FR80 Stock Bug Fixes (`s3-filmsim-bugfix`)

Combines Stage `s2-full` with **10 instruction-verified, in-place FR80 stock bug fixes** (18 changed bytes total: `S1-B1/B2/B3/B4/B5/B7`, `S2-B3`, `S3-B1`, `Row3-V`, `W3A-B1`; see [../notes/firmware-bugs-and-audit.md](../notes/firmware-bugs-and-audit.md)), keeping `0x000000..0x0FFFFF` and `0xA00000..0xAC0000` (Body-CPU & FM3 Sub-CPU) at **0 bytes modified**. Before writing `FWDC218B.BIN`, `write-sd` automatically executes **both** all 10 live bugfix tests (`K5Imx071Harness --verify-patched`) **and** the full `T0–T6` FilmSim call chain (`K5FilmSimHarness --prepatched`) directly on the pre-patched binary in FrEmulator:

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s3-filmsim-bugfix --sd-root "/Volumes/K-5 II s"
```

### Stage S4 — Unified FilmSim + 10 FR80 Fixes + 5 FM3 AstroTracer Fixes + True-RAW (`s4-filmsim-astro`)

Extends `s3-filmsim-bugfix` with all **5 FM3 Cortex-M3 Sub-CPU AstroTracer & O-GPS1 fixes** in Section S (`0xA80000..0xABFFFF`: `S4-B1` O-GPS1 `seq <= 12` bounds guard, `S4-B2` mean-solar → sidereal angular rate $2\pi/86164.0905$, `S4-B3` unsigned `udiv` eliminating the `858.99 s` negative tick wrap, `S4-B4` `0x016200` sub-millisecond Q8 linear interpolator eliminating the 2-second initial tracking dead-zone and 1 Hz stair-step jitter, and `S4-B5` `301 -> 300` test buffer overflow fix), paired with **`--true-raw`** (`0x106A112E` `ISO > 1600` Star-Eater RAW prefilter bypass). Automatically gates `build` and `write-sd` on **both FrEmulator and Unicorn Cortex-M3**:

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s4-filmsim-astro --true-raw --sd-root "/Volumes/K-5 II s"
```

> **Note**: `s4-filmsim-astro` updates the internal FM3 Sub-CPU over `MFS4` (with 100% 256 KiB word-for-word read-back verification and automatic retry in `FUN_104B49DA` / `FUN_104B506E`). Always flash with a **> 80% charged battery** and never interrupt power during `UPDATING`. Re-flashing `s0-stock` or `s3-filmsim-bugfix` via `MENU + Power-ON` restores the stock FM3 image byte-for-byte.

### Stage S5 — Final All-in-One Release (`s5-filmsim-final`, Recommended)

Supersedes `s4-filmsim-astro` by adding the final **5 FR80 bugfixes** inside the unused ROM cave `0x107D2000..0x107D230C` (`780 B`, [../tools/fremu/ml_final_bugfix.s](../tools/fremu/ml_final_bugfix.s)): **`W3C-B1`** (V-Shading Highlight Correction `-8` shift with idempotent `hl_corr_eval` refresh), **`W3B-B1`** (`24p` movie `LV 0x01` 16:9 geometry/letterbox while keeping `CIS 0x09` true `24.00 fps` sensor timing), **`W3B-B2`** (exact `24p=2400` remaining-time estimator), **`W3A-B5`** (Slice Bulb cooling `ΔT`, `ENABLE_DARK_FRAME_TV_RATIO`, unconditional clamped `K_q12` store, 4-ch scaling), and **`W3A-B6`** (`+0x800` rounded Q12 dark subtraction keeping `>= 0` safety floor for 12/14-bit `BLS` packers). Total: **20 stock bugfixes** + 20-language FilmSim + `--true-raw`. All remaining catalogued items are explicitly closed as `WONTFIX` / `FALSE_POSITIVE` / `INFO` in [../notes/firmware-bugs-and-audit.md](../notes/firmware-bugs-and-audit.md).

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s5-filmsim-final --true-raw --sd-root "/Volumes/K-5 II s"
```
