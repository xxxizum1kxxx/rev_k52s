English | [简体中文](README.zh-CN.md)

# PENTAX K-5 IIs Firmware 1.07: Reverse Engineering & Modular Firmware Mods

> [!IMPORTANT]
> **AI-generated content.** Almost all of the analysis, tooling, patches, and documentation in this repository were produced by AI coding agents under the direction of the repository owner.
> - Hardware tests on a **K-5 IIs (1.07)** covered earlier modular firmware builds and core zero-flash SD-card workflows (`devmenu`, `enable`, `TEST MODE`, `STRINGS DISP TEST`/`Icon Test`, `SWITCH TEST`, `camlog`, all four `backup-*` dumps, `DEBUG MODE DISABLE`, and the `OK + Playback` four-part version screen).
> - The [revised SRAM layout for FilmSim and Video](notes/rtos-scheduling.md) and [movie gain corrections](notes/imx071-sensor-modes.md) have **only been tested in emulation**. The hardware tests predate both changes.
> - Always read the code before running it, archive full hardware backups first, and treat untested paths as hypotheses.

> [!IMPORTANT]
> **No license.** This repository deliberately has no license file. All rights are reserved by the author.
> - Under GitHub's Terms of Service you may view and fork it on GitHub.
> - No other permission to use, copy, modify, or redistribute the contents is granted.
> - Third-party projects referenced here keep their own licenses.

> [!WARNING]
> **No Ricoh / PENTAX firmware is included.** The repository contains none of:
> - firmware images (`fwdc218b.bin` and the like), or decrypted/patched binaries built from them;
> - Ghidra projects built from them, or raw decompiler output;
> - ROM or calibration dumps (`KB541*.BIN`, `*.ADJ`, `KB541CAM.LOG`).
>
> Those files are Ricoh's copyrighted property ("転載禁止" / no redistribution). What *is* here: original reverse-engineering notes, symbol tables, zero-flash SD scripts, and offline tools/patchers that operate locally on an official firmware archive **you download yourself** from Ricoh.

> [!CAUTION]
> **Use at your own risk.** Factory modes and custom firmware flashing can wipe calibration data, wear out the shutter, or render a camera unusable.
> - This is an independent research project, not affiliated with or endorsed by RICOH IMAGING COMPANY, LTD. PENTAX and RICOH are trademarks of their respective owners.
> - Zero-flash SD tools (`sdcard/`, `tools/make_*.py`) never modify firmware; custom firmware builds live strictly under `mods/` and must only be flashed after archiving full S0 hardware backups with a charged battery. You alone are responsible for your camera.

---

## Project Structure: Two Separated Tracks

This repository is cleanly separated into **Part I: Reverse Engineering & Zero-Flash Diagnostics** and **Part II: Modular Firmware Improvements (`mods/`)**.

### Part I — Reverse Engineering & Factory Debug Mode (Read-Only / Zero-Flash)

Covers the triple-CPU architecture of the K-5 IIs (v1.07) without modifying a single byte of firmware:
- **Triple-CPU Reverse Engineering ([`notes/`](notes/README.md), [`docs/re/roadmap.md`](docs/re/roadmap.md))**: Fujitsu FR80 PRIME II main SoC (`1402` verified symbols in [`notes/k5iis_107_stubs.h`](notes/k5iis_107_stubs.h)) + Fujitsu FR `MB91Fxxx` Body-CPU (`260` named addresses) + Fujitsu FM3 ARM Cortex-M3 SR/AstroTracer Sub-CPU (`63` named addresses) — **1725 named addresses in total**, 50 μITRON 4.0 `INT #0x40` syscalls, `BOARD TEST` (10–38) MMIO mapping, 64 C++ services, IMX071 256-register SPI & 18 LV readout modes, Custom Image 3-layer Q13 ISP (`PDCU-MOD` 0-LSB match), PRIME II M-JPEG/Huffman & `WM8978` audio tables, and a **47-item 3-CPU stock bug audit** ([`notes/firmware-bugs-and-audit.md`](notes/firmware-bugs-and-audit.md)).
- **Factory Script Mode & Zero-Flash Diagnostics ([`docs/re/debug-mode-guide.md`](docs/re/debug-mode-guide.md), [`docs/re/sysparam-and-raw-diagnostics.md`](docs/re/sysparam-and-raw-diagnostics.md))**: SD-card `00077681.541` + `DEVELOP.MOD` scripts (`sdcard/`), hidden Development Menu 1–5, read-only ROM/ADJ backup helpers (`tools/hw_test.py`), 11 FrEmulator-verified `SYSPARAM.TXT` presets (`tools/make_sysparam.py`), offline DNG/RAW diagnostics (`tools/analyze_imx071_raw.py`), and FrEmulator/Unicorn harnesses (`tools/fremu/`, `tools/emulate_subcpu.py`).
- [Still RAW storage](notes/still-raw-storage.md), [lens correction and composition](notes/lens-correction.md), [Body-CPU messages](notes/bodycpu-fr.md) and [the three-CPU test](notes/composition-link.md) document reproducible experiments with stock instructions in FrEmulator and Unicorn.
- [One emulated still](notes/still-capture.md) connects three-CPU reports to a scheduled RAW job and the PEF/DNG header, including all 101 MakerNote entries.
- [Interval shooting](notes/interval-shooting.md) and [clock tests](notes/rtc-calendar.md) cover day rollover, count reports and failed date saves.
- [Multiple exposure](notes/multi-exposure.md) follows the menu count, Body countdown, RAW blend coefficients and the remaining count stored in `0205` after an early stop.
- [JPEG feedback and file output](notes/jpeg-feedback.md) checks quantization on both units, quality underflow, retries, file headers and write failures.

### Part II — Modular Firmware Improvements ([`mods/`](mods/build_fw.py), [`docs/mods/`](docs/mods/README.md))

The [offline builder](mods/build_fw.py) verifies the stock SHA-256 hashes, patch boundaries, protected regions, both section sums and the container round trip. Custom builds also run **FrEmulator and Unicorn Cortex-M3** by default. Reserve `--skip-emu` for offline diagnostics. It skips both emulator checks.

1. **Module 1: Stock Bug Fixes ([`mods/bugfix/`](docs/mods/bugfix.md) — Always Enabled)**: Mandatory core base included in **every** custom build. Fixes all **20 verified stock bugs** across FR80 (`15` fixes: IMX071 SPI `reg >= 0x100` OOB `hw_ptr` corruption, Slice Bulb cooling/4-channel/`+0x800` rounding/14-bit wrap safety, `24p` 16:9 movie framing & remaining-time estimator, V-Shading Highlight Correction `-1 EV` shift, DPC `1x` bounds, Mode `0x14` `SHR`, Row 3 `V_lines`, HDMI bit-7 mask) and FM3 Sub-CPU (`5` fixes: O-GPS1 `seq <= 12` overflow guard, AstroTracer sidereal angular rate, unsigned tick past `858.99 s`, `0x016200` sub-ms Q8 linear interpolator eliminating the 2-second initial dead-zone & 1 Hz stepping, and `301 -> 300` self-test buffer bound).
2. **Module 2: Virtual Film Magazine ([`mods/filmsim/`](docs/mods/filmsim.md) — Optional `--enable filmsim`)**: Adds a **12-slot, 20-language Interactive Virtual Film Magazine** (Pentax Four-Seasons `HARUBENI`/`KATEN`/`KYUSHU`/`FUYUNO` + `SATOBI`/`FLAT`/`GOLD` + `CLASSIC CHROME`/`VELVIA 50`/`KODACHROME 64`/`PORTRA 400`) strictly scoped to Custom Image `Screen 0x0113` (`ERASE` summon, `MUTED`/`GLOBAL` mounting, `GREEN` A/B toggle, dynamic LCD badge).
3. **Module 3: Video Enhancement ([`mods/video/`](docs/mods/video.md) — Optional `--enable video`)**: 3-axis movie exposure lock (`Auto P` / `Fixed Av` / `Cinema TAv` 180° + compensated Auto-ISO / `Manual M`, plus live `ISO` / `ERASE` / `AE-L` shortcuts), 3 custom 24p modes (`16:9 24p HQ` 1920×1080 from full-width binning with `3:2` PAR fix, `3x3 Open-Gate` 1616×1072, `2.39:1 Wide` 2176×912), default `YUV 4:2:0` + `2.0 MiB` SD buffer + 24 h timer, and a `Movie 2/2` page (gamma, WM8978 mic gain, Clean HDMI, 4 GiB rollover). Earlier K-5 IIs tests led to dropping `48p` and keeping `4:2:2` and `1080p30` experimental. The revised SRAM layout and gain calculations have only been tested in emulation.
4. **Experimental Opt-In CLI Tweaks (`mods/tweaks.py`, default all OFF)**: `--true-raw`, `--clean-hdmi`, `--no-25min`, `--unlock-1080p30`, `--enable-422` (`--clean-hdmi` and `--no-25min` are subsumed by `--enable video`; `--enable-422` and `--unlock-1080p30` exceed PRIME II real-time throughput on high-res modes).

---

## Getting Official Firmware (Required for Emulation & `mods/`)

Zero-flash `sdcard/` presets work without downloading firmware. Reproducing the disassembly, running emulators, or building modular firmware via `mods/build_fw.py` requires your own copy of official K-5 IIs 1.07 firmware:

1. Accept Ricoh's license agreement and download `k5_2s107.zip` from Ricoh's official support page:
   - English: <https://www.ricoh-imaging.co.jp/english/support/digital/k-5_2_s.html>
   - Japanese: <https://www.ricoh-imaging.co.jp/japan/support/download/digital/k5_2_s.html>
   - `python3 tools/firmware_setup.py open` opens the official page in your browser.
2. Verify SHA-256 hashes and extract decoded working copies into git-ignored `fw/`:

```bash
python3 tools/firmware_setup.py info
python3 tools/firmware_setup.py import ~/Downloads/k5_2s107.zip
python3 tools/firmware_setup.py status
```

---

## Quick Start

### Local checks

Use Python 3.10 or newer from the repository root. The tests report missing local inputs as skips. They use temporary directories for SD-card writes.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'pytest>=7' ruff unicorn
python -m pytest -q -ra
ruff check .
```

For the full suite, import the firmware above and use a JDK with `javac` (JDK 21+ recommended, tested on 25). Run the following once before repeating the tests. The first command fetches the external FrEmulator sources only if they are missing. The second prepares the Body-CPU image for the boot probe.

```bash
bash tools/fremu/build.sh
python tools/pentax_fw.py extract-body fw/fwdc218b.bin fw/bodycpu_fr.bin
```

For concurrent checkouts set a separate `FREMU_OUT` directory per checkout. Video clip analysis uses `ffprobe` and `ffmpeg`.

### A. Zero-Flash Factory Debug & Hardware Backups (Do This First)

1. Read [docs/re/debug-mode-guide.md](docs/re/debug-mode-guide.md) in full.
2. Copy `sdcard/devmenu/` to a camera-formatted SD card and power on with the **card door open** to confirm Development Menu access; leave with `[MENU]`.
3. Enable Debug Mode and run all four `backup-*` presets (`KB541CPU.BIN`, `KB541DSP.BIN`, `KB541*.ADJ`, `KB541CAM.LOG`), archiving them locally via `tools/hw_test.py`.
4. Explore zero-flash `SYSPARAM.TXT` presets in [docs/re/sysparam-and-raw-diagnostics.md](docs/re/sysparam-and-raw-diagnostics.md).

### B. Building Modular Firmware (`mods/build_fw.py`)

Read [docs/mods/README.md](docs/mods/README.md) before flashing:

```bash
python3 mods/build_fw.py modules                                          # list modules, 12 film rolls & opt-in tweaks
python3 mods/build_fw.py build --out /tmp/k5iis_bugfix.bin                # default: pure Bug-Fix firmware (all 20 fixes)
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_full.bin # Bug-Fix + 12-slot Virtual Film Magazine
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_video.bin  # Bug-Fix + Video Enhancement
python3 mods/build_fw.py stock --out /tmp/FWDC218B.BIN                    # unmodified stock 1.07 rollback image
```

---

## Repository Layout

| Path | Track | Contents |
| --- | --- | --- |
| [`docs/re/`](docs/re/debug-mode-guide.md) | Reverse Engineering | Zero-flash factory debug guide, `SYSPARAM.TXT` & RAW diagnostics guide, and RE roadmap |
| [`notes/`](notes/README.md) | Reverse Engineering | 42 bilingual analysis notes and an index, 3-CPU symbol TSVs, 47-item bug audit, and C stubs (`k5iis_107_stubs.h`) |
| `sdcard/` | Reverse Engineering | Pre-generated zero-flash SD-card debug presets (`devmenu`, `enable`, `disable`, `backup-*`, `sysparam-laptime`) |
| `tools/` | Reverse Engineering | Stock firmware importer (`firmware_setup.py`), container codec (`pentax_fw.py`), SD script generators (`make_*.py`, `hw_test.py`), read-only binary/RAW/video inspectors (`inspect_*.py`, `analyze_imx071_raw.py`, `verify_video_clips.py`, `dump_ui_assets.py`), FR80 micro-assembler (`fr80_asm.py`), Ghidra helpers, FrEmulator harnesses (`tools/fremu/`), and Unicorn Sub-CPU emulator (`emulate_subcpu.py`) |
| [`mods/`](mods/build_fw.py) | Firmware Mods | Unified modular builder (`mods/build_fw.py`), mandatory `mods/bugfix/` (20 fixes), optional `mods/filmsim/` (12-slot Virtual Film Magazine), optional `mods/video/` (Video Enhancement), and opt-in CLI `mods/tweaks.py` |
| [`docs/mods/`](docs/mods/README.md) | Firmware Mods | Modular firmware build/flash guide, Bug-Fix module spec ([`bugfix.md`](docs/mods/bugfix.md)), FilmSim module manual ([`filmsim.md`](docs/mods/filmsim.md)), and Video module manual ([`video.md`](docs/mods/video.md)) |
| `tests/` | Verification | Automated unit, link/bilingual symmetry, and gated FrEmulator + Unicorn verification tests |

Every document in `README*`, `docs/re/`, `docs/mods/`, and `notes/` is maintained in paired English (`*.md`) and Simplified Chinese (`*.zh-CN.md`).

## Optional Analysis Environment

Installed separately outside git tracking:
- [Ghidra](https://github.com/NationalSecurityAgency/ghidra) 12.1.x / 12.2+ with [desrdev/ghidra-fr60](https://github.com/desrdev/ghidra-fr60) and [bethington/ghidra-mcp](https://github.com/bethington/ghidra-mcp)
- [twang2218/pentax-firmware-tool](https://github.com/twang2218/pentax-firmware-tool) (`pfwtool`)
- [simeonpilgrim/nikon-firmware-tools](https://github.com/simeonpilgrim/nikon-firmware-tools) (`FrEmulator`)
- [Unicorn Engine](https://www.unicorn-engine.org/), [Capstone](https://www.capstone-engine.org/), and `arm-none-eabi-objdump`

See [notes/README.md](notes/README.md) for setup details.

## Related Work

- [radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion](https://github.com/radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion): factory script mechanism on Ricoh GR IV / GR IIIx
- [i-am-shodan/PHDK](https://github.com/i-am-shodan/PHDK), [i-am-shodan/PentaxFirmwareTool](https://github.com/i-am-shodan/PentaxFirmwareTool): PENTAX K-30 firmware research
