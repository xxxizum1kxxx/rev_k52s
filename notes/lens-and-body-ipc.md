English | [简体中文](lens-and-body-ipc.zh-CN.md)

# Body-CPU Dispatch Tables, K-Mount Lens Protocol & `KB541ADJ.CSV` Schema

> Provenance: FR and ARM emulation in section 5, plus static analysis of `fw/fwdc218b_dec.bin` and `fw/bodycpu_fr.bin` (disassembly, pointer-table verification via `K5BodyCpuHarness --disasm`, and format-string extraction). Not verified on physical hardware.

## 1. Correction: `0x000EC658` vs Real Body-CPU Dispatch Tables

Disassembling `0x0008FC1E..0x0008FE02` via `K5BodyCpuHarness --disasm` showed that Body-CPU table `0x000EC658` (60 entries) is **not** the IPC command dispatch table; its handlers (`0x0008FBE0..0x0008FFC4`) perform 3×3 neighborhood `uint16_t` averaging (`>> 3`) against a center cell (spatial filter / metering / AF array routine).

Full ROM pointer-table scanning identified the **real** code-prologue dispatch tables in `fw/bodycpu_fr.bin`:

| Table Addr | Entries | Unique | Prologue Hits | Sample Targets |
| --- | --- | --- | --- | --- |
| `0x000EF0B0` | 40 | 26 | 15/16 | `0x0009A4F8..` |
| `0x000F0B0C` | 22 | 22 | **16/16** | `0x000BB71E`, `0x000BB742`, `0x000BB766`, `0x000BB7FC`.. |
| `0x000F5FA4` | **342** | 258 | **16/16** | `0x000D6EEC..` (contiguous pointer run across 21 tables) |
| `0x000EE620` | 23 | 14 | 7/16 | `0x00093BCA..` |
| `0x000EEC78` | 24 | 14 | 7/16 | `0x00097644..` |

The [Body-CPU message tables](bodycpu-fr.md) cover 101 wrappers of `body_ipc_send` (`0x1049D3EA`), 100 subcommands (`R7=00..63`) and two 17-entry header tables. FrEmulator executes both the 61 absolute references and 40 relative calls. Four additional wrappers use direct headers.

On the Body-CPU side, `0x000F5FA4` (called from `0x000D6AD0` and `0x000D6C96`) is refined by Wave 3 Track W3-D: it is actually **21 separate contiguous ROM jump tables**, where the K-mount lens serial dispatcher spans only `0x00..0x3F` (sharpening **Bug S4-B7** — indices `0x40..0xFF` jump straight into unrelated state-machine tables). `0x000EF804` is two back-to-back 256-entry framing tables: **`0x000EF804`** (TX builders) and **`0x000EFC04`** (RX ack handlers). Open-bus `0xFF` timeouts collide with valid `0x00` replies (**Bug S4-B8**).

## 2. Built-in `KB541ADJ.CSV` / `KB541TST.CSV` Text Schema

FR80 contains built-in converters (`0x1061708A` reading CSV into a `0x4000`-byte `KB541CPU.ADJ` image, invoked from `0x10610122` / `0x10610200` / `0x106102DE` / `0x106103BC`):
- File names: `C:\KB%03dADJ.CSV` (`0x107A0338`), `C:\KB%03dTST.CSV` (`0x107A0358`).
- Header lines (`0x107A11E8`, `0x107A1244`):
  ```text
  ";        00   01   02   03   04 ...
  ";        ----------------------...
  ```
- Data rows (`0x107A12A0`, `0x107A12AC`, `0x107A12B4`):
  ```text
  ":%04X", "%02X","%02X",...,"%02X"\r\n
  ```
  Each row encodes 16 bytes at hex address `%04X`. The token `"**"` (`0x107A1338`) acts as a skip/wildcard marker for masked bytes.
- Parser error strings (`0x107A149C..0x107A14DC`): `Data Over...%d`, `Data Error...`, `Read Error...`, `Open Error...`, `File Not Found ...`.

## 3. K-Mount Lens EEPROM, Check & Firmware Update Protocol

| Feature / File | FR80 Address | Strings / Format |
| --- | --- | --- |
| `LENS COM CHECK` | `0x10612072` | UI menu entry testing Body-CPU ↔ lens mount serial bus (`0x107A0800..0x107A0850`) |
| `LENSEEP.LNS` / `BACKUP.LNS` | `0x10610DC2`, `0x10610E7C` → `0x10616406` / `0x106168C6` | `LENSROM_STORE` dumps EEPROM; `LENSROM_LOAD` first backs up to `C:\BACKUP.LNS`, then writes & verifies `Verify Address:%04X` / `Error  Address:%04X` / `R:%02X != W:%02X` |
| Lens hex dump format | `0x1061763A..0x10617716` | Header `ADDR : +0 +1 +2 +3 +4 +5 +6 +7 +8 +9 +A +B +C +D +E +F\r\n`, rows `%04X :` + ` %02X` |
| `LENSCPU.bin` updater | `0x1060DAB4` / `0x1061975C` | `===LENS CPU F/W  UPDATE===` (`UPDATING`, `COMPLETE`, `VERIFY ERROR`, `POWER OFF`) |
| `VLENS CTRL` | `0x1060D5A6` | Virtual lens control test mode (`0x1079FAC0`) |
| Bonus: GPS updater | `0x1061999C` | `====  GPS F/W UPDATE  ====` (O-GPS1 accessory firmware update path) |
| Lens telemetry tags | `0x104FD4B4..0x104FD5BC` | `[LENS KIND]`, `[LENS NO.]`, `[LC0]`, `[LC2]`, `[LC8]` in `(DebugMapper)` |

## 4. Wave 3: Bidirectional IPC, SAFOX X `COLOR CORT` & Bracketing

- **FR80 RX dispatcher (`0x1049513A`, `0x1077C5EA` → `0x1077EB74`)**: 27 bounds-checked entries (`< 0x1B`), incl. `0x56` (`'V'`, 4 B → `SetICcdOffsetInformationData`), `0x57` (`'W'`, 5 B → `SetAfPintShiftInformationData`), `0x58` (`'X'`, 2 B → `SetPowerOnInformationData`). All 3 FR80 wrappers `0x22/0x23/0x26` (`0x1049C72E/760/7F2`) have 0 static callers.
- **SAFOX X Runtime Tungsten/Fluorescent AF Shift (`COLOR CORT`)**: Solved on **Body-CPU `0x000E5EE6..0x000E6124`** (not FR80) — 5-segment continuous piecewise-linear curve (peak `54 µm @ av=5`, `90 µm @ av=8`), converted via `0x000E6444` and subtracted live from the selected AF-point defocus `*(int16_t*)0x34F14` (`0x34F16[11]`).
- **`TEST MODE` Flag ID Correction (`JMP:D` delay slot @ `0x1060FD58`)**: **`SR_BULB = 0x1C`** (`0x106111E4 → idx 0x0F`), **`DIS_AF_F28 = 0x1D`** (`0x1061126A → idx 0x11`), **`ONLY_AF_F28 = 0x1E`** (`0x106112EA → idx 0x12`) in 19-entry table `0x1077F6DC`.
- **Exposure Bracketing (`0x1045B320`, `0x1039BAE0`)**: EV step `id=0x06/0x07` (`0..8 → 0.0..2.0 EV`), count `id=0x4A` (`2, 3, 5`), 2-shot dir `id=0x4B` (`+/-`).

On the FR80 SAFOX X AF side (Wave 2.5): `0x10494C42` (`IccdPint4B`) and `0x10494C9E` (`PintShift5B`) are clean lock-assisted double-buffer getters (`R11` is populated in the `BEQ:D` delay slot — no uninitialized-register bug). Their writers (`0x10495CE8`/`0x10495D42`/`0x10495D9C`) exhibit a lock-collision quirk: on reader contention they invoke `assert(...)` and fall straight through to overwrite the contested buffer. See [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md) (incl. **W3D-B1..B6**).

## 5. Lens, composition and AF round trips

[Lens correction and composition](lens-correction.md) follows full and compact `46` packets, `5B` status, the 16-byte profile and 780 grid commands. The [Body-CPU checks](bodycpu-fr.md) exercise AF requests `85/13` and `85/14`, the `57` report and defocus conversion. [File checks](still-raw-storage.md) compare the original bytes with MakerNote readback.
