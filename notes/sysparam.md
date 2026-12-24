English | [简体中文](sysparam.zh-CN.md)

# `SYSPARAM.TXT` specification (K-5 IIs, firmware 1.07)

All 93 keys and parser rules below were verified by running the firmware's own `SysParam_load` (`0x104A5ED2`) and its tail helper (`0x104A7ABA`) inside Nikon FrEmulator (`tools/fremu/K5SysParamHarness.java`). Raw output: [fremulator_sysparam_all.txt](fremulator_sysparam_all.txt).

## 1. Loading & parsing rules

- **Trigger**: `SysParam_load_if_debug` (`0x104A5A78`) loads `C:\SYSPARAM.TXT` (`0x10780724`) only when `DEBUG_MODE` is on (`flags_is_debug_mode_2` `0x10483EF0`).
- **Object size**: `0x198` bytes (allocated at `0x104A7BBA`).
- **Read limit**: file size from `fs_stat` (`info + 0x10`) is clamped to `0x400` (1024) bytes.
- **Tokenizer** (`0x104A6076..0x104A61B0`):
  - `#` (`0x23`) or `0x1A` outside `[KEY]` stops parsing immediately.
  - `[` starts the key buffer (`R14 - 0xBA8`, 128 bytes); `]` closes it and starts `argv[0]` (`R14 - 0xB28`, stride `0x80`).
  - **Whitespace quirk**: CR (`0x0D`), LF (`0x0A`) and space (`0x20`) are ignored **outside** `[KEY]`, but **preserved inside** `[KEY]`.
  - `,` advances to the next `argv[]` slot; `@` commits the entry through `strcmp` (`0x106EED9E`) + `atoi` (`0x106EDBEA`).
- **Getter**: `SysParam_get(obj, idx)` (`0x104A5ACE`) checks `obj->byte[0]` (`0x104A5AAA`) and dispatches through an 89-entry jump table at `0x10780E6C` (`0x00..0x58`). All 158 call sites in the firmware have been mapped (key consumers in section 5).

## 2. Notable findings from emulation

- **Exact key count**: 93 keys (`00..92`), including 8 keys previously missing from [sd-file-entrypoints.md](sd-file-entrypoints.md): `ENABLE_SET_FLAVOR_OFFSET`, `TESE0`, `TESE1`, `TESE2` (sic), `LV_SVR_SHR_SETTING`, `LV_INTEG_TIME`, `LV_FIXED_GAIN`, and `ENABLE_SR_EVALUATION`.
- **Unconditional dump flags**: `STOREGEN` and `STORE_CIS_INFO` take 0 arguments and always set `+0x002=1` (master dump flag) plus `+0x006`/`+0x007`. `STORECPU`, `STOREAE`, `STOREAF`, `STOREIQWD`, `STOREDP`, and `STOREDEFECTPIXELDATA` also set `+0x002=1` even when passed `0`.
- **Shared offsets**: `FORCE_LEXP_DPC` and `FORCE_EX_DPC` both write `+0x011:1B`. `DIRECT_GAIN` (9 args) and `CIS_DIRECT_GAIN` (2 args) share enable byte `+0x058`.
- **Large parameter blocks**: `PM_PARAM` reads 19 integers (`+0x0A8:1B` + 72 bytes at `+0x0AC..+0x0F3`); `DIRECT_GAIN` reads 9 integers (`+0x058`, `+0x05C`, 32 bytes at `+0x070`).

## 3. Tooling

Use `tools/make_sysparam.py` to list, generate, and validate `SYSPARAM.TXT` (with `--emulate` backed by `K5SysParamHarness`):

```bash
python3 tools/make_sysparam.py keys --risk display-safe
python3 tools/make_sysparam.py write /Volumes/K-5\ II\ s --preset laptime
python3 tools/make_sysparam.py check sdcard/sysparam-laptime/SYSPARAM.TXT --emulate
```

Keys in the `calib-dangerous` tier (`PM_PARAM`, `DO_DA_CALIB`, `DAC_*`, `DA_*`) are refused by default unless `--allow-dangerous` is passed.

## 4. Full key table (93 keys)

| # | Key | argc | Risk | Object offsets | Notes |
| --- | --- | --- | --- | --- | --- |
| 00 | `STOREPREBAYER` | 1 | dump | `+0x008:1B(bool)` | |
| 01 | `STOREBAYER` | 1 | dump | `+0x009:1B(bool)` | |
| 02 | `STOREPREDARK` | 1 | dump | `+0x00A:1B(bool)` | |
| 03 | `STOREGEN` | 0 | dump | `+0x002:1B(1) +0x006:1B(1)` | unconditional |
| 04 | `STORE_CIS_INFO` | 0 | dump | `+0x002:1B(1) +0x007:1B(1)` | unconditional |
| 05 | `STORECPU` | 1 | dump | `+0x002:1B(1) +0x003:1B(bool)` | always sets `+0x002=1` |
| 06 | `STOREAE` | 1 | dump | `+0x002:1B(1) +0x004:1B(bool)` | always sets `+0x002=1` |
| 07 | `STOREAF` | 1 | dump | `+0x002:1B(1) +0x005:1B(bool)` | always sets `+0x002=1` |
| 08 | `STOREIQWD` | 1 | dump | `+0x002:1B(1) +0x006:1B(1) +0x01B:1B(bool)` | sets `+0x002/+0x006=1` |
| 09 | `STOREDP` | 1 | dump | `+0x002:1B(1) +0x006:1B(1) +0x00B:1B(bool)` | sets `+0x002/+0x006=1` |
| 10 | `STOREDEFECTPIXELDATA` | 1 | dump | `+0x002:1B(1) +0x00C:1B(bool)` | always sets `+0x002=1` |
| 11 | `FORCENR` | 1 | pipeline-alter | `+0x01C:1B(bool)` | |
| 12 | `DISABLENR` | 1 | pipeline-alter | `+0x090:1B(bool)` | |
| 13 | `DISABLE_HW_DPC` | 1 | pipeline-alter | `+0x00E:1B(bool)` | |
| 14 | `DISABLE_EX_DPC` | 1 | pipeline-alter | `+0x00F:1B(bool)` | |
| 15 | `DISABLE_BLACK_DPC` | 1 | pipeline-alter | `+0x010:1B(bool)` | |
| 16 | `FORCE_LEXP_DPC` | 1 | pipeline-alter | `+0x011:1B(bool)` | shares `+0x011` |
| 17 | `FORCE_EX_DPC` | 1 | pipeline-alter | `+0x011:1B(bool)` | shares `+0x011` |
| 18 | `FORCE_HW_DPC` | 2 | pipeline-alter | `+0x012:1B(bool) +0x014:2B` | |
| 19 | `DISABLE_ALL_NR` | 1 | pipeline-alter | `+0x016:1B(bool)` | |
| 20 | `DISABLEDPC` | 1 | pipeline-alter | `+0x00D:1B(bool)` | |
| 21 | `DISABLEBAYFLT` | 1 | pipeline-alter | `+0x017:1B(bool)` | |
| 22 | `FORCEBAYFLT` | 1 | pipeline-alter | `+0x018:1B(bool)` | |
| 23 | `DISABLEBAYPREFLT` | 1 | pipeline-alter | `+0x019:1B(bool)` | |
| 24 | `FORCEBAYPREFLT` | 1 | pipeline-alter | `+0x01A:1B(bool)` | |
| 25 | `CIS_SVR_SHR_SETTING` | 3 | pipeline-alter | `+0x01F:1B(bool) +0x094:4B` | |
| 26 | `STOREVFPNDATA` | 1 | dump | `+0x022:1B(bool)` | |
| 27 | `DISABLEVFPNCOR` | 1 | pipeline-alter | `+0x091:1B(bool)` | |
| 28 | `FORCE_FINE_SHARPNESS` | 1 | pipeline-alter | `+0x01E:1B(bool)` | |
| 29 | `BULB_DEBUG` | 1 | pipeline-alter | `+0x002:1B(bool) +0x098:1B(bool)` | |
| 30 | `PM_PARAM` | 19 | calib-dangerous | `+0x0A8:1B(bool) +0x0AC:72B` | |
| 31 | `DO_DA_CALIB` | 2 | calib-dangerous | `+0x0F4:1B(bool) +0x0F8:4B` | getter idx `0x22` |
| 32 | `DAC_SIZE_LIMIT` | 2 | calib-dangerous | `+0x0FD:3B` | |
| 33 | `DA_PARAM` | 3 | calib-dangerous | `+0x101:5B` | |
| 34 | `DAC_PARAM` | 3 | calib-dangerous | `+0x106:1B(bool) +0x108:4B` | |
| 35 | `DAC_DUMP` | 1 | calib-dangerous | `+0x110:1B(bool)` | |
| 36 | `DA_TONE_FLAT` | 1 | calib-dangerous | `+0x111:1B(bool)` | |
| 37 | `DA_DIS_DAC_CORRECT` | 1 | calib-dangerous | `+0x112:1B(bool)` | |
| 38 | `DAC_STORE_IMG` | 1 | calib-dangerous | `+0x113:1B(bool)` | |
| 39 | `DAC_DEBUG_MODE_BREAK` | 1 | calib-dangerous | `+0x114:1B(bool)` | clears `DEBUG_MODE` (idx `0x2A`) |
| 40 | `DIRECT_GAIN` | 9 | pipeline-alter | `+0x058:1B(1) +0x05C:4B +0x070:32B` | shares `+0x058` |
| 41 | `ENABLE_PHASE_CTL_GUI` | 1 | pipeline-alter | `+0x115:1B(bool)` | |
| 42 | `STORE_CAF` | 1 | dump | `+0x002:1B(bool) +0x116:1B(bool)` | |
| 43 | `STORE_LVAE` | 1 | dump | `+0x002:1B(bool) +0x117:1B(bool)` | |
| 44 | `DISABLE_BULB_ALG` | 1 | pipeline-alter | `+0x118:1B(bool)` | |
| 45 | `LV_MODE` | 2 | pipeline-alter | `+0x119:1B(bool) +0x11C:4B` | |
| 46 | `LV_DEBUG_SW` | 1 | pipeline-alter | `+0x120:1B(bool)` | |
| 47 | `ENABLE_ROLLING_CAPTURE` | 2 | pipeline-alter | `+0x121:3B` | |
| 48 | `ENABLE_ROLLING_STILL` | 4 | pipeline-alter | `+0x124:1B(bool) +0x150:4B` | |
| 49 | `ENABLE_RELEASE_LAP_TIME_DISPLAY` | 1 | **display-safe** | `+0x125:1B(bool)` | getter idx `0x58`; `0x1052AE12..0x1052AFA2` counts burst releases in `obj->half[0xC34]` (reset at `0x1052CEC6`), averages frames 2..10 (`/9`) and emits event `0x00D00027` → `half[0x6E8]` → UI `0x102AA564`. Verified on K-5 IIs 1.07: no visible overlay on rear LCD or top LCD on either a single shot or a 10+ frame burst |
| 50 | `ENABLE_SVD_1EV_UP` | 1 | pipeline-alter | `+0x126:1B(bool)` | |
| 51 | `DISABLE_V_SHADING_CORR` | 1 | pipeline-alter | `+0x127:1B(bool)` | |
| 52 | `DISABLE_H_SHADING_CORR` | 1 | pipeline-alter | `+0x128:1B(bool)` | |
| 53 | `ENABLE_SUPER_HIGH_ISO_NR` | 1 | pipeline-alter | `+0x129:1B(bool)` | |
| 54 | `DISABLE_SUBSTRACT_OB` | 1 | pipeline-alter | `+0x12A:1B(bool)` | |
| 55 | `ENABLE_DUMMY_RELEASE` | 1 | pipeline-alter | `+0x12B:1B(bool)` | |
| 56 | `ENABLE_DARK_FRAME_TV_RATIO` | 2 | pipeline-alter | `+0x12C:1B(bool) +0x12E:2B` | |
| 57 | `ENABLE_STORE_DFS_FRAME` | 1 | dump | `+0x130:1B(bool)` | |
| 58 | `ENABLE_SET_ADDTIONAL_OB` | 2 | pipeline-alter | `+0x131:3B` | |
| 59 | `ENABLE_SET_FLAVOR_OFFSET` | 2 | pipeline-alter | `+0x134:1B(bool) +0x136:2B` | previously unlisted |
| 60 | `ENABLE_FORCE_ACT_OB_CORRECT` | 1 | pipeline-alter | `+0x138:1B(bool)` | |
| 61 | `DISABLE_ACT_OB_CORRECT` | 1 | pipeline-alter | `+0x139:1B(bool)` | |
| 62 | `DISABLE_BAYER_ALL_FILTER` | 1 | pipeline-alter | `+0x13A:1B(bool)` | |
| 63 | `DISABLE_CIS_GAIN_DOWN` | 1 | pipeline-alter | `+0x13B:1B(bool)` | |
| 64 | `ENABLE_SET_CIS_GAIN_DOWN` | 2 | pipeline-alter | `+0x13C:1B(bool) +0x13E:2B` | |
| 65 | `ENABLE_SET_ADD_DFS_OFFSET` | 2 | pipeline-alter | `+0x140:1B(bool) +0x146:2B` | |
| 66 | `ENABLE_STILL_WINDOW_MODE` | 3 | pipeline-alter | `+0x141:5B` | |
| 67 | `ENABLE_V_SHADING_COEF_FIXED` | 2 | pipeline-alter | `+0x148:1B(bool) +0x14C:4B` | |
| 68 | `KILL_LV_AE` | 3 | pipeline-alter | `+0x154:1B(bool) +0x158:8B` | |
| 69 | `LV_INVALID_OFFSET_V` | 1 | pipeline-alter | `+0x160:1B(bool)` | |
| 70 | `CIS_DIRECT_GAIN` | 2 | pipeline-alter | `+0x058:1B(bool) +0x060:16B` | shares `+0x058` |
| 71 | `CIS_SELECT_OFF` | 1 | pipeline-alter | `+0x161:1B(bool)` | |
| 72 | `CIS_CLAMP_OFF` | 1 | pipeline-alter | `+0x162:1B(bool)` | |
| 73 | `CIS_STILL_BLACK_DUMMY` | 2 | pipeline-alter | `+0x163:3B` | |
| 74 | `SET_STILL_CLAMP_LEVEL` | 2 | pipeline-alter | `+0x166:1B(bool) +0x168:2B` | |
| 75 | `SET_STILL_CLAMP_AREA` | 3 | pipeline-alter | `+0x16A:1B(bool) +0x16C:4B` | |
| 76 | `CAPTURE_ALL_PIXEL` | 1 | pipeline-alter | `+0x170:1B(bool)` | |
| 77 | `CAPTURE_ALL_PIXEL_V` | 1 | pipeline-alter | `+0x171:1B(bool)` | |
| 78 | `CIS_READOUT_UPSIDEDOWN` | 1 | pipeline-alter | `+0x172:1B(bool)` | |
| 79 | `WAIT_CLOSING_CURTAIN` | 1 | pipeline-alter | `+0x173:1B(bool)` | |
| 80 | `CHANGE_CIS_AD_TIMING` | 2 | pipeline-alter | `+0x174:2B` | |
| 81 | `DIS_ISO_ADJ_GAIN` | 1 | pipeline-alter | `+0x176:1B(bool)` | |
| 82 | `DIS_RGB_ADJ_GAIN` | 1 | pipeline-alter | `+0x177:1B(bool)` | |
| 83 | `LIVEVIEW_TEMPERATURE_FREE` | 1 | pipeline-alter | `+0x179:1B(bool)` | |
| 84 | `SET_CIS_STILL_HD_CYCLE` | 2 | pipeline-alter | `+0x17A:1B(bool) +0x17C:2B` | |
| 85 | `ENABLE_SR_TRIGGER_26KHZ` | 1 | pipeline-alter | `+0x17E:1B(bool)` | |
| 86 | `TESE0` | 2 | pipeline-alter | `+0x17F:5B` | sic (`TESE0`); previously unlisted |
| 87 | `TESE1` | 2 | pipeline-alter | `+0x184:1B(bool) +0x188:4B` | sic (`TESE1`); previously unlisted |
| 88 | `TESE2` | 2 | pipeline-alter | `+0x18C:1B(bool) +0x190:4B` | sic (`TESE2`); previously unlisted |
| 89 | `LV_SVR_SHR_SETTING` | 3 | pipeline-alter | `+0x021:1B(bool) +0x09A:4B` | tail helper; previously unlisted |
| 90 | `LV_INTEG_TIME` | 2 | pipeline-alter | `+0x020:1B(bool) +0x0A0:4B` | tail helper; previously unlisted |
| 91 | `LV_FIXED_GAIN` | 2 | pipeline-alter | `+0x02C:1B(bool) +0x0A4:4B` | tail helper; previously unlisted |
| 92 | `ENABLE_SR_EVALUATION` | 1 | pipeline-alter | `+0x024:1B(bool)` | tail helper; previously unlisted |

## 5. High-value consumers & `SysParam_get` index highlights

Selected indices from the full 89-entry jump table (`0x10780E6C`) and their verified call sites (static scan across 158 `0x104A5ACE` references):

| `idx` | Offset | Key | Call sites | Observed behaviour |
| --- | --- | --- | --- | --- |
| `0x22` | `+0x0F4` | `DO_DA_CALIB` | `0x102AFC00` | Enters DA calibration loop |
| `0x26` | `+0x110` | `DAC_DUMP` | `0x1053BEBE` | Writes `C:\%08d.bin` (`0x1078F4CC`) |
| `0x29` | `+0x113` | `DAC_STORE_IMG` | `0x10535654`, `0x1053BF66` | Writes `C:\%08d.jpg` (`0x1078F4D8`) |
| `0x2A` | `+0x114` | `DAC_DEBUG_MODE_BREAK` | `0x102B05E0` | Calls `0x104F786A` to clear `DEBUG_MODE` |
| `0x2B` | `+0x115` | `ENABLE_PHASE_CTL_GUI` | 6 sites (`0x102A89A2`..`0x10556CE0`) | Phase-control debug GUI switch |
| `0x40` | `+0x116` | `STORE_CAF` | `0x105444CA`, `0x10544584`, `0x105560B6` | Contrast-AF dump |
| `0x41` | `+0x117` | `STORE_LVAE` | `0x1050E856`, `0x105444E0`, `0x105560DC` | Live-View AE dump |
| `0x42` | `+0x119` | `LV_MODE` | `0x105526DC` | Live-View mode override |
| `0x43` | `+0x120` | `LV_DEBUG_SW` | `0x105330EC`, `0x10545E7C`, `0x10546E74` | Live-View debug switch |
| `0x44` | `+0x154` | `KILL_LV_AE` | 5 sites (`0x105444F6`..`0x10551BD2`) | Disables Live-View auto-exposure |
| `0x4D` | `+0x170` | `CAPTURE_ALL_PIXEL` | 4 sites (`0x1052BF0C`..`0x106AF09E`) | Full-pixel CIS readout mode |
| `0x54` | `+0x179` | `LIVEVIEW_TEMPERATURE_FREE` | `0x1053B12C` | Overwrites the 3 thermal thresholds at `obj+0x478/0x47A/0x47C` with `200, 210, 220` (`0xC8, 0xD2, 0xDC`) — **use caution: defeats thermal protection** |
| `0x56` | `+0x17E` | `ENABLE_SR_TRIGGER_26KHZ` | `0x106AF084` | Enables 26 kHz SR trigger path |
| `0x57` | `+0x024` | `ENABLE_SR_EVALUATION` | `0x104FF788` | Dumps `0x4000` bytes under `"(CaptureProcess)"` (`0x1078BA58`) |
| `0x58` | `+0x125` | `ENABLE_RELEASE_LAP_TIME_DISPLAY` | `0x1052AE46`, `0x10533E60` | Producer `0x1052AE12..0x1052AFA2` clears `0xC005E1B0` at burst frame 2, stores frames 2..10, divides sum by `9`, and sends event `0x00D00027` → `half[0x6E8]`. Consumer `0x102AA564` (vtable `0x1071A43C`) only sets `R9+0x0C = 3, R9+0x08 = half[0x6E8]` when **`obj+0x350 == 1`** (extra UI state gate, explaining why a plain burst showed no overlay on rear/top LCD) |

Notice `0x04` (`+0x006`) has 20 call sites, `0x10` (`+0x016`, `DISABLE_ALL_NR`) has 12, and `idx 0x47` returns `0` unconditionally (`0x104A5E76`).
