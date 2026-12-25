English | [简体中文](custom-image-and-filmsim.zh-CN.md)

# Custom Image 3-Layer ISP, MakerNote `0x021A`/`0x021B`, `PDCU-MOD` Equivalence & Virtual Film Magazine

> Provenance: static disassembly of `fw/fwdc218b_dec.bin` (`0x104EAE70..0x104F0600`, `0x1056E1EC..0x1056E2D4`, `0x1058BA44..0x1058D350`, `0x10635F56..0x10636B40`), cross-checked against public `KimHoLau/PDCU-MOD` DNG data, and verified in Nikon FrEmulator (`tools/fremu/build.sh --filmsim-demo`). No firmware bytes are modified on disk.

## 1. Three-Layer PRIME II Custom Image ISP Architecture

K-5 IIs 1.07 builds its Custom Image color pipeline inside SDRAM descriptors initialized during C++ static construction:

| Layer | Init Routine | SDRAM Descriptor Range | ROM Table Range | Format |
| --- | --- | --- | --- | --- |
| 1. Color Matrix (CCM) | `custom_image_ccm_init` (`0x106360BC`) | `0xC006CA74..0xC006CC83` (12 × `0x2C` B; 9 active slots at `0xC006CAA0..0xC006CC58`) | `0x107AE890..0x107AEB20` | Signed big-endian `int16_t` `3×3` Q13 (`8192 = 1.0`), BT.601 luma weights at `0x107AE87E` (`77, 150, 29`) |
| 2. 8-Axis HSV Curves | `custom_image_hsv_init` (`0x10635F56`) & `0x1063604E` | `0xC006C904..0xC006CA68` | `0x107ADD70..0x107AE86F` | Octant hue/saturation LUTs centered at `0x80` |
| 3. 1D Tone/Contrast Params | `custom_image_tonecurve_init` (`0x106364DC`) | `0xC006CC84..0xC006CF00` | `0x107AEBFA..0x107B0DFA` | 256-byte blocks of `128 × be uint16_t` tone/contrast gain curves |

### Central Hook Gates

- **`custom_image_get_ccm_desc(this, mode_idx)` (`0x104F04F8`)**: dispatches `mode_idx` (`0..8`) through jump table `0x10789160` to SDRAM descriptors `0xC006CAA0..0xC006CC2C`. Shared by still JPEG / in-camera RAW development (`0x104EDD70`), Live View / movie (`0x104EEDD6`), and MakerNote `0x021B` export (`makernote_get_021b_matrix`, `0x104EBBD0`).
- **`custom_image_setup_isp_stage` (`0x104F03EA`)**: installs HSV (`+0x00`), ToneCurve (`+0x04`), and CCM (`+0x20`) descriptors into `isp_ctx`, after which `custom_image_apply_sliders` (`0x104F0550`) layers user Saturation/Hue/Contrast/Sharpness adjustments on top.
- **`custom_image_matmul_q13(this, dst, A, B)` (`0x104EAE70`)**: computes fixed-point Q13 matrix product `dst[r,c] = (sum_k A[r,k]*B[k,c] + 0x1000) >> 13`, followed in `0x104EBD04..0x104EBD4E` by diagonal row-sum renormalization to `0x2000` (`8192`).

## 2. Bit-Exact Equivalence with `PDCU-MOD` (K-5 IIs vs Pentax K-1 / KF)

The ROM matrix table at `0x107AE890` starts with the K-5 IIs body base matrix:

- `M[0]` (`0x107AE890`): `(12512, -4352, 32, -1728, 12832, -2912, 288, -3392, 11296)` — **byte-identical** to `PDCU-MOD`'s `BASE_MATRIX` for K-5 II / K-5 IIs.
- `M[3..11]` (`0x107AE8C6..0x107AE956`): white-point-preserving pure style matrices `R_style` (every row sums to `8192`). Comparing against `round(M_KF[k] @ inv(M_KF[0]) * 8192)` from `KimHoLau/PDCU-MOD`:

| ROM Slot | Address | Mode | Max Diff vs KF `R_style` |
| --- | --- | --- | --- |
| `M[3]` | `0x107AE8C6` | Bright | **1 LSB** (`9190` vs `9191` at `[0,0]`) |
| `M[5]` | `0x107AE8EA` | Landscape | **0 LSB** (exact) |
| `M[6]` | `0x107AE8FC` | Vibrant | **0 LSB** (exact) |
| `M[9]` | `0x107AE932` | Muted | **0 LSB** (exact) |
| `M[10]` | `0x107AE944` | Reversal Film | **0 LSB** (exact) |
| `M[11]` | `0x107AE956` | Bleach Bypass | **0 LSB** (exact) |

### Mysteries Resolved from Firmware

1. **MakerNote `0x021A` (`1068 B` with `390 B` padding)**: `makernote_build_021a_cache` (`0x1058D1C0`) allocates `0x42C` (`1068 B`) at `*(0xC00068D4)`, writes a 28-byte header (`12` params: `1..10, 0x80, 0x81`, capacity `0x28 = 40` records), and populates 25 active records (`28 + 40 × 26 = 1068 B`, leaving `15 × 26 = 390 B` trailing zeros).
2. **MakerNote `0x021B` (`328 B`, `#9..#17` "mystery" identical-row matrices)**: `makernote_write_021b` (`0x1058BA60`) loops `0..17` calling `makernote_get_021b_matrix` (`0x104EBBD0`). Slots `#9..#17` are the **Monotone** filter matrices sourced from `0xC006CB7C` → `0xC0007944` (9 grayscale filter channel weightings).
3. **Why in-camera RAW dev cannot load `PDCU-MOD` DNGs**: `makernote_write_021a` (`0x1058BA44`) and `makernote_write_021b` (`0x1058BA60`) are strictly **one-way exporters** to desktop PDCU. In-camera RAW development always dispatches through the 9-entry `custom_image_get_ccm_desc` table (`CMP #0x9, R5`).
4. **Generational boundary (`0x021F`)**: `makernote_emit_tag_021x` (`0x1056E2C0`) emits tag `0x021F` with fixed length `0x13` (`19 B`). PRIME IV's dynamic 4,984-byte per-scene `0x021F` block (used on K-1 / K-3 III) and `17³` 3D LUTs are not present in PRIME II.

### Calibrated Extended / Limited `R_style` Matrices (Q13, Row-Sum `8192`)

| Profile | Mode ID | `R_style` (`9 × int16_t` Q13) |
| --- | --- | --- |
| `HARUBENI` | 29 | `(8969, 1010, -1787, -735, 10060, -1133, -1238, 2711, 6719)` |
| `KATEN` | 30 | `(9436, -894, -350, 154, 9509, -1471, 442, -821, 8571)` |
| `KYUSHU` | 31 | `(8939, -1642, 895, 1247, 5915, 1030, 57, 2165, 5970)` |
| `FUYUNO` | 32 | `(5924, 2000, 268, 325, 7046, 821, 401, 2237, 5554)` |
| `SATOBI` | 28 | `(7198, 1159, -165, 1119, 6130, 943, 810, 1588, 5794)` |
| `FLAT` | 27 | `(8224, 67, -99, 620, 7664, -92, 268, 194, 7730)` |
| `GOLD` | 33 | `(7736, 385, 71, -118, 8011, 299, -186, 175, 8203)` |

Lens IDs (`[LENS KIND]`/`[LENS NO.]`) never enter the ISP matrix calculation, so Limited-series styles work with any lens once loaded into the Custom Image hook.

## 3. Virtual Film Magazine Architecture (Real-Hardware Target, FrEmulator Verified)

To eliminate the 9-slot limit and avoid colliding with the factory 4-way pad bindings (Down = Flash, Left = WB, Right = Custom Image, Up = Drive Mode):

- **12-slot Virtual Film Magazine** stored in ROM cave `0x107CD800..0x107CEFFF` (inside the 204.1 KiB `0xFF` run `0x107CCF7E..0x107FFFF7`): `00 NATIVE` + 4 Seasons + `SATOBI`/`FLAT`/`GOLD` + 4 Classic Films (`CLASSIC CHROME`, `VELVIA 50`, `KODACHROME 64`, `PORTRA 400`).
- **State & dynamic descriptor** placed in provably unreferenced on-chip SRAM `0x6A017800..0x6A0178FF` (zero `LDI:32` references `> 0x6A017000` in the entire 10 MB image; reset stack starts at `0x6A017000` growing down, RTOS stack at `0x6A010800`).
- **Carrier-slot multiplexing (`MOUNT: MUTED` default vs `MOUNT: GLOBAL`)**: in `MUTED` mode, factory slots `0..4, 6..8` remain 100% untouched while `Muted (5)` hosts the loaded virtual film roll. Pressing `INFO (0x09)` toggles `GLOBAL` override; `GREEN (0x16)` toggles A/B compare with `NATIVE`. Switching rolls (`00 NATIVE`..`11 PORTRA 400`) writes 10-byte defaults from `film_table + 0x26..0x2F` into `ModeParam[5]` (`0xC005D464`) and slot 5 of both `uset + 0x14` and shared master SDRAM `*(uset + 0x0C)` (`0xC005A790`), refreshes the 6-axis color radar polygon (`0x1023D4F8`), and triggers real-time OVF last-photo preview re-development via `0x10237818` (`0x01120052` `cmd=0x1C`). Before overriding a `USER` bank (`0..5`) with any film `01..11`, clean `Muted` slot-5 sliders are snapshotted into SRAM (`0x6A0178C0..0x6A0178F6`), and the 4-byte NVRAM save guard hook at `0x1048B4F6` (`0x10482F62` → `filmsim_nvram_save_hook`) temporarily swaps overridden banks back to clean `Muted` during NOR flash writes (`0x10004000`) before restoring live film sliders in RAM—so powering off in any film `01..11` never pollutes `Muted` in NVRAM, while selecting `00 NATIVE` always restores stock `Muted` defaults (`Key +4 / Contrast -3 / Sharpness -2`).
- **Conflict-free entry & modal key swallowing (`key_is_pressed` @ `0x104B73A2`)**: `ERASE (0x26)` (unused in shooting standby) opens/closes the modal menu. While open, navigation keys (`4WU/4WD/4WL/4WR/OK/MENU/INFO/GREEN/ERASE/FDL/RDL`) return `0` to native callers so Down never opens Flash. `SWS (0x00)` / `SWR (0x01)` shutter presses are never swallowed and immediately close the menu for instant capture.
- **Offline tools & PoC**:
  - `tools/inspect_custom_image.py` (`summary`, `matrices`, `curves`, `profiles`, `fit-sliders`, `preview`).
  - `mods/filmsim/filmsim.s` + `tools/fremu/K5FilmSimHarness.java` (`tools/fremu/build.sh --filmsim-demo --out-dir <dir>`; modular firmware guide: [../docs/mods/filmsim.md](../docs/mods/filmsim.md)).

For boot-recovery and flash-readiness findings prior to any hardware test, see [code-exec-and-patching.md](code-exec-and-patching.md).
