English | [简体中文](rtos-and-boot.zh-CN.md)

# RTOS, syscalls, and triple-CPU boot architecture

> Provenance: static analysis of `fw/fwdc218b_dec.bin`, `fw/fwdc218b_full_dec.bin`, and `fw/subcpu_arm.bin` (disassembly, byte scans, and FrEmulator checks). No claims are made from real-camera execution.

## 1. Triple-CPU boot overview

The K-5 IIs 1.07 firmware container (`fwdc218b.bin`, `0xAC0000` bytes) bundles three separate processors:

| Section | Container range | Target CPU | Base / entry | Role |
| --- | --- | --- | --- | --- |
| D | `0x000100–0x9FFFFF` (10 MB) | Fujitsu FR80 / FR81 | `0x10000000` | Main SoC (UI, filesystem, image pipeline, USB, script/autorun, brokers) |
| C | `0xA00100–0xA7FFFF` (512 KB) | Fujitsu FR family `MB91Fxxx` (`OIOSMUO`, BE) | Base `0x00080000`, `TBR` `0x000FFC00`, Reset `0x0008B55C` (`SP = 0x0003FFFC`) | Power, shutter/aperture/mirror, AF body commands, lens/body IPC; `0x000F8000–0x000FBFFF` (`0x78000–0x7BFFF`) is `KB541CPU.ADJ` |
| S | `0xA80000–0xABFF7F` (256 KB) | Fujitsu FM3 `MB9BFxxx` (ARM Cortex-M3 LE Thumb-2) | SP `0x200037B8`, Reset `0x00000231` | Shake Reduction (SR), dust removal, electronic level, Astrotracer ([subcpu-arm.md](subcpu-arm.md)) |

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

## 2. μITRON RTOS syscalls (`INT #0x40`)

Earlier notes incorrectly claimed the firmware does not use `INT #0x40`. In fact, FR80 uses the standard **Fujitsu μITRON trap pattern**:

```text
LDI:32  #<kernel_entry>, R12    ; 9F 8C xx xx xx xx
INT     #0x40                   ; 1F 40  -> TBR[0xBF] (0x10001EFC) -> 0x100F9442
```

Scanning `fw/fwdc218b_dec.bin` (`0x10000000–0x109FFFFF`, forward `LDI:32 R12, imm32` opcode scan allowing up to 3 setup halfwords before `1F 40`) yields:
- **165** raw `0x1F40` halfwords (includes some non-code data hits),
- **112** genuine `LDI:32 R12, 0x10xxxxxx` + `INT #0x40` sites,
- **50** unique core kernel entries in `0x100F924E..0x100FDD0C` (49 begin with `ST RP, @-R15`; `0x100FDA88` begins with `LDI:32`). All 50 are listed as `uitron_kern_*` in [k5iis_107_stubs.h](k5iis_107_stubs.h).
- The RTOS wrapper cluster lives in `0x101F4B00–0x101F5A00` (right below the `0x10200000` application boundary).

### Confirmed wrapper functions

| Wrapper address | Kernel entry | Identified role | Evidence |
| --- | --- | --- | --- |
| `0x101F4E18` | `0x100FAD28` | `set_flg` (event flag set) | Syscall pattern + callers |
| `0x101F4E30` | `0x100F9F20` | `clr_flg` (event flag clear) | Syscall pattern + callers |
| `0x101F4E50` | (calls `wai_flg` path) | Event-flag wait helper | Disassembly inspection |
| `0x101F5510` | `0x100FBFE4` | `mutex_lock` (semaphore/mutex acquire) | Paired with `0x101F5524` across firmware |
| `0x101F5524` | `0x100FC500` | `mutex_unlock` (semaphore/mutex release) | Paired with `0x101F5510` across firmware |
| `0x101F5780` | `0x100FA2B8` | `sleep_ms` (`dly_tsk` equivalent) | Single-arg millisecond delay |

### Frequently inlined kernel entries (outside `0x101F4B00–0x101F5A00`)

| Kernel entry | Site count | Notable call sites |
| --- | --- | --- |
| `0x100FCBA8` | 26 | `0x101F587A`, `0x101F58A2`, `0x104C2588..0x104D8094`, `0x1052A5D8..0x1052F9F4`, `0x1062C740/7A`, `0x106BA8C8/A7E` |
| `0x100FCF08` | 12 | `0x103B0E6C/90`, `0x104A8992`, `0x104D28B6/E5C`, `0x1050F25A/82`, `0x1065B56C/906`, `0x106A6816/BE2`, `0x106B205C` |
| `0x100FA64C` | 11 | `0x104C2572..0x104D801E`, `0x1052A5C2..0x1052F928`, `0x1062C726`, `0x106BA8AC` |
| `0x100FC2C4` | 4 | `0x101F4E82/94`, `0x101F4ED8/EA` |
| `0x100F9356` | 3 | `0x100F96A8`, `0x101F5962`, `0x10481D58` |
| `0x100F9A10` | 3 | `0x101F53EE`, `0x101F5454`, `0x1055FDEA` |

Note: `0x100FA64C` and `0x100FCBA8` are frequently paired around shared capture/SR state (11 pairs in the same functions), consistent with critical-section or lock/unlock primitives. For the complete 50-entry μITRON 4.0 classification (`acre_tsk` 28 task creation sites, `sem`/`flg`/`mbx`/`dtq`/`mpf`/`cyc`) and `BOARD TEST` peripheral map, see [board-test-and-mmio.md](board-test-and-mmio.md).

## 3. Heap and runtime library (`0x101F55xx`)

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
