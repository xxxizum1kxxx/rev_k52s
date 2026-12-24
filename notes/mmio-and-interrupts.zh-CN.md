[English](mmio-and-interrupts.md) | 简体中文

# FR80 中断向量（`TBR`）、μITRON 对象池与 MMIO 映射

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态分析与 FrEmulator 复位动态执行（`tools/fremu/K5BootProbeHarness.java`）。本文未在实机上验证。

## 1. 硬件复位链与 `K5BootProbeHarness`（`--boot-probe`）

复位入口 **`0x100F04AE`**：
1. 初始化早期 SRAM 栈 `R15 = 0x6A017000`、`ILM = 0x10`。
2. 设置 `TBR = 0x10001C00`。
3. 调用 `0x100F0000`（经 `0xFFFFFE00..0xFFFFFE88 + 0x800` 回绕写入 `IO_LO` `0x00000600..0x00000688` 配置片选与总线；写入 `CS0 = 0x10000165`、`CS1 = 0x10800145`）。
4. 调用 `0x100F00C4`（初始化 `0x50000000` 外部 SDRAM/总线控制器）。
5. 调用 `0x100F0CA4`（恢复升级器标记校验）并跳至 `0x100F242A`（调用 `0x10481DBE..0x1048214C`，清零 BSS `0xC00094E8` 共 `0x6E3E8` 字节，自 `0x1000AC08` 拷贝 `0x4F58` 字节 `.data` 到 `0xC0004590`）。

FrEmulator 验证（`tools/fremu/build.sh --boot-probe`）：
```text
Boot probe steps=173 stopPc=0x100F04D4 sp=0x6A017000 tbr=0x10001C00
  CS0@0x00000600=0x10000165  CS1@0x00000604=0x10800145  SDRAM@0x50000000=0x00000000
PASS: FR80 reset 0x100F04AE executed with minimal IO stubs.
```

## 2. `TBR @ 0x10001C00`（256 项向量，51 个唯一 ISR）

向量槽位 `vec = 0xFF - int_num`：

| `INT #` | 处理入口 | 作用 |
| --- | --- | --- |
| `0x00` | `0x100F04AE` | 硬件复位 |
| `0x0E` | `0x100F9704` | 异常 / NMI |
| `0x10..0x17`、`0x19..0x3D` | `0x1069FEC0..0x106A05C8`（步长 `0x28`，45 个桩） | 外部/外设 IRQ 跳板，调用 `irq_enter`（`0x101F4698`）+ `irq_dispatch(irq)`（`0x101F46CA`）+ `RETI` |
| `0x18` | `0x100F251A` | 专用中断处理 |
| `0x3F` | `0x100F8EE4` | 专用系统陷阱/处理 |
| `0x40` | `0x100F9442` | μITRON 系统调用分发器（保存 `R0..R14`/`RP`/`MDL`/`MDH`，转调 `@R12`） |
| 其余 206 项 | `0x100FA348` | 默认未处理向量桩 |

IRQ 监听对象表：**`irq_register(this, irq_num, obj)`**（`0x101F46F6`）将 C++ 监听器对象指针写入 **`0xC000A0EC[irq_num * 4]`**，`irq_dispatch` 调用虚表 `+0x10`。已确认注册点：
- `0x1051E13C..0x1051E19E`：IRQ `0x16, 0x14, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D`
- `0x1061CABE`：IRQ `0x17`
- `0x101F3DF6`、`0x101F3EF6`：早期驱动 IRQ 注册

## 3. μITRON 4.0 内核对象池（`0x100FDFF0–0x100FE050`）

全部 50 个真实 `INT #0x40` 内核入口（`0x100F924E..0x100FDD0C`）均引用 `0x6A010838..0x6A017000` 内部 SRAM 对象池（早期扫描误报的 2 处“带外目标”`0x101F756E` 与 `0x10480A6C` 已证实分别是普通 C++ 函数 `ui_set_text` 与析构包装函数）：

| 配置地址 | 对象池 SRAM 基址 | 数量/上限（`0x100FE038..4C`） | 对象类别（由已确认 syscall 佐证） |
| --- | --- | --- | --- |
| `0x100FDFF0` | `0x6A010838` | `40` / `20` | 任务控制块 TCB（`0x100F97C8`、`0x100FB120/38`、`0x100FBEE0`） |
| `0x100FDFF4` | `0x6A010BF8` | — | 互斥锁 / 内存池（`0x100F9840`、`0x100FA1B8`、`0x100FB1D4`、`0x100FBF54`） |
| `0x100FDFF8` | `0x6A010E28` | `10` / `10` | 数据队列 / 邮箱（`0x100F9A10`、`0x100FA22C`、`0x100FA7B4`、`0x100FAA14`、`0x100FD83C`） |
| `0x100FE004` | `0x6A011080` | `100` | **信号量 / 互斥锁**（`mutex_lock` `0x100FBFE4`、`mutex_unlock` `0x100FC500`、`0x100FC4F0`、`0x100FCBA8` ×26、`0x100FD6C8`） |
| `0x100FE008` | `0x6A0115F8` | `60` | 邮箱 / 消息缓冲（`0x100F9968`、`0x100FA000`、`0x100FA740`、`0x100FAFAC`、`0x100FC1C0`、`0x100FD97C`） |
| `0x100FE010` | `0x6A0119B8` | `140` / `100` | **事件标志**（`clr_flg` `0x100F9F20`、`set_flg` `0x100FAD28`、`wai_flg` `0x100FC2C4`、`0x100F98E8`、`0x100F9F8C`、`0x100FA6D4`） |
| `0x100FE014` | `0x6A012048` | `100` / `31` | 周期/闹钟处理器（`0x100F9B88`、`0x100FA124`、`0x100FA868`、`0x100FAECC`、`0x100FC40C`） |

## 4. `IO_HI`（`0xFFF00000–0xFFFFFFFF`）高频外设块统计

对 `fw/fwdc218b_dec.bin` 的 `LDI:32` 扫描共命中 **35,562** 次引用、**928** 个唯一寄存器地址：

| 256 B 区间 | 引用数 | 最高频寄存器 |
| --- | --- | --- |
| `0xFFFFFD00` | 8,482 | `0xFFFFFDFC`（376）、`0xFFFFFD50`（280）、`0xFFFFFD34`（235）、`0xFFFFFD00`（154） |
| `0xFFFFFC00` | 7,943 | `0xFFFFFC3C`（409）、`0xFFFFFCE4`（367）、`0xFFFFFCE8`（328）、`0xFFFFFCEC`（292） |
| `0xFFFFFB00` | 4,808 | `0xFFFFFBA8`（192）、`0xFFFFFB00`（152）、`0xFFFFFB04`（126）、`0xFFFFFB7C`（108） |
| `0xFFFFFA00` | 3,345 | `0xFFFFFA74`（94）、`0xFFFFFAD0`（89）、`0xFFFFFAF8`（87）、`0xFFFFFACC`（83） |
| `0xFFFFF900` | 2,322 | `0xFFFFF9FC`（59）、`0xFFFFF984`（51）、`0xFFFFF9BC`（49）、`0xFFFFF998`（46） |
| `0xFFFFF700` | 2,065 | `0xFFFFF7C8`（66）、`0xFFFFF7E0`（65）、`0xFFFFF7D8`（53）、`0xFFFFF7E8`（52） |
| `0xFFFFFE00` | 2,015 | `0xFFFFFE00`（797）、`0xFFFFFE08`（67）、`0xFFFFFE04`（61）、`0xFFFFFE10`（55） |
| `0xFFFFF800` | 1,958 | `0xFFFFF814`（67）、`0xFFFFF810`（67）、`0xFFFFF888`（49）、`0xFFFFF818`（44） |
| `0xFFFFFF00` | 1,043 | `0xFFFFFF60`（61）、`0xFFFFFF00`（58）、`0xFFFFFF70`（53）、`0xFFFFFF38`（47） |
| `0xFFFFF600` | 659 | `0xFFFFF6C0`（34）、`0xFFFFF6C4`（27）、`0xFFFFF6C8`（26）、`0xFFFFF6D8`（24） |
| `0xFFFFF500` | 329 | `0xFFFFF5C0`（37）、`0xFFFFF5C4`（31）、`0xFFFFF5C8`（30）、`0xFFFFF5D0`（25） |
| `0xFFFFF400` | 202 | `0xFFFFF4D8`（89，被 `SysParam_load` 调用！）、`0xFFFFF420`（8）、`0xFFFFF410`（8） |

`BOARD TEST`（10–38）硬件外设映射（RTC、SDRAM Ch0/Ch1、Flash、Audio IC、DPU、SRIC/FM3、AFE、O300/SDLED）与完整 50 项 μITRON 系统调用/封装表见 [board-test-and-mmio.zh-CN.md](board-test-and-mmio.zh-CN.md)。
