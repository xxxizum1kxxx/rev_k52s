English | [简体中文](multi-exposure.zh-CN.md)

# Multiple exposure from the menu to the RAW buffers

**Sending a count does not enable multiple exposure on its own.** From a clean 1.07 startup, accepting three exposures sends the count to the Body FR. The first report still says disabled and the FR80 masks the count in the capture snapshot. After the full settings exchange, the next report enables the RAW path. The two filter ports then receive coefficients of **42 and 42** on frame two and **42 and 128** on frame three with Auto EV Adjustment on.

This operation precedes RAW compression. The [HDR combiner](still-iq-and-raw-pipeline.md) and the [composition adjustment](composition-link.md) follow different paths.

## Reproduction and limits

Prepare [both FR images](README.md) and the local [FrEmulator](fremulator-eval.md) checkout. Run `tools/fremu/build.sh --boot-probe`. The multiple-exposure line appears only with the Body image.

- [K5MultiExposureChecks](../tools/fremu/K5MultiExposureChecks.java) runs 256 input bytes, 57 exit codes, a separate out-of-range session, eight normal sequences and two early stops. Each session starts from FR80 reset. The Body enters the [startup report sequence](cpucom.md) at `0xC6EB4`.
- The harness borrows task 46's registers and stack at a delay boundary. It provides the menu object, a return instruction for the first view callback, input events and a separate request to apply the camera profile. It calls the Body countdown and report builder explicitly. Each exposure also has an explicit allocation, snapshot and submission on the FR80. These calls test how the stages connect. The automatic transition from a physical key press or shutter signal to each entry remains unverified.
- [K5MultiImageChecks](../tools/fremu/K5MultiImageChecks.java) supplies ready bits, device completions and artificial byte counts. The stock scheduler, queues, port setup, callbacks and interrupt handlers execute in the emulator. The baseline cases emulate no sensor samples, image arithmetic, DMA payloads, storage writes or hardware timings. The measurements establish the programmed values. Pixel precision, saturation and the files a camera would save require separate evidence.

Addresses, structure offsets, keys, IRQ numbers and field identifiers are hexadecimal. Payload offsets, bit numbers, task and flag IDs, counts, dimensions and coefficients are decimal.

## Three counts and two enable checks

| Value | Owner | Evidence |
|---|---|---|
| Selected length | Camera key `64`, menu `+A8`, staged at `+AA` | Default 2. `103838D6` handles dial events 9 and 10. The normal sequence wraps between 2 and 9. |
| Auto EV Adjustment | Key `63`, menu `+A9` | `1038363A` selects widgets `014D001F/20` for on/off. `10383176 → 103837CA` saves the selection. |
| Requested length | Key `62` | `103831B4` with focus `014D000D` and event 5 calls `1038376A → 104F7B62`. This stores the requested length and sends field `1A`. |
| Remaining | Body `34A1D` | `104F7BBA` returns field `21` of report `42`. Its four bits come from payload byte 10. `104F7BAA` continues to return the requested length. |

`1038319E` handles focus `014D0006` without activating. Of the events −1 through 55, only 0, 1, 4, 5, 7, 8, 11, 23 and 27 commit the staged length. Other inputs restore it. The table starts at `1073E464`. The dial increments or decrements a byte before comparing it. For example, artificially decrementing 0 produces 255.

The [settings transfer](body-settings.md) has two separate fields. The rows below use zero-based offsets into the assembled payload.

| Field | Offset in `05` | Body single receiver | Pending → live | Dirty bits at `34631` |
|---|---:|---|---|---|
| `19` enable | 19 | `D986A` | `34A1C → 34A19` | `02` |
| `1A` length | 20 | `D9894` | `34A20 → 34A1D` | `04` |

1. On activation the menu sends only `1E` field `1A`. The Body stores the length. `34A93 & 08` is still clear. The first full `42` report returns zero remaining. `10509C18` obtains a settings snapshot, then `105174B2` tests field `1D`, bit 7 of payload byte 7. With that bit clear, `10517758..1051776A` clears the snapshot's key `62`. The camera's active setting survives.
2. The probe invokes `104FA23E` on that camera. Its six `05` segments carry `19 = (key 62 != 0)` and `1A = key 62`. `9C82A..9C856` consumes both dirty bits. `9CE12` sets `34A93 & 08` only for an enable of 1 with `34A9F & 10` clear. An inhibited 1 clears the live enable. The next `42` carries the enable and the selected length. The snapshot now keeps the length.
3. `AE5E0` copies the enable to bit 0 of `34058`. When enabled it calls `9A408`, which decrements a byte and stops at zero. It sets mask `20` of `34054` when the result is zero. `DEA80` puts the low four bits of the remaining count into `34508` only while enabled. The disabled helper leaves that byte alone. The complete builder initializes it separately.
4. For out-of-menu input, the single-field setter can send 16 while key `62` stays 3 by passing a nonzero third argument. The Body holds 16 but reports 0. A single `FF` after 254 leaves 254 on the Body and reports 14. A bulk `FF` with enable 1 writes 255 and reports 15 because the bulk receiver checks the preceding byte. None of these trials starts an image job.

## Stock processing plans

Let `R` be task 45's object (TCB `+40` pointer minus 4), `C` the task 36 controller at `R+2C` and `I` the current image at `R+408`. `R+28` is task 44's preset object. `R+30` and `C+34` point at the same pool. `R+3C` is the camera.

- `102B144C → 105331AC` builds the plans (`105376A4`) and configures the pool and controller (`10534382`). The first trigger `10533168` opens task 45. The outgoing frames are `1E` field `2B`, `03` with a zero word and the same `1E` again. Observed values are 1 for JPEG, 4 for PEF, 8 for DNG, 5 for PEF+JPEG and 9 for DNG+JPEG. `1053318A` supplies the next trigger.
- Task 44 runs `106988E2` 33 times. The probe compares each three-byte write with the actual halfword stores to serial register `94`, then sets receive-ready bit 2 of `92`. The last two [IMX071 writes](imx071-sensor-modes.md) use register 0 with values 4 and 5. No actual sensor response is supplied.
- `10512A6E` requests a frame. After `10509C18`, `I+4B` is active. `10510B86` sets `I+BBE` to 1, `+BC0` to the configured length `N` and `+BC2` to `floor(128/N)`. A separate direct test covers all byte values including zero (gate off) and 129–255 (coefficient zero).
- `1053D5E4` selects the plan. `R+1654` latches the series, `+1656` holds its length, `+1658` counts up and `+165C` tracks the last object. Each image keeps its predecessor at `I+BC8`. `I+34` points to `R+1660` for intermediate images and `R+17E2` for the last. The last selection also sends `1E` field `1A` with zero and clears key `62`.
- `10514DEC` schedules each image from plan position 0. At position 10 on later images, `10515A46 → 1062C798` copies the preceding RAW pointer and gain to `I+BC4` and `I+BC2`. At position 12, `105155E4 → 1050C1A0` builds the filter passes and sends `010E0001` to task 14. Step `14` at position 15 reschedules the predecessor for release. Intermediate images park at position 30 with state 4 and finish at position 36 once the next image uses them. The final image finishes at position 44.

Ghidra 12.2 reports bad instruction data in the control flow of `105145BC`. Check dispatch against `10514990..105149BA` and the table at `1078CF70`. The index is the step value minus 3. For instance, `14` maps to `10514B0A`, which calls `10515A18`. The decompiled signature for `10514DEC` can also omit the image in R5.

## What reaches the hardware

For the tested preset, each RAW buffer is **4992 × 3284** with 9984 bytes per row. Successive images alternate between two buffers. The first frame has no blend. For later frames `A = I+109C` has byte `A+1AD = 1`. `B = A+130` describes a two-input command.

| Field | Meaning |
|---|---|
| `B+0C,0E` | Width and height |
| `B+18,1C,20` | Current RAW, preceding accumulated RAW, output equal to current RAW |
| `B+24..2A` | Four halfwords for the current input |
| `B+2C..32` | Four halfwords for the preceding input |

Task 14 receives the job through mailbox 10. `104BFA58` runs the selected passes. `104C030A` first divides the frame into 25 strips of 128 rows and one strip of 84, using a neutral second source. A full-height gain pass follows. `104BFC5E` splits each height evenly between the two ports at `40061000` and `40065000`. `1051CB92 → 1051D282` programs each port. The probe checks the dimensions at `+04,06`, row byte counts at `+08,0A,0E`, addresses at `+10,14,1C` with the upper two bits removed, and all eight coefficients at `+22..30`.

| Pass | Current input | Preceding input |
|---|---:|---:|
| First image | No blend | No blend |
| Later images, auto off | 128 | 128 |
| Second image, auto on | `floor(128/N)` | `floor(128/N)` |
| Third and later images, auto on | `floor(128/N)` | 128 |

For three images the sum of the requested weights is 126 on a scale where 128 represents unity. For seven it is also 126. For eight it is 128. These ratios describe registers only. Other passes also apply gains. The tests do not predict final brightness.

| Hardware boundary | Simulated completion and resulting observation |
|---|---|
| Paired filters | Task 14 waits on flag 27, first mask 1 and then 2. `40060012` supplies each bit through IRQ `26`. There are 54 interrupts on the first frame and 56 thereafter. |
| Development | Task 16 waits on flag 29 mask 3. `40128004 = 0500` and pending bit 8 of `580` drive IRQ `28` through `1051F746`. |
| RAW | With RAW enabled, task 16 also waits for mask 4 while task 15 waits on flag 28. Each exposure reaches the [codec](still-capture.md), including intermediate images. The probe supplies a 32-byte result and status 0. |
| Preview | Task 19 uses three transfers for the 640 × 424 preview, six filter completions and three transfers for the 160 × 120 thumbnail. DNG adds one transfer. |
| Output | Task 21 sees `40150400 & C000 = C000`. IRQ `28` with pending bit 10 and `40150402 = 8080` returns a synthetic 24-bit length at `4015000B..0D`. A fixed `1020` produces 9 length callbacks, or 12 for RAW+JPEG. These counts include internal attempts. Task 30 replies before plan completion. |

## Completion and early stops

Four more [JPEG feedback](jpeg-feedback.md) runs vary lengths and error signals. The four feedback cases and eleven storage cases are excluded from the baseline totals below.

The complete cases select JPEG (2 or 6), PEF (3), DNG (4 or 8), PEF+JPEG (5 or 7) and DNG+JPEG (9). Auto EV Adjustment is off for 2, 5 and 8 and on for the others. Both early stops use JPEG with adjustment on. Together these cases submit 47 exposures, including 37 blends. They drive 2,612 paired filter interrupts, 49 development completions, 36 RAW completions, 609 preview completions and 99 JPEG completions.

A normal run ends with zero remaining and zero requested, while the Body enable bit is still set. In the probe `1053628C` sets `R+418 & 4000`, clears `R+1654` and retains the final index. Sending the updated full profile clears the Body enable. The menu length is unchanged.

Stopping after one or two of three JPEG exposures exercises a separate branch. `102B1B82` sends `1A = 0` and `19 = 0`. When the last reported count is strictly between zero and the requested length, `10533278` also signals task 45. The test covers both a 500-tick timeout and the `01110008` response through `102B1976` with the UI route byte `+58` set to 1.

Task 45 calls `1053D730(R,1)`. It takes the held image and selects `R+1AE6`, which starts development again without another blend. It reaches the JPEG worker and finishes at position 22, sends another `1A = 0` and resets both latch and index. The baseline cases have no mounted drive. The following tests cover the storage requests separately.

## What the file remembers after an early stop

**The last Body report survives the stop command.** The first exposure of a three-frame plan leaves 2 in the low nibble of MakerNote `0205` at byte offset `0x0A`. Two exposures leave 1. A completed plan leaves 0, even when the user chose more than two frames. The byte gives a remaining count in this mode. By itself it cannot tell you how many exposures were made.

The [simulated drive](jpeg-feedback.md#5-what-the-write-requests-contain) accepts every write in the four cases below. The firmware opens, writes and closes each listed file before finishing the partial plan. These results cover the requests sent to the device. No SD card or image pixels are involved.

| Planned | Exposed | Stop path | File requests in order | `0205[0A] & 0F` |
|---:|---:|---|---|---:|
| 3 | 1 | 500 ticks | JPG | 2 |
| 3 | 2 | UI reply | JPG | 1 |
| 4 | 2 | UI reply | JPG, PEF | 2 |
| 3 | 2 | UI reply | JPG, DNG | 1 |

1. The FR80 receives the 22 bytes of report `42` over two frames. The test keeps a separate copy after the two fragments have been checked. When the exposure is submitted, `104D0E54 → 1049468A` copies the report into the current image at `I+2A8+4`. Byte 7 still has bit 7 set.
2. During cancellation, `1A` and `19` clear the active count and enable on the Body. The writer uses the retained image. `10589A52` binds its metadata to the MakerNote object at `+14`. `10588A38` dispatches tag `0205` to `1058B834`. The accessor returns the address of the payload at `1058B850`. `1056D284` copies 22 bytes into the tag.
3. The test compares all 22 bytes at the snapshot, writer and serialized tag with the original wire payload. This also distinguishes the file's count from the unchanged menu selection and the cleared live state. The comparison uses TIFF-relative offsets for JPEG and PEF and MakerNote-relative offsets for DNG.
