English | [简体中文](still-capture.zh-CN.md)

# Settings, lens reports and RAW headers in one emulated still

**The K-5 IIs 1.07 firmware samples this state twice.** The first snapshot determines PEF or DNG and the distortion and lateral color correction settings. The second refreshes the lens and horizon reports. Restoring the live settings and sending updated reports between snapshots separates those sources in a single run.

## Reproduction and limits

Use [local firmware images](README.md), [FrEmulator](fremulator-eval.md) and a JDK. The three-CPU experiment also requires Unicorn in the Python environment.

```sh
tools/fremu/build.sh --boot-probe
tools/fremu/build.sh --imx071-probe
python3 -m pytest -q tests/test_composition_link.py
```

- With both FR images present, the boot probe includes a DNG run with no FM3 `5B` report. The horizon record stays zero. The independent still probe covers [128 RAW combinations](still-raw-storage.md), the media gate and isolated directories.
- The [three-CPU tests](../tests/test_composition_link.py) run one marked calibration and 21 captures. Sixteen cross the two readout presets, two containers and four decoded codec results. Each container sees all eight axis masks. Five further runs sample the menu reset. All captures use 14-bit RAW with at least one lens correction enabled.
- The FR80 starts at reset, the Body FR starts in the report sequence at `0xC6EB4`, and the FM3 starts at reset. See [composition transactions](composition-link.md) for the synthetic lens, GPIO and timer conditions. The [capture test](../tools/fremu/K5CaptureChecks.java) borrows task 46's context to invoke selected routines and instruction ranges, then restores the registers and resumes the scheduler. The stock kernel wakes tasks 15, 19 and 11 through their mailboxes.
- Pixel buffers are address tokens. The test supplies device completion status, 32 opaque bytes and distinguishable table data. It executes the TIFF header writer and reader. The shutter, sensor, pixel transfers, entropy coding and filesystem are outside this experiment. The harness chooses the invocation order. It produces no decodable photograph.

The separate [file output test](jpeg-feedback.md#5-what-the-write-requests-contain) runs the service and writer tasks with a simulated empty drive. It observes the actual sequence of write requests and distinguishes the writer result from the final image callback.

## 1. Which snapshot wins?

`I` denotes the `0x42C4`-byte object constructed by `0x105063D6` and `M = I + 0x2A8`. Addresses, offsets, commands and tag IDs are hexadecimal. Task IDs, dimensions, frame counts and byte lengths are decimal.

Ghidra reports an overlap at `0x105063FA` in the constructor. `MOV R4,R9` is both the success branch target at `0x105063F0` and the delay slot of `JMP:D` at `0x105063F8`. This run supplies the object address and takes the earlier branch to `0x105063FC`.

1. Task 44's `0x1052D8F4 → 0x1052B458` supplies the preset for `0x1050933C`. The raw dimensions are 4992 × 3284 and 4992 × 3344, both with a 9984-byte pitch and CFA selector 3.
2. Set `4E=1`, `8A=0/1` and `52/53` through `0x1048E586`. `0x104D0E54` captures the settings at `M+3B4` and the 91-byte lens payload at `M+40`. At this point the lens selector is 3 and all eight horizon bytes at `M+2F4` are zero. Restore all four settings and check the store.
3. Have the Body forward `5B`, then a 26-byte compact lens update in two `46` frames. `0x1050A1D0 → 0x104D1020` retrieves both reports via `0x10494E0E` and `0x1049479E`. The new selector is 4, the lookup index is 2 and the scale factor is `37A0`. The resulting `0207` contains the merged 91 bytes and `022B` contains all eight status bytes.
4. `0x10510186` still sees the first format. Even with both live correction settings back at zero, `0x10509FA2..0x1050A01A` sees the original selection. Check it against the first two bytes of `007D`, the job fields and all 780 grid commands.

Reset the menu from `(12, −9, 1)` and vary the time of the second snapshot. Each row is a separate run. Main CPU frame counts include the two final `46` frames.

| Second snapshot | Main–Body / Body–FM3 frames | `022B` byte 0 | Last three bytes signed | Grid center offset |
| --- | ---: | --- | --- | --- |
| Body settings cleared, no `05` | 42 / 43 | `01` | 12, −9, 2 | +12, +12 |
| Zero `05` staged in the FM3, input held high | 45 / 49 | `21` | 12, −9, 2 | +12, +12 |
| Tenth active callback after a new rising edge | 47 / 53 | `21` | 0, 0, 0 | 0, 0 |

The first two rows cover both PEF and DNG. The last uses DNG. The previous coordinates can still shift the grid with bit 5 clear. Whether a physical shutter can fire in this interval is unknown.

## 2. Tasks, buffers and completions

The [device model](../tools/fremu/K5ImageRtos.java) raises an IRQ only once the task is waiting on the target flag and the scheduler has switched context. Checks follow vector dispatch, callbacks, controller replies and the return to mailbox waits.

| Stage | Firmware and observations |
| --- | --- |
| RAW coding | `0x10515712 → 0x1050D38E` builds a job at `I+1374`. Task 15 receives opcode 1 from mailbox 11, starts the device via `0x104CDA4A → 0x104CDB6A → 0x1052467A` and waits for mask 1 on flag 28. |
| Codec completion | Bit 13 of `[580]` is set. Bit 15 of `40090006` signals the IRQ and the low three bits hold the supplied input. IRQ `28` follows `0x1052010E → 0x1051FDE0 → 0x1052020A → 0x10524650` with callback arguments `8000001F,1`. The emulated acknowledgement preserves the three result bits. `4009005C=F8000020` reads back as 32 bytes. Task 15 replies via `0x10513EFC(…,1,I)`. Only input 1 selects uncompressed output. |
| Placement | Supply three bases at `I+80/+84/+9C` and run `0x10511D64 → 0x1051200C → 0x10512156`. The three-plane source at `I+D54` has a **4928 × 3264** correction area, source pitch 4992 and grid destination pitch 5120, in samples. |
| Lens grid | `0x105157E6` submits `00708001` to tasks 19 and 11. The four halfwords at command `+2C..+32` are `1380,1340,0CC0,1400`. Compare every corner of the 20 × 13 × 3 commands with the [independent integer model](lens-correction.md). |
| DNG thumbnail | `0x1050E10E..0x1050E134` sets `J[29]` for `J=I+18A4`. In these RAW-only runs DNG takes an extra path through `0x104C9F8C` after the first reply. The three planes come from `I+D1C` and the destination address from `I+180`. Dimensions are 160 × 120, input strides 160 and 80, RGB output stride 480 and primary strip size 57,600 bytes. |
| Fine sharpness | Here `I[48]=1`. `0x104CA478` uses parameters at `I+18D4` and descriptors at `I+CC8/+CE4`. With parameter byte `+C` zero, the transfer width comes from the source pitch at `+14`. Thus `40020018` holds `13800CC0` for 4992 × 3264. |

The common task 19 wait sequence is `1 4 1 1 1 1 2 2 2 2 2 2 1 1 1`. DNG adds an RGB transfer. Both paths then add the fine sharpness transfer. Each addition uses mask 1. This gives **16 device IRQs for PEF and 17 for DNG**, plus one RAW completion each. Controller replies are `020F0001` and `020F0002` in order. The separate [boot test](rtos-scheduling.md) uses simplified descriptors and covers the 15 common IRQs.

## 3. Media gate and packing

`0x105117F6` produces four descriptors with RAW at group offset `+D0`. `0x104D272A` binds pointers before deciding whether to accept the request. Slot 3 can point at RAW even on a zero return. The test checks the two internal status slots at task 30 object offsets `+40` and `+74`. It clears state with `0x104D1212`, then lets `0x104D1194` decode seven input bytes with other flags zero. Of 128 Boolean combinations per slot, only `01 01 00 01 00 00 00` makes `0x104D124A` return zero and the binder return 1. This says nothing about the number of physical card slots.

The test runs `0x104D2CF2` up to `0x104D2E36`, then `0x104D2E76..0x104D2E86` to bind metadata, skipping filenames and card access. Task 30 already owns the work buffers. Let `P=*(M+684)=I+2730` and `S=*(M+688)=I+2240`.

| Tag | Packer | Bytes | Checked layout |
| --- | --- | ---: | --- |
| `0220` | `104CE0A2` | 59 | Prefix `0003` and a 57-byte record. All 15 codes and lengths match the codec registers. |
| `0404` | `104CE714` | 2,086 | `0002 0410 0410` and two groups. Each repeats 16 bytes from `P+D8`, then uses 1,024 bytes from `P+1158` and `P+1558` respectively. |
| `0405` | `104CE2F8` | 24,200 | Two BE16 dimensions 72 and 24. Six pointers at `S+4..+18` supply five BE16 arrays and one BE32 array, each of 1,728 elements. Four bytes from `S+1C` follow. |
| `0406` | `104CE8C8` | 4,116 | `0001 1010`, 16 bytes from `P+E8` and 4,096 bytes from `P+158`. |

During startup `0x1056DB74` uses `0x104CE702/0x104CE2D0/0x104CE8B6` to register the three sizes at `0xC005E404..0xC005E40C`. Each table and array receives a distinct pattern. After checking the packed bytes directly, the test uses `0x104CE4FE` on the serialized `0405` to recover all six arrays and the trailer. Their physical meaning remains open.

## 4. Reading the header from the memory stream

The [file test](../tools/fremu/K5CaptureTags.java) uses the system allocator, directories and callbacks after boot. PEF follows `0x105823CC → 0x105825BC → 0x105826DE` and DNG follows `0x1057A770 → 0x1057A964 → 0x1057AA9A`. `0x10588A38` runs 101 times in increasing tag order in each capture.

| Field | PEF | DNG |
| --- | --- | --- |
| Entry counts | Primary 22, Exif 22, GPS 1, thumbnail 8, preview 8 | Primary 38, Exif 20, GPS 1, RAW 25, preview 19 |
| Directory links | RAW in primary followed by thumbnail and preview | RGB thumbnail in primary, `014A` points to RAW and preview |
| Carrier and payload start | Exif `927C`, UNDEFINED, `32A` | Primary `C634`, BYTE, `382` |
| Inner length and offset origin | `87D4`, TIFF start | `87D8`, `PENTAX` block start |
| `0207 / 0220 / 022B` | `836 / F92 / 11E2` | `510 / C6C / EBC` |
| `0404 / 0405 / 0406` | `143A / 1C62 / 7AEA` | `1114 / 193C / 77C4` |
| RAW start here | `19480` | `27900`, immediately after the RGB thumbnail space at `19800` |

Both carrier counts are `19000`. The inner directories and aligned values occupy 34,772 and 34,776 bytes respectively, 30,404 more than in the [isolated directories](still-raw-storage.md#6-native-directories-and-makernote-readback). These positions apply to the experiment. With no JPEG bytes supplied the preview has zero length.

The [input checks](../tools/fremu/K5TiffInput.java) independently compute each value size and invoke `0x1056D45E` to read all 162 PEF entries or 204 DNG entries, including the carrier and 101 internal tags. Before each read, the destination holds the bitwise complement of the expected bytes. The test also changes `P+1A4C` from its initial `1000` here to `3456`. `0x1058B6C6` writes `007E` and `0x1057D3E6` writes DNG `C61D`. `0x106666B0` restores the field from `007E`. The marker is synthetic and carries no sensor calibration information.
