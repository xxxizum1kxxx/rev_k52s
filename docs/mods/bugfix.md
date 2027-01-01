English | [简体中文](bugfix.zh-CN.md)

# Module 1: Stock Firmware Bug Fixes (`mods/bugfix` — Always Enabled)

`bugfix` is the mandatory base module of [`mods/build_fw.py`](../../mods/build_fw.py). It is unconditionally enabled on every custom firmware build and applies all **20 instruction-verified fixes** from the closed 47-item triple-CPU firmware audit ([../../notes/firmware-bugs-and-audit.md](../../notes/firmware-bugs-and-audit.md)).

## 1. What Gets Fixed (20 Verified Stock Bugs)

### A. FM3 Sub-CPU AstroTracer & O-GPS1 Fixes (`5` bugs — Section S `0x016200`)

| Bug ID | Stock Defect & Field Impact | Surgical Fix in `mods/bugfix` |
| --- | --- | --- |
| **S4-B1** | O-GPS1 `cmd=0x06` checked `seq == 12` instead of `seq <= 12`; malformed `seq >= 13` packets overflowed RAM past `0x200027A0` by up to `+3,315 B` toward `MSP` | 12-byte unsigned `cmp r3, #12; bhi` bounds guard at FM3 `0x018B2` |
| **S4-B2** | AstroTracer used mean solar day angular rate $2\pi / 86400$ instead of Earth sidereal rotation rate $2\pi / 86164.0905$, causing systematic **$-0.2731\%$ under-tracking** on long focal lengths | Exact IEEE-754 single-precision sidereal rate `0x3898ED40` at FM3 `0x0AC64` (`2 B`) |
| **S4-B3** | Signed 32-bit `sdiv` on the 2.5 MHz hardware tick counter overflowed negative at **`858.99 s`** (~14.3 min) | Unsigned `udiv` with carry saturation up to `1,717.98 s` inside FM3 flash cave `0x016200` |
| **S4-B4** | Stock playback indexed `table[sec - 1]` against `table[0] = (0,0,0)`, leaving the sensor **completely stationary for the first `2.000 s`** (`0..1999 ms`) of every exposure, followed by a 1.5 s lag and 1 Hz stair-step jitter | Sub-millisecond Q8 (`32/125`) 3-axis linear interpolator (`astro_interp_q8_update` @ `0x016200`) hooked into both playback paths (`0x03EAC`, `0x0400A`) |
| **S4-B5** | AstroTracer self-test generator (`0x04106`) wrote `301` entries into the `300`-entry buffer at `0x1FFFF300` (6-byte overrun) | In-place loop limit fix `301 -> 300` at FM3 `0x04114` |

### B. Long-Exposure Slice Bulb, RAW ISP & DPC Fixes (`5` bugs — FR80 + Cave `0x107D2000`)

| Bug ID | Stock Defect & Field Impact | Surgical Fix in `mods/bugfix` |
| --- | --- | --- |
| **W3A-B5** | `slice_bulb_calc_k` hardcoded `1.43f` (ignoring `ENABLE_DARK_FRAME_TV_RATIO`), clamped cooling $\Delta T < 0$ to `0`, **skipped storing `K_q12` whenever $K < 1.0$** (`0x1052FEE4`), lacked an upper clamp, and applied R-channel `K` to all 4 Bayer channels | NOP cooling clamp (`0x52FDA4`) + cave helpers (`0x107D2000`) honoring `sysparam 0x34/+0x12E` or exact `10.0/7.0`, unconditionally storing rounded `[1, 65535]` `K_q12`, and applying independent 4-channel `[R, Gr, Gb, B]` scaling |
| **W3A-B6** | Two truncating `ASR #12` shifts in Slice Bulb dark subtraction introduced $\pm 1\text{ LSB}$ bias | Cave helpers add `+0x800` half-LSB rounding before every `ASR #12` across OB offsets, Bayer pixels, and BT.601 block stats while preserving the `>= 0` floor required by unsigned `BLS` 12/14-bit packers (preventing `-1` from wrapping to `0x3FFF`) |
| **W3C-B1** | V-Shading threshold (`sv8 > 0x40`) forgot to subtract `-8` (`-1 EV`) when Highlight Correction (`R8+0x52`) was active | Cave hook at `0x1050F906` idempotently refreshes `hl_corr_eval` (`0x1050F9AE`) and applies the `-8` shift before threshold comparison |
| **W3A-B1** | 1x-stride Defect Pixel Correction (`0x104C6EB6`) used `BLS` (`<=`) instead of `BC` (`<`) on `x < width` and `y < height` bounds | 2-byte in-place `BLS -> BC` fix at `0x4C6EE2` and `0x4C6EF2` |
| **S2-B3** | `SET_STILL_CLAMP_LEVEL` compared unsigned 16-bit clamp value against `1000` (`0x3E8`) with signed `BLE` | 1-byte `BLE -> BLS` fix at `0x50FB78` |

### C. IMX071 CMOS SPI Driver & Sensor Timing Fixes (`7` bugs — FR80 In-Place)

| Bug ID | Stock Defect & Field Impact | Surgical Fix in `mods/bugfix` |
| --- | --- | --- |
| **S1-B1..B3** | Signed `CMP #0x100; BGT/BLE` in `cis_spi_write_reg`, `cis_spi_write_range`, `cis_set_staged_reg`, and `cis_get_committed_reg` allowed `reg == 0x100` or negative indices, corrupting `spi_dev.hw_ptr` (`+0x410`) | 5-byte unsigned `BNC`/`BC` bounds fixes (`0x6AEAEA`, `0x6AEB80/8C`, `0x6ADB88/9C`) |
| **S1-B4** | Register `0x24`/`0x25` setters used typo bitmasks `0xF1`/`~0xF1` (`0xFFFFFF0E`) after `LSL #3` instead of `0xF8`/`~0xF8` (`0xFFFFFF07`) | 4-byte bitmask fix across setters A and B (`0x6AE420/37`, `0x6AE46A/81`) |
| **S1-B5** | `CCisDriver::apply_cfg` Mode `0x14` (`HFul 4860×1072`) copy-pasted `SVR` (`+0x4E0`) into `SHR` (`+0x0C`) | 1-byte offset fix `+0x4E0 -> +0x4E2` at `0x698747` |
| **S1-B7** | Missing `else` in `set_reg_44_df_e4` caused branch `0x4E` (`DF=0xE8, E4=0x02`) to fall through and overwrite `(0xE0, 0x20)` | 2-byte `BRA 0x106AE6E8` shared tail jump at `0x6AE6B4` |
| **Row3-V** | `TimingMgr` Row 3 (`48.00 fps`) copy-pasted `V_lines = 2176` (`0x0880`) instead of `1088` (`0x0440`) | 2-byte table fix at `0x7C5552` |

### D. Movie 24p Framing, Remaining-Time & HDMI Register Fixes (`3` bugs — FR80 + Cave `0x107D2000`)

| Bug ID | Stock Defect & Field Impact | Surgical Fix in `mods/bugfix` |
| --- | --- | --- |
| **W3B-B1** | Selecting `24p` movie (`param 0x111 == 0`, `LV 0x01`) kept true `24.00 fps` sensor timing (`CIS 0x09`) but routed LiveView preview framing and LCD letterbox through 3:2 geometry instead of 16:9 | Updates `LV_MODE_JTBL[0]` (`0x7900A0`), aspect table `[0]` (`0x78FF44`), and 4 framing/letterbox hooks (`0x10551E1C`, `0x1054AF24`, `0x1054AFE4`, `0x10555278`) to 16:9 while preserving `CIS 0x09` `24.00 fps` |
| **W3B-B2** | Movie remaining-time estimator collapsed `param 0x111` to `== 2 ? 30 : 25`, miscalculating `24p` capacity by ~4.2% | Cave hook at `0x1035488E` mapping `0 -> 2400`, `1 -> 2500`, `2 -> 3000` with delay-slot preservation |
| **S3-B1** | `0x40040800` bit-7 HDMI status getter masked with `AND #0x40` before `SUBN #0x80`, always returning `0` | 1-byte mask fix `AND #0x80` at `0x69E31C` |

## 2. Implementation & Live Dual-Emulator Verification

- Source files: [`mods/bugfix/module.py`](../../mods/bugfix/module.py) and [`mods/bugfix/fr80_cave.s`](../../mods/bugfix/fr80_cave.s).
- Every build automatically runs:
  1. `tools/fremu/build.sh --verify-bugfix <patched_fr80_dec.bin>` (`K5Imx071Harness --verify-patched --verify-cave-bugfixes`) executing all 15 FR80 fixes live in Nikon FrEmulator.
  2. `tools/emulate_subcpu.py --verify-astro-patched <patched_subcpu.bin>` executing all 5 FM3 Cortex-M3 fixes live in Unicorn.
