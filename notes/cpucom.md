English | [简体中文](cpucom.zh-CN.md)

# CPUCOM between the FR80 and the Body FR

On the K-5 IIs 1.07, the two firmware images exchange **26 full-duplex frames** in the startup experiment. The main CPU sends a version message, receives nine reports including a full lens record, then returns six segments of settings among the next eight frames. The two CPUs do their own packing, parsing and dispatch. The harness connects the pins and the serial data registers.

The [three-CPU run](composition-link.md) branches after frame 26. The Body continues at `0xC6EC0`, forwards the version and calibration to the FM3 and returns composition status on this link. `0xE30DA` can clear the tail of the main TX buffer at `0x34404`, so the empty-frame check uses the buffer immediately before each interrupt.

## Reproduction and boundaries

Run `tools/fremu/build.sh --boot-probe` with `fw/fwdc218b_dec.bin` and `fw/bodycpu_fr.bin`. [K5CpuComChecks](../tools/fremu/K5CpuComChecks.java) also runs three independent error controls with only the main image. A missing Body image skips the paired test.

The main CPU runs from reset through [the native scheduler](rtos-scheduling.md) with the same clock, bus and SD status inputs. No USB service is requested. [K5BodyLink](../tools/fremu/K5BodyLink.java) starts a second FR instance with its own stack at `0x3FFF0`, TBR at `0xFFC00` and clock status `[511]=E2`. It selects a synthetic type `FD` with `0x9E876` and checks the profile against `0xF34A4`. `[34090]=1` permits reports and `[340A3,340B1] = [1,2]` distinguishes the power-on bytes.

The Body run starts at the two consecutive calls at `0xC6EB4` and `0xC6EBA` and pauses at `0xC6EC0`. The first report is aligned with the FR80's initial transmission. Later requests arrive at scheduler idle boundaries. These choices specify **one interleaving**. They do not establish the timing or ordering on a physical camera. There is no complete Body boot, pin timing model, capture, card access or motor control.

## Wire format and interrupt path

Headers, command bytes, addresses and masks below are hexadecimal. Counts and task IDs are decimal.

- The FR80 link at `0x104907D0` has protocol at `+90`, TX at `+30` and RX at `+60`. `0x1077BF0C` gives frame lengths 1, 16, 24, 32 and 48. This test exercises **protocol 1**. `0x104912B2` writes a header, a segment byte, 13 data bytes and an 8-bit sum of the first 15 bytes. The software descriptor length 14 includes the segment byte.
- `0x10685F80` fills the TX FIFO. Each store to `0084` is captured. `0x10685FC0` arms the RX buffer and `0x104911D6` waits on flag 20, mask 3, timeout argument 50. GPIO `05A7:40` is asserted. The Body sees `0003:02` high. Its outgoing request at `0004:02` maps to FR80 `05A7:04` for Body-initiated traffic.
- For each byte, `0x853E6` writes the Body data register `0104`. The harness captures the word, supplies the opposite byte, sets `0102:04` and lets `0x853EC` read it. The Body uses the native TX/RX tables `0xEF804` and `0xEFC04`. It calls the RX handler at `0xDFC0E` **before** exchanging the two trailing sums. `0xA6B70` compares the outgoing and incoming last bytes. `0xA6932` replaces that result in R4 with zero for the pin write. Unequal trailers occur in successful exchanges.
- FR80 status `0082:04` triggers delivery of IRQ `1D`. The stock interrupt path through `0x10685944 → 0x10686134` reads 16 bytes from `0084`. `0x10490508` receives source `0D` with value 8 and sets flag bit 0. Task 10 checks the incoming sum at `0x10491230`, decodes the frame at `0x10491332` and reassembles at `0x10669B08`. The Body waits at `0xDFD2E` until the FR80 drops the ready line.
- For subsequent Body reports IRQ `12` reaches `0x104927D4`, setting flag 21 for task 9. Task 10 consumes mailbox 6. For the eight FR80-initiated exchanges after the reports, the Body controller stacks PC and PS, reads vector `11` and runs `0xC7BC0 → 0xA655E → 0xA6744(0)`. The harness verifies the return PC, PS and stack after `RETI`.

## Scheduled exchange

| Frames | FR80 header | Body header | Reassembled Body bytes |
| --- | --- | --- | --- |
| 1 | `04` | `58` | 2 |
| 2 | `01` | `4E` | 12 |
| 3–4 | `00` | `45` | 26 |
| 5–6 | `00` | `42` | 22 |
| 7–8 | `00` | `43` | 25 |
| 9, 10, 11 | `00` | `56,57,41` | 4, 5, 11 |
| 12–18 | `00` | `46` | 91 |
| 19, 20–25, 26 | `01,05,01` | `00` | 0 each |
| 27–28, 29–30 | `00` | `46` | 26 each, explicitly invoked |
| 31–50 | `00,1E,05` | `42,00` | Four two-segment reports, six single settings and a full profile |

Task 61 initiates `04` at `0x1049EF00`. The Body receiver `0xD7D74` copies `01 07 18 10 06 00` to `34570..34575`. Body report `4E` gets seven version bytes from its own ROM at `0xFFBF8`. `0x1049F4FA` dispatches complete messages only. `45` has a separate recipient from `0x1049513A`.

Task 61 reaches `0x1049E88C` with 117 fields. The test independently packs the bits from `0x1077FA84`, compares all 76 data bytes and two padding bytes at the actual FIFO, and observes all six Body `05` handlers via `0xF62AC`. The empty `00` replies still carry 13 bytes from the last lens segment. The main descriptor has length zero and no registered handler. Data left in a FIFO alone does not identify an update.

After the 26 exchanges, two calls to `0xA709C` with distinct cache markers add four frames. The test verifies all 91 bytes of the live [lens record](lens-correction.md) after each update, including fields inherited from the full packet. The receive buffers alternate `1 → 0 → 1`.

The last 20 frames are a [controlled ISO experiment](body-settings.md). The main processor requests ISO 3200 via field `02`. The Body reports ISO 100 until the same settings are sent in a full profile. The session ends with 50 serial interrupts, 29 request interrupts and 20 Body receive interrupts.

## Independent error controls

At 1,002 ticks after the first idle point, task 10 has issued the first request. The harness reads the firmware's own diagnostics from the console path at `0x101F5A5C` with `006C:0400` supplied as ready.

| Input | Status | Observation |
| --- | --- | --- |
| Serial error `0082:08` and IRQ `1D` | 5 | IRQ callback value 2, no RX drain |
| No serial IRQ | 6 | 51 further ticks before the error |
| 16 bytes starting with `58` and 15 zeros | 7 | FIFO drained, sum check fails |

All three paths signal `10001`, report command `04` with size 14, release the ready line and leave the decoder and message dispatcher untouched. Tick counts are specific to the emulated scheduler.
