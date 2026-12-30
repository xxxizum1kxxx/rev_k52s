English | [简体中文](composition-link.zh-CN.md)

# Composition adjustment from setting to readback

On the K-5 IIs 1.07 the composition settings travel over two serial links. A successful write acknowledges delivery to the Body CPU. **The position the main CPU reads depends on the last FM3 status refresh.** Under the inputs below, a request for `(12, −9, 1)` still reads as zero after nine active timer callbacks. The tenth produces `(12, −9, 2)`. The last component is twice the rotation.

## Reproduce and interpret the test

Use [the three stock 1.07 images](README.md), [FrEmulator](fremulator-eval.md), a JDK and a Python environment with Unicorn.

```sh
python3 -m pytest -q tests/test_composition_link.py tests/test_emulate_subcpu.py
```

The [pytest experiment](../tests/test_composition_link.py) connects the two FR instances in the [Java peer](../tests/fremu/K5CompositionProbe.java) to a Unicorn Cortex-M3 through pipes. Firmware writes the serial registers. The emulators synchronize at GPIO transitions and FIFO transfers. All three have private memory. Tests requiring absent images or emulators are skipped.

- The FR80 runs from reset at `0x100F04AE` under the stock μITRON scheduler. The Body FR starts in the report sequence at `0xC6EB4` with the [CPUCOM experiment](cpucom.md)'s synthetic lens and startup conditions. The [Body reset experiment](bodycpu-fr.md) runs separately.
- The FM3 starts at Thumb address `0x230` from vector `0x231`. It reaches `main` at `0x13118`, first communication at `0x1000`, calibration wait at `0x99F8` and the loop at `0x1336C`. The test supplies clock and ADC readiness, GPIO levels, FIFO readiness and timer events.
- The FRs first exchange 26 startup frames. This experiment branches there, independently of the [50-frame ISO run](body-settings.md). It schedules Body polls and reports and borrows task 46's context just before a delay on the FR80. The setters and getters use the objects created at startup. The test has no inputs from physical buttons, the viewfinder or a moving stabilizer.
- Each regular case transfers 35 frames between the main CPU and Body, including three single settings and six readbacks. The Body and FM3 transfer 38 frames, or 37 for neutral settings where `05` is omitted. A separate case labels the calibration data and ends after the 22 calibration frames.

## Startup and calibration

Body receiver `0xD7D74` saves main version `04` at `0x34570`. On reaching `0xC6EC0 → 0xE4CDC` the Body uses `0xE32FA` to send `01 07 18 10 06 00` to the FM3. The latter checks it at `0x1318 → 0x12C02`. The first four bytes are visible at `0x1FFFCF48`.

`0xE4A3C` sends `1F` according to the segment counts at `0xF7544`. Byte 1 is the segment, byte 2 identifies the group and bytes 3..14 carry up to 12 data bytes. The Body selects builders from `0xF6D04` and calls `0xC377C` to search the 47 entries at `0xF8000`. FM3 dispatch `0x197E → 0x94A8` sets a bit in the halfword at `0x1FFFC0A2` on the last segment of each group. The wait ends at `0x07FF` without a timeout. The table uses hexadecimal IDs and addresses, with decimal counts.

| Group | ID | Body address | Source bytes | Frames | Sent | FM3 address | Stored |
| ---: | --- | --- | ---: | ---: | ---: | --- | ---: |
| 0 | 01 | F8160 | 48 | 4 | 48 | 1FFFD220 | 48 |
| 1 | 11 | FA514 | 28 | 2 | 24 | 1FFFD250 | 24 |
| 2 | 12 | FA530 | 16 | 2 | 14 | 1FFFD26C | 14 |
| 3 | 13 | FA540 | 28 | 3 | 28 | 1FFFD27C | 28 |
| 4 | 14 | FA55C | 24 | 2 | 24 | 1FFFD298 | 24 |
| 5 | 15 | FA574 | 24 | 2 | 24 | 1FFFD2B0 | 22 |
| 6 | 16 | FA58C | 24 | 2 | 22 | 1FFFD2C8 | 22 |
| 7 | 1A | FA6F4 | 20 | 2 | 18 | 1FFFD2E0 | 18 |
| 8 | 1B | FA708 | 12 | 1 | 10 | 1FFFD2F4 | 10 |
| 9 | 1C | FA714 | 8 | 1 | 6 | 1FFFD170 | 6 |
| 10 | — | — | 0 | 1 | 0 | 1FFFD178 | 4 zeros |

Ten records occupy 232 bytes. Of these, 218 bytes travel in payloads and 216 reach the ten FM3 calibration blocks. Counts exclude headers, group tags, padding and trailers. Group 10 is separate. Body builder `0xE42A6` supplies only the group tag, leaving zeros in the data area. FM3 handler `0x99C4` stores two zero bytes and their combined halfword. `0x86BC` has only ten valid block pointers.

Many stock bytes are identical. A control run labels the 232 source bytes from 1 through 232 in private emulator memory and prefills each destination and the next two bytes with `A5`. The test checks every frame, including padding, endian conversions and destination bytes.

- For group 1 the Body sends the low bytes of its last four big-endian halfwords. The FM3 pairs them into two halfwords.
- The last two data bytes of group 5's second frame are absent from the stores at `0x9864..0x988C`.
- Group 7 sends offsets `0..9, 12..13, 10..11, 16..17, 14..15` in decimal. The FM3 restores field order.
- These observations establish field boundaries. The length differences alone cannot establish loss of calibration precision or a firmware defect.

## How the two links interact

1. The test aligns Body command `02` with the FM3's prepared `4E` version report. FM3 routine `0xAE2` selects builder `0xC54` via the seven entries at `0x14B94`. Body `0xE45D6` writes the result to `0x34898`. The Body also reports its own version as `4E` on the other link.
2. The FR80 calls `0x104FA5AE/0x104FA632/0x104FA6B6` via sender `0x1049E8B4` to issue three `1E` frames with field IDs `1E,1F,20`. The Body writes signed bytes at `0x3458A..0x3458C`. Notification `0x9B95A` clears the dirty flags and leaves the settings in place.
3. The Body requests `5B` via `0xC82B8 → 0xE4B42`. The FM3 returns 16 zeros during this exchange at `0x1000`, then selects `0xFBE → 0xF0A` via RX table `0x14BD4`. In a **second exchange**, the Body sends an empty command via vector `12` (`0xC7C2A → 0xE2100`) while receiving FM3 status `5B`.
4. Body routine `0xE46F6` first copies the raw eight bytes to `0x34958`. Then `0xE2F20 → 0xC82F8` rewrites two bits of the first byte. Bit `20` is set for mode `[34561]=19` or any nonzero setting. Bit `80` is set for `[34588]=0`. Otherwise the respective bits are cleared. The other seven bytes survive. With the startup profile `[34588]=1` and nonzero settings, the first byte changes from `01` to `21` before the FM3 applies the axes. **This flag alone cannot confirm movement.**
5. Body wrapper `0xE4D36` sends `02`. Then `0xE49AE` checks bit `20` to decide whether to send `05 00 07 x y θ`. FM3 handler `0xDE7C` stages the inputs at `0x1FFFC16C..0x1FFFC16E`.
6. On each readback, Body `0xD40F6 → 0xDBB3C` sends the processed eight-byte `5B` record to the FR80. The getters at `0x104FA788 + 0x5E × axis` read the live receiver. See [lens correction](lens-correction.md) for the three nonzero predicates used in the image grid.

[K5BodySubLink](../tools/fremu/K5BodySubLink.java) checks bits `40/80` at `0x0A`, timer reload `B71A` and serial registers `0xD2/0xD4`. The FM3 at `0x9E2` queues 16 halfword writes to `0x40038408`, one data byte each. It raises ready via `0xE82E(1)`, then reads 16 times. Bit-band addresses `0x42666298` and `0x4266803C` read request and write ready. Each trailer is the low byte of the sum of the preceding 15 bytes on its own side.

## Why two positions can coexist

A saved register context represents Cortex-M exception stacking and return. The IRQ 31 vector points to `0x11740`. `0x40031090` selects channel 1 and `0x40025050` supplies the event. Stock dispatch `0x12698` calls `0x1A9C`, registered at startup. Counts below restart when the input goes high. They do not indicate milliseconds.

| Input and callback | Observed execution |
| --- | --- |
| `0x42666220` low for 12 callbacks | Total count `0x1FFFC030` increases while phase `0x1FFFC028` stays at zero. Reported axes remain zero. |
| Raise input and execute the loop | `0x12DD8` sets bit 0 of `0x1FFFD16C`. |
| 4, 7 | Calls `0xE052` and `0xE666` respectively. |
| 9 | The FR80 still reads zero. |
| 10 | `0xD65A` runs, `0xC7A8` loads the request, then `0xB480` refreshes the cache. |
| 11 | For nonzero requests `0xD5DA → 0xD42C` clamps the control bytes. The cache is unchanged. |
| 14, 18, 22 | Control processing precedes the request reload and cache refresh in the same callback. |
| 23, 24 | The phase halfword is zero, the adjacent halfword is one. The last cached status remains. |

`0x1FFFC12A..0x1FFFC12C` holds the current control bytes. `0x1FFFC169..0x1FFFC16B` holds the last cached report. `0xB666..0xB6BA` doubles rotation and saturates it to −128..127. The order in this interrupt differs from the [isolated test](lens-correction.md), which deliberately calls the status function after the clamp.

| Injected x, y, θ | Control at callback 11 | Signed bytes read by the FR80 at callbacks 10, 11 and 23 |
| --- | --- | --- |
| 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| 12, −9, 1 | 12, −9, 1 | 12, −9, 2 |
| −24, 24, 0 | −24, 24, 0 | −24, 24, 0 |
| 127, −128, 127 | 16, −16, 8 | 127, −128, 127 |
| −128, 127, −128 | −16, 16, −8 | −128, 127, −128 |

The last two rows use out-of-menu inputs to distinguish control from status through the low-level setters. The experiment does not measure physical sensor travel, image pixels or camera response time. It leaves camera control logic unchanged.
