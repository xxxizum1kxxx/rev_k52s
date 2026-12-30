English | [简体中文](README.zh-CN.md)

# PENTAX K-5 IIs (1.07) Modular Firmware Improvements Guide

This directory documents the modular custom firmware system under [`mods/`](../../mods/build_fw.py) for PENTAX K-5 IIs (v1.07). Stock firmware files under `fw/` remain strictly read-only on disk.

> For zero-flash factory debug scripts, ROM/ADJ backup procedures, and `SYSPARAM.TXT` diagnostics, see [`docs/re/`](../re/debug-mode-guide.md).

## 1. Modular Architecture

Custom firmware builds are composed of orthogonal, byte-disjoint modules managed by [`mods/build_fw.py`](../../mods/build_fw.py):

| Module | Activation | Scope & Footprint | Documentation |
| --- | --- | --- | --- |
| **`bugfix`** | **Always Enabled** (mandatory core base on every custom build) | All **20 verified stock firmware fixes**: 10 FR80 in-place surgical fixes (`18 B`), 5 FR80 cave-assisted fixes (`0x107D2000..0x107D27FF`, `780 B`), and 5 FM3 Sub-CPU AstroTracer & O-GPS1 fixes (`0x016200` in Section S) | [bugfix.md](bugfix.md) |
| **`filmsim`** | **Optional** (`--enable filmsim`) | **12-slot, 20-language Interactive Virtual Film Magazine** scoped strictly to Custom Image `Screen 0x0113` (`0x107CD800..0x107CEFFF` ROM cave + SRAM `0x6A017000` + 8 screen hooks and 1 NVRAM save guard) | [filmsim.md](filmsim.md) |
| **`video`** | **Optional** (`--enable video`) | **Video Enhancement Suite**: 3-axis exposure lock (`P` / `Av` / `Cinema TAv` / `M` + live `AE-L`), 3 custom 24p modes (`16:9 24p HQ` with `3:2` PAR fix, `3x3 Open-Gate`, `2.39:1 Wide`), default `YUV 4:2:0` + `2.0 MiB` SD buffer + 24 h timer, and a `Movie 2/2` page (`0x107CF000..0x107D1FFF` + `0x107D2800` LUT + SRAM `0x6A017100`) | [video.md](video.md) |

When `--enable filmsim` / `--enable video` are **omitted**, the builder produces a **pure `bugfix` firmware** and enforces **0 byte diffs** across the entire FilmSim ROM cave (`0x7CD800..0x7CEFFF`), `STR_ROW_619`, all 9 FilmSim hook sites, and every video cave, table, and hook site.

Enabling either optional module reserves 512 bytes at the low end of SRAM pool 8 once. Capacity falls from 393 units to 391. A bugfix-only build leaves the pool table unchanged. The [new layout](../../notes/rtos-scheduling.md) and [movie gain corrections](../../notes/imx071-sensor-modes.md) have only been tested in emulation. Hardware observations and sample clips predate both changes.

With the local stock images, Body FR image and FrEmulator installed, run `python -m pytest -q tests/test_module_sram.py`. The capture tests boot FilmSim alone, Video alone and both together. Each configuration runs a complete JPEG + PEF save, an early stop with JPEG + DNG and a simulated JPEG write failure. The tests compare all 512 bytes after startup and after each transfer using an in-memory drive.

## 2. Flashing Safety Rules

1. **Archive full hardware backups first** — Before flashing any custom image, complete steps `6a..6d` in [../re/debug-mode-guide.md](../re/debug-mode-guide.md) (`tools/hw_test.py`) so `KB541CPU.BIN`, `KB541DSP.BIN`, `KB541.ADJ`, `KB541CPU.ADJ`, and `KB541CAM.LOG` are safely archived in your local git-ignored `backups/` folder.
2. **Battery > 80% (100% recommended)** — Never power off or remove the SD card while `UPDATING` is displayed. Because `bugfix` also updates the FM3 Sub-CPU (Section S, `0xA80000..0xABFFFF`) with full 256 KiB word-for-word read-back verification (`FUN_104B506E`), stable power is mandatory.
3. **Hardware-protected regions are locked at 0 byte diffs** — Every build enforces 0 byte diffs in FR80 BootROM/reset (`0x000000..0x00FFFF`), ADJ/emergency recovery updater (`0x030000..0x0FFFFF`), Body-CPU Section C (`0xA00000..0xA7FFFF`), FM3 vector table (`0xA80000..0xA801FF`), and FM3 `0x30000` self-programming flash stub (`0xAB0000..0xAB050B`).
4. **Delete `FWDC218B.BIN` from the SD card** immediately after `COMPLETE` appears.
5. **Instant stock 1.07 rollback (`MENU + Power-ON`)** — Powering on while holding **`MENU`** enters the official updater directly (`1.07 -> 1.07` same-version reflash is permitted at `0x101F7280`, and `filmsim` hooks stay bypassed via cold-boot lazy activation). Flash a `stock` image at any time to restore unmodified 1.07 across both FR80 and FM3 byte-for-byte.

## 3. Building & Writing to SD Card (`mods/build_fw.py`)

Both `build` and `write-sd` verify the stock container and working image against their SHA-256 hashes before and after patching. They recompute the `main` (`0x9FFFEC`) and `sub` (`0xABFFFC`) checksum words in memory and check patch ranges, the container round trip and both section sums. By default, **FrEmulator and Unicorn Cortex-M3** run on the two patched CPU images. Reserve `--skip-emu` for offline diagnostics. It skips both emulator checks.

The builder stages and reads back each file in the destination directory before replacing the target. `write-sd` also removes the macOS `._FWDC218B.BIN` sidecar and rechecks the final file’s SHA-256 and section sums.

```bash
# Inspect registered modules, 12 film rolls, and experimental tweaks
python3 mods/build_fw.py modules

# 1. Pure Bug-Fix Firmware (default: `bugfix` enabled, `filmsim` disabled)
python3 mods/build_fw.py build --out /tmp/k5iis_bugfix.bin
python3 mods/build_fw.py write-sd --sd-root "/Volumes/K-5 II s"

# 2. Bug-Fix + 12-Slot Virtual Film Magazine (`bugfix` + `filmsim`)
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_bugfix_filmsim.bin
python3 mods/build_fw.py write-sd --enable filmsim --sd-root "/Volumes/K-5 II s"

# 3. Bug-Fix + Video Enhancement (add `--enable filmsim` to combine all modules)
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_bugfix_video.bin
python3 mods/build_fw.py write-sd --enable video --sd-root "/Volumes/K-5 II s"

# 4. Unmodified Stock 1.07 Rollback Image (0 byte diffs)
python3 mods/build_fw.py stock --out /tmp/FWDC218B.BIN
python3 mods/build_fw.py stock --sd-root "/Volumes/K-5 II s"
```

To flash on camera: copy/write `FWDC218B.BIN` to a camera-formatted SD card, insert into Slot 1 with a full battery, hold **`MENU`** while powering on, confirm `Ver:1.07 -> Ver:1.07`, wait for `COMPLETE`, power off, and delete `FWDC218B.BIN` from the card.

## 4. Experimental Opt-In CLI Tweaks (Default All OFF)

Separate from the main modules (`bugfix`, `filmsim`, `video`), `mods/build_fw.py` keeps five surgical non-bugfix micro-tweaks available as opt-in CLI flags (all disabled by default). Two of the video tweaks (`--clean-hdmi` and `--no-25min`) are built into `--enable video` and are automatically deduplicated when that module is enabled; `--unlock-1080p30` and `--enable-422` remain opt-in experimental tweaks because they exceed PRIME II's real-time M-JPEG ceiling on high-resolution modes (see [video.md](video.md) Section 8):

| CLI Flag | Changed Bytes | Description |
| --- | --- | --- |
| `--true-raw` | `4 B` (`0x6A112E`) | Bypasses forced `ISO > 1600` `BayerPreFilter` ("Star Eater") in `isp_bayer_prefilter_eval` |
| `--clean-hdmi` | `2 B` (`0x69F1D6`) | Forces active-low HDMI OSD alpha register `0x400408C0 = 0x8000` (OFF); rear LCD OSD untouched |
| `--no-25min` | `8 B` (`0x62C028/328`) | Raises the `25 min` (`0x0016E360` ms) movie clip timer cap to `24 h` (`0x05265C00` ms) |
| `--unlock-1080p30` | `4 B` (`0x40AC34/AD0E`) | Replaces the `1080p25` Movie menu gate with native `TimingMgr` Row 4 `30.00 fps` (exceeds PRIME II ceiling; drops ~25% frames) |
| `--enable-422` | `8 B` (`0x54AE58..F9C6`) | Switches movie hardware resize & M-JPEG encoder from `4:2:0` to `4:2:2` using pre-allocated pools (exceeds PRIME II ceiling on high-res modes; drops 20–50% frames) |
