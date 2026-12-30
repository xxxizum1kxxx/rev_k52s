[English](rtos-and-boot.md) | 简体中文

# RTOS、系统调用与三 CPU 启动架构

> 数据来源：对 `fw/fwdc218b_dec.bin`、`fw/fwdc218b_full_dec.bin` 和 `fw/subcpu_arm.bin` 的静态分析（反汇编、字节扫描与 FrEmulator 验证）。本文所有新结论均未在实机上验证。

## 1. 三 CPU 启动概览

K-5 IIs 1.07 固件容器（`fwdc218b.bin`，`0xAC0000` 字节）封装了三个独立处理器：

| 段 | 容器偏移 | 目标处理器 | 基址 / 入口 | 职责 |
| --- | --- | --- | --- | --- |
| D | `0x000000–0x9FFFFF`（10 MiB） | 富士通 FR80 / FR81 | `0x10000000` | 主 SoC（UI、文件系统、成像管线、USB、脚本/Autorun、命令代理） |
| C | `0xA00000–0xA7FFFF`（512 KiB） | 富士通 FR 系列 `MB91Fxxx`（`OIOSMUO`，大端） | 基址 `0x00080000`，`TBR` `0x000FFC00`，复位 `0x0008B55C`（`SP = 0x0003FFFC`） | 电源、快门/光圈/反光板、机身 AF 指令与 IPC；`0x000F8000–0x000FBFFF`（`0x78000–0x7BFFF`）为 `KB541CPU.ADJ` |
| S | `0xA80000–0xABFFFF`（256 KiB） | 富士通 FM3 `MB9BFxxx`（ARM Cortex-M3 LE Thumb-2） | SP `0x200037B8`，复位 `0x00000231` | 防抖（SR）、除尘、电子水平仪、天体追踪（[subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)） |

表中列出三个镜像的完整范围，包含头部或尾部。工具处理的区段从 D 和 C 的 `+0x100` 开始，S 区段在 `0xABFF7F` 结束。机身复位中复制到 RAM 的三个区段见[机身启动](bodycpu-fr.zh-CN.md)。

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

## 2. 任务调度与系统调用

`tools/fremu/build.sh --boot-probe` 从复位进入内核，跑到 60 个工作任务都执行过一次的 SD 复位轮询点。详见[调度与镜头作业实验](rtos-scheduling.zh-CN.md)和[内核对象、入口与调用点](board-test-and-mmio.zh-CN.md)。

向量槽 `0x10001EFC` 指向分发器 `0x100F9442`。调用方将服务地址放在 R12，执行 `INT #0x40`。分发器保存现场，在 `0x100F94A8` 经 R12 调用服务。`0x100F94FC` 的 `RETI` 返回后，若地址 `0x44` 的请求置位，向量 `0x3F` 可切换任务。时钟向量 `0x18` 通过 `0x106CB238` 调用 `0x100FDD0C`，实验也验证了高低两个 32 位字的进位。

`fw/fwdc218b_dec.bin` 中 `1F 40` 出现 360 次，其中半字对齐的有 168 次。匹配 `LDI:32 #entry,R12` 并核实中间指令后，得到 110 处调用，对应 50 个入口。102 处直接相邻，7 处中间有 `EXTSH R4`，1 处有 `A2B8 8B84`。旧扫描将 `0x1025C336` 和 `0x1045E8B2` 误计为调用。两处均为 `LDI:20 #0x1F40,R6` 的后半字，之前装入 R12 的目标已由 `CALL:D` 消费。

## 3. 堆与基础运行库（`0x101F55xx`）

`op_new` 和 `op_new_array` 都向 `0x101F52B4` 传入管理器、字节数和下标 4（内存池 ID 5）。释放操作调用 `0x101F52FC`，按地址查找所属池。`0x101F53B0` 从 `0x106F1D90` 复制 8 组 16 字节的描述符，每组依次为属性、大小、起始地址和分配粒度。原厂第 8 池覆盖 `[0x6A017000, 0x6A030000)`。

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
