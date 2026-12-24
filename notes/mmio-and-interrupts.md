English | [简体中文](mmio-and-interrupts.zh-CN.md)

# FR80 interrupts (`TBR`), μITRON pools, and MMIO map

> Provenance: static analysis of `fw/fwdc218b_dec.bin` and dynamic reset execution in FrEmulator (`tools/fremu/K5BootProbeHarness.java`). No claims are made from real-camera execution.

## 1. Hardware reset & `K5BootProbeHarness` (`--boot-probe`)

Reset entry **`0x100F04AE`**:
1. Sets early SRAM stack `R15 = 0x6A017000`, `ILM = 0x10`.
2. Installs `TBR = 0x10001C00`.
3. Calls `0x100F0000` (chip-select / bus config via `0xFFFFFE00..0xFFFFFE88 + 0x800` wrapping into `IO_LO` `0x00000600..0x00000688`; writes `CS0 = 0x10000165`, `CS1 = 0x10800145`).
4. Calls `0x100F00C4` (external SDRAM/bus init at `0x50000000`).
5. Calls `0x100F0CA4` (recovery updater marker check) and jumps to `0x100F242A` (calls `0x10481DBE..0x1048214C`, zeroes BSS `0xC00094E8` size `0x6E3E8`, copies `.data` from `0x1000AC08` size `0x4F58` to `0xC0004590`).

FrEmulator verification (`tools/fremu/build.sh --boot-probe`):
```text
Boot probe steps=173 stopPc=0x100F04D4 sp=0x6A017000 tbr=0x10001C00
  CS0@0x00000600=0x10000165  CS1@0x00000604=0x10800145  SDRAM@0x50000000=0x00000000
PASS: FR80 reset 0x100F04AE executed with minimal IO stubs.
```

## 2. `TBR @ 0x10001C00` (256 vectors, 51 unique ISRs)

Vector index `vec = 0xFF - int_num`:

| `INT #` | Handler | Role |
| --- | --- | --- |
| `0x00` | `0x100F04AE` | Hardware reset |
| `0x0E` | `0x100F9704` | Exception / NMI |
| `0x10..0x17`, `0x19..0x3D` | `0x1069FEC0..0x106A05C8` (stride `0x28`, 45 stubs) | External/peripheral IRQ trampolines calling `irq_enter` (`0x101F4698`) + `irq_dispatch(irq)` (`0x101F46CA`) + `RETI` |
| `0x18` | `0x100F251A` | Dedicated interrupt handler |
| `0x3F` | `0x100F8EE4` | Dedicated system trap / handler |
| `0x40` | `0x100F9442` | μITRON syscall dispatcher (saves `R0..R14`, `RP`, `MDL`, `MDH`; invokes `@R12`) |
| all other 206 vectors | `0x100FA348` | Default unhandled vector stub |

IRQ listener table: **`irq_register(this, irq_num, obj)`** (`0x101F46F6`) stores C++ handler objects in **`0xC000A0EC[irq_num * 4]`**; `irq_dispatch` invokes `vtable+0x10`. Known registrations:
- `0x1051E13C..0x1051E19E`: IRQs `0x16, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D`
- `0x1061CABE`: IRQ `0x17`
- `0x101F3DF6`, `0x101F3EF6`: early driver IRQ registrations

## 3. μITRON 4.0 object pools (`0x100FDFF0–0x100FE050`)

All 50 genuine `INT #0x40` kernel entries (`0x100F924E..0x100FDD0C`) reference these exact SRAM object pools inside `0x6A010838..0x6A017000` (the 2 earlier flagged "out-of-band" targets `0x101F756E` and `0x10480A6C` were confirmed as false-positive window matches — regular C++ functions `ui_set_text` and a destructor wrapper):

| Config addr | Pool SRAM base | Count / limit (`0x100FE038..4C`) | Object class (verified by syscalls) |
| --- | --- | --- | --- |
| `0x100FDFF0` | `0x6A010838` | `40` / `20` | Task Control Blocks (`0x100F97C8`, `0x100FB120/38`, `0x100FBEE0`) |
| `0x100FDFF4` | `0x6A010BF8` | — | Mutex / memory pool (`0x100F9840`, `0x100FA1B8`, `0x100FB1D4`, `0x100FBF54`) |
| `0x100FDFF8` | `0x6A010E28` | `10` / `10` | Data queues / mailboxes (`0x100F9A10`, `0x100FA22C`, `0x100FA7B4`, `0x100FAA14`, `0x100FD83C`) |
| `0x100FE004` | `0x6A011080` | `100` | **Semaphores / mutexes** (`mutex_lock` `0x100FBFE4`, `mutex_unlock` `0x100FC500`, `0x100FC4F0`, `0x100FCBA8` ×26, `0x100FD6C8`) |
| `0x100FE008` | `0x6A0115F8` | `60` | Mailboxes / message buffers (`0x100F9968`, `0x100FA000`, `0x100FA740`, `0x100FAFAC`, `0x100FC1C0`, `0x100FD97C`) |
| `0x100FE010` | `0x6A0119B8` | `140` / `100` | **Event flags** (`clr_flg` `0x100F9F20`, `set_flg` `0x100FAD28`, `wai_flg` `0x100FC2C4`, `0x100F98E8`, `0x100F9F8C`, `0x100FA6D4`) |
| `0x100FE014` | `0x6A012048` | `100` / `31` | Cyclic / alarm handlers (`0x100F9B88`, `0x100FA124`, `0x100FA868`, `0x100FAECC`, `0x100FC40C`) |

## 4. `IO_HI` (`0xFFF00000–0xFFFFFFFF`) peripheral block frequency map

`LDI:32` scan of `fw/fwdc218b_dec.bin` found **35,562** references across **928** unique addresses:

| 256 B block | Refs | Hottest registers |
| --- | --- | --- |
| `0xFFFFFD00` | 8,482 | `0xFFFFFDFC` (376), `0xFFFFFD50` (280), `0xFFFFFD34` (235), `0xFFFFFD00` (154) |
| `0xFFFFFC00` | 7,943 | `0xFFFFFC3C` (409), `0xFFFFFCE4` (367), `0xFFFFFCE8` (328), `0xFFFFFCEC` (292) |
| `0xFFFFFB00` | 4,808 | `0xFFFFFBA8` (192), `0xFFFFFB00` (152), `0xFFFFFB04` (126), `0xFFFFFB7C` (108) |
| `0xFFFFFA00` | 3,345 | `0xFFFFFA74` (94), `0xFFFFFAD0` (89), `0xFFFFFAF8` (87), `0xFFFFFACC` (83) |
| `0xFFFFF900` | 2,322 | `0xFFFFF9FC` (59), `0xFFFFF984` (51), `0xFFFFF9BC` (49), `0xFFFFF998` (46) |
| `0xFFFFF700` | 2,065 | `0xFFFFF7C8` (66), `0xFFFFF7E0` (65), `0xFFFFF7D8` (53), `0xFFFFF7E8` (52) |
| `0xFFFFFE00` | 2,015 | `0xFFFFFE00` (797), `0xFFFFFE08` (67), `0xFFFFFE04` (61), `0xFFFFFE10` (55) |
| `0xFFFFF800` | 1,958 | `0xFFFFF814` (67), `0xFFFFF810` (67), `0xFFFFF888` (49), `0xFFFFF818` (44) |
| `0xFFFFFF00` | 1,043 | `0xFFFFFF60` (61), `0xFFFFFF00` (58), `0xFFFFFF70` (53), `0xFFFFFF38` (47) |
| `0xFFFFF600` | 659 | `0xFFFFF6C0` (34), `0xFFFFF6C4` (27), `0xFFFFF6C8` (26), `0xFFFFF6D8` (24) |
| `0xFFFFF500` | 329 | `0xFFFFF5C0` (37), `0xFFFFF5C4` (31), `0xFFFFF5C8` (30), `0xFFFFF5D0` (25) |
| `0xFFFFF400` | 202 | `0xFFFFF4D8` (89, used in `SysParam_load`!), `0xFFFFF420` (8), `0xFFFFF410` (8) |

For the `BOARD TEST` (10–38) hardware-to-driver mapping (RTC, SDRAM Ch0/Ch1, Flash, Audio IC, DPU, SRIC/FM3, AFE, O300/SDLED) and complete 50-entry μITRON syscall/wrapper table, see [board-test-and-mmio.md](board-test-and-mmio.md).
