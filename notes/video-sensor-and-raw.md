English | [简体中文](video-sensor-and-raw.zh-CN.md)

# Live View Sensor Readout, Exposure Control, FPS Timing & `C:\MOV%04d.RAW` (V3)

> Provenance: static disassembly and `SYSPARAM` jump-table inspection on `fw/fwdc218b_dec.bin`. No physical-camera writes or firmware modifications performed.

## 1. `(LiveViewService)` Raw Dump Hooks (`C:\MOV%04d.RAW` & `C:\Pch%04d.raw`)

Both built-in raw dumpers live inside `(LiveViewService)` (`0x10552AFE..0x10552C56`):

| Function | VA | Verified Behavior |
| --- | --- | --- |
| `lv_raw_dump_pch` | `0x10552AFE` | Called from `0x10545EC0`. Computes byte count `width * height` from `*(uint16_t*)(cfg + 0x80) * *(uint16_t*)(cfg + 0x62)` where `cfg = *(obj + 0x120C)`. Formats `C:\Pch%04d.raw` (`0x1078FC3C`), writes via FS vtable (`+0x28` open, `+0x40` write, `+0x30` close), and increments counter modulo `9999` (`0x270F`). |
| `lv_raw_dump_movie` | `0x10552BDE` | Increments global frame counter **`0xC0006558`**, formats `C:\MOV%04d.RAW` (`0x1078FC4C`), reads ring-buffer frame pointer from **`*(obj + 0x138C + *(obj + 0x139C) * 4)`**, and writes to SD through the same FS vtable (protected by `init_hub_settings_c_inst` `0x1049319E` → `+0x2C` → `0x10669982`). |

**RAW Video Feasibility Assessment**: `lv_raw_dump_movie` proves the firmware already maintains a multi-slot raw frame ring buffer (`obj+0x138C`, indexed by `obj+0x139C`) during Live View. However, writing full frames synchronously to SD via the FAT filesystem vtable (`0x1058EFB4` / `+0x40`) is suitable only for **short burst/diagnostic frame captures** unless paired with a custom asynchronous DMA writer and reduced crop window (e.g., `[Zoom]` readout).

## 2. CMOS Drive Modes & Register Diagnostics

| Anchor | VA | Details |
| --- | --- | --- |
| `lv_cis_config_lookup` | `0x10552664` | 8 callers (`0x105457F2..0x10554EFC`); resolves IMX071 timing/readout descriptor struct |
| `lv_cis_mode_apply` | `0x10552378` | 6 callers (`0x1054567E..0x10554F38`); applies CIS drive mode and returns config ptr stored at `obj+0x120C` |
| `[LVS] CHANGE CIS DRIVE MODE 0/1` | `0x10554E42` / `0x10554F0E` | Switches Live View drive mode (`0` / `1`), writes `obj+0x3774` / `obj+0x120C`, sets dirty flag `obj+0x4261 = 1` |
| `[SENSOR REG]` dump | `0x10556320` | Iterates `(reg_idx, uint16_t val)` pairs from `*(obj + 0x84)` vtable into `obj + 0x39F4` via `DebugMapper` writers (`0x104FCE6C`, `0x104FCD90`, `0x104FCE24`) |

### `CAutoExposureService` (`0x104DA07E`, strings `0x10784298..0x10784A00`)

Explicitly documents the Sony IMX071 readout and exposure model:
- **`ESensorMode`**: `0: HBin` (horizontal binning), `1: HFul` (full horizontal), `2: 9Mix` (9-pixel mix/low-light).
- **`EFlickerFreq`**: `0: NoDe`, `1: 50Hz`, `2: 60Hz`, `3: Unkn`.
- **APEX equation**: `iBv8 = iAv8 + iTv8 - iXv8 - iSv8 - iLogMag8` (all Q3 / 1/8 EV).
- **Sensor crop / zoom rectangle**: `[Zoom] StartX / StartY / SizeH / SizeV` (`0x10784678`) — primary candidate for exploring 1:1 sensor crop video.
- **Aperture constraint**: `MOVIE RECOMMEND AV` (`0x104208A4`) and `[P-Line] IsNoLens / IsPermitAvRing` (`0x1078430C`) govern mechanical aperture-lever lock during recording.

## 3. Verified Live View / Exposure `SYSPARAM.TXT` Hooks

From `SysParam_get` (`0x104A5ACE`, 89-entry jump table `0x10780E6C`) and tail parser (`0x104A7ABA`):

| Key | `idx` / Object Offset | Verified Callers | Role |
| --- | --- | --- | --- |
| `LV_MODE` | `idx 0x42` (`+0x119`) | `0x105526DC` | Live View mode override |
| `LV_DEBUG_SW` | `idx 0x43` (`+0x120`) | `0x105330EC`, `0x10545E7C`, `0x10546E74` | Enables LV diagnostic dumps (`LvGn/AeDa/CAF%04d.txt` @ `0x105564B0..C0`) |
| `KILL_LV_AE` | `idx 0x44` (`+0x154`) | `0x105444F6`, `0x10545BF0`, `0x10545E92`, `0x10551AF6`, `0x10551BD2` | Disables Live View auto-exposure loop (foundation for manual shutter/ISO lock) |
| `LV_INVALID_OFFSET_V` | `idx 0x45` (`+0x160`) | `0x1054664A` | Vertical readout offset override |
| `CAPTURE_ALL_PIXEL` | `idx 0x4D` (`+0x170`) | `0x1052BF0C`, `0x1052C732`, `0x106ADE36`, `0x106AF09E` | Full-pixel CIS readout toggle |
| `CAPTURE_ALL_PIXEL_V` | `idx 0x4E` (`+0x171`) | `0x1052C052`, `0x1052C74E` | Vertical full-pixel readout toggle |
| `CIS_READOUT_UPSIDEDOWN` | `idx 0x4F` (`+0x172`) | `0x1052BF78`, `0x106ADE20` | 180° inverted sensor readout |
| `LV_SVR_SHR_SETTING` | tail parser (`0x104A7AC6`, `+0x021`/`+0x09A`) | direct struct access | Manual LV shutter register override (not exposed via `jtbl[0x00..0x58]`) |
| `LV_INTEG_TIME` | tail parser (`0x104A7B12`, `+0x020`/`+0x0A0`) | direct struct access | Fixed LV integration time (exposure duration) |
| `LV_FIXED_GAIN` | tail parser (`0x104A7B4C`, `+0x02C`/`+0x0A4`) | direct struct access | Fixed LV analog/digital gain |

## 4. Wave 2.5 Update: IMX071 `SVR`/`SHR` Formula & Shutter-Angle Tables

Verified from `LiveViewService` (`0x10556D32..0x10556E48`) and `TimingMgr` (`0x107C557C`):
- **`V_fw = floor((T_VD_us * 1000) / T_H_ns)`**, **`SVR = floor(exp_us / T_VD_us)`**, **`SHR = V_fw - floor(((exp_us - SVR * T_VD_us) * 1000) / T_H_ns)`**.
- **`LV_SVR_SHR_SETTING`** (`+0x21`, `+0x9A`, `+0x9C`) **bypasses** the DebugMode slot 3 gate (`0x10556CD4`) required by `LV_INTEG_TIME`, and writes directly to `CCisDriver::set_svr_shr` (`0x106974BC`). Beware: neither path clamps `SVR`/`SHR` to `0..0xFFF`, and `CIS_SVR_SHR_SETTING` (`idx 0x1D`) overrides it if also set.
- **180° shutter-angle examples**:
  - `1080p25` / `720p25` (Row 2, `V_fw=2000, T_H=20.00 µs`): `1/50 s` = **`(SVR=0, SHR=1000)`** (`20,000 µs`); `1/25 s` = `(1, 2000)`.
  - `720p30` (Row 4, `V_fw=1500, T_H=22.22 µs`): `1/60 s` = **`(SVR=0, SHR=750)`** (`16,667 µs`); `1/30 s` = `(1, 1500)`.
  - `24p` (Row 1, `V_fw=2175, T_H=19.15 µs`): `1/48 s` = **`(SVR=0, SHR=1088)`** (`20,814 µs`).
- **Row 3 (`48 fps`) table mismatch**: `0x107C554C[3]` = `2176` (copied from Row 1 `24 fps`), whereas computed `V_fw` = **`1087`** (`2176 / 2 = 1088`).
- **Hardware Silicon Boundary Measurements (`LV_SVR_SHR_SETTING` in Still LV `0x03`, K-5 IIs 1.07)**:
  - `LV_FIXED_GAIN=1,32768` + `LV_SVR_SHR_SETTING=1,0,750` (without `KILL_LV_AE`): locks sensor shutter & gain so tightly that the still-running `LiveViewAeSolver` drives the mechanical lens aperture closed in bright highlights.
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,0`: freezes aperture & ISO, and **`SHR = 0` collapses LiveView to 100% pitch black** (confirms zero firmware lower clamp and IMX071 reset-pulse collision at `SHR = 0`).
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,10`: immediately restores a bright, locked LiveView frame even in shadows (controlled-variable proof that `SHR = 0` caused the blackout).
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,4095` (`0x0FFF > V_fw`): remains **bright and smooth with zero crash/blackout** — the IMX071 line comparator never matches `4095` before VSYNC reset, safely degrading to full 360° frame integration.
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,1,750`: maintains normal frame rate without 15 fps halving; default Still LV mode `0x03` ignores multi-frame `SVR` (dual-frame slow-shutter path is gated on `LV == 0x0A` at `0x10556E80`).
- Full 256-register map, 18 LV readout descriptors, and confirmed SPI/driver bugs (**S1-B1..B9**): [imx071-sensor-modes.md](imx071-sensor-modes.md), [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md).
