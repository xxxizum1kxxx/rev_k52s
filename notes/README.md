English | [简体中文](README.zh-CN.md)

# PENTAX K-5 IIs firmware 1.07 analysis notes

## Samples

The firmware itself is **not** in this repository. Obtain it from Ricoh and prepare `fw/` with `tools/firmware_setup.py` (see the top-level README). The tool checks these hashes:

| File | SHA-256 |
| --- | --- |
| `k5_2s107.zip` (official download) | `c2352d91669c8dce47fe84298baa47dedaa438b156a834a8a8a130f84e14db1f` |
| `fw/fwdc218b.bin` (original, obfuscated) | `36b626a9ecd02e22161a1f3ef4e764f7641c2565bb82c866977aeb9eaad5ac97` |
| `fw/fwdc218b_dec.bin` (pfwtool-compatible decode) | `8379b15c058dfa6cb597ef159b3920c50722c033c7e83a0e8a55a46a91ffecd1` |
| `fw/fwdc218b_full_dec.bin` (all 3 sections decoded) | `a31b6c8e88fefc634280235a3540486475aa349927b93137f0cfdf287eb4f4d3` |
| `fw/subcpu_arm.bin` (Section S, FM3 Cortex-M3) | `8d105c94b344ff11bb9ba159ac72e8ad4fe489e593af96bb70c14d1e971a4b84` |

The container is 0xAC0000 bytes, with header `HOKKTKIYHTNTMU` and `Copyright` at 0x24, which selects pfwtool's big-endian branch.
- `[0x100, 0xA00000)` and `[0xA00100, 0xA80000)` are de-obfuscated with their IVs.
- The trailing section from `0xA80000` is the ARM sub-CPU image, decoded by `tools/pentax_fw.py`; see [memory-map.md](memory-map.md).

## Loading

- Language `fr81:BE:16:default`, compiler spec `fcc911` (FR81 = FR80 + FPU superset).
- Base: **file offset 0 maps to 0x10000000** (the whole image is mapped linearly).
  - Evidence 1: there are 128,493 sites of `LDI:32 #imm,Ri` followed by `CALL @Ri`. After subtracting 0x10000000, 99,755 of the targets (78%) land exactly on FR function prologues (`ST RP,@-R15` / `ENTER` / `STM1`). No other candidate base exceeds 20%.
  - Evidence 2: string references make sense, e.g. `0x10245F6A` references `"DEBUG MODE"` (0x10710AD8).
  - Candidates 0x0F87A000 / 0x0F86D000 score high but are false hits: those immediates really point to 0x102xxxxx functions and just happen to fall into the string-dense area around file offset 0x97xxxx.
- Rough layout by file offset:
  - `0x000000`: header (plus FR80 `TBR` vector table at `0x10001C00`, 256 entries / 51 unique ISRs)
  - `0x100000–0x1DFFFF`: packed data/tables (where most Ghidra decode errors occur; only 6 `LDI:32` refs from `0x10200000–0x106FFFFF` point into `0x101B4F4C..0x101B4F7C`)
  - `0x1E0000–0x1FFFFF`: RTOS wrapper cluster and runtime helpers (495 FR function prologues)
  - `0x200000–0x6FFFFF`: main code
  - `0x700000+`: strings, resources, and two large `0xFF` padding caves (`0x107CCF7E` 204.1 KiB, `0x109E5F40` 104.2 KiB)
- Peripherals and IO: the code is full of `0xFFFxxxxx` and `0xC000xxxx` addresses.
  - For example, `_DAT_c000468c` is a 0/1/2 mode value selecting the `DEBUG MODE` vs `PC VENDOR` label; it is not the debug flag, see section 5 of [debug-mode-consumers.md](debug-mode-consumers.md).

## Ghidra analysis (`notes/ghidra_report.txt`)

- `tools/gen_seeds.py` produced [9809 seed addresses](seed_functions.txt). Recognizing consecutive `LDI:32` instructions and register saves before RP recovered 295 candidates while retaining all 9,514 original addresses. Ghidra 12.2 created all 9,809 entries with `SeedFunctions.java` under `-noanalysis` in an isolated project. The following figures are historical. One Ghidra 12.2 analysis recorded **33,933 functions** and **1,545,252 instructions**. The [archived report](ghidra_report.txt) is a separate snapshot with 33,927 functions and 1,537,956 instructions. The error counts below come from that snapshot.
- `SetupK5MemoryAndNames.java` maps `IO_LO`, `SRAM`, `SDRAM_POOLS`, `SDRAM_WORK` and `IO_HI`. The current [FR80 symbol table](../tools/names.tsv) has 1402 entries. The 68 ROM data addresses marked `data` in column three receive labels in Ghidra and `NSTUB_DATA` declarations in the C header.
- 2,381 decode failures, of which 2,363 are in the `0x10100000–0x101DFFFF` packed data area (data mistaken for code). The main code area `0x10200000–0x106FFFFF` has only 2.
  An isolated import reproduced all 1334 function names and 68 data labels. Check the disassembly when reading inferred signatures and delay slots. For example, `0x101F531A` is a branch target in a delay slot and Ghidra can omit the R5 byte count at `0x101F52B4`.
- Decompilation works, e.g.:
  - `FUN_10245f40`: `ui_show_debug_mode_label`, shows `"DEBUG MODE"` when `_DAT_c000468c` is 0, otherwise `"PC VENDOR"`
  - `FUN_1060f57a`: builds the debug script file name from `C:\%08d.%03d`

## Documents

- [memory-map.md](memory-map.md): container layout, triple-CPU overview, address spaces, system flags
- [bodycpu-fr.md](bodycpu-fr.md), `bodycpu-names.tsv`: Fujitsu FR (`MB91Fxxx`) Body Control CPU (`KB541CPU.BIN`) Ghidra analysis, 101 IPC wrappers for 100 subcommands, and FrEmulator reset execution (`tools/fremu/K5BodyCpuHarness.java`)
- [subcpu-arm.md](subcpu-arm.md), `subcpu-names.tsv`: Fujitsu FM3 (ARM Cortex-M3) SR/DR/AH/Astrotracer Sub-CPU analysis, Hall resolution (`0.932/0.921 µm/LSB`), Pixel Shift feasibility, and Unicorn verification (`tools/emulate_subcpu.py`)
- [rtos-and-boot.md](rtos-and-boot.md): triple-CPU boot flow, singleton init hub, corrected μITRON `INT #0x40` syscall table, heap
- [mmio-and-interrupts.md](mmio-and-interrupts.md): FR80 `TBR @ 0x10001C00` (51 unique ISRs), μITRON SRAM object pools, `IO_HI` register map, and FrEmulator early-boot reset probe (`tools/fremu/K5BootProbeHarness.java`)
- [The scheduler trace](rtos-scheduling.md) covers 60 tasks, 36 mailbox loops, two ISP queues and 15 device interrupts.
- [The CPUCOM experiment](cpucom.md) exercises 26 startup frames, two short lens updates and three error paths on the native scheduler.
- [Three-CPU composition test](composition-link.md) follows FM3 reset, 22 calibration frames, timer updates and live readback on the FR80.
- [Simulated capture](still-capture.md) follows two snapshots, scheduled RAW and lens jobs, and native readback of the PEF/DNG headers.
- [Interval shooting](interval-shooting.md) follows menu settings through the Body timer and remaining count reports.
- [Multiple exposure](multi-exposure.md) follows the menu count, Body countdown, RAW blend coefficients and the remaining count stored in `0205` after an early stop.
- [JPEG feedback and file output](jpeg-feedback.md) checks quantization on both units, quality underflow, retries, file headers and write failures.
- [The RTC and date menu](rtc-calendar.md) reproduces a failed RTC write that still sets the validity markers.
- [Body settings and ISO](body-settings.md) compares 117 fields and follows ISO requests through notification and readback in 20 further frames.
- [board-test-and-mmio.md](board-test-and-mmio.md): `BOARD TEST` (10–38) hardware-to-driver mapping, 50 μITRON services and 110 `INT #0x40` sites
- [gui-and-input.md](gui-and-input.md): OSD/screen framework, complete 54-entry key matrix, 16-entry mode dial table
- [osd-and-vram.md](osd-and-vram.md): `osd_draw_string` (`0x1048354A`) / `24×48` 2-bpp bitmap font engine and FrEmulator HUD PNG rendering PoC (`tools/fremu/K5OsdRenderHarness.java`)
- [ui-assets-and-strings.md](ui-assets-and-strings.md): two-stage UI sprite pipeline (`955/955` SW Zero-RLE + PRIME II HW codec @ `0x40090000`) and `903×21` localized string table (`tools/dump_ui_assets.py`)
- [imaging-and-liveview.md](imaging-and-liveview.md): `0x10100000` UI sprite pack (`tools/inspect_blob_101.py`), OpenDML `MJPG` AVI muxer, Live View / RAW anchors, `LV_DEBUG_SW`, and `ENABLE_PHASE_CTL_GUI`
- [video-mjpeg-and-limits.md](video-mjpeg-and-limits.md): Phase 3 V1–V2 M-JPEG IJG Q-table scaling (`0x10521328`), PRIME II codec MMIO (`0x40030000`/`0x40150000`), `25 min` (`0x16E360` ms) & `4 GiB - 50 MiB` (`0xFCE00000`) limits (`tools/inspect_video_tables.py`)
- [video-sensor-and-raw.md](video-sensor-and-raw.md): Phase 3 V3 `C:\MOV%04d.RAW` / `C:\Pch%04d.raw` dumpers, IMX071 `ESensorMode` / drive modes, and `SYSPARAM` LV exposure hooks
- [video-audio-hdmi-isp.md](video-audio-hdmi-isp.md): Phase 3 V4–V7 audio controller (`0x5C009000`), LCD/HDMI DMA (`0x40040000..0x40040C00`, Clean HDMI feasibility), `(MovieDigitalFilterParamServer)`, Rack Focus feasibility, and FrEmulator Video Assist HUD PoC (`--video-hud`)
- [custom-image-and-filmsim.md](custom-image-and-filmsim.md): Phase 4 F1–F5 Custom Image 3-layer ISP, MakerNote `0x021A`/`0x021B`, `PDCU-MOD` 0-LSB equivalence, 12-slot Virtual Film Magazine PoC (`--filmsim-demo`), and `tools/inspect_custom_image.py`
- [imx071-sensor-modes.md](imx071-sensor-modes.md): Sony IMX071 256/256 SPI defaults, 4-ch PGA formula, 23-row timing tables, and all 18 LiveView readout modes (`tools/inspect_imx071_modes.py`, `--imx071-probe`)
- [still-iq-and-raw-pipeline.md](still-iq-and-raw-pipeline.md): `BayerPreFilter` ("Star Eater") matrix, 7-stage gain chain, default OB clamp table, `5056×3346` overscan, and Bulb/DFS pipeline (`tools/analyze_imx071_raw.py`)
- [lens-correction.md](lens-correction.md) traces lens profiles, composition adjustment across three processors, grid arithmetic and driver callbacks.
- [still-raw-storage.md](still-raw-storage.md) traces both still frames, Slice Bulb stores, PRIME II Huffman data and PEF/DNG compression and fallback.
- [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md): complete 3-CPU catalog of 47 audited stock firmware bugs/quirks (20 fixed in [`mods/bugfix`](../docs/mods/bugfix.md))
- [../docs/re/sysparam-and-raw-diagnostics.md](../docs/re/sysparam-and-raw-diagnostics.md): zero-flash `SYSPARAM.TXT` presets (11 verified) and offline DNG/RAW diagnostics (`tools/analyze_imx071_raw.py`)
- [telemetry-and-services.md](telemetry-and-services.md): named allocator `0x1062E686` (306 callers), all 64 C++ service tags, all 55 `(DebugMapper)` fields, and `ENABLE_SR_EVALUATION` (`C:\SR%04d.bin`)
- [lens-and-body-ipc.md](lens-and-body-ipc.md): Body-CPU prologue dispatch tables (`0x000EF0B0`, `0x000F0B0C`, `0x000F5FA4`), `KB541ADJ.CSV`/`TST.CSV`, K-mount `LENSEEP.LNS`/`LENSCPU.bin`, and O-GPS1 updater
- [usb-vendor-protocol.md](usb-vendor-protocol.md): complete USB `PC VENDOR` handler map, outer `LMTPClassDriver`/`CUsbDeviceProtocolFactory`/`PtpFileService` layer, and `AUTORUN` state manager (`0x1049319E`)
- [camera-subsystems.md](camera-subsystems.md): settings store, flash partitions, `InternalCmdBroker`, USB/`PC VENDOR` broker, Body-CPU IPC, capture/LV/SR hooks
- [code-exec-and-patching.md](code-exec-and-patching.md): SD/USB code-load audit, crypto signature audit, ROM caves, in-memory hook PoC (`--hook-demo`), and symbolic FR80 assembler + interactive ML OSD menu PoC (`tools/fr80_asm.py`, `--menu-demo`)
- [camera-logs-and-adj.md](camera-logs-and-adj.md): `KB541CAM.LOG`, `KB541.ADJ`, and `KB541CPU.ADJ` layouts and read-only parser (`tools/parse_cam_log.py`)
- [k5iis_107_stubs.h](k5iis_107_stubs.h): Magic Lantern-style C stubs header generated from `tools/names.tsv` (**1402** verified FR80 symbols; **1725** distinct addresses counted per CPU) via `tools/gen_stubs.py`
- [sd-file-entrypoints.md](sd-file-entrypoints.md): every SD-card entry file (`KBCHG.BIN`, `NOWAIT`, `C:\%08d.bin`/`.jpg`, `WRITE_CF_VNDR`)
- [debug-script.md](debug-script.md): factory script file name, entry conditions, command table, execution semantics
- `emulate_parse_all.txt`: P-code emulation results
- [../docs/re/debug-mode-guide.md](../docs/re/debug-mode-guide.md): user guide and hardware test log
- [debug-mode-consumers.md](debug-mode-consumers.md): every DEBUG_MODE read, the TEST MODE menu page (`0x65`/`0x67` commit logic), the in-menu exit
- [firmware-checksum.md](firmware-checksum.md): updater model-marker check, zero word-sum rule, `pentax_fw.py checksum/fix`
- [k5-vs-k5iis.md](k5-vs-k5iis.md): comparison with K-5 1.16 and function-name porting (`tools/port_names.py`)
- [fremulator-eval.md](fremulator-eval.md), `fremulator_parse_all.txt`: running `parse_command` on Nikon FrEmulator (`tools/fremu/`)
- [sysparam.md](sysparam.md), [fremulator_sysparam_all.txt](fremulator_sysparam_all.txt): all 93 `SYSPARAM.TXT` keys verified in FrEmulator, getter jump table, and high-value consumers
- [autorun.md](autorun.md), [fremulator_autorun_probe.txt](fremulator_autorun_probe.txt): all 25 `AUTORUN.541` keywords, error codes, `0x82` handshake root cause, and FrEmulator probe results
- Tools:
  - Card files and emulation: `tools/make_debug_card.py`, `tools/make_sysparam.py`, `tools/make_autorun.py`, `tools/hw_test.py`, `tools/emulate_parse.py`, `tools/emulate_subcpu.py`
  - Firmware & logs: `tools/firmware_setup.py`, `tools/pentax_fw.py` (`extract-body`, `extract-sub`), `tools/parse_cam_log.py`, `tools/inspect_blob_101.py`, `tools/inspect_video_tables.py`, `tools/inspect_custom_image.py`, `tools/inspect_imx071_modes.py`, `tools/analyze_imx071_raw.py`, `tools/verify_video_clips.py` (modular firmware patcher lives separately under [`mods/`](../docs/mods/README.md))
  - Analysis helpers & stubs: `tools/port_names.py`, `tools/containing.py`, `tools/dump_decomp.py`, `tools/gen_stubs.py`, `tools/ghidra_scripts/SetupK5MemoryAndNames.java`
  - FrEmulator build & PoCs: `tools/fremu/build.sh` (`--autorun --probe-handshake`, `--hook-demo`, `--osd-demo`, `--body-cpu`, `--boot-probe`, `--menu-demo`, `--video-hud`, `--filmsim-demo`, `--imx071-probe`, `--iq-video-demo`)

Raw decompiler output (`notes/dec_*.c`) is derived from the copyrighted firmware and is not committed. Regenerate it locally with `tools/dump_decomp.py`.

## Open leads

- Resolved statically / in FrEmulator (pending hardware confirmation if desired):
  - `C:\%08d.bin` (`DAC_DUMP`) and `C:\%08d.jpg` (`DAC_STORE_IMG`) — see [sd-file-entrypoints.md](sd-file-entrypoints.md).
  - `AUTORUN.541` handshake `0x1060B090` → `0x1060B7BA(0x20, 0x08)` `0x82` root cause (`0x1049E2F8(mgr,0) == 1` inner gate, `mgr[2] ∈ {2,3}` outer gate) — verified in FrEmulator (`--probe-handshake`) and non-cable `boot_class` paths confirmed on hardware; see [autorun.md](autorun.md).
  - `ENABLE_RELEASE_LAP_TIME_DISPLAY` consumer (`0x102AA564`, gated on `obj+0x350 == 1`) — see [sysparam.md](sysparam.md).
- Remaining open leads (tracked in [../docs/re/roadmap.md](../docs/re/roadmap.md)):
  - **P2-6**: K-5 1.16 (`k5_v116m.zip`) cross-generation symbol porting (blocked: `k5_v116m.zip` not present locally).
  - Establish normal callers and physical effects of the mapped Body-CPU commands, and identify callers of the ten 28-byte records at `0x6A010F68`.
  - Decode compression format of the 799-entry UI sprite pack (`0x10103E78`) to export individual icons as PNGs.
  - Hardware verification of untested `SYSPARAM.TXT`, `AUTORUN.541`, and `TEST MODE` paths.

## Environment

- Ghidra 12.1.x / 12.2+ with the `ghidra-fr60` extension (FR60 and FR81) and `GhidraMCP` 7.0+, built from source against the installed Ghidra version (`tools/ghidra-mcp-headless.sh` and `tools/fremu/build.sh` auto-detect `GHIDRA_HOME` and JDK 21+ `JAVA_HOME` across macOS Homebrew and Linux paths).
- The GhidraMCP source (`tools/ghidra-mcp`, tag v7.0.0-rc.3) has one local change in `build.gradle`: the Java 21 toolchain is replaced by `options.release = 21` so it builds with JDK 25. Keep that change when rebuilding.
- Ghidra project: `ghidra/K5IIs.gpr`, program `fwdc218b_dec.bin`. The project embeds firmware bytes and is git-ignored.
- AI integration (`.cursor/mcp.json` → `bridge-mcp-ghidra` → `127.0.0.1:8089`). Use one of:
  - Headless: `tools/ghidra-mcp-headless.sh`
  - GUI: run `ghidraRun`, open the project, enable GhidraMCPPlugin under `File > Configure > Utility`
  - The two cannot open the same project at once (project lock).
- Re-import and analyse (about 30 minutes):

```sh
# Main FR80 firmware (about 25 minutes on macOS)
GHIDRA_HEADLESS_MAXMEM=8G $GHIDRA_HOME/support/analyzeHeadless ghidra K5IIs \
  -import fw/fwdc218b_dec.bin -overwrite -loader BinaryLoader -loader-baseAddr 0x10000000 \
  -processor fr81:BE:16:default -cspec fcc911 -scriptPath tools/ghidra_scripts \
  -preScript SeedFunctions.java notes/seed_functions.txt \
  -postScript SetupK5MemoryAndNames.java tools/names.tsv \
  -postScript ReportStats.java ghidra/report_dig.txt -analysisTimeoutPerFile 7200

# Sub-CPU FM3 ARM Cortex-M3 firmware (about 1 minute)
GHIDRA_HEADLESS_MAXMEM=4G $GHIDRA_HOME/support/analyzeHeadless ghidra K5IIs_SubCPU \
  -import fw/subcpu_arm.bin -overwrite -loader BinaryLoader -loader-baseAddr 0x00000000 \
  -processor ARM:LE:32:Cortex -analysisTimeoutPerFile 1200
```
