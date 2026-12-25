English | [简体中文](firmware-bugs-and-audit.zh-CN.md)

# Complete 3-CPU Stock Firmware Bug Audit (PENTAX K-5 IIs 1.07)

> Provenance: static disassembly across FR80 (`fw/fwdc218b_dec.bin`), Body-CPU (`fw/bodycpu_fr.bin`), and FM3 Sub-CPU (`fw/subcpu_arm.bin`), with live reproduction of **S1-B1** and **S3-B1** in FrEmulator (`tools/fremu/build.sh --imx071-probe`) and **S4-B2** in Unicorn (`tools/emulate_subcpu.py`).

## 1. Summary Table (46 Confirmed Bugs, Quirks & Dead Paths)

| ID | CPU | Severity | Exact VA | Root Cause & Verified Fix |
| --- | --- | --- | --- | --- |
| **S1-B1** | FR80 | **HIGH** | `0x106AEAC0` (`0x106AEAEA`) | Signed `CMP #0x100,R5; BGT` (`ed 29`) allows `reg == 0x100` **and** `reg < 0`. **Live-reproduced in FrEmulator**: emits `[02:00:42]` and overwrites `spi_dev.hw_ptr` (`C0910000 -> 00420000`). Fix: `ed -> e5` (`BNC`, unsigned `>= 0x100`) at file offset `0x6AEAEA` (1 B). |
| **S1-B2** | FR80 | **HIGH** | `0x106AEB46` (`0x106AEB80/8C`) | Signed `CMP #0x100,R9/R11; BLE` (`ec 04`) allows `== 0x100` and `< 0` in `cis_spi_write_range`. Fix: `ec -> e4` (`BC`, unsigned `< 0x100`) at `0x6AEB80` & `0x6AEB8C` (2 B). |
| **S1-B3** | FR80 | MED | `0x106ADB88` / `0x106ADB9C` | Signed `CMP #0x100,R5; BGT` (`ed`) in `cis_set_staged_reg` / `cis_get_committed_reg`. Fix: `ed -> e5` (`BNC`, unsigned `>= 0x100`) at `0x6ADB88` & `0x6ADB9C` (2 B). |
| **S1-B4** | FR80 | MED | `0x106AE420/37` & `0x106AE46A/81` | Bitmask typo `#0xF1`/`#0xFFFFFF0E` instead of `#0xF8`/`#0xFFFFFF07` after `LSL #3` (drops bit 3, clobbers bits `[2:1]`). Fix: `cf1c->cf8c` & `0e->07` ×2 (4 B). |
| **S1-B5** | FR80 | MED | `0x10698744` (`0x698747`) | Copy-paste in `CCisDriver::apply_cfg` mode `0x14` (`HFul 4860×1072`): loads `SVR` (`+0x4E0`) into `SHR` (`+0x0C`). Fix: `e0 -> e2` (`+0x4E2`) at `0x698747` (1 B). |
| **S1-B6** | FR80 | MED | `0x106984E2..0x10698874` | Shared `this+0x4A4` `mode_struct` leaves stale `reg 0x01[6]` and `0x08..0x0B` across mode switches. |
| **S1-B7** | FR80 | LOW-MED | `0x106AE684` (`0x106AE6B4`) | Missing `else` overwrites `0x4E` branch (`DF=0xE8, E4=0x02`) with `(0xE0, 0x20)`. Fix: `8b 94 -> e0 19` (`BRA 0x106AE6E8` shared tail) at `0x6AE6B4` (2 B). |
| **S1-B8** | FR80 | LOW | `0x10697524` / `0x106AE8B6` | `pgc==0` yields `idx=1`; full-byte `0x8F` overwrite clobbers `0x8F[0]` gain-down bit. |
| **S1-B9** | FR80 | LOW | `0x106AE80A` / `0x106974BC` | Drops `mode_struct+0x14` (`0x23[4]`); no `0..0xFFF` clamp on `SVR`/`SHR`; no `< 3` guard in `CHANGE_CIS_AD_TIMING`. |
| **S2-B1** | FR80 | MED | `0x1050F96C..0x1050F9AC` | **H-Shading Correction (`R8+0x51`) is dead code**: writes `0` on every branch, never `1`. |
| **S2-B2** | FR80 | MED | `0x1052C0CA..0x1052C0EE` | `ENABLE_STILL_WINDOW_MODE` subtracts `0x3C` from unsigned `+0x7A` (`1 - 60 = 0xFFC5` when combined with `CAPTURE_ALL_PIXEL`). |
| **S2-B3** | FR80 | LOW | `0x1050FB78` (`0x50FB78`) | `SET_STILL_CLAMP_LEVEL` compares unsigned `LDUH` vs `0x3E8` (`1000`) with signed `BLE` (`ec`). Fix: `ec -> ee` (`BLS`) at `0x50FB78` (1 B). |
| **S2-B4** | FR80 | LOW | `0x1052C732..0x1052C760` | `CAPTURE_ALL_PIXEL_V` silently overwrites `CAPTURE_ALL_PIXEL` width `5056 -> 4976`. |
| **S2-B5** | FR80 | LOW | `0x10520998..0x105209A4` | Dead JPEG target-size clamp `CMP #0x7FFFF` after `EXTUH` (max `0xFFFF`). |
| **S3-B1** | FR80 | MED | `0x1069E314` (`0x1069E31C`) | Copy-pasted from bit-6 getter `0x1069E2FE`: left `AND #0x40` (`c4 00`) before `SUBN #0x80` on `0x40040800` (**always returns `0`**; setter is `0x1069E2D0` `OR #0x80`). Fix: `c4 -> c8` at `0x69E31C` (1 B). |
| **Row3-V** | FR80 | MED | `0x107C5552` (`0x7C5552`) | `TimingMgr` Row 3 (`48.00 fps`, `VD = 8789×64`) copy-pasted `V_lines = 2176` (`0x0880`) from Row 1 (`24.00 fps`) instead of `1088` (`0x0440`). Fix: `08 80 -> 04 40` (2 B). |
| **S3-B2** | FR80 | MED | `0x104CB6B4..0x104CB716` | Swapped `max(100)` / `min(10000)` clamps in M-JPEG Q rate-control `95..105%` band (mitigated by exit clamp). |
| **S3-B3** | FR80 | MED | `0x10556D00..0x10556D30` | `LV_INTEG_TIME` silently skipped unless DebugMode slot 3 (`0x5AA5A55A`) **and** `ENABLE_PHASE_CTL_GUI != 0`. |
| **S3-B4** | FR80 | LOW | `0x10621B32..0x10621B6A` | Asymmetric full-register overwrites on `audio_reg_bit_a` (`+0xC0`) / `audio_reg_bit_b` (`+0xC8`). |
| **S4-B1** | FM3 | **HIGH** | `0x018AC` (`0x018B2`) | GPS upload `cmd=0x06` checks `seq == 12` instead of `<= 12`, immediately overwriting `0x200027A0` (parsed mag/accel array) on `seq >= 13` and up to `+3,315 B` toward MSP `0x200037B8`. Fix: 12 B in-place unsigned `cmp r3, #12; bhi #0x190c` guard at `0x018B2`. |
| **S4-B2** | FM3 | **HIGH** | `0x0AC64` | **AstroTracer solar-day bug**: `0x3898825A = 7.2722047e-5 rad/s` (`2π/86400`) instead of sidereal `2π/86164.0905` → **`-0.2731%` systematic under-tracking** (~4.9″/300 s at equator). Fix: `5a 82 -> 40 ed` (`0x3898ED40`, 2 B). |
| **S4-B3** | FM3 | MED | `0x03EBA` / `0x04014` | AstroTracer 2.5 MHz signed `sdiv` tick wraps negative at **`858.99 s` (~14.3 min)**. Fix: unsigned `udiv` + carry saturation (`1,717.98 s`). |
| **S4-B4** | FM3 | **HIGH** | `0x03EAC` / `0x0400A` | **2-second initial dead-zone + 1.5 s lag + 1 Hz stair-step**: `table[0] == (0,0,0)` (`t=0`), so `sec=0` and `sec=1 -> table[0]` hold sensor at `(0,0,0)` for `0..1999 ms` (~2.76 px trail at 200 mm!). Fix: `0x016200` sub-millisecond Q8 (`32/125`) linear interpolator on both `0x03EAC` and `0x0400A`. |
| **S4-B5** | FM3 | MED | `0x04114` (`0x04116`) | AstroTracer test generator writes `301` entries (`0x12D`) into 300-entry buffer `0x1FFFF300` (6 B overflow at `0x1FFFFA08`). Fix: `2d -> 2c` (`300`, 1 B). |
| **S4-B6** | FM3 | **HIGH** | `0x01362` / `0x01464` | Unrestricted `MEM C->D` / `D->C` arbitrary RAM/MMIO R/W; `dst == NULL` hangs forever at `0x01540`. |
| **S4-B7** | Body | MED | `0x000D6AD0` / `0x000D6C96` | Unchecked index into K-mount lens table `0x000F5FA4` (spans only `0x00..0x3F` of 21 contiguous jump tables) executes `CALL @R0` OOB. |
| **S4-B8** | Body | LOW | `0x000D6C00..0x000D6C06` | Open-bus `0xFF` timeout silently collides with valid `0x00` lens reply; hard-coded 2-retry abort (`0x000D6A88`/`0x000D6C34`). |
| **W3A-B1** | FR80 | MED | `0x104C6EE2` / `0x104C6EF2` | Off-by-one `BLS` (`ee 04`, `<=`) instead of `BC` (`e4 04`, `<`) in 1×-stride DPC interpolator `0x104C6EB6`. Fix: `ee -> e4` ×2 (2 B). |
| **W3A-B2** | FR80 | MED | `0x104C6DC4..0x104C6E58` | No neighbor clamp and no `R0 == 0` guard before `DIV0U` in DPC interpolators; Bayer loop checks 6/8 outer slots. |
| **W3A-B3** | FR80 | LOW | `0x104C0342..0x104C0362` | `(BayerFrameOperation)` fills `0x9E080` `u16`s with `0x0080` before 32-byte aligning `@0xC005D3D0`. |
| **W3A-B4** | FR80 | LOW | `0x1052FB48..0x1052FB82` | Latent `DIV0U` in dead `0x1052FAB2`: zero-check runs before `LSR R1`. |
| **W3A-B5** | FR80 | MED | `0x1052FD68..0x1052FF0C` | Slice Bulb `K` hardcodes `1.43f` (ignores `ENABLE_DARK_FRAME_TV_RATIO`), clamps cooling `ΔT` to `0`, no upper clamp (`int32` overflow), channel-0-only scaling. |
| **W3A-B6** | FR80 | LOW | `0x10530470..0x10530556` | Slice Bulb applies two separate truncating `ASR #12` shifts (±1 LSB bias) and hard-clamps negative results to `0`. |
| **W3A-B7** | FR80 | INFO | `0x1052A232` / `0x105354FC` | `ENABLE_ROLLING_STILL` has no silent electronic shutter / EFCS bypass. |
| **W3A-B8** | FR80 | INFO | Multiple | Confirmed 0-caller dead functions: `0x104C6372`, `0x104F9B20`, `0x104C64CE`, `0x1052FAB2`, `0x1053061A`, `0x1053511E`. |
| **W3B-B1** | FR80 | MED | `0x105526B2..0x105526B4` | `param 0x111 == 0` (`24p`) defaults to LV logical `0x01` (3:2 `1620×1072`) instead of 16:9. |
| **W3B-B2** | FR80 | LOW | `0x1035488E..0x1035489E` | Remaining-time estimator collapses `0x111` to `== 2 ? 30 : 25` fps. |
| **W3B-B3** | FR80 | INFO | `0x1052B94E..0x1052B96A` | `60 fps` / Row 5 exists in AVI/timing tables but is omitted from core FPS/LV/CCis dispatch. |
| **W3B-B4** | FR80 | LOW | `0x1055314A/72` | Allocates 32 MiB of `4:2:2` YUV pools then hardcodes `4:2:0` (8 MiB wasted; enables zero-alloc `4:2:2` patch). |
| **W3C-B1** | FR80 | LOW-MED | `0x1050F8CA..0x1050F910` | V-Shading threshold (`sv8 > 0x40`) omits the `-8` (`-1 EV`) shift for Highlight Correction (`R8+0x52`). |
| **W3C-B2** | FR80 | INFO | `0x1051805C` | Stubbed always-`0` gate (`RET:D; LDI:8 #0,R4`) with 4 callers on `id 0xD3` path. |
| **W3D-B1** | Body | **MED-HIGH** | `0x000A6744..0x000D40BE` | Unbounded mutual recursion if FR80 echoes any `0x40..0x5F` opcode in `0x342CE` (SRAM stack overflow risk). |
| **W3D-B2** | FR80 | *False pos.* | `0x1045C950..0x1045C9D0` | *Reclassified (NOT a bug)*: `0x1045C952: BNE:D 0x1045C9A6` executes `0x1045C954: CMP #1,R0` in its delay slot before `0x1045C9A6: BNE:D` (valid GCC `fcc911` scheduling; do not modify). |
| **W3D-B3** | FR80 | LOW | `0x1049DC54..0x1049DC7C` | Unchecked index into 19-entry `0x1077F6DC` flag table (only `!= 0x10` checked). |
| **W3D-B4** | Body | LOW-MED | `0x000B74B8/D8`, `0x000E647C` | Unchecked divide-by-zero in SAFOX X color-channel calibration and `COLOR CORT` pulse conversion. |
| **W3D-B5** | Body | LOW | `0x0009B400..0x0009B436` | Unchecked step index into 6-byte 1/3-EV LUTs (`0xEF09C/A2/A8`). |
| **W3D-B6** | Body | INFO | `0x000D6CA6..0x000D6CAA` | `uint8_t` lens-block counter `0x35E0D` wraps silently without saturation. |

All **10 verified in-place FR80 surgical fixes (`18` changed bytes across 16 sites: S1-B1, S1-B2, S1-B3, S1-B4, S1-B5, S1-B7, S2-B3, S3-B1, Row3-V, W3A-B1)** are integrated into both [../tools/build_filmsim_fw.py](../tools/build_filmsim_fw.py) (`--stage s3-filmsim-bugfix`) and [../tools/build_iq_video_fw.py](../tools/build_iq_video_fw.py), and verified live in FrEmulator; additionally, all **5 FM3 AstroTracer & O-GPS1 fixes (`S4-B1..B5`)** are integrated into [../tools/build_filmsim_fw.py](../tools/build_filmsim_fw.py) (`--stage s4-filmsim-astro`) and verified live in Unicorn ([../tools/emulate_subcpu.py](../tools/emulate_subcpu.py) `--verify-astro-patched`). Machine-readable summary: `python3 tools/inspect_imx071_modes.py bugs-summary --json`.
