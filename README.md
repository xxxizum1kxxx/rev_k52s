English | [简体中文](README.zh-CN.md)

# PENTAX K-5 IIs firmware 1.07: factory debug mode research

> [!IMPORTANT]
> **AI-generated content.** Almost all of the analysis, tooling and documentation here was produced by AI coding agents (LLMs in Cursor driving Ghidra through GhidraMCP), under the direction of the repository owner.
> - Core SD-card workflows (`devmenu`, `enable`, `TEST MODE`, `STRINGS DISP TEST`/`Icon Test`, `SWITCH TEST`, `camlog`, all 4 `backup-*` dumps, `DEBUG MODE DISABLE`, and the `OK + Playback` four-part version screen) were verified on a real **K-5 IIs (1.07)** on 2026-12-24; see [docs/debug-mode-guide.md](docs/debug-mode-guide.md#6-hardware-test-log). Untested commands remain hypotheses.
> - Read the code before running it, and treat unverified claims as hypotheses until hardware tests confirm them.

> [!IMPORTANT]
> **No license.** This repository deliberately has no license file. All rights are reserved by the author.
> - Under GitHub's Terms of Service you may view and fork it on GitHub.
> - No other permission to use, copy, modify or redistribute the contents is granted.
> - Third-party projects referenced here keep their own licenses.

> [!WARNING]
> **No Ricoh / PENTAX firmware is included.** The repository contains none of:
> - the firmware images (`fwdc218b.bin` and the like), or decrypted or decompressed versions of them;
> - Ghidra projects built from them, or raw decompiler output;
> - ROM or calibration dumps.
>
> Those files are Ricoh's copyrighted property; Ricoh's download page says "転載禁止" (no redistribution).
> - What *is* here: original notes, address tables, short identifier strings quoted for interoperability, and tools that work on a firmware file **you download yourself** from Ricoh's official site.
> - See [Getting the firmware](#getting-the-firmware).
> - Do not commit or share firmware, decoded images or camera dumps (`KB541*.BIN`, `*.ADJ`, …).

> [!CAUTION]
> **Use at your own risk.** Factory modes can wipe calibration data, wear out the shutter or make the camera unusable.
> - This is an independent project, not affiliated with or endorsed by RICOH IMAGING COMPANY, LTD.
> - PENTAX and RICOH are trademarks of their respective owners.
> - Nothing here modifies firmware, but you alone are responsible for what you do to your camera.

## What this is

The K-5 IIs firmware (and, by comparison, the K-5 firmware) contains a factory script mode, inherited by much later Ricoh bodies such as the GR IV. It is driven by two files on the SD card:

- `00077681.541`: a text script with commands such as `[DEBUG_MODE EN]` or `[OPEN_DEBUG_MENU]`
- `DEVELOP.MOD`: a marker file

With the card door open at power-on, the camera runs the script. From there you can reach:

- the hidden **Development Menu 1–5**: switch test, shutter count, version info, calibration and ROM backup;
- a **TEST MODE** page in the normal menu;
- **`SYSPARAM.TXT`** image-pipeline debug switches;
- a BASIC-like **AUTORUN** test language.

Core SD-card factory debug workflows are **verified on real K-5 IIs (1.07) hardware**, alongside a **Magic Lantern-grade triple-CPU reverse-engineering foundation** covering FR80 main SoC + Fujitsu FR `MB91Fxxx` Body-CPU + Fujitsu FM3 ARM Cortex-M3 SR Sub-CPU, `TBR @ 0x10001C00` & 50 μITRON `INT #0x40` calls (+ 28 `acre_tsk` sites), `BOARD TEST` (10–38) hardware mapping, `(DebugMapper)` telemetry & 64 C++ service classes, OpenDML `MJPG` AVI muxer, Body-CPU dispatch tables & `KB541ADJ.CSV`/`LENSEEP.LNS` schemas, `903×21` UI string table & `955/955` Stage-1 Zero-RLE sprites (+ PRIME II HW codec @ `0x40090000`), USB `PC VENDOR` & `LMTPClassDriver`/`PtpFileService`, **989 unique verified symbols across all 3 CPUs** (`804` FR80 in `notes/k5iis_107_stubs.h` + `128` Body-CPU + `57` Sub-CPU), an FR80 symbolic micro-assembler (`tools/fr80_asm.py`) driving an interactive two-page ML OSD menu PoC (`--menu-demo`), a Video Assist HUD PoC (`--video-hud`: 2.35:1 cropmarks, Zebra, Focus Peaking, L/R VU bars), a 12-slot Virtual Film Magazine PoC (`--filmsim-demo`: Pentax Four-Seasons + `SATOBI`/`FLAT`/`GOLD` + 4 classic film simulations with `ERASE` modal key swallowing & `MUTED`/`GLOBAL` carrier mounting), plus an **IMX071/IQ/Video deep-mining suite** (`--imx071-probe`, `--iq-video-demo`, 11 safe `SYSPARAM.TXT` presets, `WM8978` audio codec & exact M-JPEG/SVR-SHR tables, **46 confirmed stock bugs/quirks**, `1080p30` 4-byte UI unlock, zero-alloc `4:2:2` 8-byte patch, SAFOX X `COLOR CORT`, DPC/Slice Bulb/HDR audit, and offline staged packager `tools/build_iq_video_fw.py`; see [docs/iq-video-enhancement-guide.md](docs/iq-video-enhancement-guide.md)) in FrEmulator, plus a Unicorn Sub-CPU emulator. See [followup_roadmap.md](followup_roadmap.md) for completion status and remaining open directions.

## Quick start (testers)

You need a K-5 IIs on firmware 1.07, a full battery, an SD card formatted in the camera, and Python 3.

1. Read [docs/debug-mode-guide.md](docs/debug-mode-guide.md) in full.
2. Copy the two files from `sdcard/devmenu/` to the root of the card. They are generated files, not firmware.
   - The other presets are under `sdcard/`, or can be generated with `python3 tools/make_debug_card.py write <card-root> --preset <name>`.
3. With the card door **open**, power on. The Development Menu should appear; leave with `[MENU]` without changing anything.
4. Fill in the test log in section 6 of the guide and report back. Report file sizes only; never send dump files.

No firmware download is needed for this; the card files are self-contained.

## Getting the firmware

Only needed to reproduce the analysis, run the emulators or regenerate the card files. Ricoh only allows owners of the camera to download it, after accepting its software license agreement.

1. Open Ricoh's official page and read the license agreement:
   - K-5 IIs 1.07: <https://www.ricoh-imaging.co.jp/english/support/digital/k-5_2_s.html> (Japanese: <https://www.ricoh-imaging.co.jp/japan/support/download/digital/k5_2_s.html>)
   - K-5 1.16 (comparison only): <https://www.ricoh-imaging.co.jp/english/support/digital/k-5_s.html>
   - `python3 tools/firmware_setup.py open` opens the K-5 IIs page in your browser.
2. Download `k5_2s107.zip` (Windows/Mac zip; for the K-5, `k5_v116m.zip`) yourself.
3. Let the helper verify, extract and decode it locally:

```bash
python3 tools/firmware_setup.py info                 # official URLs and expected SHA-256
python3 tools/firmware_setup.py import ~/Downloads/k5_2s107.zip
python3 tools/firmware_setup.py status
```

`import` checks the SHA-256 of the archive and of `fwdc218b.bin`, then writes these files to `fw/`, which is git-ignored:
- `fwdc218b.bin`
- `fwdc218b_dec.bin` (pfwtool-compatible)
- `fwdc218b_full_dec.bin`
- `subcpu_arm.bin`

Each output is verified against reference hashes, so your analysis lines up byte for byte with the addresses in `notes/`. The tool never downloads anything and never uploads anything.

To update the camera itself to 1.07, follow Ricoh's own procedure on that page: copy `fwdc218b.bin` to a formatted card and power on while holding MENU. Never flash files produced by this repository's tools.

## Repository layout

| Path | Contents |
| --- | --- |
| [docs/](docs/debug-mode-guide.md) | User guide and hardware test log |
| [followup_roadmap.md](followup_roadmap.md) | Active next-phase reverse-engineering roadmap (Body CPU, OSD/VRAM, TBR/μITRON, Imaging/LV, USB vendor, K-5 porting) |
| [notes/](notes/README.md) | Analysis notes: triple-CPU memory map, FM3 Sub-CPU, RTOS/boot, GUI/keys, subsystems, code-exec/hook PoC, logs/ADJ, C stubs header (`k5iis_107_stubs.h`) |
| `sdcard/` | Ready-made SD-card script presets (`devmenu`, `enable`, `enable-autorun`, `disable`, `camlog`, `backup-*`, `sysparam-laptime`, `autorun-hello`) |
| `tools/firmware_setup.py` | Verify, extract and decode the official firmware you downloaded |
| `tools/make_debug_card.py` | Generate and check SD-card scripts (refuses dangerous commands by default) |
| `tools/make_sysparam.py` | Generate and validate `SYSPARAM.TXT` against all 93 emulated keys |
| `tools/make_autorun.py` | Generate and validate `AUTORUN.541` against all 25 built-in keywords |
| `tools/hw_test.py` | Stage/clean SD-card test steps and archive read-only camera backups |
| `tools/parse_cam_log.py`, `tools/inspect_blob_101.py`, `tools/inspect_video_tables.py`, `tools/inspect_custom_image.py`, `tools/inspect_imx071_modes.py`, `tools/analyze_imx071_raw.py`, `tools/build_iq_video_fw.py` | Read-only inspectors for `KB541CAM.LOG`/`*.ADJ`, `0x10100000` UI sprites, M-JPEG/`WM8978`/video tables, Custom Image Q13 matrices, IMX071 SPI/modes/PRIME II Huffman, DNG/RAW diagnostics, and offline staged IQ/Video firmware packager |
| `tools/pentax_fw.py` | Firmware container codec, self-test, `extract-body`/`extract-sub`, integrity check/fix (offline use) |
| `tools/emulate_parse.py`, `tools/emulate_subcpu.py`, `tools/fremu/` | Emulate FR80 parser/handshake/hook/OSD-PNG/boot-probe/IMX071-probe/IQ-Video-demo + Body-CPU reset (FrEmulator) and FM3 ARM Sub-CPU (Unicorn) |
| `tools/gh.py`, `mkfunc.py`, `callers.py`, `containing.py`, `port_names.py`, `dump_decomp.py`, `gen_stubs.py`, `ghidra_scripts/` | Ghidra / GhidraMCP helpers and C stub header generator |
| `tools/names.tsv`, `notes/*.tsv` | Address → name tables (804 FR80 + 128 Body-CPU + 57 Sub-CPU = 989 unique verified symbols) |

Every document exists in English (`*.md`, default) and Simplified Chinese (`*.zh-CN.md`).

## Analysis environment (optional)

Each of the following is cloned or installed separately and is not part of this repository:

- [Ghidra](https://github.com/NationalSecurityAgency/ghidra) 12.1.x / 12.2+
- [desrdev/ghidra-fr60](https://github.com/desrdev/ghidra-fr60): FR60/FR81 processor
- [bethington/ghidra-mcp](https://github.com/bethington/ghidra-mcp): GhidraMCP
- [twang2218/pentax-firmware-tool](https://github.com/twang2218/pentax-firmware-tool): pfwtool, reference decoder
- [simeonpilgrim/nikon-firmware-tools](https://github.com/simeonpilgrim/nikon-firmware-tools): FrEmulator
- [Unicorn Engine](https://www.unicorn-engine.org/), [Capstone](https://www.capstone-engine.org/), and `arm-none-eabi-objdump` (for FM3 ARM Cortex-M3 Sub-CPU emulation and disassembly)

Setup details are in [notes/README.md](notes/README.md).

## Related work

- [radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion](https://github.com/radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion): the same factory-script mechanism on the GR IV / GR IIIx
- [i-am-shodan/PHDK](https://github.com/i-am-shodan/PHDK), [i-am-shodan/PentaxFirmwareTool](https://github.com/i-am-shodan/PentaxFirmwareTool): PENTAX K-30 firmware work
