English | [简体中文](jpeg-feedback.zh-CN.md)

# Still JPEG size feedback and the two quantization engines

**The nine completions in a JPEG-only [multiple exposure](multi-exposure.md) are three jobs with two size probes and one full request each.** RAW+JPEG adds a fourth job. Returning an error on every request still lets the worker report the end of the sequence. The zero lengths remain visible to the next stage.

Run `tools/fremu/build.sh --boot-probe` after preparing the [1.07 images](README.md). [K5JpegChecks](../tools/fremu/K5JpegChecks.java) starts at FR80 reset and invokes individual routines at the first task. [K5JpegOutputChecks](../tools/fremu/K5JpegOutputChecks.java) additionally requires the Body image. It observes stock jobs under the scheduler and provides device IRQs and lengths. No pixel compression, SD data or physical timing is simulated.

Addresses, field offsets, opcodes and IRQ numbers below are hexadecimal. Sizes, task IDs, quality parameters and percentages are decimal.

## 1. Two copies of the quantization tables

| | First unit | Unit used by task 21 |
|---|---|---|
| Job setup | `10520854` | `10521ED0` |
| Table builder | `10521328` | `1052241A` |
| Luma and chroma in ROM | `1078E2B8 / 1078E2F8` | `1078E551 / 1078E591` |
| Selector and jump table | `10691124 / 107C29E8` | `10691AAC / 107C2B10` |
| Active table addresses | `40030100 / 40030140` | `40150100 / 40150140` |

The corresponding 64-byte ROM tables are identical. Each routine uses the same integer formula for all 10,000 inputs tested. The check clears both output banks before each call pair and compares 2,560,000 bytes. For base coefficient `b` and quality `q` in 1 through 10000 the result is

```text
scale = 500000 // q                  if q <= 5000
        (10000 - q) // 50           otherwise
value = min(255, max(1, (b * scale + 50) // 100))
```

At 5000 the bytes match ROM. At 10000 every byte is 1. At 100 all 128 bytes are 255. Quantization can hide small changes to the requested quality. For example 9495 and 9500 both give a scale of 10.

The first unit also receives four Huffman tables. `1078E338` and `1078E408` each contain a DC selector, 16 counts, 12 symbols, an AC selector, 16 counts and 162 symbols. The test compares counts and symbols at `40030200/10/20/30` and `40030300/10/20/30`. `1078E366` starts the luma AC symbols and `1078E436` the chroma AC symbols. The still table routine visits only selectors 0 and 1 on the second unit.

## 2. Jobs and callbacks

Let `I` denote the [image object](multi-exposure.md) and `J = I+1940`. `10515876 → 1050E4E4` prepares `J` and sends `00C00002`. Task 21 dispatches at `104CC93C`. Its four input pointers start at `J+00`, the four output pointers at `J+10`, the four enable bytes at `J+20`. The following rows are in execution order for the default preset.

| Slot | Enabled for | Input at `I+` | Output at `I+` | Width × height, stride | Target / limit in bytes | Callback |
|---:|---|---|---|---|---:|---|
| 0 | JPEG or RAW+JPEG | `CC8` | `DA8` | 4928 × 3264, 4992 | 7,148,896 / 9,293,568 | `03000003` |
| 3 | PEF or DNG with or without JPEG | `D38` | `DFC` | 4928 × 3264, 4992 | 1,376,256 / 1,507,328 | `03000005` |
| 1 | All three modes | `D00` | `DC4` | 640 × 480, 640 | 38,912 / 40,960 | `03000004` |
| 2 | All three modes | `D1C` | `DE0` | 160 × 120, 160 | 7,168 / 8,192 | `03000002` |

Each output holds a buffer pointer, target `T`, limit `L` and final length in four words. The input width and height describe the JPEG request. The earlier preview transfer has 424 active lines. `104CCFEE` runs once per enabled slot. Even disabled slots produce the corresponding notification. Only the last one goes through `10513EFC → 1051443A → 1050E554` to collect the four lengths.

### Two measurements before the full request

`104CD310` starts with `q = 9500`. For each probe the device descriptor at R6 on entry to `10521ED0` holds the quality at `+20`, sample flag 1 at `+24` and factor at `+25`. Measured length `m` becomes an estimated size `M`. For width above 640 the factor is 8 and `M = 64m`. At 640 it is 2 and `M = 4m`. Below 640 it is zero and `M = m`. Both bytes are zero for the full request and retries.

1. `104CB228` takes the target and first estimate. For positive estimates use `x = T/M` and truncate `100x` to an integer `p`. The range 90–110 retains 9500. At 46 or less, and at exact ratio 2, a lookup uses `trunc(1000x)` in the first curve. Above 193, except for the exact ratio just mentioned, the result is 10000. The other cases use the polynomial below, multiplied by 100, truncated and bounded to 100–10000.
2. After the second measurement, `104CD49E..104CD4FC` compares the low 32 bits of `100M` with `floor(70T/100)`. Below this threshold `104CB4CE` looks up the second curve with the **first** estimate for widths of at least 640. For the 160-wide thumbnail the second length has overwritten the saved estimate. At or above the threshold `104CB5BA` adjusts the current quality using `p` calculated from the second estimate.
3. `104CCFEE` now issues the full request and stores its returned length. The [worker checks](../tools/fremu/K5JpegOutputChecks.java) compare the actual DQT bytes after startup on every request, including retries.

```text
-27.893 x^6 + 220.75 x^5 - 719.19 x^4 + 1238.6 x^3
            - 1198 x^2 + 630.06 x - 49.384
```

The threshold is much smaller than 70% of the target. Compare second-probe lengths 781 and 782 for slot 0, 150 and 151 for slot 3, 68 and 69 for slot 1, and 50 and 51 for slot 2. In each pair the first selects the fallback curve, the second selects adjustment. This check uses the instructions and register values. Hardware error frequency is unknown.

The curves occupy 101 words each at `1000C100 / 1000C294`, copied to `C0005A88 / C0005C1C` at boot. The second has `80, 850, 89` at indices 5–7. Its search returns the last midpoint and stops when the bounds meet. Whenever it visits index 6, the bounds are 6 and 7, so either branch ends the search there. With 85 substituted in the emulated RAM copy, all 2,201 tested inputs gave the same results as before. The check restores the original value.

## 3. Where the quality jumps

This resolves [S3-B2](firmware-bugs-and-audit.md). The shared adjustment routine has callers at `104CC620` and `104CD520`. The following table describes the latter call from the still worker. It uses the integer percentage `p = trunc(100 × target / estimate)`, with an incoming quality in 100–10000.

| `p` | Change before final bounds |
|---|---|
| 0–89 | −200 below 8000, −50 below 9000, −30 below 9500, otherwise −100 |
| 90–94 | −70 below 8000, −50 below 9000, otherwise −5 |
| 95–105 | 0 |
| 106–110 | +70 below 8000, +50 below 9000, otherwise +5 |
| 111–140 | +100 below 9500, otherwise +50 |
| 141 and above | +200 below 9500, otherwise +50 |

The overlap at `104CB6A2` is a delay slot that also serves as a branch target. Check the branches against register values. The apparently reversed comparisons around `104CB6B4..104CB716` are outside the 95–105 deadband. With the stated input bounds the final checks give the expected result on those two adjacent ranges.

There is a separate edge case. Below 90%, `104CB648..104CB65C` subtracts 200 from a quality below 8000. For 100–199 the unsigned subtraction wraps. The lower-bound test accepts that large word, and `104CB71C..104CB73E` limits it to **10000**. For inputs 200–300 the result is 100. The direct test checks all 201 values at 89%.

This also reaches the device under the stock scheduler. In the PEF+JPEG case, slot 3 uses target 1,376,256. A first synthetic length of 400,000 gives an estimate of 25,600,000 and changes 9500 to 100. The next length of 24,000 gives 1,536,000 and an integer percentage of 89. The full request uses 10000. Its 128 active table bytes are all 1. This proves the software path under supplied feedback. No on-camera data establishes that these two measurements arise from the same scene. No firmware patch is applied.

### Paired reference encodes

At either of two thresholds for slot 3, a single byte changes the decision. Let `a` and `b` be the first and second measured lengths in bytes. The target is 1,376,256 and the sample factor is 8.

- The initial lookup uses `trunc(21504000 / a)`. Increasing `a` from 341333 to 341334 reduces the lookup input from 63 to 62 and the second quality from 200 to 100.
- The adjustment uses `trunc(2150400 / b)`. Increasing `b` from 23893 to 23894 lowers the percentage from 90 to 89 and changes the decrement from 70 to 200.
- Passing all four pairs through `104CB228 → 104CB5BA` yields rows `130, 100` and `100, 10000` for increasing `a` down the rows and increasing `b` across the columns. Only the lower right case underflows.

Can one RGB input generate both lengths needed for a jump? Each row below encodes the same 616 × 408 synthetic sample twice with libjpeg-turbo 3.2.1. A fixed seed selects one of two values per channel. The first encode uses quality 95. The second uses the lookup result divided by 100. Lengths count bytes after the SOS segment up to but excluding EOI, including byte stuffing.

| Sampling | Channel levels | First bytes | Second quality | Second bytes | Percent | Full request quality |
|---|---|---:|---:|---:|---:|---:|
| 4:2:0 | 18, 237 | 341835 | 100 | 33018 | 65 | 10000 |
| 4:2:0 | 19, 236 | 340468 | 200 | 32479 | 66 | 100 |
| 4:2:2 | 38, 217 | 421060 | 100 | 24608 | 87 | 10000 |
| 4:2:2 | 39, 216 | 419466 | 100 | 23790 | 90 | 100 |

All 16 quantization tables in the eight streams matched the formula in section 1. All 32 Huffman tables matched the ROM tables for the first engine. The [boot check](../tools/fremu/K5JpegChecks.java) supplies these four length pairs and the four boundary pairs to stock code, then checks both qualities and all 128 final quantization bytes. It uses the recorded lengths so it needs no `cjpeg` installation.

The following Python snippet reproduces the lengths with `cjpeg`. The `-baseline` option caps quantization coefficients at 255, which matters at low quality. This reference divides each input dimension by eight. Hardware pixel selection, byte counting and behavior on high-contrast photographs remain unverified. The last column describes the initial full request. Retries can follow.

```python
from random import Random
from subprocess import check_output

bits = Random(541).randbytes(616 * 408 * 3)

def scan(sample, lo, quality):
    lut = bytes([lo]) * 128 + bytes([255 - lo]) * 128
    ppm = b"P6\n616 408\n255\n" + bits.translate(lut)
    jpg = check_output(["cjpeg", "-baseline", "-dct", "int", "-sample", sample,
                        "-quality", str(quality)], input=ppm)
    start = jpg.index(b"\xff\xda") + 2
    start += int.from_bytes(jpg[start:start + 2], "big")
    assert jpg[-2:] == b"\xff\xd9"
    return len(jpg) - start - 2

for sample, lo, q in [("2x2", 18, 1), ("2x2", 19, 2), ("2x1", 38, 1), ("2x1", 39, 1)]:
    print(sample, lo, scan(sample, lo, 95), scan(sample, lo, q))
```

### Reuse and retries are separate operations

The call at `104CD022` targets **`104CD606`**. The older symbol at `104CD650` was an instruction inside one branch. When the request and the preceding latch at `C0005DB0` both select reuse, the routine receives the previous quality and the previous full length as a percentage of its target. The fraction has the opposite orientation to the adjustment above. It leaves 99–101 unchanged, decreases quality above 101 and increases it below 99. The test calls this helper directly over 256 percentage values. The ten default series use fresh probes.

- The first full request accepts `0 < length <= L`. Zero or a value above `L` calls `104CD52E → 104CD13A`. These retries require `0 < length < L` to exit early. The worker subtracts 500 for the two large slots in the tested configuration and 1000 for the two small ones, with a floor of 100. The third selector in the code subtracts 2000.
- In slot 0, two probes of 120,000 produce qualities 9500 and 9500, then 9495 for the full request. Returning `L+1`, `L` and `L−1` in sequence requests 8995 and then 8495. The second full-size output in this run accepts exactly `L` on its first full request.
- IRQ `28` uses pending bit 10 at `580`. A completion at `40150402` with status `80` results in `80000023 → 02060001` and reads the 24-bit length at `4015000B..0D`. A separate error at `40150FF6` with mask `2000` enabled at `40150FF4` results in `80000024 → 02060002`. `10521E0A` stops the unit and the task treats the result as zero.
- With only errors for JPEG, task 21 consumes 23 interrupts for slot 0, 13 for slot 1 and 13 for slot 2. In each case the two failed probes still produce a full request at 9900. Each slot finally returns quality 100 and length zero. The run still reports all four notifications.

## 4. The next task receives a budget

`1050E554` copies the four slot lengths to `I+290..29C` in slot order. In the tested preset, let `s0..s3` denote those lengths.

| Interim word | Value in the test |
|---|---|
| `I+B20` | JPEG reservation `DFFF` plus `s0 + s2` |
| `I+B24` for PEF | `20000` plus `s2 + s3` and the synthetic 32-byte RAW result |
| `I+B24` for DNG | `30000` plus `s3`, 57,600 RGB thumbnail bytes and `4992 × 3284 × 2` bytes |
| `I+B1C` | Sum of the enabled JPEG and RAW budgets |

After the 49 errors the JPEG reservation is still `DFFF` even though the payload lengths are zero. `105158BE → 1050E6B6` hands `I+1970` to task 30 as `00800001`. In the no-card setup, `104D272A` rejects the group. Worker 5 also sees `1056B9B2` return zero at `105924F4`. Task 30 sends `00800001` back to the controller, which clears the budgets and advances the plan. This completion gives no evidence of a saved file.

Ghidra 12.2 can stop decompiling `104D2CB4` at overlapping instructions. A separate read-only project with `DecompileOptions.setMaxBadData(32)` recovered the grouping logic. Check the delay slots at `104D2CCA..104D2CCC` and `104D33AA..104D33B4` against the instructions. In the emulator inspect the binding arguments at `104D2CFE` and its result at `104D2D00`.

The four additional paired captures exercise capacity boundaries, both sides of the probe cutoff and continuous errors. They contribute 18, 12, 16 and 49 device events, respectively, in addition to the 99 fixed-length events in the multiple-exposure tests.

## 5. What the write requests contain

The [media test](../tools/fremu/K5MediaChecks.java) follows the last exposure through file creation and close. It starts with the same two CPUs and the same task 21 jobs. The last full requests receive four different byte patterns and lengths, so swapping two buffers is observable. The 32 RAW bytes are also markers. These inputs cannot be decoded into a photograph.

### Three separate decisions

In the simulated boot, drive C has a letter but no device in the corresponding vector. Let `M = [TCB(30)+40] − 8` and `S = [TCB(5)+40] − 4`. The test supplies `01 01 00 01 00 00 00` after the last settings snapshot. Task 30 uses `104D1212 → 104D1194` to load this record at `M+40`. Task 5 has a separate copy at `S+4C`. Changing one leaves the other unchanged at submission.

| Task 30 | Task 5 | Device | Observed result |
|---|---|---|---|
| Clear | Ready | Absent | `104D272A` rejects both groups. The last status query still reaches the volume lookup. |
| Ready | Clear | Absent | Both groups reach the service. Open and close report 1 before device access. |
| Ready | Ready | Absent | The PEF path reaches directory lookup. The empty device slot prevents opening the file. |
| Ready | Ready | Simulated | Task 62 runs after a successful open. The stock writer runs and returns a result for each file. |

The seven bytes are controlled inputs. These cases do not establish which physical contacts or card events set them. The [header checks](../tools/fremu/K5MediaHeader.java) inspect the memory offered to each write. Within the filesystem, only calls through the device vtable are simulated. There is no emulated FAT volume or SD controller.

| Code | Observed role |
|---|---|
| `104D2D00`, `104D2F8A` | Check the binding results for groups `I+1970+C` and `I+1970+12C`. |
| `104D2436 → 10590E10 → 10591798` | Send operation 1 to task 5 and open a file. |
| `106C1B3A`, `106C1F00`, `106C17D2` | Request directory creation, scan with `????????.???` and open the selected path. |
| `105879D6`, `10587658` | Task 62 handles the job and fills its `0x43000`-byte work buffer with `FF`. |
| `10587582 → 106C1A00 → 106C1984` | Seek to each segment and write the supplied span. The loop advances only on a write return of 1. |
| `104D25A8 → 10590E88 → 105918FC` | Send operation 4. Check handle information and call `106C188A` to close. |
| `105924D4 → 10593774 → 106C1E64` | Request the volume values after the group. |

### Filenames, data sources and failure handling

With the boot defaults, both paired captures open `C:\DCIM\100_0101\IMGP0001.JPG` first. The second path has the same number and ends in `.PEF` or `.DNG`. The test does not supply a filename. It provides an empty search result and checks the wildcard and each path. This says nothing about counter rollover or an existing directory full of images.

The four final lengths in slot order are 16,433, 8,251, 4,113 and 12,331 bytes. These examples use the same inputs throughout. All sizes in this table are decimal bytes.

| File | Budget from `1050E554` | Transfers in order | Total requested on success |
|---|---:|---|---:|
| JPG | 77,889 | 58,752 header + 16,433 from slot 0 | 75,185 |
| PEF | 147,548 | 107,680 header + 32 RAW + 12,331 from slot 3 | 120,043 |
| DNG | 33,053,995 | 162,048 header + 128 RAW + 12,331 from slot 3 | 174,507 |

- All three headers contain slot 1, the 640 × 480 preview. MakerNote `0003` gives its length and `0004` its offset. The origin is the TIFF base in JPEG and PEF, and the `PENTAX` block in DNG. JPEG and PEF also carry slot 2 as a JPEG thumbnail. DNG reserves a 160 × 120 × 3 RGB thumbnail ending at the first RAW byte.
- The JPEG APP1 starts with `Exif`. Its MakerNote directory has 99 entries, including `0404` and `0406`. PEF and DNG have 101, including the additional `0220` and `0405`. Check the ordered callback sequence separately for each file. The [single-exposure test](still-capture.md) also round-trips the raw metadata through the reader.
- The [DNG wrapper](still-raw-storage.md) adds 72 header bytes and a two-byte EOI. The strip count is 106. EOI ends there. The write spans 128 bytes, and the preview starts 128 bytes after the strip start. PEF's 32-byte strip needs no such wrapper. The DNG budget still includes a full 32,787,456-byte sensor frame.

`104D16C8` receives `10000` after open, `42000` after the writer, `10002` after close and `10010` after the group status check. The word at `[R6+4]` is zero on these successful replies. Forcing the second write to return zero changes the `42000` result to 1 and produces an extra `1003C` with no body before `10002`. A failed JPG data write still leads to the PEF request. A failed DNG strip write stops before its preview. In both cases the controller gets `00800001` and the three budget words are cleared. Neither the completion nor the close result alone proves the file was saved. The camera's display, card contents and recovery behavior remain untested.

Eleven storage tests add 120 JPEG completions. These cover three readiness controls, four full sequences and four [early stops](multi-exposure.md#what-the-file-remembers-after-an-early-stop). Thirteen files open successfully, including two with a subsequent simulated write failure.
