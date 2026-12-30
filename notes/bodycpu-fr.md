English | [简体中文](bodycpu-fr.zh-CN.md)

# Body Control CPU (`KB541CPU.BIN`, Fujitsu FR `MB91Fxxx`)

[The CPUCOM experiment](cpucom.md) exercises 26 startup frames, two short lens updates and three error paths on the native scheduler.

> Provenance: static disassembly/Ghidra analysis (`ghidra/K5IIs_BodyCPU.gpr`, `fw/bodycpu_fr.bin`, `fw/fwdc218b_dec.bin`) and dynamic verification in FrEmulator (`tools/fremu/K5BodyCpuHarness.java`). No claims are made from real-camera execution.

## 1. Image layout & Ghidra stats

Extract cleanly with `python3 tools/pentax_fw.py extract-body fw/fwdc218b.bin fw/bodycpu_fr.bin`:
- Size: `0x80000` (512 KiB), SHA-256 `35c19573aa98750a09976c774ac7077254d4037b2f94a17254fc8d9d1293d843`.
- Header (`0x0000–0x007F`): magic `OIOSMUO`, copyright, model string `PENTAX K-5II s`, model code `541` (`0x021D`) at `0x60`, script id `77681` (`0x12F71`) at `0x64`, marker `0x021D021D A55A5AA5` at `0x70`.
- Linear mapping: **`0x00080000–0x000FFFFF`** (big-endian Fujitsu FR `MB91Fxxx`).
- Live calibration sector: `0x78000–0x7BFFF` (`0x000F8000–0x000FBFFF`, 16 KiB **`KB541CPU.ADJ`**, header `[0x00000006, 0x002F0000]`). Updater read-back check `FUN_104B5022` skips word indices `0x1E000..0x1EFFF` (`0x78000..0x7BFFF`) to preserve per-body calibration.
- Ghidra 12.2 (`fr81:BE:16:default`, `fcc911`, 2,524 seeds): **`3,190` functions**, **`179,193` instructions**, **only `1` error bookmark**.
- Top internal IO registers: `0xFFFFFF3E` (59), `0xFFFFFF7F` (52), `0xFFFFFF66` (23), `0xFFFFFF0F` (19), `0xFFFFFF4E` (19), `0xFFFFFF64` (12), `0xFFFFFE52` (11), `0xFFFFFE88` (11), `0xFFFFF942` (9).

## 2. Vector table (`TBR @ 0x000FFC00`) & reset execution

The hardware default `TBR` (`0x000FFC00`, file offset `0x7FC00`) holds 66 valid ROM vectors, with **14 unique non-default ISRs** (default stub `0x000C7DE8`):

| Vector / INT | Handler | Vector / INT | Handler |
| --- | --- | --- | --- |
| `0x00` (Reset) | `0x0008B55C` | `0x29` | `0x000C7CF0` |
| `0x11` | `0x000C7BC0` | `0x2D` | `0x000C7B7A` |
| `0x12` | `0x000C7C2A` | `0x33` | `0x000C7AA2` |
| `0x13` | `0x000C7C92` | `0x35` | `0x000C7AC6` |
| `0x14` | `0x000C7D6C` | `0x36` | `0x000C7AF4` |
| `0x26` | `0x000C7B26` | `0x38` | `0x000C7B22` |
| `0x39` | `0x000C7B24` | `0x3A` | `0x000C7A44` |

### FrEmulator verification (`tools/fremu/build.sh --body-cpu`)

[K5BodyBootChecks](../tools/fremu/K5BodyBootChecks.java) loads the stock Body image at `0x80000` with executable RAM `0x30000..0x47FFF`, a low register window and the reset TBR. It presets all 48 KiB at `0x34000..0x3FFFF` before running the reset vector.

```text
Body-CPU magic="OIOSMUO" model="PENTAX K-5II s" code=541 (0x21D) scriptId=77681
TBR=0x000FFC00 reset=0x0008B55C uniqueNonDefaultISRs=14
ADJ@0x000F8000 hdr=[0x00000006, 0x002F0000]
Reset slice steps=40827 stopPc=0x0003E30A sp=0x0003FFE4 bss_word=0x00000000
Body reset: 49152 bytes cleared, 3866 bytes copied across 3 regions [PASS]
Body startup: 7266408 steps to 80080, 32 ADC samples, 470 serial transfers [PASS]
PASS: Body-CPU FR image verified and reset slice executed in FrEmulator.
```

At `0x8B576` the original code has set SP to `0x3FFFC` and cleared all 49,152 bytes. The test then fills each copy destination with the inverse of the corresponding ROM byte. It checks all three copies at `0x8B61E` and the two-byte gap at `0x3EA52`.

| ROM source | RAM destination | Byte count |
| --- | --- | --- |
| `0xFCAB4` | `0x3F2A0` | `0x468` |
| `0xFC000` | `0x3E000` | `0xA52` |
| `0xFCA54` | `0x3EA54` | `0x60` |

The call at `0xC68C8` enters the second copy at `0x3E30A` with argument 3 and RP `0xC68CA`. After the two RAM routines, the word at `0320` is `0F00`. The test mirrors clock requests `E0,E2` from `0510` to `0511`, supplies two ready reads at `00F2`, and completes 32 ten-bit ADC conversions with sample 512. Serial peers at `0074,0060,008C` supply zero data for 250, 4 and 216 transfers. These are synthetic peripheral inputs. The firmware executes the original loops and calls.

The hardware initialization routine `0xC6C72` returns to `0xC6C32`. The application then calls `0x80382 → … → 0x80536 → 0x801A6`. The relative call at `0x801AA` reaches **`0x80080`** with R4 = 9 and RP `0x801AC`. The regression stops before executing this target. Continuing in the stock image produced an unsupported instruction at `0x80086` in FrEmulator. The image hash matches section 1. No return value is assumed. This trace does not reach the [CPUCOM experiment](cpucom.md) at `0xC6EB4`. The reported step counts apply to this emulator and these inputs.

A separate Ghidra 12.2 import reproduced the three RAM copies and checked the [Body symbol table](bodycpu-names.tsv) under `-noanalysis`. All 238 function entries and 12 distinct table addresses matched. `0xF5FA4` has two names and `0xD6C00` labels an instruction inside `0xD6BA2`, giving 252 names at 251 addresses. This targeted import covers a subset of the historical analysis in section 1.

## 3. FR80 requests and Body-CPU dispatch

`python3 tools/callers.py 1049d3ea` finds 61 absolute references from `LDI:32` and 40 relative calls. [K5BodyIpcChecks](../tools/fremu/K5BodyIpcChecks.java) executes **101 wrappers for 100 subcommands** from entry through `body_ipc_send` (`0x1049D3EA`). It assumes lock acquisition succeeds and stops at the event service before transport. Each wrapper supplies two indices. `R6` selects one of 17 header records at `0x1077F418` and `R7` selects one of 100 (selector, length) pairs at `0x1077F43A`. Reply tables start at `0x1077F502` and `0x1077F524`. All records are two bytes. `0x1049D266` returns index 17 if none of the 17 reply headers match, tested for all 256 input bytes.

Header, index and wrapper addresses below are hex. Lengths are decimal bytes in selector order, starting at selector 0 within each header. The first pending bit is relative to bit 0 of `0x342EC`, least significant bit first. The two wrappers for `R7=10` share the same `84/04` row. `0x1049C3F0` requests the two reply data bytes, `0x1049C432` supplies a null destination.

| R6 | Header | R7 | First..last entry | TX lengths | Reply lengths | First bit |
| --- | --- | --- | --- | --- | --- | ---: |
| `02` | `82` | `00..07` | `1049C11A..1049C258` | `2,2,2,2,39,4,1,2` | `1,1,1,1,1,1,1,1` | 2 |
| `03` | `83` | `08..0B` | `1049C286..1049C30E` | `2,1,3,1` | `1,1,1,1` | 10 |
| `04` | `84` | `0C..10` | `1049C334..1049C432` | `3,2,2,2,4` | `1,1,1,1,3` | 14 |
| `05` | `85` | `11..26` | `1049C45A..1049C7F2` | `1,1,3,3,2,2,2,2,1,1,1,1,1,1,1,2,3,3,3,2,3,3` | `1,1,2,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1` | 24 |
| `06` | `86` | `27..29` | `1049C824..1049C880` | `2,2,1` | `1,1,1` | 48 |
| `07` | `87` | `2A..39` | `1049C8A6..1049CB58` | `1,7,1,5,1,1,1,1,3,5,7,1,1,1,26,2` | `1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1` | 56 |
| `08` | `88` | `3A..41` | `1049CB86..1049CC7A` | `1,1,1,1,1,1,1,1` | `65,13,13,13,1,1,1,1` | — |
| `09` | `90` | `42..4A` | `1049CC9A..1049CE14` | `1,2,1,1,1,2,2,3,2` | `10,2,2,39,182,182,6,3,3` | 80 |
| `0A` | `91` | `4B..4C` | `1049CE3A..1049CE80` | `1,1` | `4,78` | 96 |
| `0B` | `92` | `4D` | `1049CEA2` | `1` | `91` | 104 |
| `0C` | `93` | `4E..4F` | `1049CEDE..1049CF2C` | `2,1` | `3,39` | 105 |
| `0D` | `94` | `50..58` | `1049CF68..1049D098` | `1,1,52,39,39,9,2,2,4` | `5,11,26,9,39,9,3,3,1` | 112 |
| `0E` | `95` | `59..63` | `1049D0B8..1049D204` | `1,1,1,1,1,1,1,13,1,1,1` | `5,11,11,3,1,1,1,26,26,8,8` | 128 |

- `0x1049F7BA` writes the descriptor header in RAM. `0x1049D526` inserts the selector at offsets 0, 13, 26, … and consumes one source byte at each other position. TX lengths include all selectors, excluding the header. `0x1049D744` splits off just the first byte and copies the remaining `n−1` reply bytes unchanged. The probe tests the reply splitter separately with synthetic data for each length, up to 182.
- Four additional wrappers (`0x1049C0D2`, `0x1049C0F6`, `0x1049D226`, `0x1049D244`) call `0x1049D2AC` with direct headers `80,81,99,9F` and lengths `0,0,0,1`. Bulk and individual settings use a [separate message family](lens-correction.md).
- [K5BodyStillChecks](../tools/fremu/K5BodyStillChecks.java) copies the 101 packed requests to an independent Body FR instance. It supplies the header at `0x342CE`, segment at `0x342D6` and up to 13 bytes at `0x34344` with zero padding. `0xDFC00..0xDFC10` dispatches each segment via `0xEFC04 + 4 × header`. Post-processing at `0xD54B8` uses `0xD57C0/0xD57D8` and `0xF0044` indexed relative to `0x80`.
- **92 distinct commands** set one pending bit in `0x342EC..0x342FD`. Add the selector to the base in the last column, except `94/08` uses bit 127. For all eight `88` selectors the bitmap stays clear. The TX, RX and post-processing entries point to simple returns at `0xD54B6`, `0xD7C7C` and `0xD5F52`. This only establishes the behavior of these dispatchers.
- For `82/04` the TX length is 39 including three selectors. `0xD904C` assembles 25 data bytes (12 + 12 + 1) at `0x34A73`. The TX length alone does not give the size consumed by a particular handler.

Run `tools/fremu/build.sh --imx071-probe` with both FR images present. These checks establish packet layout and selected handler effects in RAM. They leave the physical transport, command reachability in ordinary use and resulting mechanical actions open.

## 4. AF test from OK to the reported correction

The dirty path at `0x1022ADFC` sends two requests. The mode goes through `0x104F8366 → 0x1049C792`. The correction adds the signed delta at `menu+0xA4` to the previous value from `0x104F8428`. `0x104F83F2` updates two 32-bit log copies through `0x1062DB2E` and sends the low halfword through `0x1049C7C0`.

| R7 | Header and payload | Body handler | RAM |
| --- | --- | --- | --- |
| `24` | `85 13 mode` | `0xD919E → 0xD9260` | `0x34608` |
| `25` | `85 14 hi lo` | `0xD919E → 0xD9288` | signed BE16 at `0x3460A` |

The probe varies four modes and eleven signed values, including both 16-bit limits. `0xD40BE → 0xDBA0C` sends header `57`, the original signed correction, the mode, a second BE16 from `0x3511A` (test value −79) and eight pad bytes. FR80 `0x1049513A` selects slot 2 and `0x10495D42`. `0x10494C9E` retrieves the record and `0x10497C7A` exposes keys 0, 1 and 2. `0x104F83A8` reads the mode. All 44 round trips preserve the values.

The defocus calculation uses a separate conversion at `0xE6238/0xE62C8`. With `[0x34B3F]=08`, halfwords `[0x350B6]=[0x350BA]=0100`, `[0x350B4]=34` and starting defocus 200, the contribution at `0x34F62` equals `correction >> 2` and `0x34F14` becomes `200 + contribution`. The arithmetic shift maps −1 to −1 and +1 to 0. Setting `0x350B4` to `3C` inhibits the term. Other inputs can change the scaling and saturation at `0xE6444`. These tests do not calibrate the physical units.

## 5. Interpreting pointer scans

A scan of `0x80100..0xF7FFF` found 29 runs with at least 16 code pointers. Adjacent tables can form one run. `0xEC658` contains 60 neighborhood averaging handlers (3 × 3, `>> 3`). `0xEF804` and `0xEFC04` are separate 256-entry TX/RX tables. The 342 pointers starting at `0xF5FA4` span 21 tables, of which only the first 64 entries belong to the K-mount serial dispatcher. Other large runs start at `0xEC908` (545), `0xF1724` (1,756) and `0xF68A0` (809).

See [lens IPC and service formats](lens-and-body-ipc.md), [lens correction and composition](lens-correction.md) and [firmware audit](firmware-bugs-and-audit.md) for the related S4 and W3D findings.
