English | [简体中文](rtc-calendar.zh-CN.md)

# The real-time clock, system time and date menu

**The K-5 IIs 1.07 date menu marks time as valid even if the RTC write fails.** In emulation, with the marker initially clear and an error on the first byte, the kernel accepts the new time and both settings copies acquire the valid marker. The RTC driver reports failure. If the device still supplies the previous time, invoking the startup reader again restores that older value.

This is a property of the stock control flow. The experiment never accesses a physical RTC, NOR or SD card. It does not simulate battery loss or establish which values would survive a power cycle.

## Reproduction

Prepare the [main image](README.md) and [FrEmulator](fremulator-eval.md) and run `tools/fremu/build.sh --boot-probe`. The [RTC test](../tools/fremu/K5RtcChecks.java) executes FR80 reset through `0x10481D52` in task 1. It supplies ready bits and receive bytes, using the firmware's clock and settings instances. It then invokes selected stock routines. For the save test a menu and camera object in emulated RAM refer to the startup settings instance. Neither the Body nor the FM3 image is required.

## 1. Reading and selecting the time

`0x105EBE0A` passes keys `190, 1A6..1A9` to `0x104A8268` for two zone indices, their daylight saving flags and the slot selector. `0x104A7FB4` reads the RTC via `0x10489B0E`. Then `0x1048D522` checks the 32-bit marker at settings object `+1C`. Offsets, keys, command bytes and marker values are hexadecimal.

| RTC input | Error at driver `+14` | Settings marker | Local time at initialization |
| --- | ---: | --- | --- |
| Transfer fails | 1 | Any | Default |
| Bit mask `10` set at offset `+1` | 2 | Any | Default |
| Both `10` and `20` clear there | 3 | Any | Default |
| `10` clear and `20` set | 0 | Other than `A55A5AA5` | Default |
| `10` clear and `20` set | 0 | `A55A5AA5` | RTC date and time |

Of 512 combinations of 256 status bytes and two marker states, 64 select the synthetic `2024-02-29 23:42:55`. The others select `2012-01-01 00:00:00` and write `FFFFFFFF` to both local and shared markers. The default year comes from `0x1077924C`. The fixture selects index 62 with a 21,600-second offset. A zero kernel clock corresponds to a different instant, `2011-01-01 06:00:00`.

## 2. Register transfers

The control, status and data pointers lead to `0x5C005000`, `0x5C005001` and `0x5C005009`. The test supplies the ready bit on polling at `0x10682A54`, checks the byte sent via `0x10682A04` and supplies input just before `0x10682A0C` reads the register. Electrical timing is outside the model.

| Operation | Entry | Transmit | Receive |
| --- | --- | --- | --- |
| Read | `0x10489D9C` | `64 E0 65` | 16 bytes |
| Write | `0x10489C16` | `64 E0` and 16 bytes | None |

`0x10489A2E` emits `20 20` followed by second, minute, hour, weekday, day, month, year minus 2000, one caller parameter and six zeros. The test uses the last day of February in every year from 2000 through 2099. `0x1048151A` computes the weekday from the date with Sunday as zero. Giving the wrong weekday on input leaves date byte `+4` unchanged and the computed weekday correct.

`0x1077ABE0` encodes integers 0 through 159 as a pair of nibbles and maps 160 through 255 to zero. `0x1077ACE0` computes `10 × high nibble + low nibble` for all 256 byte values. The [board test](board-test-and-mmio.md) `RTC2` uses a separate display string `TIME M:%02d S:%02d` at `0x107987D8`. `0x10481698` and `0x1048169E` read the minute and second respectively. Earlier names misidentified these fields.

## 3. When saving fails

1. The call at `0x102414C2` invokes `0x10241A20` on control `011C006D`. It stores settings `1A4/1A5`, copies the year, month, day, hour and minute, and forces seconds to zero.
2. `0x104A807A` sets the kernel clock first. `0x104A7FC6` then attempts to write the RTC. Injecting control bit `80` at each of 18 write and 19 read polls separately stops the driver at that byte with return value 0 and error 1. The next read after clearing the simulated failure succeeds.
3. In all 18 failed menu writes, the return value is ignored. At `0x10241AF0` the call to `0x104F9BC2(camera, 1)` uses `0x1048D1C2` to update `store+1C` and `[store+0C]+8`. Both markers become `A55A5AA5` and local system time is `2024-02-29 23:58:00`.
4. For failure on the first address byte only, supply the older `23:42:55` record and invoke `0x105EBE0A` again. Both checks pass and the older value replaces the chosen time. This step reuses the RAM markers without restarting the camera.

## 4. Date ranges and arithmetic

- The year, month and day dials are at `0x102416C2/16FC/1724`. Years span the default year through that year plus 49, or 2012 through 2061. Month and day wrap independently. `0x1024176A` caps the day after a change of month or year. The test covers six edits on each of 18,263 dates, or 109,578 edits.
- `0x104A89AC` initializes the epoch year to the default minus one, 2011. `0x104A8586` subtracts the selected offset from local time. `0x104A8384` performs the reverse conversion. The 75 entries at `0x10780FF4` are seconds, with a further 3,600 added for daylight saving. Both slots are tested through selection, setting and readback. These internal offsets should not be interpreted directly as UTC offsets.
- `0x104816EA` agrees with the Java Gregorian calendar on all 4,800 month lengths from 2000 through 2399. Row 51 has zero offset. The test checks the last second and the following second of every month from 2011 through 2099, covering 1,068 rollovers.
- **Synthetic inputs outside the menu range** exercise two distinct boundaries at the default offset. `2011-01-01 00:00:00` clamps to kernel zero and reads back as `06:00:00`. With both checks passing, `2010-12-31 00:00:00` wraps the 32-bit seconds and reads back as `2147-02-06 06:28:16`. The date dials do not offer either input.

[Interval shooting](interval-shooting.md) uses the same local time conversion on the kernel clock.
