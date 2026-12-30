English | [简体中文](rtos-scheduling.zh-CN.md)

# From reset to a scheduled lens job

[The CPUCOM experiment](cpucom.md) exercises 26 startup frames, two short lens updates and three error paths on the native scheduler.

On the K-5 IIs 1.07 main CPU, the boot application starts **60 tasks**. A job submitted to the existing ISP controller travels through two mailboxes and two event flags. The stock scheduler runs the workers and returns them to their mailbox waits. Device completion is supplied by the experiment.

## Reproduction and limits

Use the local decoded FR80 image, the JDK and the emulator checkout described in [the setup notes](README.md).

```sh
tools/fremu/build.sh --boot-probe
python3 -m pytest -q tests/test_uitron.py tests/test_fremu_harnesses.py -k 'uitron or boot_and_scheduler'
```

The short reset smoke test runs first. [K5RtosChecks](../tools/fremu/K5RtosChecks.java) then boots a separate copy to task 1 and exercises objects through ordinary wrappers or existing trap instructions. [K5ScheduledLensChecks](../tools/fremu/K5ScheduledLensChecks.java) starts from reset again and follows the task graph. The two runs together hit [50 kernel functions](board-test-and-mmio.md). The fixture lists all 110 observed static trap sites.

[K5Rtos](../tools/fremu/K5Rtos.java) supplies registers in RAM. It sets `[5A3] = 40` for normal startup, `[4007000A] = [400E000A] = 2000` and then the polled ready bits `A2:02`, `67000024:00020000`, `5C005000:01` and `101:01`. Register addresses and masks here are hexadecimal. The interrupt controller stacks PC and PS, reads the vector via TBR and runs firmware through `RETI`. The harness schedules interrupt delivery at specific return or idle boundaries. No device clock, DMA completion time, SD medium, mechanical operation or image quality can be inferred from these timings.

## Bootstrap

1. Reset `100F04AE` sets SP to `6A017000`. CRT entry `100F242A` initializes BSS and data. At `100F24C8` SSP becomes `6A010800`, TBR becomes `10001C00` and execution jumps to `100FB28C`.
2. The kernel initializes its object tables. `100F24E0` walks 40 constructor pointers in `[100FE27C,100FE31C)`. Eight variable pools exist by the time task 1 runs.
3. `100FDF20` describes idle task 0 (`100FBD90`, 256-byte stack at `6A014620`) and task 1 (`10481CFE`, 4096-byte stack at `6A014720`). When idle has a pending request at byte `44`, vector `3F` dispatches through `100F8EE4`. Task 1 begins with priority 1 and USP `6A015720`.
4. Task 1 looks up `10482176` and uses virtual slots `+10`, `+18` and `+28`. After the first phase, 60 tasks are dormant. The trace counted 23 alarm and 9 periodic creation calls. At `10481D52`, after six injected ticks, all 60 tasks are ready and the alarm count is 24. Task 1 exits via `INT 40` at `10481D58`.
5. All 60 enter `101F5944` once before task 5 reaches the SD reset poll at `104A3C18`. We stop there. `Boot_run` at `105E5878` is the virtual entry for task 61. Reaching it does not establish that every startup mode completes.

## What the scheduler records

Task IDs and sizes below are decimal. `u16[6A0142C8]` is the current ID. The TCB address is `6A012758 + 44h × id`. Priorities run to 31 and the configured maximum task ID is 100. The priority-15 ready queue at `6A014278` changed from `00020063` to `00630002` when the isolated probe rotated two runnable tasks, IDs 2 and 99.

| TCB offset (hex) | Field or observed values |
| --- | --- |
| `0C, 10, 14` | Entry, stack base, stack bytes |
| `18, 1A, 1C` | Current, initial and base priority, 16 bits each |
| `1E, 1F` | State (`10` dormant, `02` ready, `04` waiting) and wait kind (`03` flag, `06` mailbox) |
| `20, 24, 28` | Wait object ID, mask and result pointer on the flag path |
| `34, 40` | Timeout delta (`FFFFFFFF` indefinite) and entry argument |

[The 60-row trace](../tools/fremu/fixtures/tasks.tsv) records return PCs for both calls, stack size, priority, vtable, adjusted entry and mailbox dispatch. The 271,360 requested stack bytes come from pool 6 for 59 tasks and pool 7 for task 10. All low-end `5AA55AA5` guards survive the experiment. At `101F5944` a signed adjustment and method pointer come from the slot at `[task+10]+10`. For the 36 tasks using `101F523E`, the handler comes from the next slot, with its own adjustment.

## A still job under preemption

Immediately before task 1 exits the probe prepares a synthetic 4992 × 3284 frame and [lens profile](lens-correction.md), runs `1051080C` and calls `105157E6` on the controller belonging to task 36 (`this` delta −20 bytes). The controller already points to the worker at `+58`. That worker points to the engine at `+34`. Both handlers use a −8 byte adjustment, priority 14 and a 4096-byte stack.

- Task 19 reads `00708001` from mailbox 15 and enters `104C8F90`. All four corners of the 780 commands match the independent integer model. The count excludes the terminator.
- Task 11 takes `00708001` from mailbox 7 at `104BC2D4`. The list pointer, observer and `40160042/44` count and DMA address agree with task 19. The start and interrupt registers hold `4060` and `8000`.
- Only when the scheduler has parked the worker in a flag wait (`0403`) does the probe supply the pending device status. The lens completion also requires the engine to be waiting. The interrupt vectors point to `106A0280` and `106A0230`. The listener index is the vector minus `10h`.

| Count | Vector → listener (hex) | Pending / enable | Handler → source → consumer → event (hex) | Flag ID and mask |
| --- | --- | --- | --- | --- |
| 8 | `28 → 18` | `580` bit 11, `4002000A/C = 8000` | `1051F4EA → 80000001 → 10524C4E → 00300001` | FLG 31 × `1` |
| 1 | `28 → 18` | `580` bit 19, `40160004 = 8080` | `1051F6F0 → 80000007 → 104BC2B2 → 02020001` | FLG 24 × `1` |
| 6 | `26 → 16` | `40060010/12 = 0020` | `1051F596 → 80000003 → 1052690E → 020A0002` | FLG 31 × `2` |

Task 11 converts the engine wake-up into `020B0001` and the worker receives mask 4. The 15 masks at the task 19 waits and at its observer `104C8F32` independently read `1,4,1,1,1,1,2,2,2,2,2,2,1,1,1`. The controller callback `10513EFC` runs in task 19 with `020F0001` then `020F0002`. Both tasks end up waiting indefinitely for their own mailboxes. Start and interrupt state return to `0060` and zero. The observer is detached.

A [second run with native buffer placement](still-capture.md) also schedules task 15 for RAW. It adds a fine sharpness transfer and, for DNG, an RGB thumbnail. The simplified run above intentionally stops at the common stages.

The isolated [driver test](../tools/fremu/K5LensDriverChecks.java) also exercises missing enable and pending bits. This scheduled run checks the positive path from queue submission through wake-up. Neither experiment supplies real pixels.

## SRAM pool 8 and optional module state

The stock routine at `0x101F53B0` copies eight descriptors from `0x106F1D90`. The manager returned by `0x101F5282` lives at `0xC000A1AC`, with 20 bytes per slot. Slot 7 selects kernel pool ID 8 at `0x6A010F08`. The allocator uses `floor((size − 4) / (unit + 4))` units, each with four bytes of bookkeeping. Up to the SD poll, we observed one request for pool 8 through `0x101F52B4`. It requested 512 bytes and returned `0x6A02F700` at `0x1049FD10`.

| Parameter | Stock or bugfix only | FilmSim, video or both |
| --- | --- | --- |
| Start (inclusive) | `0x6A017000` | `0x6A017200` |
| Total bytes | `0x19000` | `0x18E00` |
| 256-byte units | 393 | 391 |
| Payload bytes | 100,608 | 100,096 |
| Metadata start | `0x6A02F900` | `0x6A02F900` |
| End (exclusive) | `0x6A030000` | `0x6A030000` |

[K5PoolChecks](../tools/fremu/K5PoolChecks.java) repeats this request in a private boot of task 1, then requests `0x17D00`, `0x100` and `0x100`. The stock allocator returns `0x6A017A00`, `0x6A017900` and `0x6A017800`. The last two addresses used to hold video and FilmSim state. A literal scan misses dynamically assigned addresses. The last three requests are deliberate pressure. We have no evidence of an overwrite during ordinary use.

[The builder](../mods/common.py) places FilmSim at `0x6A017000..0x6A0170FF` and video at `0x6A017100..0x6A0171FF`. Video reads the FilmSim marker at `+0x70`, so enabling either module reserves both blocks once. The reset stack grows down from `0x6A017000` and the SP literal at `0x100F04B0` stays intact. Two parallel arrays contain the same sizes and bases. We observed the code reading the descriptor table. To keep all three consistent the only allowed changes within these tables are four bytes at offsets `6F1D6E, 6F1D8E, 6F1E06, 6F1E0A`.

The stress test writes the whole payload, fails a request after exhaustion, frees alternate blocks, verifies that no two consecutive blocks are available and finally recovers a single contiguous region. All 512 reserved bytes survive reset through the end of this test. A separate run with scheduled module hooks checks the expected display and video fields and verifies that a disabled module’s space remains untouched. Pool capacity drops by 512 bytes. Other workloads and physical stability remain unverified.

## On-demand services and USB buffer space

[K5ServiceChecks](../tools/fremu/K5ServiceChecks.java) boots a separate copy, uses the task 61 object before task 1 exits and follows `[Boot+0xB8]` and `[env+0xCC]` to the service manager. It requests slots `0,0,1,2,3,0,2` through `0x105E3A78(hub, slot, 0)`. The third argument follows the nonwaiting form at `0x105E3B98`. This is an explicit service request without a cable or USB traffic.

- The one-time guard is at `hub+0x3D`. `0x105E3C7C` invokes virtual slots `+0x10, +0x18, +0x28` on the object returned by `0x10608958`. These dispatch to `0x1060898A, 0x10608AD4, 0x10608B38`. Slot 1 already exists. Slot 3 returns null. Repeated requests reuse the original objects. Looping over low-level constructors would skip this guard and would not represent reconnects.
- The trace covers all 15 immediate call sites that load pool index 7 into R6 in the delay slot. [45 requests](../tools/fremu/fixtures/usb-pool.tsv) total 68,328 bytes, or 304 units after rounding. `0x105F2578` allocates 65,536 bytes at `0x6A01CF00`. Both `0xC006AC44` and the first word of the object pointed to by `[0xC006AC40]` hold this address. Free space is 22,784 bytes stock and 22,272 after reservation. Every returned address matches. These numbers do not bound indirect selections or other workloads.
- [Ten additional tasks](../tools/fremu/fixtures/service-tasks.tsv) request 51,200 bytes of stack. USB initialization accounts for 62 and 63. Slot 0 accounts for 64 and 65, slot 2 for 66–71. At the first SD reset poll task 62 is still ready at priority 22. The harness clears bit 0 of `0x6700002F` and sets bit 1 of `0x6700002C` after internal clock enable. Task 5 returns to mailbox 3 and task 62 reaches `0x10607C56`. At idle `0x100FBD96` each of the 70 workers has entered once. 33 wait for flags, 36 for mailboxes and one for a delay. All stack guards are intact.
