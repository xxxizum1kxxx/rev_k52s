English | [简体中文](rtos-and-boot.zh-CN.md)

# RTOS, syscalls, and triple-CPU boot architecture

> Provenance: static analysis of `fw/fwdc218b_dec.bin`, `fw/fwdc218b_full_dec.bin`, and `fw/subcpu_arm.bin` (disassembly, byte scans, and FrEmulator checks). No claims are made from real-camera execution.

## 1. Triple-CPU boot overview

The K-5 IIs 1.07 firmware container (`fwdc218b.bin`, `0xAC0000` bytes) bundles three separate processors:

| Section | Container range | Target CPU | Base / entry | Role |
| --- | --- | --- | --- | --- |
| D | `0x000000–0x9FFFFF` (10 MiB) | Fujitsu FR80 / FR81 | `0x10000000` | Main SoC (UI, filesystem, image pipeline, USB, script/autorun, brokers) |
| C | `0xA00000–0xA7FFFF` (512 KiB) | Fujitsu FR family `MB91Fxxx` (`OIOSMUO`, BE) | Base `0x00080000`, `TBR` `0x000FFC00`, Reset `0x0008B55C` (`SP = 0x0003FFFC`) | Power, shutter/aperture/mirror, AF body commands, lens/body IPC; `0x000F8000–0x000FBFFF` (`0x78000–0x7BFFF`) is `KB541CPU.ADJ` |
| S | `0xA80000–0xABFFFF` (256 KiB) | Fujitsu FM3 `MB9BFxxx` (ARM Cortex-M3 LE Thumb-2) | SP `0x200037B8`, Reset `0x00000231` | Shake Reduction (SR), dust removal, electronic level, Astrotracer ([subcpu-arm.md](subcpu-arm.md)) |

These are the complete image extents including headers or trailers. The tool processes D and C starting at `+0x100` and S through `0xABFF7F`. See [Body startup](bodycpu-fr.md) for the three regions copied into RAM.

### Main CPU (FR80) hardware reset & boot dispatch

At hardware reset, `TBR` (`0x10001C00`, referenced from `0x100F04B6` and `0x100F24D0`) jumps to **`0x100F04AE`**, which sets the early SRAM stack (`LDI:32 #0x6A017000, R15`), installs `TBR = 0x10001C00` (256 valid vectors, 51 unique ISRs), and calls early init routines `0x100F0000` and `0x100F00C4`.

Higher-level startup runs `Boot_run` (`0x105E5878`) → `Boot_dispatch` (`0x105E5B58`), classifying startup via `Boot_classify` (`0x105E815A`) and routing through:
- `Boot_is_normal_poweron` (`0x105E8C74`)
- `Boot_special_poweron` (`0x105E81D8`)
- `Boot_abnormal_poweron` (`0x105E82B2`)
- `Boot_try_script_mode` (`0x105E49FA`) → checks `ScriptMode_check_enabled` (`0x1060C076`)
- `Boot_try_dev_menu_keys` (`0x105E4A1E`) → `keys_dev_menu_combo` (`0x1060C09E`)
- `Boot_try_autorun` (`0x105E4A42`) → `AutoTest_load_autorun` (`0x1060940E`)

### Singleton initialization hub (`0x104825D8`)

A central init routine at `0x104825D8..0x10482804` lazily fetches **21 subsystem singletons** and invokes each object's virtual init slot (`vtable+0x68` / `+0x04` pattern, arg `R5=0`):

| Call site | Singleton getter | Notes |
| --- | --- | --- |
| `0x104825DC` | `0x10596296` | Core subsystem |
| `0x104825F8` | `0x1048A18C` | Settings / state area |
| `0x10482612` | `0x1048F030` | Settings / state area |
| `0x1048262C` | `0x104A8A1E` | Sys/config area |
| `0x10482646` | `0x1049319E` | Settings / state area |
| `0x10482660` | `0x1058EFB4` | **`FileSystem_instance`** |
| `0x1048267A` | `0x104921FA` | Settings / state area |
| `0x10482694` | `0x104BB746` | Hardware / peripheral manager |
| `0x104826AE` | `0x1055DD44` | Media / capture manager |
| `0x104826C8` | `0x1061B538` | UI / OSD service |
| `0x104826E2` | `0x104B012A` | Peripheral / camera control |
| `0x104826FC` | `0x104B70BA` | Input / key manager |
| `0x10482716` | `0x104B8812` | Input / dial / switch manager |
| `0x10482730` | `0x105CD10E` | **`InternalCmdBroker_instance`** |
| `0x1048274A` | `0x105CC2B4` | Command / broker companion |
| `0x10482764` | `0x105D1BA8` | Command / broker companion |
| `0x1048277E` | `0x10615B0C` | Service / debug menu companion |
| `0x10482798` | `0x105D44D6` | Command handler manager |
| `0x104827B2` | `0x1061CCDC` | UI / debug service |
| `0x104827CC` | `0x1036C9E6` | Playback / GUI manager |
| `0x104827E6` | `0x1063F9BE` | Late subsystem init |

## 2. Task scheduling and system calls

`tools/fremu/build.sh --boot-probe` runs from reset into the kernel and stops at the SD reset poll after all 60 workers have executed. See the [scheduler experiment](rtos-scheduling.md) and [kernel tables and callers](board-test-and-mmio.md).

Vector slot `0x10001EFC` points to `0x100F9442`. The caller loads R12 with the service address and executes `INT #0x40`. The dispatcher saves context and calls via R12 at `0x100F94A8`. After `RETI` at `0x100F94FC` a request at byte `0x44` can trigger a task switch through vector `0x3F`. Clock vector `0x18` reaches `0x100FDD0C` through `0x106CB238`. The probe exercises carry between the two 32-bit halves of the clock.

`fw/fwdc218b_dec.bin` contains 360 occurrences of `1F 40`, 168 aligned on halfword boundaries. Pairing with `LDI:32 #entry,R12` and checking intervening instructions gives 110 sites and 50 destinations. The load is adjacent in 102 cases, followed by `EXTSH R4` in seven and by `A2B8 8B84` in one. The earlier scan also counted `0x1025C336` and `0x1045E8B2`. Both are immediate data inside `LDI:20 #0x1F40,R6`. A preceding `CALL:D` had already consumed the R12 target.

## 3. Heap and runtime library (`0x101F55xx`)

`op_new` and `op_new_array` call `0x101F52B4` with the manager, byte count and index 4 (pool ID 5). Deletion uses `0x101F52FC` to find the owning pool by address. `0x101F53B0` copies eight 16-byte descriptors from `0x106F1D90`. Each holds attributes, size, base and granularity. Stock pool 8 spans `[0x6A017000, 0x6A030000)`.

| Address | Symbol | Role |
| --- | --- | --- |
| `0x101F55AE` | `op_new` | C++ scalar `operator new` |
| `0x101F55CE` | `op_delete` | C++ scalar `operator delete` |
| `0x101F55F0` | `op_new_array` | C++ `operator new[]` |
| `0x101F5610` | `op_delete_array` | C++ `operator delete[]` |
| `0x106EEA1A` | `sprintf` | Standard formatted print (verified in FrEmulator hook PoC) |
| `0x106EED9E` | `strcmp` | Standard string compare |

## 4. Logging & diagnostics strings

Plain ASCII RTOS panic/assert markers (`KERNEL`, `uITRON`, `FATAL`, `ASSERT`, `PANIC`, `WATCHDOG`, `EXCEPTION`, `TASK`) have **0** matches in `fw/fwdc218b_dec.bin`. Instead, the firmware exposes diagnostics through:
- `TEST MODE` screens (`0x1060Cxxx–0x10615xxx`) and `CAMERA LOG DISP` (`0x10618A78`, [camera-logs-and-adj.md](camera-logs-and-adj.md))
- `SYSPARAM.TXT` runtime flags ([sysparam.md](sysparam.md))
- `AUTORUN.541` scripting (`0x1060925A–0x1060BC24`, [autorun.md](autorun.md))
