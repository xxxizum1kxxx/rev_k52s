[English](rtos-and-boot.md) | 简体中文

# RTOS、系统调用与三 CPU 启动架构

> 数据来源：对 `fw/fwdc218b_dec.bin`、`fw/fwdc218b_full_dec.bin` 和 `fw/subcpu_arm.bin` 的静态分析（反汇编、字节扫描与 FrEmulator 验证）。本文所有新结论均未在实机上验证。

## 1. 三 CPU 启动概览

K-5 IIs 1.07 固件容器（`fwdc218b.bin`，`0xAC0000` 字节）封装了三个独立处理器：

| 段 | 容器偏移 | 目标处理器 | 基址 / 入口 | 职责 |
| --- | --- | --- | --- | --- |
| D | `0x000100–0x9FFFFF`（10 MB） | 富士通 FR80 / FR81 | `0x10000000` | 主 SoC（UI、文件系统、成像管线、USB、脚本/Autorun、命令代理） |
| C | `0xA00100–0xA7FFFF`（512 KB） | 富士通 FR 系列 `MB91Fxxx`（`OIOSMUO`，大端） | 基址 `0x00080000`，`TBR` `0x000FFC00`，复位 `0x0008B55C`（`SP = 0x0003FFFC`） | 电源、快门/光圈/反光板、机身 AF 指令与 IPC；`0x000F8000–0x000FBFFF`（`0x78000–0x7BFFF`）为 `KB541CPU.ADJ` |
| S | `0xA80000–0xABFF7F`（256 KB） | 富士通 FM3 `MB9BFxxx`（ARM Cortex-M3 LE Thumb-2） | SP `0x200037B8`，复位 `0x00000231` | 防抖（SR）、除尘、电子水平仪、天体追踪（[subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)） |

### 主 CPU（FR80）硬件复位与启动分发

硬件复位时，`TBR`（`0x10001C00`，由 `0x100F04B6` 与 `0x100F24D0` 引用）跳转至 **`0x100F04AE`**，依次初始化早期 SRAM 栈（`LDI:32 #0x6A017000, R15`）、装载 `TBR = 0x10001C00`（256 项全有效向量、51 个唯一 ISR），随后调用早期初始化例程 `0x100F0000` 与 `0x100F00C4`。

高层启动流程由 `Boot_run`（`0x105E5878`）→ `Boot_dispatch`（`0x105E5B58`）经 `Boot_classify`（`0x105E815A`）判断启动类型，依次路由：
- `Boot_is_normal_poweron`（`0x105E8C74`）
- `Boot_special_poweron`（`0x105E81D8`）
- `Boot_abnormal_poweron`（`0x105E82B2`）
- `Boot_try_script_mode`（`0x105E49FA`）→ `ScriptMode_check_enabled`（`0x1060C076`）
- `Boot_try_dev_menu_keys`（`0x105E4A1E`）→ `keys_dev_menu_combo`（`0x1060C09E`）
- `Boot_try_autorun`（`0x105E4A42`）→ `AutoTest_load_autorun`（`0x1060940E`）

### 单例初始化中枢（`0x104825D8`）

`0x104825D8..0x10482804` 的集中初始化函数依次获取 **21 个子系统单例**，并以 `R5=0` 调用各自虚表 `+0x68` / `+0x04` 处的初始化槽：

| 调用点 | 单例获取函数 | 说明 |
| --- | --- | --- |
| `0x104825DC` | `0x10596296` | 核心子系统 |
| `0x104825F8` | `0x1048A18C` | 设置 / 状态模块 |
| `0x10482612` | `0x1048F030` | 设置 / 状态模块 |
| `0x1048262C` | `0x104A8A1E` | 系统 / 配置模块 |
| `0x10482646` | `0x1049319E` | 设置 / 状态模块 |
| `0x10482660` | `0x1058EFB4` | **`FileSystem_instance`** |
| `0x1048267A` | `0x104921FA` | 设置 / 状态模块 |
| `0x10482694` | `0x104BB746` | 硬件 / 外设管理 |
| `0x104826AE` | `0x1055DD44` | 介质 / 拍摄管理 |
| `0x104826C8` | `0x1061B538` | UI / OSD 服务 |
| `0x104826E2` | `0x104B012A` | 外设 / 机身控制 |
| `0x104826FC` | `0x104B70BA` | 输入 / 按键管理 |
| `0x10482716` | `0x104B8812` | 输入 / 拨盘 / 开关管理 |
| `0x10482730` | `0x105CD10E` | **`InternalCmdBroker_instance`** |
| `0x1048274A` | `0x105CC2B4` | 命令 / 代理伴随组件 |
| `0x10482764` | `0x105D1BA8` | 命令 / 代理伴随组件 |
| `0x1048277E` | `0x10615B0C` | 服务 / 调试菜单伴随组件 |
| `0x10482798` | `0x105D44D6` | 命令处理管理 |
| `0x104827B2` | `0x1061CCDC` | UI / 调试服务 |
| `0x104827CC` | `0x1036C9E6` | 回放 / GUI 管理 |
| `0x104827E6` | `0x1063F9BE` | 后期子系统初始化 |

## 2. μITRON RTOS 系统调用（`INT #0x40`）

早期笔记误称固件未使用 `INT #0x40`。实际上 FR80 固件遵循标准**富士通 μITRON 陷阱约定**：

```text
LDI:32  #<kernel_entry>, R12    ; 9F 8C xx xx xx xx
INT     #0x40                   ; 1F 40  -> TBR[0xBF] (0x10001EFC) -> 0x100F9442
```

对 `fw/fwdc218b_dec.bin`（`0x10000000–0x109FFFFF`，前向 `LDI:32 R12, imm32` 指令扫描，允许 `1F 40` 前最多 3 个准备半字）结果：
- 共 **165** 处原始 `0x1F40` 半字（含少量非代码误命中），
- 共 **112** 处真实 `LDI:32 R12, 0x10xxxxxx` + `INT #0x40` 调用点，
- 指向 **50** 个核心内核入口（`0x100F924E..0x100FDD0C`，其中 49 个以 `ST RP, @-R15` 开头，`0x100FDA88` 以 `LDI:32` 开头）。全部 50 个已作为 `uitron_kern_*` 收录于 [k5iis_107_stubs.h](k5iis_107_stubs.h)。
- RTOS 封装函数簇集中在 `0x101F4B00–0x101F5A00`（紧邻 `0x10200000` 应用区下方）。

### 已确认的封装函数

| 封装地址 | 内核入口 | 已识别作用 | 依据 |
| --- | --- | --- | --- |
| `0x101F4E18` | `0x100FAD28` | `set_flg`（置位事件标志） | 系统调用模式与调用点 |
| `0x101F4E30` | `0x100F9F20` | `clr_flg`（清除事件标志） | 系统调用模式与调用点 |
| `0x101F4E50` | （进入 `wai_flg` 路径） | 等待事件标志辅助函数 | 反汇编检查 |
| `0x101F5510` | `0x100FBFE4` | `mutex_lock`（互斥锁加锁） | 全固件与 `0x101F5524` 成对出现 |
| `0x101F5524` | `0x100FC500` | `mutex_unlock`（互斥锁解锁） | 全固件与 `0x101F5510` 成对出现 |
| `0x101F5780` | `0x100FA2B8` | `sleep_ms`（类 `dly_tsk` 毫秒延时） | 单参数毫秒休眠 |

### 高频内联内核入口（`0x101F4B00–0x101F5A00` 之外）

| 内核入口 | 调用点数 | 代表调用点 |
| --- | --- | --- |
| `0x100FCBA8` | 26 | `0x101F587A`、`0x101F58A2`、`0x104C2588..0x104D8094`、`0x1052A5D8..0x1052F9F4`、`0x1062C740/7A`、`0x106BA8C8/A7E` |
| `0x100FCF08` | 12 | `0x103B0E6C/90`、`0x104A8992`、`0x104D28B6/E5C`、`0x1050F25A/82`、`0x1065B56C/906`、`0x106A6816/BE2`、`0x106B205C` |
| `0x100FA64C` | 11 | `0x104C2572..0x104D801E`、`0x1052A5C2..0x1052F928`、`0x1062C726`、`0x106BA8AC` |
| `0x100FC2C4` | 4 | `0x101F4E82/94`、`0x101F4ED8/EA` |
| `0x100F9356` | 3 | `0x100F96A8`、`0x101F5962`、`0x10481D58` |
| `0x100F9A10` | 3 | `0x101F53EE`、`0x101F5454`、`0x1055FDEA` |

说明：`0x100FA64C` 与 `0x100FCBA8` 在拍摄/SR 状态逻辑中多次成对出现（共 11 对），符合临界区加/解锁原语特征。完整 50 项 μITRON 4.0 内核入口分类（含 `acre_tsk` 28 个动态任务创建点与 `sem`/`flg`/`mbx`/`dtq`/`mpf`/`cyc` 全表）及 `BOARD TEST` 外设映射见 [board-test-and-mmio.zh-CN.md](board-test-and-mmio.zh-CN.md)。

## 3. 堆与基础运行库（`0x101F55xx`）

| 地址 | 符号 | 作用 |
| --- | --- | --- |
| `0x101F55AE` | `op_new` | C++ 标量 `operator new` |
| `0x101F55CE` | `op_delete` | C++ 标量 `operator delete` |
| `0x101F55F0` | `op_new_array` | C++ `operator new[]` |
| `0x101F5610` | `op_delete_array` | C++ `operator delete[]` |
| `0x106EEA1A` | `sprintf` | 格式化输出（已在 FrEmulator Hook PoC 中动态验证） |
| `0x106EED9E` | `strcmp` | 字符串比较 |

## 4. 诊断与日志字符串审计

`fw/fwdc218b_dec.bin` 中不存在明文 RTOS 恐慌/断言字符串（`KERNEL`、`uITRON`、`FATAL`、`ASSERT`、`PANIC`、`WATCHDOG`、`EXCEPTION`、`TASK` 命中数均为 **0**）。固件改用以下通道输出诊断：
- `TEST MODE` 界面（`0x1060Cxxx–0x10615xxx`）与 `CAMERA LOG DISP`（`0x10618A78`，[camera-logs-and-adj.zh-CN.md](camera-logs-and-adj.zh-CN.md)）
- `SYSPARAM.TXT` 运行时标志（[sysparam.zh-CN.md](sysparam.zh-CN.md)）
- `AUTORUN.541` 脚本（`0x1060925A–0x1060BC24`，[autorun.zh-CN.md](autorun.zh-CN.md)）
