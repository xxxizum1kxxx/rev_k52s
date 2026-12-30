English | [简体中文](board-test-and-mmio.zh-CN.md)

# `BOARD TEST` (10–38) Hardware Map & μITRON Service Table

> Provenance: static disassembly, SRAM tables and FrEmulator runs of `fw/fwdc218b_dec.bin`. Not tested on physical hardware (except the `36 : FLASH INIT` safety warning already documented in [../docs/re/debug-mode-guide.md](../docs/re/debug-mode-guide.md)).

## 1. `BOARD TEST` Command Suite (`10–38`, `0x105D23F8..0x105D3D00`)

The factory board-test screen (`"BOARD TEST START"` @ `0x10798790`, ref `0x105D23F8`) dispatches 28 numbered hardware checks (`10..38`, gap at `12`) to driver subsystems. Common UI helpers: `0x105D2692` (draw status line), `0x105D2628` (clear/refresh), and `0x105D2E14` (polling wait loop checking state `2` via `0x105D2DAC` with 500 ms ticks `0x01F4`).

| Test # | Label | Code Ref | Driver / Helper Calls | Mapped Hardware / MMIO / Note |
| --- | --- | --- | --- | --- |
| `10` | `RTC1` | `0x105D2E8A` | `0x104A8028`, `0x104A7FC6`, `0x104A7FB4` | Resets the system time to the default date, writes the RTC, then reads it back. [Register trace](rtc-calendar.md) |
| `11` | `SD CARD` | `0x105D3072` | `0x105D2692` | SD slot presence / card I/O test |
| `13` | `SDRAM` | `0x105D3118` | `0x105D3E30` (`ch%02X`, `0x101F5282`/`0x101F52B4`) | Ch0/Ch1 byte/word/dword random & sequential test (buffer size `0x02001000`, `0xFFF00000` alignment mask) |
| `14` | `Flash Memory` | `0x105D31E0` | `0x10615B0C`, `0x106163EC` → `0x1048CAC8` | NOR Flash read/magic check (`0xA55A5AA5`), marker `0x3E3` |
| `15–16` | `CPU Port1/2` | `0x105D324E`, `0x105D32A8` | `0x105D2692` | Body-CPU FR (`KB541CPU.BIN`) handshake / port lines |
| `17–24` | `DPU In 1..8` | `0x105D3302..0x105D3578` | `0x105D2692`, `0x105D2E14`, `0x1063F9BE`/`0x1063FABC` | DPU input lines (`24` initializes `0x1063F9BE` subsystem) |
| `25–26` | `AUDIO IC 1/2` | `0x105D35E6`, `0x105D366E` | `0x1063EB5A/6C/7E` → `0x106213E6/420/26C` → `0x10621B32` | Audio codec/IC register block (`*(obj+0x10)` offsets `+0x00/+0x02/+0x04/+0x20/+0x22/+0x28/+0xC0/+0xC8`, RAM `0x5C009000` / `0xC006C710/30`), `AudioService` uses `0xFFFFFCE8/FC`, `0xFFFFFE00..10`, `0xFFFFFEE8` |
| `27–29` | `DPU Out 1/2`, `Analog` | `0x105D36E8..0x105D37A8` | `0x105D2692`, `0x105D2E14` | DPU output and analog rail checks |
| `30–33` | `SRIC Out/In 1..2` | `0x105D3808..0x105D3928` | `0x105D2692`, `0x105D2E14` | Shake-Reduction IC (FM3 Cortex-M3 `subcpu_arm.bin`) interface pins |
| `34` | `AFE` | `0x105D398E` | `0x101F3F0E`, `0x101F3F7A`, `0x105D2E14` | Analog Front End (uses singleton `0xC00094E8` / flag `0xC000A0E8`) |
| `35` | `O300 & SDLED` | `0x105D3A34` | `0x104A4A7E` → `0x1067DA2A`/`0x1067D9E6`, `0x105D257E`/`0x105D264E` | Status LCD/LED (`O300` + SD access LED) & overlay framebuffer init (`0x104AC19C`/`0x1061B840`) |
| `36` | `FLASH INIT` | `0x105D3AEE` | `0x1061619E`, `0x10615F40`, `0x10615F82` | **Destructive:** wipes flags then **re-enables** `DEBUG_MODE` + `CFDOOR_OPEN` |
| `37` | `CPU ADJ INIT` | `0x105D3BA6` | `0x1058EFB4`, `0x106C216C`, `0x1047E176` | **Destructive:** loads `C:\KB%03dCPU.ADJ` (`0x10798808`) into Body-CPU calibration area |
| `38` | `RTC2` | `0x105D3C9A` | `0x104A8A1E`, `0x104A7FB4`, `0x10481698/9E` | Reads minutes and seconds with format `0x107987D8`. Passes 1 to `0x105D2E14` only on a successful read with a nonzero minute or second. |

## 2. Kernel object tables

The service at `0x100FDA88` fills thirteen big-endian halfwords in a caller buffer. A call from task 1 returns `31, 32767, 100, 100, 140, 0, 60, 100, 0, 10, 10, 20, 40`. Table addresses and limits are in separate ROM arrays. The stride column uses bytes. Index an allocated object with its **ID minus one**.

| Pointer (hex) | SRAM base (hex) | Object | Slots × stride | Limit (hex) |
| --- | --- | --- | --- | --- |
| `100FDFF0` | `6A010838` | ALM | 40 × 24 | `100FE038` |
| `100FDFF4` | `6A010BF8` | CYC | 20 × 28 | `100FE03A` |
| `100FDFF8` | `6A010E28` | MPL | 10 × 32 | `100FE03C` |
| `100FDFFC` | `6A010F68` | ? | 10 × 28 | `100FE03E` |
| `100FE004` | `6A011080` | MTX | 100 × 14 | `100FE042` |
| `100FE008` | `6A0115F8` | MBX | 60 × 16 | `100FE044` |
| `100FE010` | `6A0119B8` | FLG | 140 × 12 | `100FE048` |
| `100FE014` | `6A012048` | SEM | 100 × 10 | `100FE04A` |

The pointers at `100FE000` and `100FE00C` are zero. The ten slots at `6A010F68` could fit fixed-size pools. None of the recovered trap targets establishes their type. The first word of unused timer records is zero. Unallocated semaphore, mutex, flag, mailbox and variable-pool records start with `FFFE`.

Task records have a separate formula, `0x6A012758 + id × 0x44`, including idle task 0. See [the scheduler trace](rtos-scheduling.md) for the fields and wait reasons.

## 3. Kernel entries reached through R12

The [service fixture](../tools/fremu/fixtures/uitron.tsv) records **110 trap instructions**. Each role is a behavioral name for this firmware. The labels do not imply a particular kernel release or ABI compatibility. [The ROM check](../tests/test_uitron.py) reconstructs the instruction pairs. [The emulator](../tools/fremu/K5Rtos.java) compares the saved PC and R12 at `0x100F9442`, then checks the destination of `CALL @R12`. Two complementary runs execute all 50 targets. This does not imply that every caller ran.

| Kernel entry | Observed role | Sites | `INT #0x40` instruction addresses (hex) |
| --- | --- | --- | --- |
| `0x100F924E` | `cre_tsk` | 1 | `101F59CE` |
| `0x100F9356` | `ext_tsk` | 3 | `100F96A8`, `101F5962`, `10481D58` |
| `0x100F93B6` | `sta_tsk` | 1 | `101F5858` |
| `0x100F97C8` | `acre_alm` | 1 | `101F4B62` |
| `0x100F9840` | `acre_cyc` | 2 | `101F4C86`, `101F4D1C` |
| `0x100F98E8` | `acre_flg` | 1 | `101F4F1C` |
| `0x100F9968` | `acre_mbx` | 1 | `101F5142` |
| `0x100F9A10` | `acre_mpl` | 3 | `101F53EE`, `101F5454`, `1055FDEA` |
| `0x100F9AE8` | `acre_mtx` | 1 | `101F557E` |
| `0x100F9B88` | `acre_sem` | 1 | `101F5712` |
| `0x100F9C28` | `acre_tsk` | 1 | `101F59B4` |
| `0x100F9F20` | `clr_flg` | 1 | `101F4E42` |
| `0x100F9F8C` | `cre_flg` | 1 | `101F4F36` |
| `0x100FA000` | `cre_mbx` | 1 | `101F515C` |
| `0x100FA090` | `cre_mtx` | 1 | `101F559A` |
| `0x100FA124` | `cre_sem` | 1 | `101F572A` |
| `0x100FA1B8` | `del_cyc` | 1 | `101F4CF2` |
| `0x100FA22C` | `del_mpl` | 1 | `1055FE34` |
| `0x100FA2B8` | `dly_tsk` | 1 | `101F5786` |
| `0x100FA64C` | `get_pri` | 11 | `104C2572`, `104C261C`, `104D7E66`, `104D801E`, `1052A5C2`, `1052B05E`, `1052DCF2`, `1052F7E0`, `1052F928`, `1062C726`, `106BA8AC` |
| `0x100FA6D4` | `ref_flg` | 1 | `101F4E04` |
| `0x100FA740` | `ref_mbx` | 1 | `101F5108` |
| `0x100FA7B4` | `ref_mpl` | 1 | `1055FE9E` |
| `0x100FA868` | `ref_sem` | 1 | `101F56E8` |
| `0x100FA8D4` | `ref_tsk` | 1 | `101F5904` |
| `0x100FAA14` | `rel_mpl` | 2 | `101F533C`, `1055FE76` |
| `0x100FAC94` | `rot_rdq` | 1 | `10514DCE` |
| `0x100FAD28` | `set_flg` | 1 | `101F4E22` |
| `0x100FAEA4` | `set_tim` | 1 | `104A896C` |
| `0x100FAECC` | `sig_sem` | 1 | `101F5692` |
| `0x100FAFAC` | `snd_mbx` | 1 | `101F500E` |
| `0x100FB120` | `sns_ctx` | 1 | `101F5756` |
| `0x100FB138` | `sta_alm` | 1 | `101F4B8E` |
| `0x100FB1D4` | `sta_cyc` | 2 | `101F4D36`, `101F4D4A` |
| `0x100FBEE0` | `stp_alm` | 1 | `101F4BAE` |
| `0x100FBF54` | `stp_cyc` | 2 | `101F4CE4`, `101F4D6E` |
| `0x100FBFE4` | `tloc_mtx` | 1 | `101F551E` |
| `0x100FC1C0` | `trcv_mbx` | 1 | `101F504C` |
| `0x100FC2C4` | `twai_flg` | 4 | `101F4E82`, `101F4E94`, `101F4ED8`, `101F4EEA` |
| `0x100FC40C` | `twai_sem` | 2 | `101F56B2`, `101F56C0` |
| `0x100FC4F0` | `unl_cpu` | 1 | `104832B4` |
| `0x100FC500` | `unl_mtx` | 1 | `101F552E` |
| `0x100FCBA8` | `chg_pri` | 26 | `101F587A`, `101F58A2`, `104C2588`, `104C25D0`, `104C2632`, `104C267A`, `104D7E7C`, `104D7FCA`, `104D8034`, `104D8094`, `1052A5D8`, `1052A6D4`, `1052A89A`, `1052AD8C`, `1052B074`, `1052B436`, `1052DD08`, `1052E59A`, `1052F7F6`, `1052F8F6`, `1052F93E`, `1052F9F4`, `1062C740`, `1062C77A`, `106BA8C8`, `106BAA7E` |
| `0x100FCEE4` | `get_tid` | 1 | `101F5774` |
| `0x100FCF08` | `get_tim` | 12 | `103B0E6C`, `103B0E90`, `104A8992`, `104D28B6`, `104D2E5C`, `1050F25A`, `1050F282`, `1065B56C`, `1065B906`, `106A6816`, `106A6BE2`, `106B205C` |
| `0x100FD6C8` | `loc_cpu` | 2 | `100F32E4`, `1048326A` |
| `0x100FD83C` | `pget_mpl` | 2 | `101F52EA`, `1055FE62` |
| `0x100FD97C` | `prcv_mbx` | 1 | `101F50AE` |
| `0x100FDA88` | `ref_cfg` | 1 | `101F58D0` |
| `0x100FDD0C` | `tick` | 1 | `106CB23E` |

## 4. C++ wrappers and caller counts

Counts refer to immediate `LDI:32` plus `CALL` or `CALL:D` instructions. REL marks a relative call. An address in a vtable adds no direct call. The first address in each group gives the shared high halfword.

| Wrappers (hex) | Roles in order | Direct calls or related operation |
| --- | --- | --- |
| `101F4B40 / 4B78 / 4B9C` | `acre_alm / sta_alm / stp_alm` | 28 / 28 / 19 |
| `101F4C5C / 4CBE / 4D5C` | `acre_cyc / start_or_recreate_cyc / stp_cyc` | `4C5C` × 10 + 1 REL |
| `101F4DDE / 4E18 / 4E30` | `acre_flg / set_flg / clr_flg` | `4E50` OR, `4EA6` AND |
| `101F4FA2 / 4FB0 / 5030 / 5092` | `acre_mbx / snd_mbx / trcv_mbx / prcv_mbx` | `50F2` → `ref_mbx` |
| `101F5282 / 52B4 / 52FC / 53B0` | `instance / allocate / release / create_memory_pools` | `acre_mpl` × 8 |
| `101F5500 / 5510 / 5524` | `acre_mtx / tloc_mtx / unl_mtx` | `5500` × 62, `5510` × 184 |
| `101F5678 / 5688 / 56A0` | `acre_sem / sig_sem / twai_sem` | `5678` × 54 |
| `101F5750 / 5764 / 5780` | `in_task_context / get_tid / dly_tsk` | `5750` → `sns_ctx` |
| `101F57E8 / 5844` | `create_task_with_stack / sta_tsk` | 79 / 78 |
| `101F596A` | `acre_tsk / cre_tsk` | 1 REL |
| `1055FDC2 / FE22 / FE4E / FE6C / FE88` | `acre_mpl / del_mpl / pget_mpl / rel_mpl / ref_mpl` | MPL |

The former identification of `0x101F4B20` as task creation was incorrect. It restores a vtable and conditionally deletes an alarm object. Its 28 direct callers and one data reference are separate from the 28 direct calls to `0x101F4B40`. The latter installs `0x101F4BBC` as the alarm trampoline. Starting an alarm for two ticks fires it on the third injected tick. A period of three fires on ticks 4, 7 and 10. Neither operation creates a task.

`0x101F57E8` requests a stack and calls `0x101F596A`. The descriptor holds attributes, the C++ task object, trampoline `0x101F5944`, a halfword priority at `+0x0C`, stack size and stack address. ID 0 selects automatic assignment. ID 99 exercised explicit creation. The wrapper reports `-2` on a misaligned stack size. [The trace](../tools/fremu/fixtures/tasks.tsv) pairs the 60 observed creation and start return PCs with task IDs, vtables and signed `this` adjustments.

`0x100FA64C` reads a priority and `0x100FCBA8` changes it. Eleven sites save the current priority with ID 0, change it and later restore it. A real mutex uses `0x100FBFE4` and `0x100FC500`. Locking twice returned `-28` and the owner field cleared on release.

The mailbox send helper allocates a 24-byte envelope, stores a priority at `+4` and copies a 32-bit payload least-significant byte first at `+8`. A send of `0x01234567` left `67 45 23 01` and polling returned the original value. Polling an empty mailbox failed. A timed receive with timeout zero also cleared the output word.
