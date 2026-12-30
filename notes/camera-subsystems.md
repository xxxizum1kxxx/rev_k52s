English | [简体中文](camera-subsystems.zh-CN.md)

# Camera subsystems and command brokers

> Provenance: static analysis of `fw/fwdc218b_dec.bin` (disassembly, jump-table dumps, and xref counts) plus FrEmulator verification for settings, IPC and the `AUTORUN.541` handshake. No claims are made from real-camera execution.

## 1. Central settings store & EEPROM commit

| Address | Role | Notes |
| --- | --- | --- |
| `0x1048E586` | `settings_set` | Updates the local and shared copies via `0x10488C38` (banked) or `0x10488494` (flat) |
| `0x1048E68A` | `settings_get` | Reads the local copy via `0x10488D2A` (banked) or `0x104884EA` (flat) |
| `0x1048D0B8` | `settings_tx_begin` | Compares `0x1994` bytes and returns 1 if the copies differ, otherwise 0 |
| `0x1048D0DC` | `settings_tx_end` | Refreshes the local copy from the shared copy |
| `0x1048BD74` | `settings_commit` | Persists dirty settings to EEPROM/flash |
| `0x10483F04..0x10483FF8` | `flags_*` | Accessors for `DEBUG_MODE`, `CFDOOR_OPEN`, `SCRIPT_EN_MODE`, `SW_DEBUG_MENU` |
| `0x10615F40..0x1061618C` | `SysFlags_*` | High-level persistent flag setters + `SysFlags_commit` (`0x1061618C`) |

Local storage starts at `store+0x14` and shared storage at `*(store+0x0C)`. Profile `FF` selects the current byte at `store+0x19A8`. For keys `00..FF`, `0x1048F936` reads the bank halfword at `0x1077AF5C + 14 × id + 2 × profile`. The resulting byte offset is `0x420 + 0x368 × bank + id`. Flat keys `100..1AF` have byte offset `0x108 + id − 0x100`.

[K5BodyIpcChecks](../tools/fremu/K5BodyIpcChecks.java) checks 1,792 banked reads/writes across seven profiles and 176 flat keys. Of the 256 rows, 215 preserve the profile, 26 always map to 0, eight remap only 1 to 0, and seven (keys `62..68`) map to `0,1,0,0,0,0,0`. This covers the stored [composition values](lens-correction.md). The probe runs in RAM and makes no EEPROM persistence claim.

## 2. Flash partition manager

| Address | Role | Notes |
| --- | --- | --- |
| `0x10482DE4` | `flash_read_part(mgr, part_id, dst, halfwords)` | Copies BE16 halfwords from a numbered flash partition |

Key partitions mapped to backup dumps (see [camera-logs-and-adj.md](camera-logs-and-adj.md)):
- `0x01` (`0x1000` halfwords, 8 KiB): `KB541CAM.LOG`
- `0x02`: separate service/calibration partition (`0x1061927A`)
- `0x0E, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x0C, 0x0D, 0x0A, 0x0B`: 12 × 64 KiB `KB541.ADJ` dump order (`0x10618D80..0x10618FA0`)

## 3. File system & SD entry points

- `FileSystem_instance` (`0x1058EFB4`) is registered both in the boot init hub (`0x10482660`) and inside `InternalCmdBroker` slot `0x04`/`0x05` (`0x105DA25A`).
- `FileInfo_ctor` (`0x106C11B4`), `FileInfo_dtor` (`0x106C121E`), and `fs_stat` (`0x106C1D86`) handle file queries.
- Peripheral SD entry points (`KBCHG.BIN`, `NOWAIT`, `C:\%08d.bin`/`.jpg`, `WRITE_CF_VNDR`) are detailed in [sd-file-entrypoints.md](sd-file-entrypoints.md).

## 4. Internal command broker (`0x105CCC68`)

`InternalCmdBroker_instance` (`0x105CD10E`) dispatches `(group, cmd)` pairs through `0x105CCC68`. Its registration routine (`0x105D9FEE..0x105DA410`) calls `InternalCmdBroker_register(broker, slot, handler)` (`0x105CCE7E`) — note that `R5 = slot` is loaded in the `CALL:D` delay slot:

| Handler ctor | Alloc size | Registered slot(s) | Notes |
| --- | --- | --- | --- |
| `0x105D5704` | `0x14` | `0x23` | `0x105DA03C` |
| `0x105DB412` | `0x118` | `0x1D` | `0x105DA07C` |
| `0x105D77CA` | `0x3C` | `0x10` (`obj+0`), `0x11` (`obj+8`) | `0x105DA0C6`, `0x105DA0E2` |
| `0x105D5E5E` | `0x14` | `0x16`, `0x17` | `0x105DA120`, `0x105DA130` |
| `0x105D6BD8` | `0x20` | `0x14` (`obj+4`), `0x15` (`obj+4`) | `0x105DA178`, `0x105DA192` |
| `0x105D46A4` | `0x24` | `0x1A` (`obj+4`), `0x1B` (`obj+4`) | `0x105DA1DC`, `0x105DA1F8` |
| `0x105DB134` | `0x14` | `0x13` | `0x105DA236` |
| `0x105DCC1E` | `0x10` | `0x04`, `0x05` | Holds `FileSystem_instance()+0x14` (`0x105DA25A`) |
| `0x105DAEEE` | `0x20` | `0x09` (`obj+4`) | `0x105DA2E0` |
| `0x105DADB6` | `0x10` | `0x02`, `0x03` | Holds `UsbVendorBroker+0x08/+0x0C` (`0x105DA304`) |
| `0x105DD886` | `0x1C` | `0x18`, `0x19` | `0x105DA388`, `0x105DA398` |
| `0x105E0F14` | `0x24` | `0x20`, `0x21` | `AUTORUN.541` handshake target (`0x105DA3D6`, `0x105DA3E6`; vtable `0x1079AB90`) |

Broker status → `AUTORUN.541` error map (`0x1079F498`): `0x02→0x80`, `0x04→0x81`, `0x08→0x82`, `0x10→0x83`, `0x20→0x84`.

## 5. USB / `PC VENDOR` broker (`0x105CDCDE`)

Distinct from `InternalCmdBroker`, `UsbVendorBroker_instance` (`0x105CD426`) dispatches external USB vendor commands via `0x105CDCDE`:

| Group | Command range | Jump table | Unique handlers | Notes |
| --- | --- | --- | --- | --- |
| `0x02` | `0x00–0x17` (24) | `0x10797F58` | 14 (11 default → `0x105CE148`) | Active: `0x00–0x05, 0x09, 0x0A, 0x0C, 0x14–0x17` |
| `0x03` | `0x00–0x38` (57) | `0x10797FB8` | 41 (17 default → `0x105CE148`) | Active: `0x00–0x05, 0x07–0x09, 0x0F, 0x13–0x14, 0x1B–0x25, 0x28–0x38` |
| `0x10` | `0x05` | direct | 1 | Single command |
| `0x11` | `0x40` | direct | 1 | Single command |
| other | — | — | — | Returns `0x81` |

## 6. Body-CPU IPC & state gate

- [101 wrappers of `body_ipc_send`](bodycpu-fr.md) reach `0x1049D3EA` via 61 absolute references and 40 relative calls, covering 100 subcommands.
- [AF test](debug-mode-consumers.md) uses `0x1049C792` (`R7=24`) to send `85 13 mode` for modes 0..3 and `0x1049C7C0` (`R7=25`) to send `85 14 hi lo` for the signed big-endian correction.
- **`0x1049E2F8(mgr, field_id)`** reads body/camera state fields through `vtable+0x68` (used by `AUTORUN.541` outer gate `field=2 ∈ {2,3}` and inner gate `field=0 == 1`, verified dynamically in FrEmulator).

## 7. Capture, Live View, Movie, and SR hooks

- **Release lap time**: `0x1052AE12..0x1052AFA2` averages shutter-release lap frames 2..10 (divides by 9), posts event `0x00D00027` → `half[0x6E8]`; UI consumer `0x102AA564` (calls `0x10533E56` / `0x10533E6E`) updates `R9+0x0C = 3, R9+0x08 = half[0x6E8]` only when `obj+0x350 == 1`.
- **Live View thermal thresholds**: `0x1053B12C` checks `SYSPARAM` `LIVEVIEW_TEMPERATURE_FREE` (`idx 0x54`) and overrides `obj+0x478/47A/47C` to `200, 210, 220` (`0xC8, 0xD2, 0xDC`).
- **Shake Reduction (SR) diagnostics**:
  - `ENABLE_SR_TRIGGER_26KHZ` (`idx 0x56`) → `0x106AF084`
  - `ENABLE_SR_EVALUATION` (`idx 0x57`) → `0x104FF788` (`"(CaptureProcess)"`, dumps `0x4000` bytes)
  - Actual SR/DR/Astrotracer actuator control runs on the FM3 Cortex-M3 Sub-CPU ([subcpu-arm.md](subcpu-arm.md)).
