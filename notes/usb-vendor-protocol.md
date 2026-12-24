English | [简体中文](usb-vendor-protocol.zh-CN.md)

# USB `PC VENDOR` protocol & `AUTORUN` state-gate source

> Provenance: static analysis of `fw/fwdc218b_dec.bin` (jump tables, call extraction, disassembly). No claims are made from real-camera USB capture.

## 1. Dispatcher architecture (`UsbVendorBroker_dispatch` @ `0x105CDCDE`)

- Singleton: `UsbVendorBroker_instance` (`0x105CD426`), also bridged into `InternalCmdBroker` slots `0x02` and `0x03` (`0x105DA304`).
- Packet header parsing: `0x105CD3DC` (group byte at `req+0x858`, subcommand byte at `req+0x859`).
- Byte accessors: `0x105CD3CA` (read arg byte), `0x105CD3C0` (write reply byte).
- Default / unsupported group returns **`0x81`**.
- Out of 55 active jump-table slots (`13` in Group `0x02`, `40` in Group `0x03`, plus `0x10/0x05` and `0x11/0x40`), **14** in Group `0x03` are trivial 4-byte return stubs, leaving **41 real multi-instruction handlers**.

## 2. Group `0x02` (`0x10797F58`, 13 real handlers)

| Cmd | Handler | Key callees (role indicator) |
| --- | --- | --- |
| `0x00` | `0x105CE372` | `0x105CD3DC`, `0x105CD3C0` (status/reply query) |
| `0x01` | `0x105CE3B2` | `0x105CD3DC`, `0x105CD3CA` (set/arg command) |
| `0x02` | `0x105CEA80` | `0x105CD3DC`, `0x105CD3CA`, `0x105CD3C0` |
| `0x03` | `0x105CEB04` | `0x105CD3DC`, `0x105CD3CA` |
| `0x04` | `0x105CEB66` | `0x104BC3BA`, `0x105CEC9A` (body/peripheral control) |
| `0x05` | `0x105CF030` | `0x104A5A40` (`SysParam_instance`) |
| `0x09` | `0x105CF06A` | `0x105CD3DC`, `0x105CD3C0` |
| `0x0A` | `0x105CF0BC` | `0x105CE334`, `0x105CF298` |
| `0x0C` | `0x105CF2B0` | `0x104BC3BA`, `0x104C2E98`, `0x104C6110`, `0x104C2F24` |
| `0x14` | `0x105CF3B0` | `0x105CD3DC`, `0x105CD3CA` |
| `0x15` | `0x105CF3FC` | `0x105CD3DC`, `0x105CD3C0` |
| `0x16` | `0x105CF492` | `0x105CD3CA`, `0x101F5780` (`sleep_ms`) |
| `0x17` | `0x105CF578` | `0x105CD3CA`, `0x105CD3C0` |

## 3. Group `0x03` (`0x10797FB8`, 26 real handlers + 14 trivial stubs)

| Cmd | Handler | Key callees (role indicator) |
| --- | --- | --- |
| `0x00`, `0x01` | `0x105CF5F0`, `0x105CF62A` | `0x104A5A40` (`SysParam_instance`) |
| `0x02`–`0x05` | `0x105CF662`..`0x105CF7B4` | `0x1048A18C` (`settings_a`), `0x1048B8B6`, `0x10484686`/`0x10483B9A` |
| `0x07`–`0x09` | `0x105CF864`, `0x105CF93C`, `0x105CF950` | `0x105CD3DC`, `0x105CE334` |
| `0x13`, `0x14` | `0x105CF968`, `0x105CFA0A` | `0x104A5A40` (`SysParam_instance`) |
| `0x1D`, `0x1F` | `0x105CFAA4`, `0x105CFAE4` | `0x104A5A40`; `0x105339CE` |
| `0x21` | `0x105CFBC0` | `0x105CE334` |
| `0x22`, `0x23` | `0x105CFC4A`, `0x105CFCDC` | `0x1062E64E`, `0x1062E700` (camera log / calibration manager area) |
| `0x24`, `0x25` | `0x105CFD34`, `0x105CFD62` | `0x105CD3C0`; `0x105D0006` |
| `0x28` | `0x105D0010` | `0x10533A66` |
| `0x2B`, `0x2C`, `0x30` | `0x105D004E`, `0x105D0088`, `0x105D00CC` | `0x104A5A40` (`SysParam_instance`) |
| `0x35`, `0x36` | `0x105D0116`, `0x105D0146` | `0x1053E762` → `0x10559E7A` / `0x10559F74` (capture/LV subsystem) |
| `0x37`, `0x38` | `0x105D0176`, `0x105D01B2` | `0x104A5A40` (`SysParam_instance`) |
| `0x10/0x05` | `0x105D01EC` | `0x10533370` |
| `0x11/0x40` | `0x105D021A` | `0x104A5A40` (`SysParam_instance`) |

The 14 trivial return stubs in Group `0x03` are `0x0F`, `0x1B`, `0x1C`, `0x1E`, `0x20`, `0x29`, `0x2A`, `0x2D`, `0x2E`, `0x2F`, `0x31`, `0x32`, `0x33`, and `0x34`.

## 4. `AUTORUN.541` state manager source (`0x1049319E`)

Disassembly of `AutorunSlot20_init` (`0x105E0F9E`) identifies the exact singletons wired into `InternalCmdBroker` slot `0x20`:
- `this+0x04` = `0x1048F030()` (`init_hub_settings_b_inst`)
- `this+0x08` = `0x1048A18C()` (`init_hub_settings_a_inst`)
- **`this+0x10` = `0x1049319E()`** (`init_hub_settings_c_inst`) — this is the `mgr` pointer passed to `body_state_get(mgr, 0)` (inner gate, requires `1`, else `0x82`) and `body_state_get(mgr, 2)` (outer gate, requires `{2, 3}`, else `0x84`).

`body_state_get` (`0x1049E2F8`) has **63** `LDI:32` call sites across the broker/service layer (`0x104BB390..0x1062209E`).
