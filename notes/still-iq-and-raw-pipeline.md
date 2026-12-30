English | [简体中文](still-iq-and-raw-pipeline.zh-CN.md)

# Single-Frame Still IQ, True RAW, 7-Stage Gain Chain, OB/Clamp & Bulb/DFS Pipeline

> Provenance: static disassembly of `fw/fwdc218b_dec.bin` (Track S2), cross-checked live in FrEmulator (`tools/fremu/build.sh --imx071-probe`). No firmware bytes modified on disk.

## 1. High-ISO Baked RAW Bayer Spatial Filter ("Star Eater", `0x105103F4..0x105105D4`)

- Model vtable **`0x107C4450`** (`isp_bayer_nr_model_ctor @ 0x106A0FFA`):
  - `BayerFilter` (`R8+0x3D`, `0x106A112A`): **always returns `0`** on K-5 IIs 1.07.
  - `BayerPreFilter` (`R8+0x3E`, `0x106A112E`): engages **unconditionally for `sv8 > 0x40` (every ISO > 1600)** regardless of shutter speed or temperature, and conditionally for ISO 100–1600 by `(sv8, tv8, temp_c, mode 9/12)`.
  - Packed into `*(isp+0x5C) = (BayerPreFilter << 16) | BayerFilter` (FR80 `LSL2 #0` = `LSL #16`).
- Verified live in FrEmulator at 20 °C fast Tv: `ISO 100 → 0`, `ISO 1600 → 0`, **`ISO 3200 → 1` (forced ON)**.
- **`*(sysparam + 0x23)` solved**: debug/USB-only master raw-test bypass flag written by `UsbVendorBroker G03[0x00]` (`0x105CF5F0`), NOT parsed from `SYSPARAM.TXT`.
- Overrides (highest precedence last): `FORCEBAYFLT` (`0x13`), `DISABLEBAYFLT` (`0x12`), `FORCEBAYPREFLT` (`0x15`), `DISABLEBAYPREFLT` (`0x14`), `*(sysparam+0x23)`, `DISABLE_ALL_NR` (`0x10`), `DISABLE_BAYER_ALL_FILTER` (`0x3B`).

## 2. 7-Stage Gain Chain (`0x1050FC02..0x10510130`, `Svd Gain` Table `0x1078C364`)

112-entry `uint32_t` table (`sv8 = 0x00..0x6F`, 1/8 EV steps, Q13 `0x2000 = 8192 = 1.0×`). Entries `0x70..0x7F` are code pointers, not gains.

| ISO | `sv8` | `Svd Gain` (Q13 / ×) | Analog PGA (`Cis Gain`) | Digital (`Bayer Boost`) | Regime |
| --- | --- | --- | --- | --- | --- |
| 80 | `0x1D` | `0x018AC` / `0.771×` | `0.771×` | `1.000×` | Pull-down |
| **100** | **`0x20`** | **`0x02000` / `1.000×`** | **`1.000×`** | `1.000×` | **Unity Gain** |
| 160 | `0x25` | `0x03159` / `1.542×` | `1.542×` | `1.000×` | HL-Corr starts (`sv8 - 8`) |
| 200 | `0x28` | `0x04000` / `2.000×` | `2.000×` | `1.000×` | Analog PGA |
| 400 | `0x30` | `0x08000` / `4.000×` | `4.000×` | `1.000×` | Analog PGA |
| 800 | `0x38` | `0x10000` / `8.000×` | `8.000×` | `1.000×` | Analog PGA |
| **1600** | **`0x40`** | **`0x20000` / `16.000×`** | **`16.000×` (CAP)** | `1.000×` | **Max Analog PGA** |
| 3200 | `0x48` | `0x40000` / `32.000×` | `16.000×` (capped) | **`2.000×`** | Digital boost starts |
| 6400..51200 | `0x50..0x68` | `64×..512×` | `16.000×` (capped) | `4×..32×` | Digital boost |

## 3. OB Clamp, Pedestal, Overscan & Rolling Shutter

- **Default OB clamp table (`0x1078C274..0x1078C364`)**: 5×4×6 `uint16_t` mapping `(tv8, sv8, temp)` → **`{64, 128, 256, 512, 1023}` ADU**.
- **`DISABLE_SUBSTRACT_OB` (`0x32`)**: skips OB subtraction; **`ENABLE_SET_ADDTIONAL_OB` (`0x36`, `+0x132`)** and **`ENABLE_SET_FLAVOR_OFFSET` (`0x37`, `+0x136`)** read raw unsigned `LDUH` with no upper clamp.
- **`C:\VFPND.csv` (`0x1055D7BA`)**: diagnostic CSV **writer** (not loader) dumping `[STILL/VIEW VFPN CORRECT DATA]`.
- **`CAPTURE_ALL_PIXEL` (`0x4D`, `0x1052BF0C`)**: sets `5056 × 3346` (pitch `5120`, `+0x7A = 1`). Do NOT combine with `CAPTURE_ALL_PIXEL_V` (**Bug S2-B4**) or `ENABLE_STILL_WINDOW_MODE` (**Bug S2-B2**).
- **`ENABLE_ROLLING_STILL` (`0x2D`)**: args 2 & 3 (`+0x152`, `+0x153`) are dead; `0x1052A232` still invokes Body-CPU exposure IPC (`0x104965A8`, `0x104946E6`, `0x1055927C` → `0x104999AA`).

## 4. `(CBS BULB)` & `ENABLE_DARK_FRAME_TV_RATIO` (`0x1050A5B8`)

- **Default dark-frame duration**: **`7 / 10` (`70%`)** of light-frame exposure (`t_dfs = t_light * 7 / 10`).
- **`ENABLE_DARK_FRAME_TV_RATIO(1, percent)`**: overrides to `t_dfs = t_light * percent / 100`.
- **`DISABLE_BULB_ALG` (`0x46`, `0x1050A43E`)**: clears `R8+0xD0`, bypassing `(CBS BULB)` / `[Slice Bulb Operation]` (`X4096` channel subtraction).
- **Thermal `Cis Gain Down`**: normal (`0x1052F332`, 0/1/2 stops) & Bulb IEEE-754 double model (`0x1052F418`, 0..4 stops, slice ~`30.0 * 2^(5-x)` s). Overridden by `DISABLE_CIS_GAIN_DOWN` (`0x3C`).

## 5. Direct-Offset Audit of 0-Getter `SYSPARAM` Keys (Corrected in Wave 3)

- **Live via direct reads**: `DISABLE_V_SHADING_CORR` (`+0x127`), `DISABLE_H_SHADING_CORR` (`+0x128`, target dead **S2-B1**), `CIS_DIRECT_GAIN` (`+0x058`, `+0x060..+0x06C`), `DISABLENR` (`+0x090`, gated on `sysparam_get_hw_flag_104A5AAE @ 0x104A5AAE` → `0x104F7936()` — **not** `is_sysparam_loaded`).
- **Live via getter**: `FORCENR` (`idx 0x17` @ `0x1050F3F0`), `DISABLENR` (`idx 0x18` @ `0x1050F40C`, overrides `FORCENR`), `FORCE_FINE_SHARPNESS` (`idx 0x19` @ `0x10510706`), `ENABLE_V_SHADING_COEF_FIXED` (`idx 0x38` @ `0x104C0708`).
- **Unreferenced in FW 1.07**: `ENABLE_SUPER_HIGH_ISO_NR` (`idx 0x31`, 0 consumers), `ENABLE_SET_ADD_DFS_OFFSET`, `WAIT_CLOSING_CURTAIN`, `TESE0/1/2`, `STOREVFPNDATA`, `BULB_DEBUG`, `DA_TONE_FLAT`, `STORE_CIS_INFO`, `STOREDP`.

## 6. Wave 3: DPC, Slice Bulb, PEF/DNG, Lens Corrections, HDR & D-Range

- **`(DpcService)` (`0x104C2E50..0x104C7452`) — Zero dynamic hot-pixel filter**: Purely static-table interpolation over 6 ADJ/flash slots (`0x4F..0x54`), capped at **`0x2A94` (10,900)** entries/slot (`125,712 B` total Variant A). Astrophotographers disabling `BayerPreFilter` face **no secondary dynamic star-eater** in DPC or `(BayerFrameOperation)`.
- **`[Slice Bulb Operation]` (`0x1052FD68..0x10530A70`)**: Exact K formula: `dt_mid = max(0, (T_exp - T_dark_end) * 0.05)`, `K = 1.43 * 2^(dt_mid / 5.6)` (doubling temp `5.6 °C`), truncated `int(K * 4096)`. Hardcodes `1.43f ≈ 10/7` ignoring `ENABLE_DARK_FRAME_TV_RATIO`, clamps cooling `ΔT < 0` to `0`, and subtraction kernels apply channel 0 (`R8+0xCCC`) across all 4 Bayer phases (**`W3A-B5/B6`**).
- [RAW storage and framing](still-raw-storage.md) follows the two 14-bit still buffers and all 15 Huffman entries from the stack through registers, MakerNote and DNG. Compressed PEF and DNG use TIFF `0xFFFF` and `7` respectively. Both use `1` on fallback.
- `uitron_mpl_region_table` (`0x106F1D90`) lists `pool[0]=0xE0000000/512 MB` and `pool[1]=0xC0980000/502.5 MB`. `ENABLE_ROLLING_STILL` has **no silent electronic shutter / EFCS** (**`W3A-B7`**).
- [Lens payload](lens-correction.md) byte 2 bit `0x20` gates distortion (`0x52`) and lateral CA (`0x53`). Each setting must equal 1. Either active correction enables Fine Sharpness (`ISP+0x48`). Both flags also appear in MakerNote `0x007D`.
- **HDR**: `(DigitalFilterHdr)` (`0x1064F218`) is a single-frame YUV 3×3 filter; **`(CombineHighDynamicRangeImage)`** (`0x1066ACC8`) is the real multi-frame align+merge operating on **8-bit YUV422 planar** (software quarter-scale auto-align `0x1066B40A`; cannot output DNG/RAW).
- **D-Range**: **Highlight Correction (`id 0x69`)** clamps min ISO to `160` and lowers `SvdGain` + OB clamp by **`-1 EV` (`sv8 - 8`)** (V-Shading omits this `-8` shift → **`W3C-B1`**); **Shadow Correction (`id 0x6A`)** has zero effect on RAW gain or OB clamp.
- **MakerNote `0x022D` (`WBLevels`)**: XOR-obfuscated via `((val + 0x3039) ^ 0xFFFF) & 0xFFFF` (`0x1058D1B0`).

See also [imx071-sensor-modes.md](imx071-sensor-modes.md), [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md), and [../docs/re/sysparam-and-raw-diagnostics.md](../docs/re/sysparam-and-raw-diagnostics.md).
