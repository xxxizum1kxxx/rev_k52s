English | [简体中文](interval-shooting.zh-CN.md)

# Interval shooting, timer stages and remaining count

**When the selected time equals the current second, the K-5 IIs 1.07 sends a 24-hour wait.** The next occurrence must be strictly later in local whole seconds. A timed start uses the wait first and switches to the period after the first count change. Immediate mode uses the period and leaves the run bit clear at initial configuration.

## Reproduction and scope

Prepare [both FR images](README.md) and [FrEmulator](fremulator-eval.md), then run these probes.

```sh
tools/fremu/build.sh --imx071-probe
tools/fremu/build.sh --boot-probe
```

- The first checks the [menu](../tools/fremu/K5IntervalMenuChecks.java) and [timer calculations](../tools/fremu/K5IntervalTimerChecks.java) in isolation. The second includes a [paired session](../tools/fremu/K5IntervalChecks.java) with FR80 reset and the Body FR entering the [report sequence](cpucom.md) at `0xC6EB4`.
- The test borrows task 46's stack for menu calls. Edit tests stop before redraw. A `RET` stands in for the first view callback of the start event. Task 10, serial interrupts, Body reception, counting and report parsing run stock code.
- The harness supplies clock samples, handshake signals and timer interrupts. It explicitly invokes the Body main-loop settings function and report builder. RAM stands in for timer registers. The experiment does not simulate mechanics, interrupt periods or the shutter. A count change is no evidence of an exposure or file write.
- Addresses, keys, fields, message identifiers and offsets below are hexadecimal. Counts, times, event numbers and statistics are decimal.

## 1. Editing and committing

| Item | Editor | Staged → saved | Exit | Settings keys |
| --- | --- | --- | --- | --- |
| Period h/m/s | `103911E2 / 10391240 / 1039129C` | `CB..CD → BF..C1` | `10391940` | `105 / 104 / 103` |
| Units, tens, hundreds | `10391050 / 103910DA / 1039115E` | `CE / D0 / D2 → C2 / C4 / C6` | `103919CC` | `106 / 107` high and low |
| Start mode | Staged at `D4` | `D4 → C8` | `10391A64` | `102` |
| Start h/m | `103912F6 / 1039131A` | `D5 / D6 → C9 / CA` | `10391AA0` | `10A / 109` |

- The period spans one second to 24 hours. Only `24:00:00` is valid at 24 hours. Dials wrap independently. Decrementing the seconds in `00:00:01` gives `00:00:59`, while decrementing the minutes in `00:01:00` gives `00:00:01`. The test covers six edits on each of 86,400 periods, or 518,400 edits.
- Timed mode 0 permits one frame. Immediate mode 1 requires at least two. Each decimal digit is a halfword. Testing `000..999`, both modes, three digits and both directions gives 12,000 edits. `104F8FE6` stores the low 16 bits of its input. The three-digit limit comes from the menu.
- Only hours and minutes are editable for the start, with 5,760 edits checked. Key `108` keeps its prior seconds. All four exit tables at `10744A74 / 10744AE4 / 10744B54 / 10744BC4` commit on events 0, 1, 4, 5, 7, 8, 11, 23 and 27. Others restore the saved values. Tests cover all 28 entries and three out-of-range inputs per table.

## 2. From the menu to six settings segments

`103905C0` handles event 5. With focus `014E0019` and `menu+D7` equal to 1 it selects action `AB`. Otherwise it writes `101=1`, calls `104FA23E` to send the profile, prepares a delay of 150 at `1039081A` and selects action `1E`. The action identifier and the serial command below are in separate namespaces.

The startup store and `[camera+10]` have distinct local copies with the same backing pointer at `+0C`. After setting the menu count to 999 the startup copy still reads 2 until `1048D0DC` refreshes it. The menu path refreshes and passes its own copy. `104BB45E` invokes `104BA894` to build 117 fields, then `1049E88C` sends six `05` segments. The Body receives [segment 2](body-settings.md), numbered from zero, through the branch at `D8022`.

| Fields | Segment 2 payload offsets | Body RAM | Meaning |
| --- | --- | --- | --- |
| `21 / 22` | `0` low / high nibble | `34590 / 34591` | Enable, start mode |
| `23..25` | `1..3` | `34592..34594` | Period s/m/h |
| `26 / 27` | `4 / 5` | `34596..34597` | Big-endian count |
| `28..2A` | `6..8` | `34598..3459A` | Initial wait s/m/h |

`104BAC40..104BADC2` reads the [local system clock](rtc-calendar.md). It subtracts the current second of the day from the target and adds 86,400 when the difference is zero or negative. Both modes populate the wait. The 68 cases combine both modes, target seconds 0 or 37 and 17 clock samples including midnight, millisecond boundaries and low-word rollover.

| Target | Local time | Wait sent |
| --- | --- | --- |
| 12:34:00 | 12:33:59.999 | 00:00:01 |
| 12:34:00 | 12:34:00.000 or 12:34:00.999 | 24:00:00 |
| 12:34:00 | 12:34:01.000 | 23:59:59 |

## 3. Body timer

When enabled and idle, `AC3EA` copies the mode to `340BB` and the 16-bit count to `340DC`. `ACBEC` selects the time `t` by mode and computes `r = max(0, t − L)`. The initial plan uses `L=11` and rearming uses `L=12`. The table describes the arithmetic only. Actual elapsed time is unmeasured.

| Condition | Stages at `340D0` | Return | Bits set at `34093` |
| --- | ---: | ---: | --- |
| `r=0` | 1 | `max(1,t)` | `04` only if `t=0` |
| `1≤r<60` | 2 | `r` | `10` |
| `r≥60` | `1 + ceil(r/60)` | 60 | `02` for a nonzero remainder |

The table at `EC634` points to `518/519/51A`. For one initial stage with a return value up to 12, the selector is 1 and `519` receives `4 × value − 2`. Otherwise the selector is 3 and the value is used directly. In `51A`, bits 3..2 hold the selector, `02` enables interrupts and `80` enables counting. Repeating the start call preserves the active count. The isolated tests cover 172,802 inputs and 320 start, repeat and cancel cycles.

After setting bit 0 at `51A` the test injects vector `29`. `C7CF0` invokes `AC5C4` and `AC9AE` through `830CA`. The first advances stages, the second can decrement the count and rearm via `ACA66`. Short reloads also depend on count parity. Counting stops at `340DC=0`. Explicit cancellation uses `104F8E28` to send `1E` field `21=0` and `AC3EA → AC524` to clear state.

## 4. Reporting progress

| Start | Initial wait | Period | Count | Injected IRQs | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| Timed | 1 s | 5 s | 999 | 999 | Initial reload 2, then 18 and 19 alternate. Includes 256 → 255 |
| Timed | 72 s | 13 s | 4 | 9 | Three initial stages, then two per count |
| Timed | 24 h | 1 s | 1 | 1,441 | Every stage checked, count reaches zero only at the end |
| Immediate | Field contains 1 s | 72 s | 2 | 0 | Period gives three stages with run bit clear, then cancellation |

At 13 observation points the test explicitly requests a report. `DAABC` writes `340DC` at zero-based decimal offsets 11 and 12 of report `42`, high byte first. `104F904C` reads field `0x24` (decimal 36), while `104F9018` still gives the original count. `1038D1A0` checks for a difference and `1038D1CE` checks for zero. The last case also reports zero after cancellation. That field alone cannot distinguish completion from cancellation.
