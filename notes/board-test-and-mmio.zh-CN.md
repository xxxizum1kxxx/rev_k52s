[English](board-test-and-mmio.md) | 简体中文

# `BOARD TEST`（10–38）硬件外设映射与 μITRON 4.0 完整服务表

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态反汇编、`LDI:32` 引用与 SRAM 对象池交叉分析。除 [../docs/re/debug-mode-guide.zh-CN.md](../docs/re/debug-mode-guide.zh-CN.md) 已记录的 `36 : FLASH INIT` 风险提示外，本文其余结论未在实机上验证。

## 1. `BOARD TEST` 自检套件（`10–38`，`0x105D23F8..0x105D3D00`）

工厂板级自检画面（`"BOARD TEST START"` @ `0x10798790`，引用点 `0x105D23F8`）共调度 28 项硬件单项测试（`10..38`，缺号 `12`）。公共辅助函数：`0x105D2692`（状态行绘制）、`0x105D2628`（清屏/刷新）、`0x105D2E14`（500 ms 周期轮询等待，检测 `0x105D2DAC == 2`）。

| 编号 | 名称 | 代码引用 | 驱动/辅助调用 | 映射硬件 / MMIO / 说明 |
| --- | --- | --- | --- | --- |
| `10` | `RTC1` | `0x105D2E8A` | `0x104A8A1E`、`0x104A8028`、`0x104A7FC6`、`0x104813C6` | RTC / 系统时钟（`IO_HI` `0xFFFFF410..0xFFFFF458`、`0xFFFFF4D8`、`0xFFFFFE00`、`0xFFFFFE80`） |
| `11` | `SD CARD` | `0x105D3072` | `0x105D2692` | SD 卡槽检测 / 读写测试 |
| `13` | `SDRAM` | `0x105D3118` | `0x105D3E30`（`ch%02X`，`0x101F5282`/`0x101F52B4`） | Ch0/Ch1 字节/字/双字随机与顺序自检（缓冲 `0x02001000`，`0xFFF00000` 对齐掩码） |
| `14` | `Flash Memory` | `0x105D31E0` | `0x10615B0C`、`0x106163EC` → `0x1048CAC8` | NOR Flash 读校验（魔数 `0xA55A5AA5`，标记 `0x3E3`） |
| `15–16` | `CPU Port1/2` | `0x105D324E`、`0x105D32A8` | `0x105D2692` | 机身控制 CPU（`KB541CPU.BIN`）端口握手 |
| `17–24` | `DPU In 1..8` | `0x105D3302..0x105D3578` | `0x105D2692`、`0x105D2E14`、`0x1063F9BE`/`0x1063FABC` | DPU 输入信号（`24` 初始化 `0x1063F9BE` 子系统） |
| `25–26` | `AUDIO IC 1/2` | `0x105D35E6`、`0x105D366E` | `0x1063EB5A/6C/7E` → `0x106213E6/420/26C` → `0x10621B32` | 音频 IC 寄存器块（`*(obj+0x10)` 偏移 `+0x00/+0x02/+0x04/+0x20/+0x22/+0x28/+0xC0/+0xC8`，RAM `0x5C009000` / `0xC006C710/30`）；`AudioService` 使用 `0xFFFFFCE8/FC`、`0xFFFFFE00..10`、`0xFFFFFEE8` |
| `27–29` | `DPU Out 1/2`、`Analog` | `0x105D36E8..0x105D37A8` | `0x105D2692`、`0x105D2E14` | DPU 输出与模拟通道 |
| `30–33` | `SRIC Out/In 1..2` | `0x105D3808..0x105D3928` | `0x105D2692`、`0x105D2E14` | 防抖副核（FM3 Cortex-M3 `subcpu_arm.bin`）接口引脚 |
| `34` | `AFE` | `0x105D398E` | `0x101F3F0E`、`0x101F3F7A`、`0x105D2E14` | 模拟前端 AFE（单例 `0xC00094E8` / 标志 `0xC000A0E8`） |
| `35` | `O300 & SDLED` | `0x105D3A34` | `0x104A4A7E` → `0x1067DA2A`/`0x1067D9E6`、`0x105D257E`/`0x105D264E` | 状态指示灯（O300 与 SD 读写灯）及叠层显存初始化（`0x104AC19C`/`0x1061B840`） |
| `36` | `FLASH INIT` | `0x105D3AEE` | `0x1061619E`、`0x10615F40`、`0x10615F82` | **破坏性：** 清除标志后**重新开启** `DEBUG_MODE` 与 `CFDOOR_OPEN` |
| `37` | `CPU ADJ INIT` | `0x105D3BA6` | `0x1058EFB4`、`0x106C216C`、`0x1047E176` | **破坏性：** 从 `C:\KB%03dCPU.ADJ`（`0x10798808`）初始化机身校准区 |
| `38` | `RTC2` | `0x105D3C9A` | `0x104A8A1E`、`0x104A7FB4`、`0x10481698/9E` | 第二项 RTC 回读与日期格式化（`0x1077ABE0`） |

## 2. μITRON 4.0 内核对象池配置（`0x100FDFF0..0x100FE050`）

| 配置指针 | SRAM 对象池基址 | 上限 / 初始值 | 对象类型 |
| --- | --- | --- | --- |
| `0x100FDFF0` | `0x6A010838` | `40` / `20`（`0x100FE038/3A`） | 任务控制块（`TCB`，步长 `0x18` B） |
| `0x100FDFF4` | `0x6A010BF8` | — | 固定长内存池 / 互斥锁（`MPF`/`MTX`） |
| `0x100FDFF8` | `0x6A010E28` | `10` / `10`（`0x100FE03C/3E`） | 数据队列（`DTQ`） |
| `0x100FDFFC` | `0x6A010F68` | — | 辅助内核表 |
| `0x100FE004` | `0x6A011080` | `100`（`0x100FE042`） | 信号量（`SEM`） |
| `0x100FE008` | `0x6A0115F8` | `60`（`0x100FE044`） | 邮箱（`MBX`） |
| `0x100FE010` | `0x6A0119B8` | `140` / `100`（`0x100FE048/4A`） | 事件标志（`FLG`） |
| `0x100FE014` | `0x6A012048` | `100` / `31`（`0x100FE04C/4E`） | 周期 / 闹钟处理器（`CYC`/`ALM`） |

## 3. 完整 `INT #0x40` 系统调用与封装映射（50 个内核入口）

经前向 `LDI:32 R12, #kern + INT #0x40` 扫描确认全部 **110** 处调用点、**50** 个唯一内核入口：

| 对象池 / 类别 | 内核入口 | 调用数 | 封装地址（`0x101F4B00..5A00`） | μITRON 4.0 角色 |
| --- | --- | --- | --- | --- |
| Task (`TCB`) | `0x100F97C8` | 1 | `0x101F4B20`（**28 处调用**） | `acre_tsk`（自动分配任务 ID，转调 `0x100FD084`） |
| Task (`TCB`) | `0x100FB138` | 1 | `0x101F4B78`（**28 处调用**） | `sta_tsk`（启动任务） |
| Task (`TCB`) | `0x100FBEE0` | 1 | `0x101F4B9C`（19 处调用） | `del_tsk` / `ter_tsk` |
| Task / Sleep | `0x100FB120` | 1 | `0x101F56F0` | `wup_tsk` / `rel_wai` |
| Task / Wait | `0x100FCEE4` | 1 | `0x101F570E` | `slp_tsk` / `tslp_tsk` |
| Time | `0x100FA2B8` | 1 | `0x101F5780`（`sleep_ms`） | `dly_tsk`（毫秒延时） |
| Flag (`FLG`) | `0x100F98E8` | 1 | `0x101F4EB6` | `acre_flg` |
| Flag (`FLG`) | `0x100F9F8C` | 1 | `0x101F4ED0` | `del_flg` |
| Flag (`FLG`) | `0x100FA6D4` | 1 | `0x101F4DDE` | `ref_flg` / `pol_flg` |
| Flag (`FLG`) | `0x100FAD28` | 1 | `0x101F4E18`（`set_flg`） | `set_flg` |
| Flag (`FLG`) | `0x100F9F20` | 1 | `0x101F4E30`（`clr_flg`） | `clr_flg` |
| Flag (`FLG`) | `0x100FC2C4` | 4 | `0x101F4E1C..0x101F4E84` | `twai_flg` / `wai_flg` |
| Sem (`SEM`) | `0x100F9AE8` | 1 | `0x101F5518` | `acre_sem` |
| Sem (`SEM`) | `0x100FA090` | 1 | `0x101F5534` | `del_sem` |
| Sem (`SEM`) | `0x100FBFE4` | 1 | `0x101F5500`（`mutex_lock`，62 处） | `wai_sem` / `twai_sem` |
| Sem (`SEM`) | `0x100FC500` | 1 | `0x101F5524`（`mutex_unlock`） | `sig_sem` |
| Sem (`SEM`) | `0x100FCBA8` | **26** | `0x101F5866` / `0x101F5888` + 内联 | `unl_cpu` / `sig_sem`（与 `0x100FA64C` 成对 11 次） |
| Sem (`SEM`) | `0x100FCF08` | **12** | 内联 | `sem` 等待 / 轮询辅助 |
| Sem (`SEM`) | `0x100FC4F0` | 1 | `0x104832AE` | `ref_sem` / 临界辅助 |
| Sem (临界) | `0x100FA64C` | **11** | 内联 | `loc_cpu` / `dis_dsp`（与 `0x100FCBA8` 成对 11 次） |
| Mailbox (`MBX`) | `0x100F9968` | 1 | `0x101F50DC` | `acre_mbx` |
| Mailbox (`MBX`) | `0x100FA000` | 1 | `0x101F50F6` | `del_mbx` |
| Mailbox (`MBX`) | `0x100FA740` | 1 | `0x101F50A2` | `ref_mbx` / `prcv_mbx` |
| Mailbox (`MBX`) | `0x100FAFAC` | 1 | `0x101F5006` | `snd_mbx` |
| Mailbox (`MBX`) | `0x100FC1C0` | 1 | `0x101F5030` | `rcv_mbx` |
| Mailbox (`MBX`) | `0x100FD97C` | 1 | `0x101F5092` | `trcv_mbx` |
| DTQ (`DTQ`) | `0x100F9A10` | 3 | `0x101F53EE`、`0x1055FDE4` | `acre_dtq` |
| DTQ (`DTQ`) | `0x100FA22C` | 1 | `0x1055FE2E` | `del_dtq` |
| DTQ (`DTQ`) | `0x100FA7B4` | 1 | `0x1055FE98` | `ref_dtq` / `psnd_dtq` |
| DTQ (`DTQ`) | `0x100FAA14` | 2 | `0x101F5334`、`0x1055FE6E` | `snd_dtq` |
| DTQ (`DTQ`) | `0x100FD83C` | 2 | `0x101F52E4`、`0x1055FE5C` | `rcv_dtq` / `trcv_dtq` |
| MTX/MPF | `0x100F9840` | 2 | `0x101F4C3C`（10 处）、`0x101F4CC4` | `acre_mpf` / `acre_mtx` |
| MTX/MPF | `0x100FA1B8` | 1 | `0x101F4CEA` | `del_mpf` / `del_mtx` |
| MTX/MPF | `0x100FBF54` | 2 | `0x101F4D5C`（19 处）、`0x101F4CC4` | `get_mpf` / `loc_mtx` |
| MTX/MPF | `0x100FB1D4` | 2 | `0x101F4CD0`、`0x101F4CE4` | `rel_mpf` / `unl_mtx` |
| CYC/ALM | `0x100F9B88` | 1 | `0x101F56AC` | `acre_cyc` / `acre_alm` |
| CYC/ALM | `0x100FA124` | 1 | `0x101F56C4` | `del_cyc` / `del_alm` |
| CYC/ALM | `0x100FA868` | 1 | `0x101F5682` | `sta_cyc` / `sta_alm` |
| CYC/ALM | `0x100FAECC` | 1 | `0x101F568A` | `stp_cyc` / `stp_alm` |
| CYC/ALM | `0x100FC40C` | 2 | `0x101F5678`（54 处） | `cre_cyc` / `ref_cyc` 封装 |
| CYC/ALM | `0x100F9C28` | 1 | `0x101F594E` | `acre_cyc`（含 `0x5AA55AA5` 保护） |
| CYC/ALM | `0x100F924E` | 1 | `0x101F5968` | `cre_cyc`（指定 ID） |
| CYC/ALM | `0x100FA8D4` | 1 | `0x101F58FE` | `sta_cyc`（全局定时器） |
| System / Init | `0x100FDA88` | 1 | `0x101F58B0` | `ref_cfg` / 内核配置查询 |
| System / Init | `0x100FD6C8` | 2 | `0x100F32DE`、`0x10483264` | 内核对象池初始化 |
| System / Misc | `0x100F9356` | 3 | `0x101F5944`、`0x100F96A2`、`0x10481D52` | `ext_tsk` / `ret_int` / 处理器退出 |
| System / Misc | `0x100F93B6` | 1 | `0x101F5846` | `def_inh` / IRQ 控制 |
| System / Misc | `0x100FAC94` | 1 | `0x10514DC8` | 辅助内核调用 |
| System / Misc | `0x100FAEA4` | 1 | `0x104A8966` | `get_tim` / `set_tim` |
| System / Misc | `0x100FDD0C` | 1 | `0x106CB238` | `tcb`/`mpf` 调试或栈查询 |

## 4. 动态任务创建点（`acre_tsk` @ `0x101F4B20`，共 28 处）

`0x101F4B20`（与 `0x101F4B78` `sta_tsk` 配对）的全部 28 处调用点：
`0x102AEBA6`、`0x10348198`、`0x1042022C`、`0x104B0030`、`0x104B7A28`、`0x104BDD1E`、`0x104BEFB4`、`0x104BF68E`、`0x104C23B8`、`0x104C8E00`、`0x104CC868`、`0x104D4910`、`0x104D7D2C`、`0x104D8412`、`0x105203E4`、`0x105292EE`、`0x10532136`、`0x1054399E`、`0x10597FFC`、`0x105B07CE`、`0x105D1834`、`0x1060914C`、`0x1060BF8A`、`0x1060D130`（工厂菜单）、`0x10658C58`、`0x1065C686`、`0x1067D24A`、`0x106A2C30`。
