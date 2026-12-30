English | [简体中文](still-raw-storage.zh-CN.md)

# Still RAW storage from the frame descriptor to TIFF

The two still descriptors initialized by K-5 IIs 1.07 select 14-bit samples with a two-byte stride per pixel. A compressed DNG writer emits TIFF `Compression=7` and surrounds the codec payload with a two-component lossless JPEG header and an EOI marker. Its uncompressed path emits `Compression=1` and `BitsPerSample=16`. Thus a 16-bit DNG tag alone cannot establish sensor precision.

## Reproduce the checks

Use the [1.07 FR80 image](README.md) and the [FrEmulator setup](fremulator-eval.md). Run from the repository root.

```sh
python3 tools/inspect_imx071_modes.py prime2-huffman --json
tools/fremu/build.sh --imx071-probe
python3 -m pytest -q tests/test_inspect_imx071_modes.py tests/test_fremu_harnesses.py
```

[K5RawChecks.java](../tools/fremu/K5RawChecks.java) executes original FR80 routines and bounded instruction ranges in RAM. It builds the two descriptors, chooses settings, programs memory standing in for the codec registers, supplies completion values, then runs the file writers and the compression-tag reader. The test skips the RTOS waits, DMA start and shutdown. It supplies an opaque 32-byte payload and checks that framing preserves every byte. No entropy coding, physical sensor readout, SD-card I/O or complete photograph is simulated.

## 1. Two still configurations

`0x1052D4C2` initializes the first record at `capture+0x70`. `0x10526FB4` copies it to `capture+0x218` and the code at `0x1052D6AA` changes the second record. The probe stops at `0x1052D6BA` before importing Live View modes. `0x1052D8F4` selects the record and `0x1052B458` builds the frame parameters. The two fields at `record+0x6C/+0x70` select the row stride and precision independently.

| Slot | Selectors | Frame | Active dimensions | Bytes per row | Bytes per frame |
| --- | --- | --- | --- | ---: | ---: |
| 0 | 7, 5 | 4992 × 3284 | 4928 × 3264 | 9984 | 32,787,456 |
| 1 | 7, 5 | 4992 × 3344 | 4928 × 3264 | 9984 | 33,386,496 |

`0x10512FEE` computes the size from width, height and precision. `0x1050933C` imports the stride and computes `ISP[0x1C4]` as stride times height. These independent calculations agree in both rows. The test also forces selectors `4,4` in emulated RAM to exercise the 12-bit branches. Neither initialized slot has those values.

The copy at `0x104BBE36` reads `source+0x26` for **both** destination halfwords at `+0x24/+0x26`. A synthetic pair `0x0123,0x0234` becomes `0x0234,0x0234`. Both stock rows contain `0x0100,0x0100`. The direct reads at `0x105093EE..0x10509400` still use separate offsets in the supplied input. A user-visible effect has not been established.

## 2. The Slice Bulb stores

`0x10530370` is the subtraction routine called at `0x1052EDE4`. `0x10530380` falls inside it. Both store routines below take unsigned 32-bit lanes and cap each lane independently.

| Entry | Input `a=0xABC, b=0xDEF` | Stored pair | Limit |
| --- | --- | --- | ---: |
| `0x10530804` | 12-bit | `AB CD EF`, equivalent to `(a << 12) \| b` | 4095 |
| `0x10530880` | 14-bit | `0A BC 0D EF`, two big-endian halfwords | 16383 |

The test sweeps `0..16383` in each lane in opposite directions, then checks overflow, both cursor positions and buffer guards. It uses widths divisible by four. In particular, `0xFFFFFFFF` saturates to white, which explains why [W3A-B6](firmware-bugs-and-audit.md) preserves the zero floor. The 14-bit routine has calls at `0x1052ED04`, `0x1052ED6A` and `0x1052EE0E`. These stores characterize an intermediate buffer. Final strip layout depends on the encoder and container.

## 3. Compression selection and the two writers

`0x10510186` reads settings `0x4E` (tested values 1 and 2, RAW and RAW+JPEG) and `0x8A` (tested values 0 and 1). `0x1050D38E` prepares `ISP+0x1374`. The worker at `0x104CDB6A` passes a descriptor to `0x1052467A`. The result path reads `0x40090006 & 7` and `0x4009005C & 0x07FFFFFF`. `0x106955D6` uses the table at `0x107C2F2C`. Inputs 0 through 3 keep their values and 4 through 7 map to 3. `0x10524A82` and `0x104CDC8E` preserve these four results. **Only input 1** clears `ISP+0x45` at `0x1050D414`. The reason real hardware would return that status remains open.

`0x105117F6` creates the descriptor at `group+0xD0`. `0x104D272A` binds it to image slot 3 and sets file class 1 or 2. The probe explicitly supplies that group's metadata to the corresponding writer. The PEF path uses IFD index 0 and the DNG path uses index 1 for RAW. The table shows the 14-bit cases.

| Writer | Injected status | Group mode | Descriptor `+0x1C` | TIFF `0x0103` | TIFF `0x0102` | Reader enum | Strip bytes |
| --- | --- | ---: | ---: | --- | ---: | ---: | --- |
| PEF | 0, 2–7 | 1 | 3 | `0xFFFF` | 14 | 3 | encoded count |
| DNG | 0, 2–7 | 2 | 3 | `7` | 14 | 1 | encoded count + 74 |
| PEF | 1 | 5 | 0 | `1` | 14 | 0 | frame size |
| DNG | 1 | 6 | 0 | `1` | 16 | 0 | frame size |

The compression writers are `0x10584400` and `0x1057D0AA`. `0x1058666C` writes BitsPerSample from descriptor `+0x24` and `0x1058684E` writes StripByteCounts from `+0x18`. The reader at `0x10574E80` groups TIFF 6 and 7 into enum 1. DNGVersion is `1.1.0.0`. WhiteLevel at `0x1057D3E6` comes from `*(writer+0x70) + 0x1A4C`, verified using two sentinel values. The test does not assume a calibrated white level.

The 128 combinations cover both slots, two precision inputs, two output settings, two containers and eight supplied statuses. The [offline RAW analyzer](../docs/re/sysparam-and-raw-diagnostics.md) accepts uncompressed DNG. A compressed strip requires a separate lossless conversion before that analysis.

## 4. Following the same Huffman table

1. [The static inspector](../tools/inspect_imx071_modes.py) decodes immediate loads and frame-relative halfword stores at `0x10524820..0x105248B6`. The last length uses the shared branch target and delay slot at `0x105248B6`. The two arrays occupy `FP-0x40` and `FP-0x22`. Each code is left-aligned in 12 bits. Their prefix intervals partition all 4096 values. Exchanging two symbol destinations still preserves the prefix tree but reduces the per-index reference match to 13.
2. The native default path (descriptor byte `+0x20 = 0`) fills the two arrays only when both pointers at `+0x28/+0x2C` are present. A separate test supplies a reversed table with `+0x20 = 1`. `0x106956E0` writes codes shifted left four to `0x4009001A..36` and lengths to `0x40090038..54`. `0x10695754` reads them back with masks `0xFFFC` and `0x000F`.
3. `0x104CE0A2` serializes 12 bytes of parameters, 15 big-endian code halfwords and 15 single-byte lengths. The MakerNote `0x0220` writer at `0x1058BB74` prefixes those 57 bytes with a halfword, `1` for the 12-bit control or `3` for 14 bits. `0x104CE1BC` expands the same record for the DNG writer. The handler runs on a tag from the native directory builder. Section 6 checks its serialized form.
4. For mode 2, `0x1057CAE6` calls `0x10620830` to prepend a 72-byte header at 14 bits and `0x10620970` to append two bytes. SOF3 declares two components, half the RAW width and the full height. The DHT symbol order is `3,4,2,5,1,6,0,7,8,9,10,11,12,13,14`. Reconstructing canonical codes from the emitted length histogram and symbol list matches all 15 register entries. The DNG seed `0x2000` maps to point transform 0 at `0x10620A8C`. The test also checks the start-of-scan predictor 1, output pointer, payload guards and end marker.

**Forced 12-bit control.** With selectors `4,4` the header is 64 bytes. The DHT length field is 32, leaving `32 − 2 − 1 − 16 = 13` symbol bytes, while the 16 counts still sum to 15. The 14-bit field is 34 and fits exactly. No normal still-image path to the inconsistent 12-bit combination has been shown. This observation is limited to the forced control.

## 5. CFA, crop and reference levels

The two initialized records have `record+68 = 3`. `0x1052B458` copies this to `frame+4`. The slice `0x1050933C..0x10509502` passes it to `ISP+1B4` and `META+708`, where `META = ISP+2A8`. The DNG handler (`0x105869DE/0x105868B2`) emits `02 01 01 00` in tag `828E`. The PEF Exif handler (`0x105844F6/0x1058452A`) emits `00 02 00 02` followed by the same four bytes in `A302`. Changing only the selector from 0 through 3 yields RGGB, GRBG, GBRG and **BGGR** respectively. This identifies the phase declared by these writers. An arbitrary sensor dump can have a different origin. Use `--cfa BGGR` on bare data only when the origin is known to match.

`0x105119FC` sets the RAW descriptor's crop origin at `+08/+0C` and size at `+10/+14`. `0x1057D432/0x1057D4A4` write `DefaultCropOrigin=(22,10)` and `DefaultCropSize=(4928,3264)` to `C61F/C620` for both slots. CFA repeat `828D` and BlackLevel repeat `C619` are both 2 × 2. `0x1057D19A` expands four halfwords at `META+6B8,6C0,6C8,6D0` to the four LONG values in `C61A`. Tests use distinct synthetic values to establish order. Black and white calibration in a photograph may differ.

## 6. Native directories and MakerNote readback

[K5FileTags](../tools/fremu/K5FileTags.java) runs seven directory builders. It provides empty vectors with spare capacity, replaces the RTOS allocator and supplies a placeholder model name. Firmware allocates the tag objects, sorts them in increasing ID order and looks them up via `0x1056CE18`. The checks verify every lookup. These counts describe initial directories before file-specific callbacks.

| Format | Primary | Separate RAW | Exif | MakerNote |
| --- | --- | --- | --- | --- |
| PEF (`0x105825BC`) | `0x1058280A`, 22 including RAW | — | `0x10582B1E`, 22 | `0x10583390`, 101 |
| DNG (`0x1057A964`) | `0x1057ABC4`, 38 including `C612` | `0x1057B112`, 25 including `C61D` | `0x1057B728`, 20 | `0x1057BCCE`, 101 |

The PEF carrier is Exif `927C` (UNDEFINED). The DNG primary directory has `C634` (BYTE) and its Exif directory lacks `927C`. Both growable objects initially reserve `0x19000` bytes of capacity and have no payload pointer. The MakerNote tag factory is `0x1056DBB8`. `0x10589A52` binds the lens, horizon and settings objects at `writer+1C/+44/+50`. The handler dispatcher starts at `0x10588A38`.

| Tag | Declaration | Behavior of the tested writer |
| --- | --- | --- |
| `007D` | BYTE[3] | `0x1058B638` writes distortion and lateral CA flags in bytes 0 and 1. Byte 2 starts at zero and a sentinel survives there. |
| `0207` | UNDEFINED[91] | `0x1058B894` copies the entire lens payload, including values retained across a short update. |
| `0220` | UNDEFINED[59] | `0x1058BB74` writes the two-byte prefix and 57 codec bytes described in section 4. |
| `022B` | UNDEFINED[8] | `0x1058C438` copies the eight status bytes and excludes the five Body transfer pad bytes. |

The TIFF binder `0x10585CFE` places the horizon record and settings at `+18/+1C`. `0x10585D4E → 0x10586334` writes orientation `0112`. With setting `DF=0` the first status byte masked by 7 maps `1,2,3,4` to `1,3,6,8`, default 1. With `DF=1,2,255` the result is always 1 in the 1,024-case sweep. See [lens correction and composition](lens-correction.md) for the two data sources.

`0x1056D860` constructs the wrapper at `base+15C` with flag 0 for PEF or 1 for DNG. `0x1056D8FA` places the block and `0x1056D92E` computes its size. A memory stream (`0x1058E5FA`) receives the prefilled directory via `0x1056D8D8 → 0x1056CEC0 → 0x1056D39E` with a null callback. Entries occupy 12 bytes. Values larger than four bytes are stored out of line, rounded up to a multiple of four bytes. The independent reader `0x1056D45E` uses a populated RAM cache initialized by `0x10579730`.

| Variant | Prefix | Offset origin | Offsets of `0207 / 0220 / 022B` at placement `0x80` | Test bytes |
| --- | --- | --- | --- | ---: |
| PEF | `AOC\0MM` | TIFF | `058C / 0CE8 / 0F38` | 4,368 |
| DNG | `PENTAX \0MM` | Start of this block | `0510 / 0C6C / 0EBC` | 4,372 |

Moving the block to `0x240` changes the PEF offsets by `0x1C0` and leaves DNG offsets unchanged. All **404 entry reads** (101 × 2 formats × 2 locations) compare ID, type, count and payload against the source objects. These sizes use the default counts, with `0404..0406` empty and only the four selected writers supplying live values. The test covers the inner block and carrier allocation, without assembling an entire file or prescribing the final MakerNote size.

See [still-image processing](still-iq-and-raw-pipeline.md) and [Body-CPU messages](bodycpu-fr.md).

The [post-boot capture](still-capture.md) exercises the native allocator, media gate and callbacks. With the additional 30,404 aligned bytes for `0404..0406`, the inner lengths in that test are 34,772 and 34,776 bytes.
