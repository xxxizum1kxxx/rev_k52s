English | [简体中文](lens-correction.zh-CN.md)

# Still lens correction and composition adjustment

Two paths meet at the sampling grid. The Body CPU supplies a 16-byte lens profile in a 91-byte record. The FM3 supplies a later status report via the Body CPU. The FR80 retains signed composition values as raw bytes in metadata, but passes **three presence bits** to the grid builder. In the test, X values −24, −1, +1 and +24 alone all give the same center offset (−12, 0).

## Reproduce

Use [stock 1.07 images](README.md) in `fw/` and set up [FrEmulator](fremulator-eval.md). The FR80 checks use `fwdc218b_dec.bin`. Place `bodycpu_fr.bin` beside it for the Body FR checks. Run the ARM tests with `subcpu_arm.bin` and Unicorn.

```sh
tools/fremu/build.sh --imx071-probe
python3 -m pytest -q tests/test_fremu_harnesses.py tests/test_emulate_subcpu.py tests/test_composition_link.py
```

[K5BodyStillChecks](../tools/fremu/K5BodyStillChecks.java) and [K5LensChecks](../tools/fremu/K5LensChecks.java) run original instructions in separate FR instances. [K5LensModel](../tools/fremu/K5LensModel.java) computes expected results independently of ROM. [The ARM tests](../tests/test_emulate_subcpu.py) and the FR checks share [18 synthetic command/report pairs](../tools/fremu/fixtures/composition.tsv). Each pair describes two points in time. The tests do not assume that a command takes effect during the same serial exchange.

Addresses and object offsets below are hexadecimal. Indices in `p` (the 91-byte payload) and `b` (the 16-byte profile) are decimal. Byte offsets into Body cache `B = 0x34100` are hexadecimal. Counts are decimal. No image, lens EEPROM or camera settings are written to a device.

The [three-CPU test](composition-link.md) synchronizes both serial links at the registers. The 18 isolated cases below deliberately call `0xB480` after clamping to check the control values. The FM3 timer can refresh its cache before the clamp, so readback for out-of-range inputs depends on call order.

## 1. Profile selection on the Body CPU

`0x9E876` clears 16 bytes at `B+60` via `0x9E942`. The following paths supply a profile.

| Conditions in the probe | Source | Result |
| --- | --- | --- |
| `B[26] & 0x10` and `B[43] & 8` | `0xA1062`, loop `0xA10CC..0xA10EA` | 16 calls to `0x9EF14` with `FF`. The test supplies the received bytes at this boundary. |
| Kind 7, `B[26..27]=10 18`, `B[43]=0` | `0xD2252`, descending from type `F4` at `0xF26DC` | 21 type codes, 29 distinct nonzero blocks |
| Kind 4, `B[26..27]=00 10`, `B[43]=0` | `0xD1B22(1)`, table `0xF175C` indexed by `B[13]−3` | 18 type codes, 12 distinct nonzero blocks |

The two ROM paths copy from `0x341B0` to `0x34160`. The sweep sets `B[41]=FF` and tries 256 type bytes × 8 selectors in `B[02]` per family. It checks all 4,096 transmitted records and runs one full grid per distinct nonzero block in each family. These counts refer to these cache states. No retail lens identity is inferred.

- For kind 7 the lookup uses `B[13]`. The reported ID is `((B[43] & 3) << 8) | B[42]`. The test sets both type bytes equal. For `D9..F4` the observed presence bits match `(0x0EFEBF0F >> (0xF4−type)) & 1`. `0xDEDF2` tests the reported byte.
- For kind 4 the reported type is `B[13]`. Nonzero cases are `03 18 27 33 34 38 E4 ED EF F5 F6 F7 F8 FA FB FC FD FE`.
- **Type `FD`** takes `0xD1B66 → 0xD1DD2`. The test `(B[02] & 3) == 7` can never succeed. All 256 byte values select the second row at `0xF34A4`. It differs from the row at `0xF3494`. This is a branch invariant. The intended row and image impact are unknown.
- `0xDEBE2` builds the header at `0x3451C..0x3451F`. In the ROM sweep `B[26] & 8` is clear and flag `0x20` agrees with profile presence. Other states, including serial supply, need separate treatment.

## 2. Header `46` and the FR80 lens object

`0xA706C` and `0xA709C` send seven or two 13-byte segments via `0xD3B4A` and `0xD3AE2`. The probe intercepts `0xA6744` and executes `0xDFAE4..0xDFAF4` with the original TX table `0xEF804 + 4 × 0x46`. Builder `0xDAEE4` uses segment `0x342D5` and flag `0x342D9` and fills `0x34404`. The full packet is zero outside these ranges.

| Payload positions | Source |
| --- | --- |
| `0..5` | `full, kind, flags, ID_hi, ID_lo, B[29]` |
| `13..24` | `B[00..0B]` |
| `26..37` | `B[0C..17]` |
| `39..46` | `B[18..1F]` |
| `47..50` | `B[40..43]` |
| `52..61` | `B[44..4D]` |
| `65..76` | `B[60..6B]` |
| `78..81` | `B[6C..6F]` |

The short update consumes the first 25 of 26 bytes. It replaces `p[0..12]` and positions `15,21,22,24,26,27,28,31,39,45,52,58`. Thus the selector at `p[15]` can change without a new profile. Byte 77 between the two parts of the profile is padding.

`0x105067FC → 0x104D086C → 0x10496886` constructs the lens object at `ISP+0x2E4`. It has vtable `0x1077E1F4`, followed by `p` at `+4`. `0x1049513A` dispatches `46` from the packet pointed to by `RX+10`. A nonzero first byte selects slot 25 (`0x104952DE → 0x104969D0`). Zero selects slot 8 (`0x104952C2 → 0x104969DE`, map `0x1077D010`). Both use `0x104957B4`. The first short update after a full one inherits the full record before the patch. Two successive short updates verify both buffers.

The slots are `RX+74/+78`, published index `+134`, reader state `+138` and last-full flag `+1E4`. The probe stops before notification at `0x104954A6` and uses `0x1049479E` to retrieve the current object. MakerNote `0207` preserves the merged 91 bytes. [RAW storage](still-raw-storage.md) describes the on-disk offsets.

## 3. Capability, settings and the job

Selector 10 of `0x10496914` reads the BE16 lens number at `p[3..4]`, also exposed by `[LENS NO.]`. Test 9 of `0x1049695C` uses `0x1077CD38 + 9 × 8` to test `p[2] & 0x20`. The dispatch at `0x10509FA2..0x1050A01A` uses the vtable at `ISP+42C0` (`0x1078C554`).

| Method | Computed state |
| --- | --- |
| `+140 → 0x1051075C` | `D=ISP[57]` and `C=ISP[58]` require the capability bit and a setting of exactly 1 at keys `52` (distortion) and `53` (lateral chromatic aberration) respectively. |
| `+130 → 0x105106B6` | Fine Sharpness `ISP[48]` is set by a nonzero byte at `settings+9C+6`, either correction, or loaded SysParam with `+1E` set. |
| `+158 → 0x1051080C` | `ISP[55] = D OR C OR ISP[42]` for the tested boolean inputs. |

The probe varies all 256 capability bytes and 432 combinations of ID, capability and settings. MakerNote `007D` independently reproduces D and C. `0x1050DFF6` builds `J = ISP+18A4` with stage flag `J[48]`, D and C at `+54/+55`, the lens pointer at `+58` and three 32-bit presence values at `+5C/+60/+64`. One caller (`0x10502E48`, `R8=0`) explicitly clears the three stage/correction bytes after construction at `0x10502E96..0x10502EB4`.

## 4. Decoding the 16 bytes

The getter rows at `0x1077CF90`, keys `4B..5A`, select `b = p[65..76] + p[78..81]`. `0x10646AD4` initializes grid state `V = worker+40`. `0x10646F78` writes nine signed halfwords at `V+18..28`. `V+30` holds the index, `V+E28` the factor.

```text
index = [5,4,6,7,2,3,1,0][p[15] & 7]
BIAS  = [256,127,118,82,54,33,15,0][index]
GAIN  = [0,138,208,240,254,256,256,256][index]
flags = (p[2] & 0x0C) ? (b[15] & 0xFC) : b[15]
factor = (p[2] & 0x10) ? 0x37A0 : 0x5488
```

1. Read bits most-significant first. Decode three signed 12-bit values (group A), then two groups of three signed 9-bit values (B, C). The remaining six bits of `b[11]` are three 2-bit exponents in A, B, C order.
2. Left-shift A by its exponent plus 2, and B and C by their respective exponents. Narrow each to signed 16 bits.
3. Add a bias to the last value of each group. Take `b[12]` as unsigned, `b[13]` and `b[14]` as signed. Double for flag bits 7, 6 and 5 respectively. Multiply by `BIAS`, divide by 256 and add, then narrow to signed 16 bits again.
4. When flag bits 4, 3 or 2 are set, scale the corresponding group by `GAIN / 256`. All signed divisions truncate toward zero. Narrowing before scaling matters.
5. `V[E31]` tests for nonzero A with flag bit 1. `V[E32]` tests for nonzero B or C with bit 0. `0x106478A2` combines these tests with OR. The job mode then chooses the terms. With the fixture below and both corrections requested, flags 1, 2 and 3 yield identical commands.

`0x10647580` does not vary the tested initialization with the lens number. Varying the number over all 65,536 values while holding the packet otherwise fixed preserves the decoded result. Additional tests use 8,192 mixed vectors and 728 individual bit changes covering every payload byte.

## 5. Composition adjustment through three processors

The menu uses indices at `+DA/+DB/+DC`. `0x10410526` saves values using tables `0x1075ABB4` (−24..24) and `0x1075ABF0` (−8..8). Reverse lookups `0x1041098A/0x104109B6` return index zero on a miss, which corresponds to the minimum value. `0x10410902..0x10410980` permits nonzero rotation only if both absolute displacements are at most 16. The total is `49² + 16 × 33² = 19,825` triples. `0x10410580` restores saved values when key `68` is 1 and otherwise takes the reset path at `0x1041083E`.

- FR80 setters `0x104FA5AE/0x104FA632/0x104FA6B6` use [settings keys](camera-subsystems.md) `65..67` when `R6=1`. Otherwise they send each field. The corresponding getters `0x104FA788/0x104FA7E6/0x104FA844` read the store with `R5=1` or return the live status bytes. All 768 axis/byte pairs are checked.
- Settings sender `0x1049EAAA` uses `0x1077FA6C`. `0x1049E88C` packs header `05` with 117 fields into 76 bytes. Each `0x1077FA84 + 8 × i` row gives offset, mask and shift. All 608 bits are covered once. Fields `1E,1F,20` occupy decimal offsets 23..25 (segment 1, bytes 10..12). The stock initializer `0x104BA894` clears these at `0x104BADC2..0x104BADCE`. Nonzero bulk inputs here are synthetic. `0x1049E8B4` sends an individual change as header `1E` with field ID and value.
- Body FR `0xDFC00` dispatches bulk segment 1 via `0xD7DBA → 0xF62AC[1] → 0xD7EEA`, and individual writes via `0xD8654` and `0xF60D4 + 4 × field` to `0xD9918/0xD9936/0xD9954`. The resulting bytes are at `0x3458A..0x3458C`. Dirty bits are `0x34631 & C0` and `0x34632 & 1`. Tests stop before notification at `0x9B95A`. Fifteen pairs use real menu save/restore and three out-of-range cases call the setters directly.
- `0xC82F8..0xC8334` sets bit `20` at `0x34958` if `[0x34561]=19` or any axis is nonzero. `0xE49AE` sets the mask at `0x34957` to 7 and calls through `0xE49A0` to `0xE21EE(5)`. The sender at `0xE2288` builds a **separate** 16-byte FM3 command (`0xE47EA → 0xE333E`). It starts `05 00 07 x y rotation` and ends with the low byte of the sum of bytes 0..14. The [serial test](../tools/fremu/K5BodySubLink.java) executes the original GPIO handshake and all 16 transfers through `0xD4`.
- FM3 `0xDE7C` uses the mask to stage values at `0x1FFFC16C..0x1FFFC16E`. `0xC7A8` copies to `0x1FFFC12A..0x1FFFC12C`. `0xD5DA → 0xD42C` applies calibration block 0, halfword `+4`, bits 8..10 to reverse axis signs, then clamps to ±24 (±16 for nonzero rotation) and ±8. Negating −128 in byte storage gives −128. The ARM test covers all eight masks and 6,144 signed input/axis/calibration combinations.
- `0xB480` caches `x,y,2×rotation` at `0x1FFFC169..0x1FFFC16B`. `0xF0A` includes them at bytes 7..9 of a **later** `5B` report. The ARM tests check the checksum and the MFS4 byte exchange independently. The Body FR replays that report in a second serial transaction. `0xE2D1E` receives 13 payload bytes at `0x347C4`. `0xE48BE` uses `0xF7144 + 4 × 0x5B → 0xE46F6` to copy eight bytes to `0x34958`. `0xC82F8` recomputes bits `20` and `80` of the first byte before `0xD40F6 → 0xDBB3C` sends the eight-byte record with five pad bytes to the FR80.
- FR80 `0x1049513A` selects slot 21, `0x10495EAA` (`SetAutoHorizontalInformationData`). `0x10494E0E` retrieves `H=ISP+2A8+2F0`. Vtable `0x1077E62C` slot `+10` (`0x104981E4`) returns raw payload bytes 5..7 for keys 10..12. MakerNote `022B` includes all eight data bytes. Slot `+18` (`0x10498202`) tests nonzero at `0x1050E262..0x1050E2C0`. Only these predicates reach the three job fields.

For mask `(x != 0) + 2×(y != 0) + 4×(rotation != 0)`, `0x10648A90` supplies the following center adjustments at `V+6E/+70`. These values constrain this grid path only. Sensor motion and optical alignment have not been measured.

```text
mask    0     1     2     3     4     5     6     7
dx      0   -12     0   -12     0    12   -12    12
dy      0     0    12    12     0     0     0    12
```

## 6. Grid and fixed-point arithmetic

`0x105157E6` sends message `00708001`. The probe resumes the consumer at `0x104C8FE6` with that message. `0x104C91D0` checks the stage and correction flags. `J[2A]` selects the calls at `0x104C9390` or `0x104C9500` into `0x104CAACE`. Pixel transfers (`0x104C98EE` on the alternate path and `0x104CA732`) are skipped. The tests execute the constructor slice `0x104C8C8A..0x104C8DB4`, count tiles at `0x10646DA2` and bind storage at `0x10646D46` before `0x10646D74 → 0x106477F8`.

`0x106479A2` sees five rows of three signed words at `FP−5C` in power order **7, 5, 3, 2, 1**. Distortion contributes `(A0,A1,A2,0,0)` to all planes. Lateral CA adds `(0,0,B0,B1,B2)` on the first plane and `(0,0,C0,C1,C2)` on the third. The plane names here specify list order. No RGB assignment is assumed.

- `0x10647636` generates 1,024 Q11 distance factors. `0x106476E2` generates 361 sine/cosine pairs in Q8 at ⅛° steps. The 128 arctangent entries at `0x107BC63A` complete 1,874 checks.
- For absolute components `u ≤ v`, `0x10649102` returns `v × table[(u << 10) / v]` or `v × 0xB50` on equality. Normalize by unsigned division of `distance << 8` by `factor`, then multiply by 5.
- `0x10649218` evaluates the radial scale in Q19. It changes intermediate divisors at `r ≥ 0x8CCCC`. The [integer reference](../tools/fremu/K5LensModel.java) preserves 32-bit multiplication and division order. Tests include 35 single-term cases around the threshold and 20,000 mixed inputs.
- Five radii on all three planes bound the common sampling step. Two synthetic extremes give first-grid zoom limits 275 and 236 for the 13-row case. `0x106493EA` emits each Q8 source coordinate as `(center × 256 + (position − center) × scale / 2048) & 0x3FFFFF`. The probe compares all four corners of every tile, the radius and scale workspaces, the end record and boundary guards.

**Example.** Set `p[2]=0x20`, `p[15]=3`, no axis offset, and `b=04 12 22 17 31 02 03 06 07 08 09 00 00 00 00 03` in hex. The result is `A=(260,2184,1484)`, `B=(32,128,−125)`, `C=(7,16,36)`. With both corrections enabled at 4992 × 3284, the top-left source origins in Q8 hex are `(1331,0D0E)`, `(1298,0CA9)` and `(1154,0BD4)`.

## 7. Command list and completion

The example uses 256-pixel tiles, 20 columns, 13 rows, three planes and destination stride 5,120. That gives **780 commands plus an end record**, 64 bytes each. Additional geometries exercise tile sizes from 16 to 256. The fields below describe the tested commands.

The example uses a synthetic frame with equal source width and pitch. [Stock buffer placement](still-capture.md) gives 4928 × 3264 for the correction grid, source pitch 4992 and destination pitch 5120. The command count stays at 780.

| Offset | Value |
| --- | --- |
| `00..1F` | BE32 x/y pairs for top left, top right, bottom left, bottom right |
| `20` | Destination address |
| `24,25` | `log2(tile) & 7` for both dimensions in these cases |
| `26,27` | `0x106488F6..0x10648912` stores `V[48]` then `V[49]` at `+26`. Byte `+27` retains the test marker `A5` even in the end record. |
| `28` | Source address |
| `2C,2E,30,32` | Source stride, width, height and destination stride as BE16 |
| `34..3F` | Zero |

`0x104CACD2` queues a second `00708001` message. Its payload gives count at `+32` (excluding the end) and the list pointer at `+34`. [K5LensDriverChecks](../tools/fremu/K5LensDriverChecks.java) runs the consumer and interrupt handler on separate stacks in shared RAM. The consumer resumes at `0x104BC304` and programs `0x40160000` via `0x10518C8E`.

| Register offsets | Observed writes |
| --- | --- |
| `02,04` | `4060`, `8000` |
| `10,14,16,18` | Source address masked by `3FFFFFFF`, stride masked by `7FF0`, width, height |
| `20,24` | Destination address masked by `3FFFFFF0`, stride |
| `40,42,44,50` | `80FF`, count, list address masked by `3FFFFFF0`, `0040` |

For injected `+04=8080`, `0x1051F6F0` dispatches source `80000007` through `0x1052020A/0x10518C62`. `0x104BC2B2` receives `02020001` and signals bit 1. Either `8000` or `0080` alone produces no such notification. `0x10518F14` clears start and interrupt state. `0x104C8F32` receives `020B0001` and signals bit 4. The isolated driver tests model RTOS service success, replace device registers with RAM and supply the pending interrupt. They do not validate DMA, pixel interpolation, scheduling or physical image quality.

In a separate [run from reset](rtos-scheduling.md), the native kernel delivers messages to tasks 19 and 11 through mailboxes 15 and 7. After 15 injected device interrupts the controller receives both replies and the workers wait on their mailboxes again.
