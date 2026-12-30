English | [简体中文](subcpu-arm.zh-CN.md)

# ARM Cortex-M3 Sub-CPU (`fw/subcpu_arm.bin`, Fujitsu FM3)

The [composition tests](lens-correction.md) share 18 synthetic packet pairs between the FR and ARM emulators to check command `05`, axis reversal, clamping and a later `5B` status.

## 1. Triple-CPU Architecture (Corrected)

Cross-checking the three firmware sections of `fw/fwdc218b.bin` against the real-camera backup sizes clarifies the K-5 IIs processor topology:

| Section | File / Backup | Size | Architecture | Role |
| --- | --- | --- | --- | --- |
| D | `FWDC218D.BIN` (`0x000000–0x9FFFFF`, `KB541DSP.BIN`) | 10 MiB | Fujitsu FR80/FR81 (BE, base `0x10000000`) | Main DSP / SoC: image pipeline, GUI, SD, USB, LiveView, factory script |
| C | `FWDC218C.BIN` (`0xA00000–0xA7FFFF`, `KB541CPU.BIN`) | 512 KiB | Big-endian MCU (reset vector `0x0008B55C` at `0x7FFFC`, magic `OIOSMUO`) | **Body Control CPU** (`CPU VER`); `0x10000–0x6FFFF` matches `KB541CPU.BIN` 100.00%, `0x78000–0x7BFFF` is the 16 KiB `KB541CPU.ADJ` calibration region |
| S | `FWDC218S.BIN` (`0xA80000–0xABFFFF`, `fw/subcpu_arm.bin`) | 256 KiB | **Fujitsu FM3 (`MB9BFxxx`, ARM Cortex-M3 LE Thumb-2, base `0x00000000`)** | **SR / Astrotracer / Electronic-Level / Dust-Removal Sub-CPU** (reused `KB536-CPU` codebase) |

These are complete file ranges. See the [container layout](memory-map.md) for the ranges processed by the tool.

`KB541CPU.BIN` is **not** the ARM sub-CPU; it is Section C (the 512 KiB Body Control CPU). Only `0x00080–0x000FF` (128 bytes) and `0x78160–0x7A94B` (live calibration inside `KB541CPU.ADJ`) differ between the official Section C image and a live `KB541CPU.BIN` dump.

## 2. MCU Identification & Memory Map

- **MCU family**: Fujitsu FM3 (`MB9BFxxx`), ARM Cortex-M3, little-endian Thumb-2.
- **Evidence**:
  - Clock init (`0x00012D0C`) writes `SCM_CTL`/`SCM_STR` at `0x40010000`, unlocks `HW_WDT` (`0x40011C00`) with `0x1ACCE551`, and unlocks `CR_TRIM` (`0x4002E000`) with `0x1ACCE554`.
  - IRQ vector table (`0x00000000`, initial SP `0x200037B8`, reset `0x00000231`) matches the FM3 layout exactly:
    - `IRQ4` (`0x0E882`): `EXINT0_7`
    - `IRQ5` (`0x0E888`): `EXINT8_15`
    - `IRQ6` (`0x0ED32`): `DTIM / QPRC`
    - `IRQ7..22` (`0x1046C..0x1053E`, stride `0x0E`): `MFS0..MFS7` RX/TX
    - `IRQ25..27` (`0x0F3DC/0x0F48C/0x0F53C`, stride `0xB0`): `ADC0/1/2`
    - `IRQ31` (`0x11740`): `BT0_7` (Base Timer)
  - Disassembly from `0xAC8C` identifies the words `4000F025` at `0xACA8` and `4000F020` at `0xAD74` as conditional Thumb-2 `BIC` instructions clearing the sign bit. `0xAC64` holds a single-precision literal loaded at `0xAAA2`.

| Peripheral | Base Address | Observed Role |
| --- | --- | --- |
| `CRG` | `0x40010000` | Main oscillator, PLL, bus prescalers |
| `HW_WDT` | `0x40011000` / `0x40011C00` | Hardware watchdog (magic `0x1ACCE551`) |
| `DTIM` | `0x40015000` | Dual timer |
| `MFT0` | `0x40020000` | Multi-function timer (SR motor PWM) |
| `BT0–BT9` | `0x40025000` | Base timers (`BT0/BT3/BT8/BT9`, `BTSEL` `0x40025FFC`) |
| `ADC0` | `0x40027000` | Gyro / Hall / thermistor ADC |
| `CR_TRIM` | `0x4002E000` | CR oscillator trim (magic `0x1ACCE554`) |
| `EXTI` / `INTREQ` | `0x40030000` / `0x40031000` | External interrupts & handshake |
| `GPIO` | `0x40033000` | `PDIR4` `0x40033310` (T100 rev), MSHS pins (`0x40033314` b2/b6, `0x40033401` b7) |
| `MFS4` | `0x40038400` | Serial/CSIO DSP↔SR IPC (`TDR/RDR` `0x40038408`, `SSR.RDRF` `0x40038405` b2) |

### Flash layout (`fw/subcpu_arm.bin`, 256 KiB)

| Range | Contents |
| --- | --- |
| `0x00000–0x15AB3` | Vector table, code, rodata, embedded `__func__` names (`0x14C94–0x159CD`) |
| `0x15AB4–0x15AE3` | Three runtime RAM initialization descriptors |
| `0x15AE4–0x1614F` | Compressed RAM initializer including trailing alignment |
| `0x16150–0x2FFFF` | Erased `0xFF` padding |
| `0x30000–0x3050B` | Secondary **flash-update / self-programming stub** (1,292 bytes; uses `MFS4` bit-band `0x427080A4`/`0x427080A8` and RAM buffer `0x1FFFD300`) |
| `0x3050C–0x3FF7F` | Erased `0xFF` padding |
| `0x3FF80–0x3FF8F` | Container trailer identifier and padding |
| `0x3FF90–0x3FFFF` | Copyright trailer (`PENTAX K-5 II s`) |

SRAM spans the Cortex-M3 `0x20000000` boundary (ten calibration blocks start between `0x1FFFD170` and `0x1FFFD2F4`, with initial SP `0x200037B8`).

## 3. Boot Flow & Subsystems

Vector `0x231` selects the Thumb code at `0x230`. After clock setup at `0x12D0C`, `0x12C → 0x134` uses the three records at `0x15AB4` to expand 4,484 bytes at `0x1FFFC000`, copy 1,292 bytes to `0x20003800` and zero 26,164 bytes in `[0x1FFFD184,0x200037B8)`. The [reset test](../tests/test_emulate_subcpu.py) compares two RAM prefills at `0x210`. The [three-CPU run](composition-link.md) continues into the loop, timer interrupts and axis readback.

- **Startup (`0x00013118`, `main`)**: initializes GPIO/serial/ADC, prints `KB536-CPU. FW-Ver %02d.%02d.%02d.%02d` (version getters `0x12BDC..0x12BE8` return `01, 07, 18, 10` matching main header BCD `01 07 18 10`!), prints `SystemClock %dMHz.`, checks timer and `T100 ver` (`(PDIR4 & 0x3C) >> 2` via `0x0000E820`), executes `FirstDspCommunication` (`0x00001000`), initializes SR (`Flash_Data_Copy` `0x00008076`, 10 calibration blocks via `0x000086BC`) and AH/level (`AhService_Initialize` `0x0000D7B6`), then enters the MSHS-polled main loop.
- **Shake Reduction (SR)**: PID control (`ee_pid_k`, `ee_pid_ti`, `ee_pid_td`), gyro/hall offsets (`ee_gyro0`, `ee_hall0`), PWM limits (`ee_is_pwmmax`), `SR Centering ON/OFF`, and factory test commands (`SrService_SrTestProcess`).
- **Dust Removal (DR)**: emits `DUST-0 end.` / `DUST-1 end.` debug strings.
- **Electronic Level & Astrotracer (`AhService_*`)**: I2C accelerometer (`Acc init OK.(DeviceID %2X)`), GPS tracking (`GPS DATA FULL.`, `%02X:Calc Astor trace data.`), single-precision trajectory calculations beginning at `0xAA0C`.
- **Self-update (`UserFirmUpEntry`, `0x0000164C`)**: triggered by IPC command `0x7F`; waits on MSHS, reads 16-byte header, and jumps to RAM stub (`0x20003C10`).

## 4. Body FR ↔ FM3 IPC protocol (`0x00001000`, `0x000009E2`)

- **Transport**: 16-byte fixed CSIO/SPI frames over `MFS4` (`0x40038408`), gated by `MSHS` handshake GPIO lines (`0x40033314` b2/b6, `0x40033401` b7). `FUN_000009E2` transmits 16 bytes, asserts handshake (`0x0E82E(1)`), then reads 16 reply bytes.
- **Command dispatch table (`0x00014BD4`, 23 entries, stride 8, terminated by `-1`)**:

| Cmd | Handler | Notes |
| --- | --- | --- |
| `0x01`–`0x04` | `0x010A0`–`0x01318` | Core SR/status exchange |
| `0x05` | `0x0DE7C` | `AhService` (level / accelerometer / Astrotracer) |
| `0x06` | `0x018AC` | Control command |
| `0x10`, `0x1F` | `0x0132E`, `0x0197E` | Mode / 11 calibration groups via `0x94A8` |
| `0x4E` | `0x00CA0` | `ReplyCpuInfo` |
| `0x59` | `0x00EEC` | `CameraBasicInfo` (builds `0x59`-prefixed 16B status frame via `0x00D48`) |
| `0x5B` | `0x00FBE` | Status / telemetry |
| `0x60`, `0x61`, `0x73`, `0x7D` | `0x01362`–`0x0191C` | SR / system control |
| `0x7F` | `0x0164C` | `UserFirmUpEntry` (enters RAM flash-update flow) |
| `0x80`, `0x87` | `0x0182C`, `0x01976` | Factory / debug control |
| `0x94` | `0x0197A` | `CMD:94h` SR test |
| `0x95`, `0x9A` | `0x093D8`, `0x09A58` | SR adjust (`SR-ADJUST 0–9`) |
| `0x99` | `0x0A1EE` | Memory / RAM access (`MEM C to D` / `MEM D to C`) |
| `0x9C` | `0x09CA4` | `CMD:9Ch(Write)` SR parameter write |

## 5. Verification

Verified statically via Ghidra 12.2 (`ARM:LE:32:Cortex`, `subcpu_arm.bin`) and dynamically in Unicorn (`UC_ARCH_ARM | UC_MODE_THUMB`):

```bash
.venv/bin/python tools/emulate_subcpu.py
.venv/bin/pytest tests/test_emulate_subcpu.py tests/test_composition_link.py -v
```

Dynamic results (no real hardware):
- `probe_version()` → `(0x01, 0x07, 0x18, 0x10)` (matches firmware header BCD)
- `probe_calib_blocks()` → 10 valid SRAM pointers (`0x1FFFD170–0x1FFFD2F4`) + NULL for index 10
- `probe_t100_hw_ver()` → matches `(PDIR4 & 0x3C) >> 2`
- `probe_mfs4_txrx()` → exact 16-byte TX and RX wire transfer verified
- `probe_astro_constants()` → **X = `0.932 µm/LSB` (`5.129 LSB/px`, Q8 = `1313`)**, **Y = `0.921 µm/LSB` (`5.190 LSB/px`, Q8 = `1329`)**; AstroTracer `0x0AC64` uses **solar day `2π/86400`** (systematic **`−0.2731%` under-tracking**).

## 6. Pixel Shift (RRS) Feasibility & Confirmed FM3 Bugs (Track S4)

- **4-frame Pixel Shift Super-Resolution (RRS)**: physically feasible (`~0.19 px/LSB` resolution) by writing static Q8 targets `1313`/`1329` to `0x1FFFCFF0`/`F4`/`D070` via `cmd=0x61` (`MEM D to C`).
- **Astro-dithering**: directly achievable via `cmd=0x05` (±24 steps, ~13 px/step).
- **AstroTracer 300 s cap & bugs**: cap enforced on FM3 (`0x0AC3E`/`0x03ED2`/`0x04026`). Live Unicorn execution of `0x0AA0C` + `0x03EAC`/`0x03F0C` further revealed that `table[0] == (0, 0, 0)` (`t = 0.0 s`) while stock playback indexes `table[sec - 1]`, leaving the sensor **completely stationary for the first `2.000 s`** (`0..1999 ms`) of every exposure and stepping at 1 Hz with a 1–2 s lag (**S4-B4**). All 5 bugs (**S4-B1..B5**) are fixed by default in [`mods/bugfix`](../docs/mods/bugfix.md) (including the `0x016200` sub-second Q8 linear interpolator) and verified live via `.venv/bin/python tools/emulate_subcpu.py --verify-astro-patched`; full details in [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md).

Symbol table: [subcpu-names.tsv](subcpu-names.tsv).
