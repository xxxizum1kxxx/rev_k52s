English | [简体中文](board-test-and-mmio.zh-CN.md)

# `BOARD TEST` (10–38) Hardware Map & Complete μITRON 4.0 Service Table

> Provenance: static disassembly and `LDI:32` / SRAM-pool cross-reference analysis of `fw/fwdc218b_dec.bin`. Not tested on physical hardware (except the `36 : FLASH INIT` safety warning already documented in [../docs/re/debug-mode-guide.md](../docs/re/debug-mode-guide.md)).

## 1. `BOARD TEST` Command Suite (`10–38`, `0x105D23F8..0x105D3D00`)

The factory board-test screen (`"BOARD TEST START"` @ `0x10798790`, ref `0x105D23F8`) dispatches 28 numbered hardware checks (`10..38`, gap at `12`) to driver subsystems. Common UI helpers: `0x105D2692` (draw status line), `0x105D2628` (clear/refresh), and `0x105D2E14` (polling wait loop checking state `2` via `0x105D2DAC` with 500 ms ticks `0x01F4`).

| Test # | Label | Code Ref | Driver / Helper Calls | Mapped Hardware / MMIO / Note |
| --- | --- | --- | --- | --- |
| `10` | `RTC1` | `0x105D2E8A` | `0x104A8A1E`, `0x104A8028`, `0x104A7FC6`, `0x104813C6` | RTC / System clock (`IO_HI` `0xFFFFF410..0xFFFFF458`, `0xFFFFF4D8`, `0xFFFFFE00`, `0xFFFFFE80`) |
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
| `38` | `RTC2` | `0x105D3C9A` | `0x104A8A1E`, `0x104A7FB4`, `0x10481698/9E` | Secondary RTC readback / weekday-date formatting (`0x1077ABE0`) |

## 2. μITRON 4.0 Kernel Pool Configuration (`0x100FDFF0..0x100FE050`)

| Config Ptr | SRAM Pool Base | Max / Init Count | Object Type |
| --- | --- | --- | --- |
| `0x100FDFF0` | `0x6A010838` | `40` / `20` (`0x100FE038/3A`) | Tasks (`TCB`, stride `0x18` B) |
| `0x100FDFF4` | `0x6A010BF8` | — | Fixed-size memory pools / mutexes (`MPF`/`MTX`) |
| `0x100FDFF8` | `0x6A010E28` | `10` / `10` (`0x100FE03C/3E`) | Data queues (`DTQ`) |
| `0x100FDFFC` | `0x6A010F68` | — | Auxiliary kernel table |
| `0x100FE004` | `0x6A011080` | `100` (`0x100FE042`) | Semaphores (`SEM`) |
| `0x100FE008` | `0x6A0115F8` | `60` (`0x100FE044`) | Mailboxes (`MBX`) |
| `0x100FE010` | `0x6A0119B8` | `140` / `100` (`0x100FE048/4A`) | Event flags (`FLG`) |
| `0x100FE014` | `0x6A012048` | `100` / `31` (`0x100FE04C/4E`) | Cyclic / alarm handlers (`CYC`/`ALM`) |

## 3. Complete `INT #0x40` Syscall & Wrapper Map (50 Kernel Entries)

Every entry below was verified by forward `LDI:32 R12, #kern + INT #0x40` scan (`110` direct sites, `50` unique kernel entries):

| Pool / Class | Kernel Entry | Calls | Wrapper (`0x101F4B00..5A00`) | μITRON 4.0 Role |
| --- | --- | --- | --- | --- |
| Task (`TCB`) | `0x100F97C8` | 1 | `0x101F4B20` (**28 callers**) | `acre_tsk` (auto-assign task ID, calls `0x100FD084`) |
| Task (`TCB`) | `0x100FB138` | 1 | `0x101F4B78` (**28 callers**) | `sta_tsk` (start task with `stacd`) |
| Task (`TCB`) | `0x100FBEE0` | 1 | `0x101F4B9C` (19 callers) | `del_tsk` / `ter_tsk` |
| Task / Sleep | `0x100FB120` | 1 | `0x101F56F0` | `wup_tsk` / `rel_wai` |
| Task / Wait | `0x100FCEE4` | 1 | `0x101F570E` | `slp_tsk` / `tslp_tsk` |
| Time | `0x100FA2B8` | 1 | `0x101F5780` (`sleep_ms`) | `dly_tsk` (millisecond sleep) |
| Flag (`FLG`) | `0x100F98E8` | 1 | `0x101F4EB6` | `acre_flg` |
| Flag (`FLG`) | `0x100F9F8C` | 1 | `0x101F4ED0` | `del_flg` |
| Flag (`FLG`) | `0x100FA6D4` | 1 | `0x101F4DDE` | `ref_flg` / `pol_flg` |
| Flag (`FLG`) | `0x100FAD28` | 1 | `0x101F4E18` (`set_flg`) | `set_flg` |
| Flag (`FLG`) | `0x100F9F20` | 1 | `0x101F4E30` (`clr_flg`) | `clr_flg` |
| Flag (`FLG`) | `0x100FC2C4` | 4 | `0x101F4E1C..0x101F4E84` | `twai_flg` / `wai_flg` |
| Sem (`SEM`) | `0x100F9AE8` | 1 | `0x101F5518` | `acre_sem` |
| Sem (`SEM`) | `0x100FA090` | 1 | `0x101F5534` | `del_sem` |
| Sem (`SEM`) | `0x100FBFE4` | 1 | `0x101F5500` (`mutex_lock`, 62 callers) | `wai_sem` / `twai_sem` |
| Sem (`SEM`) | `0x100FC500` | 1 | `0x101F5524` (`mutex_unlock`) | `sig_sem` |
| Sem (`SEM`) | `0x100FCBA8` | **26** | `0x101F5866` / `0x101F5888` + inline | `unl_cpu` / `sig_sem` (paired 11× with `0x100FA64C`) |
| Sem (`SEM`) | `0x100FCF08` | **12** | inline | `sem` wait / poll helper |
| Sem (`SEM`) | `0x100FC4F0` | 1 | `0x104832AE` | `ref_sem` / critical helper |
| Sem (time?) | `0x100FA64C` | **11** | inline | `loc_cpu` / `dis_dsp` (paired 11× with `0x100FCBA8`) |
| Mailbox (`MBX`) | `0x100F9968` | 1 | `0x101F50DC` | `acre_mbx` |
| Mailbox (`MBX`) | `0x100FA000` | 1 | `0x101F50F6` | `del_mbx` |
| Mailbox (`MBX`) | `0x100FA740` | 1 | `0x101F50A2` | `ref_mbx` / `prcv_mbx` |
| Mailbox (`MBX`) | `0x100FAFAC` | 1 | `0x101F5006` | `snd_mbx` |
| Mailbox (`MBX`) | `0x100FC1C0` | 1 | `0x101F5030` | `rcv_mbx` |
| Mailbox (`MBX`) | `0x100FD97C` | 1 | `0x101F5092` | `trcv_mbx` |
| DTQ (`DTQ`) | `0x100F9A10` | 3 | `0x101F53EE`, `0x1055FDE4` | `acre_dtq` |
| DTQ (`DTQ`) | `0x100FA22C` | 1 | `0x1055FE2E` | `del_dtq` |
| DTQ (`DTQ`) | `0x100FA7B4` | 1 | `0x1055FE98` | `ref_dtq` / `psnd_dtq` |
| DTQ (`DTQ`) | `0x100FAA14` | 2 | `0x101F5334`, `0x1055FE6E` | `snd_dtq` |
| DTQ (`DTQ`) | `0x100FD83C` | 2 | `0x101F52E4`, `0x1055FE5C` | `rcv_dtq` / `trcv_dtq` |
| MTX/MPF | `0x100F9840` | 2 | `0x101F4C3C` (10 callers), `0x101F4CC4` | `acre_mpf` / `acre_mtx` |
| MTX/MPF | `0x100FA1B8` | 1 | `0x101F4CEA` | `del_mpf` / `del_mtx` |
| MTX/MPF | `0x100FBF54` | 2 | `0x101F4D5C` (19 callers), `0x101F4CC4` | `get_mpf` / `loc_mtx` |
| MTX/MPF | `0x100FB1D4` | 2 | `0x101F4CD0`, `0x101F4CE4` | `rel_mpf` / `unl_mtx` |
| CYC/ALM | `0x100F9B88` | 1 | `0x101F56AC` | `acre_cyc` / `acre_alm` |
| CYC/ALM | `0x100FA124` | 1 | `0x101F56C4` | `del_cyc` / `del_alm` |
| CYC/ALM | `0x100FA868` | 1 | `0x101F5682` | `sta_cyc` / `sta_alm` |
| CYC/ALM | `0x100FAECC` | 1 | `0x101F568A` | `stp_cyc` / `stp_alm` |
| CYC/ALM | `0x100FC40C` | 2 | `0x101F5678` (54 callers) | `cre_cyc` / `ref_cyc` wrapper |
| CYC/ALM | `0x100F9C28` | 1 | `0x101F594E` | `acre_cyc` (with `0x5AA55AA5` guard) |
| CYC/ALM | `0x100F924E` | 1 | `0x101F5968` | `cre_cyc` (explicit ID) |
| CYC/ALM | `0x100FA8D4` | 1 | `0x101F58FE` | `sta_cyc` (global timer) |
| System / Init | `0x100FDA88` | 1 | `0x101F58B0` | `ref_cfg` / kernel info query |
| System / Init | `0x100FD6C8` | 2 | `0x100F32DE`, `0x10483264` | Kernel pool initialization |
| System / Misc | `0x100F9356` | 3 | `0x101F5944`, `0x100F96A2`, `0x10481D52` | `ext_tsk` / `ret_int` / handler exit |
| System / Misc | `0x100F93B6` | 1 | `0x101F5846` | `def_inh` / IRQ ctrl |
| System / Misc | `0x100FAC94` | 1 | `0x10514DC8` | Auxiliary kernel call |
| System / Misc | `0x100FAEA4` | 1 | `0x104A8966` | `get_tim` / `set_tim` |
| System / Misc | `0x100FDD0C` | 1 | `0x106CB238` | `tcb`/`mpf` debug or stack query |

## 4. Dynamic Task Creation Sites (`acre_tsk` @ `0x101F4B20`, 28 Sites)

All 28 callers of `0x101F4B20` (`acre_tsk`, paired with `0x101F4B78` `sta_tsk`) live in:
`0x102AEBA6`, `0x10348198`, `0x1042022C`, `0x104B0030`, `0x104B7A28`, `0x104BDD1E`, `0x104BEFB4`, `0x104BF68E`, `0x104C23B8`, `0x104C8E00`, `0x104CC868`, `0x104D4910`, `0x104D7D2C`, `0x104D8412`, `0x105203E4`, `0x105292EE`, `0x10532136`, `0x1054399E`, `0x10597FFC`, `0x105B07CE`, `0x105D1834`, `0x1060914C`, `0x1060BF8A`, `0x1060D130` (factory menu), `0x10658C58`, `0x1065C686`, `0x1067D24A`, `0x106A2C30`.
