English | [简体中文](lens-and-body-ipc.zh-CN.md)

# Body-CPU Dispatch Tables, K-Mount Lens Protocol & `KB541ADJ.CSV` Schema

> Provenance: static analysis of `fw/fwdc218b_dec.bin` and `fw/bodycpu_fr.bin` (disassembly, pointer-table verification via `K5BodyCpuHarness --disasm`, and format-string extraction). Not verified on physical hardware.

## 1. Correction: `0x000EC658` vs Real Body-CPU Dispatch Tables

Disassembling `0x0008FC1E..0x0008FE02` via `K5BodyCpuHarness --disasm` showed that Body-CPU table `0x000EC658` (60 entries) is **not** the IPC command dispatch table; its handlers (`0x0008FBE0..0x0008FFC4`) perform 3×3 neighborhood `uint16_t` averaging (`>> 3`) against a center cell (spatial filter / metering / AF array routine).

Full ROM pointer-table scanning identified the **real** code-prologue dispatch tables in `fw/bodycpu_fr.bin`:

| Table Addr | Entries | Unique | Prologue Hits | Sample Targets |
| --- | --- | --- | --- | --- |
| `0x000EF0B0` | 40 | 26 | 15/16 | `0x0009A4F8..` |
| `0x000F0B0C` | 22 | 22 | **16/16** | `0x000BB71E`, `0x000BB742`, `0x000BB766`, `0x000BB7FC`.. |
| `0x000F5FA4` | **342** | 258 | **16/16** | `0x000D6EEC..` (main Body-CPU state / command / event dispatch) |
| `0x000EE620` | 23 | 14 | 7/16 | `0x00093BCA..` |
| `0x000EEC78` | 24 | 14 | 7/16 | `0x00097644..` |

On the FR80 side, `body_ipc_send` (`0x1049D3EA`) remains confirmed with 61 wrappers (`0x1049C11A..0x1049CBAE`, group headers `0x1077F418`: `0x80..0x88, 0x90..0x95, 0x99`; `(subcmd, wire_len)` table `0x1077F43A`: `0x00..0x3B`).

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
