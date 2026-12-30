English | [简体中文](imx071-sensor-modes.zh-CN.md)

# Sony IMX071 SPI Register Map, Timing Tables & 18 LiveView Readout Modes

> Provenance: read-only static disassembly of `fw/fwdc218b_dec.bin` (FR80 BE, base `0x10000000`) plus live FR80 execution in Nikon FrEmulator (`tools/fremu/build.sh --imx071-probe`). No firmware bytes modified on disk.

## 1. `CCisDriver` & `CCisImx071` SPI Architecture

- **`CCisDriver`** (ctor `0x10696F48`, vtable `0x107C31A4`) embeds **`CCisImx071`** at `this+0x14` and the dual-TG timing manager at `this+0x46C`.
- **`CCisImx071`** (ctor `0x106AD55A`, vtable `0x107C5364`) maintains two `uint16_t[256]` arrays:
  - `staged_regs` (`this+0x010`)
  - `committed_regs` (`this+0x210`)
  - `spi_dev` = `{hw_ptr, cs_gpio}` (`this+0x410`), `force_write` (`+0x428`), `lock` (`+0x429`).
- **SPI wire protocol**: standard Sony Exmor 3-byte frame via `cis_spi_txrx_3b` (`0x106988E2`):
  - Write: `[0x02, reg_addr, reg_val]` (`cis_spi_write_reg @ 0x106AEAC0`, 128 total callers: 72 `LDI:32` + 56 `CALL:D`).
  - Burst write: `cis_spi_write_range @ 0x106AEB46` via `0x106989C0` / `0x106989EA`.
  - Read: `[0x82, reg_addr, 0x00]` (`cis_spi_read_reg @ 0x106AECE8`).
- Full 256/256 power-on defaults can be dumped directly via `python3 tools/inspect_imx071_modes.py spi-defaults`.

## 2. High-Value IMX071 SPI Control Registers

| Reg | Bits | Default | Setter VA | Role / SysParam |
| --- | --- | --- | --- | --- |
| `0x00` | `[0]` | `0` | `0x106ADF16` | `STANDBY` (`1` = standby) |
| `0x00` | `[1]` | `0` | `0x106ADF56` | Register hold / sync toggle |
| `0x00` | `[7:4]` | `0x0` | `0x106ADFAA` | Drive mode (`0`=Still, `1`=0x14/15, `2`=9..10/17..18, `3`=11/12, `4`=D..F/13, `5`=16) |
| `0x01` | `[1:0],[2],[6]` | `0` | `0x106ADFD4/FFC/07C` | Readout sub-mode & Still/LV select |
| `0x02..0x03` | `[11:0]` | `0x000` | `0x106AE0A8` | **`SVR`** (vertical sync extension; `CIS_SVR_SHR_SETTING`, `idx 0x1D`) |
| `0x06..0x07` | `[11:0]` | `0x001` | `0x106AE160` | **`SHR`** (electronic shutter line count; **Bug S1-B5** in mode `0x14`) |
| `0x08..0x0B` | `2×12b` | `0,0` | `0x106AE1B2/204` | Window readout params A/B (**Bug S1-B6** stale across mode switch) |
| `0x0E..0x0F` | `[11:0]` | `0x00C` | `0x106AE256` | Still black dummy start (`CIS_STILL_BLACK_DUMMY`, `idx 0x4A`, Still=`0x34`) |
| `0x1F..0x20` | `[10:0]` | `0x3FF` | `0x106AE33C` | Global analog `PGC` / ramp ref (init `0x200`) |
| `0x23` | `[0..2]` | `0,1,0` | `0x106AE382/A8/CE` | OB Clamp disable (**active-LOW arg**: `CIS_CLAMP_OFF`, `idx 0x49`) |
| `0x27..0x29` | `[5:0],[10:0]` | `0x1A,03,54` | `0x106AE4AA/CA` | OB Clamp area (`SET_STILL_CLAMP_AREA`, `idx 0x4C`, Still=`0x18,0x0E`) |
| `0x2C..0x33` | `4×12b` | `0×4` | `0x106AE5D8` | **4-channel Analog PGA (`PGC_R/Gr/Gb/B`)** |
| `0x4C`, `0x50` | `8b` | `0x73,0x34` | `0x106ADE8E/A0` | Row/column selector (`CIS_SELECT_OFF`, `idx 0x48` -> `0x71,0x35`) |
| `0x65`,`0x6A[3]`,`0x76..77`,`0xC3` | `8b/11b` | — | `0x106AE740..C2` | **ADC ramp timing** (`CHANGE_CIS_AD_TIMING`, `idx 0x51`) |
| `0x8E..0x8F` | `[3:0]` | `0x00,0x05` | `0x106AE6F4` | Gain-down index `min(15, (pgc-1)/32+1)` (**Bug S1-B8**: `0x8F` overwritten!) |
| `0xF8` | `[7]` | `0` | `0x106AE7D6` | Frame/register latch strobe (pulsed `1` then `0`) |
| `0xFA..0xFB` | `2×8b` | `0,0` | `0x106AE8C6/D6` | Still (`0x00,0x00`) vs LV/HS (`0x03,0x01`) output control |

## 3. Verified 4-Channel Analog PGA Formula (`0x10697890`)

For Q13 linear gain `g >= 0x2000` (`8192 = 1.0×`), `cis_calc_4ch_pga_gain` (`0x10697890`) computes in-place:

$$\text{code}_{ch} = \min\!\left(\text{0x0EFF},\; \left\lfloor \left(1.0 - \frac{8192.0}{g_{ch}}\right) \times 4095.0 + 0.5 \right\rfloor\right)$$

The [stock PGA check](../tools/fremu/K5Imx071Harness.java) executes 1,738 instructions in FrEmulator and checks codes 0, 2048, 3071 and 3839 for 1×, 2×, 4× and 16×. The last value is the `0x0EFF` ceiling. The driver test below also produces 3583 at 8×.

### 3.1 Movie gain from metering to the sensor and ISP

Run `python -m pytest -q tests/test_fremu_harnesses.py -k video_mod_gated` with local 1.07 firmware and FrEmulator. The [test](../tools/fremu/K5MovieGainChecks.java) supplies six samples where the AE solver returns. It models the camera mode, timing inputs, shutter device call and SPI endpoint. Firmware instructions copy the samples, calculate shutter registers, split the gain, construct SPI commands and write to memory-backed ISP registers. The experiment supplies no sensor pixels, physical histogram or recorded brightness measurements.

- At `1055195E` the service prepares a new batch. `104F2708` copies six original gains from AE object `+D0` to LiveView object `+3588`. In the test, `+3574` selects zero-based slot 2 for a separate copy at `+3550`. The video hook at `10551A6E` changes this copy.
- `105474B8` handles the per-frame updates. Shutter and gain indices are at `+3570` and `+3572`. The second hook at `1054755E` reads an original slot. Seven calls select `0,1,2,3,4,5,5`. The service copy, all six slots and the AE source remain unchanged during these updates. Each hook compensates its own input once.
- `10553CB8` applies calibration to four channels and `10697890` calculates the analog codes. `10553D4C → 1069786C → 106AE5D8` prepares the write to sensor registers `2C..33`. `10549EF8 → 1052348E` sends the digital gain to four ISP banks. Each bank retains the low 11 bits at `+D4/D6/D8/DA`.
- Three LiveView modes, two calibration paths and 16 ISO selections each run in standby, recording and seven per-frame updates. All 864 checks verify a ten-byte SPI request, four analog gain codes and 16 ISP writes.

### 3.2 Two corrections in the optional video module

**Short exposures with Auto ISO.** Let `g` be metered Q13 gain (8192 is unity), `a` metered time and `t` applied shutter time, both in microseconds. At `g = 16384, a = t = 250`, the previous calculation `((g >> 4) × (a >> 2)) / max(1, t >> 6)` yielded 21162, an excess of 29.16%. The module now keeps the 64-bit product from `MULU`, restores `MDH` after `DIV0U` and runs 32 `DIV1` steps to compute `floor(g × a / t)`. A quotient wider than 32 bits saturates immediately. The initial Auto ISO range is `8192..1048576`. A zero timing input preserves the incoming gain. Both times start at 20833 on cold boot.

**Digital gain at high ISO.** Let `s` be the analog gain split stored at LiveView object `+42AC`. `10551DBA..105520AC` derives it from the mode and calibration. The test copies the two 11703 values at image addresses `10008164/66` to the simulated settings object. It also exercises the 8192 path via option `52`. An individual camera may have different calibration values.

| LiveView mode | Coefficient | Split `s` | Maximum applied Q13 gain |
| --- | ---: | ---: | ---: |
| `10`, `02` | 11703 | 45875 | 366999 |
| `10`, `02` | 8192 | 65536 | 524287 |
| `04` (control) | 11703 | 28740 | 229919 |
| `04` (control) | 8192 | 41057 | 328455 |

For a gain request `q > s`, stock code calculates `floor(1024 × q / s)` and shifts right by two before writing to the ISP. At `q = 8 × s` the 11-bit field wraps to zero. With `s = 45875`, raising the ISO selection from 3200 to 4500 previously changed the register value from 1462 to 20. The [module](../mods/video/video.s) now limits overridden requests to `8 × s − 1` for a nonzero split, giving 2047 in this example. AE-L saves the applied value. Stock metering without an override bypasses the limit. All menu selections remain available, and the highest ones can produce identical output.

## 4. 23-Row HD/VD Timing Tables (`27 MHz` Master Clock)

Tables: HD `0x107C53DC`, VD `0x107C5494`, `V_lines` `0x107C554C` (`div` map: `0x0000→1`, `0x0400→4`, `0x0800→16`, `0x0C00→64`).
Key rows (full 23 rows via `python3 tools/inspect_imx071_modes.py timing-table`):
- **Row 0 (Still)**: `div=1, HD=1040, V=3346` → `f_H = 25,961.5 Hz`, `7.76 fps` (`ENABLE_SR_TRIGGER_26KHZ` forces `HD=1040`; `CAPTURE_ALL_PIXEL` forces `HD=1056`).
- **Row 1 / 2 / 4 (Video)**: `HD=517 (24 fps)` / `540 (25 fps)` / `600 (30 fps)`.
- **Row 5 / 7 / 8**: `60.00 / 100.00 / 119.89 fps` (`f_H = 67.5 kHz`).
- **Row 22 (logical mode `0x0C`)**: `div=1, HD=520, V=258` → **`201.25 fps`** (`VD=8385`).

## 5. All 9 LiveView / Video CIS Descriptors (18 Modes)

| Slot | Init VA | Active W×H | Raw W×H | Sensor Span | BPL | Readout Role |
| ---: | --- | --- | --- | --- | ---: | --- |
| 0 | `0x1054FA38` | `1620×1072` | `1664×1092` | `1664×1092` | `2496` | 3:2 LV / still preview (modes 1,2,3,12) |
| 1 | `0x1054FCC2` | `1620×912` | `1664×932` | `1664×932` | `2496` | 16:9 LV / Movie (modes 4,5) |
| 2 | `0x1054FFA6` | `1430×1072` | `1472×1092` | `1472×1092` | `2208` | 4:3 LV (modes 6,7) |
| 3 | `0x105502A0` | `1620×208` | `1664×228` | `1664×228` | `2496` | Wide strip (mode 8, fast CDAF) |
| 4 | `0x10550540` | `1560×624` | `1600×644` | `1600×644` | `2400` | Reduced-height fallback (modes 9,13,14) |
| 5 | `0x105507F0` | `512×448` | `544×468` | `1632×468` | `816` | **9Mix / 3×3 binning** (modes 10,11,15) |
| 6 | `0x10550ADE` | **`2432×912`** | `2464×932` | `4928×932` | `3696` | **2:1 HBin 16:9** (mode 16) |
| 7 | `0x10550CB2` | **`4860×1072`** | `4928×1092` | `4928×1092` | `7392` | **HFul 1:1 horizontal** (mode 17) |
| 8 | `0x10550F6A` | **`4928×256`** | `4960×276` | `4960×276` | `7440` | **HFul strip** (mode 18, 1:1 CDAF) |

`LV_MODE` (`idx 0x42`, enable `+0x119`, selector `*(u32*)(sysparam+0x11C)`) overrides via jump table `0x1079016C`:
- `0 → 0x0A` (`9Mix 512×448`)
- `1 → 0x03` (`3:2 1620×1072`)
- `2 → 0x11` (**`HFul 4860×1072`**)
- `3 → 0x10` (**`2:1 HBin 2432×912`**)
- `4 → 0x08` (`Strip 1620×208`)
- `5 → 0x0E`, `6 → 0x0D` (`Fallback 1560×624`)

See also [still-iq-and-raw-pipeline.md](still-iq-and-raw-pipeline.md), [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md), and [video-sensor-and-raw.md](video-sensor-and-raw.md).
