English | [简体中文](body-settings.zh-CN.md)

# Body settings and ISO readback

In this K-5 IIs 1.07 simulation, **a successful send can leave the reported ISO unchanged**. A single-field request for ISO 3200 updated the main processor's settings store. The Body FR still reported ISO 100. The next full profile from that same store changed the report to ISO 3200.

The FR80 starts at reset. The Body FR starts at the controlled entry used in the [communication experiment](cpucom.md). The harness invokes stock routines explicitly. We have no matching physical control sequence or sensor gain measurement. The experiment leaves the firmware unchanged.

## Reproduction

Place the stock extracted `fwdc218b_dec.bin` and `bodycpu_fr.bin` in `fw/` and run the following from the repository root.

```sh
python -m pytest -q tests/test_body_settings.py
tools/fremu/build.sh --boot-probe
tools/fremu/build.sh --imx071-probe
```

- The [static tests](../tests/test_body_settings.py) check the FR80 packing table, 48 direct call sites and the Body dispatch tables. Fixture integrity can be tested without firmware.
- The [boot probe](../tools/fremu/K5CpuComChecks.java) and [Body peer](../tools/fremu/K5BodyLink.java) connect two emulators at their serial registers and handshake pins. There are 26 startup frames, four short lens update frames and 20 ISO frames.
- The [settings probe](../tools/fremu/K5BodySettingsChecks.java) and [FR80 packing checks](../tools/fremu/K5BodyIpcChecks.java) pass payloads directly to the native Body receive dispatcher at `0xDFC00`. They compare writes before notification and separately follow the ISO notification to completion. Body tests require the second image.

Addresses, headers, field IDs, masks and encoded values are hexadecimal. Byte offsets, counts, indices and ISO numbers are decimal. Offsets start at zero.

## Twenty frames in one session

The harness captures the control object, settings store and another configuration argument when task 61 reaches `0x104BB45E`. It captures the report receiver at `0x1049513A`. It borrows the stack of task 46 just before a delay at `0x101F5780` and restores the registers afterwards. This supplies a task context. We have no evidence that task 46 normally sets ISO. Two synthetic higher-level caller objects on this stack point at the live service instances.

| Frames | Operation | Checks |
| --- | --- | --- |
| 31–32 | Low nibble of input `[34001]` set to `6`, Body sends `42` | Mode `06`, first report byte `0F` |
| 33–35 | Three `1E` requests for field `02` | Requests `48,40,48` all yield `20` after recalculation |
| 36–37 | Body regenerates `42` | FR80 reads `20` twice, profile 0 key `47` still holds `48` |
| 38–43 | Same profile passed to `0x104BB45E` with argument five set to 1, six segments of `05` | Segment 0 changes the source to `48` without another settings write |
| 44–45 | Body regenerates `42` | FR80 reads `48` twice |
| 46–47 | Input changed to `0`, Body sends `42` | Mode `00`, first report byte `02` |
| 48–50 | Three equivalent `1E` requests for field `04` | Body bytes `34A49` and `34A48` follow `48,40,48` |

`0x9D4C4` derives the mode from the input state. `0xDDE42 → 0xDE19E` fills `34500` through the table at `0xF645C`. Mode 6 selects `0xDE22A`. `0xD39C6` sends two segments. `0xDAABC` places `34A46` and `34A4C` at offsets 6 and 17 of the 22-byte report. On the FR80, `0x1049468A` copies the report and indices 24 and 54 of `0x104964BA` extract those bytes. Setting only `34A00` loses the mode when the selector runs during notification.

The three single-field calls exercise different parts of the sender.

1. `0x104B9EF4` and `0x104B9BF4` take the numeric value 3200. `0x1047F4AE` finds `48` in the table at `0x1077753C`. Both calls return 1.
2. `0x105E06E4` tests the first report field. `0F` selects `0x104BA638` for field `02`. Other values select `0x104BA5C0` for `04`. The input `40` represents ISO 1600. The outer function returns 0.
3. `0x104F4A7C` converts index 25 to `48` via `0x1047F5A4`, writes key `47` or `7B` according to an explicit selector, then sends the indexed setting. It returns 1. The harness calls this function directly. Its normal entry path is still unknown.

## What overwrites a single-field request

The Body dispatcher at `0xD8654` uses `0xF60D4`. For field `02`, handler `0xD9582` loads address `34A4E` at `0xD9596`. The new value and bit `04` in `3462E` are observable at the notification entry `0x9B95A`. At `0x9C9C6` the firmware reads the previous value from `34A4F`, applies limits through `0x9E090 → 0x9A41C` and writes the result to `34A4E`. `0x9D156` copies the result to `34A4D,34A4C` and, in mode 6, to `34A46`.

| Route | First destination | Result after notification |
| --- | --- | --- |
| `1E` field `02` | `34A4E` | Recalculated from `34A4F` |
| `05` first segment, offset 2 | `34A4F`, address loaded at `0xD7E2C` | New value limited and written to `34A4E` |
| `06` offset 5 | `34A4F`, address loaded at `0xD85CC` | Same as `05` |
| `1E` field `04` | `34A49` | New value limited and written to `34A48` |

In isolation, the old source represents ISO 400. The tests compare 38 values between ISO 80 and 51200 common to `0x10777AFA`, `0x10777B24` and the numeric conversion table. Four limit pairs (`20..58,28..58,1D..68,25..68`) give 608 cases. `0x9E0EA` sets the upper limit, `0x9E108` calculates the lower limit. Other inputs that can raise the lower limit are held fixed.

Of the four combinations of `34090:01` and `34060:04` tested here, only the first clear and the second set take the early branch after `0x9B97C` that skips recalculation. In that case `34A4E` retains the new byte, `34A4F` retains the old source and the copies remain untouched. The `06` sender `0x1049E8A0` is an explicitly invoked control with no known direct caller.

## All 117 settings

The [fixture](../tools/fremu/fixtures/body-settings.tsv) is in field ID order. `offset` is the absolute byte offset in `05`, split into 13-byte segments. `mask` selects a byte or nibble. `handler` is the `1E` Body entry. The two sets of `bytes` and `flags` list direct destinations and OR masks for ordinary valid values. A dash denotes no entry. `sender_ldi32` lists instructions that load `0x1049E8B4` for a direct call. 47 sites use literal IDs and `0x104B93F8` gets the ID from R8. Together they cover 35 IDs. Indirect callers may exist for other IDs.

- `1E` is tested with all 256 input bytes per ID. `2E,2F,37,70` return immediately. `18` writes and notifies without setting the bulk flag `34631:01`. Each of `26/27,4D/4E,73/74` shares a big-endian word. Single writes preserve the other byte.
- Each of 272 `05` profiles runs through six segments. The low nibble `36` supplies both `345A2,345A3`. The high nibble `37` is unused. The single `36` handler also updates one pair of cached limits based on `345A4` and other state. `3A` has an extra destination `34A68` in bulk. Bulk `70` writes `3466D` and sets `3463B:80`.
- The single `69,6A` flags are `3463A:80,3463B:01`. Bulk flags `3463B:02,3463B:04` coincide with `6B,6C`. Segment 5 also sets `34629:82` unconditionally.
- Single `01,02,03,13,14,18,19,1A` skip `FF`. In bulk, `01..04` skip `FF` and `13,14` skip nibble `F`. Each of `18,19,1A` in bulk tests the **preceding byte** against `FF` near `0xD7F90,0xD7FA2,0xD7FB8`. The probe covers all 16 combinations for `17..1A`.
- 512 `06` cases cover the separate ten-byte layout, shared validity test and two defaults for initially zero destinations. All three formats compare the entire `34560..34AA3` window before notification or on return without notification. This checks neighboring bytes as well as targets and flags.
