[English](subcpu-arm.md) | 简体中文

# ARM Cortex-M3 副处理器（`fw/subcpu_arm.bin`，富士通 FM3）

[构图微调实验](lens-correction.zh-CN.md)使用同一批 18 对合成报文，分别在 FR 与 ARM 模拟器中核对命令 `05`、符号反转、限位及后续 `5B` 状态。

## 1. 三核架构修正

将 `fw/fwdc218b.bin` 的三个分段与实机只读备份逐段比对后，确认 K-5 IIs 实际采用**三处理器**架构：

| 分段 | 文件 / 备份 | 大小 | 架构 | 职责 |
| --- | --- | --- | --- | --- |
| D | `FWDC218D.BIN`（`0x000000–0x9FFFFF`，`KB541DSP.BIN`） | 10 MiB | 富士通 FR80/FR81（大端，基址 `0x10000000`） | 主 DSP / SoC：图像管线、GUI、SD、USB、LiveView、工厂脚本 |
| C | `FWDC218C.BIN`（`0xA00000–0xA7FFFF`，`KB541CPU.BIN`） | 512 KiB | 大端 MCU（`0x7FFFC` 复位向量 `0x0008B55C`，魔数 `OIOSMUO`） | **机身控制 CPU**（`CPU VER`）；`0x10000–0x6FFFF` 与 `KB541CPU.BIN` 100.00% 一致，`0x78000–0x7BFFF` 为 16 KiB `KB541CPU.ADJ` 校准区 |
| S | `FWDC218S.BIN`（`0xA80000–0xABFFFF`，`fw/subcpu_arm.bin`） | 256 KiB | **富士通 FM3（`MB9BFxxx`，ARM Cortex-M3 小端 Thumb-2，基址 `0x00000000`）** | **防抖 / 天体追踪 / 电子水平仪 / 除尘副处理器**（沿用 `KB536-CPU` 代码库） |

上表为完整文件范围，工具实际处理范围见[容器布局](memory-map.zh-CN.md)。

`KB541CPU.BIN` **并非** ARM 副处理器，而是 C 段机身控制 CPU。实机 `KB541CPU.BIN` 与官方 C 段镜像仅在 `0x00080–0x000FF`（128 字节）与 `0x78160–0x7A94B`（`KB541CPU.ADJ` 校准区）存在差异。

## 2. MCU 识别与内存映射

- **MCU 系列**：富士通 FM3（`MB9BFxxx`），ARM Cortex-M3 小端 Thumb-2。
- **依据**：
  - 时钟初始化（`0x00012D0C`）操作 `0x40010000`（`SCM_CTL`/`SCM_STR`），以 `0x1ACCE551` 解锁 `HW_WDT`（`0x40011C00`），以 `0x1ACCE554` 解锁 `CR_TRIM`（`0x4002E000`）。
  - 向量表（`0x00000000`，初始 SP `0x200037B8`，复位 `0x00000231`）与 FM3 完全吻合：
    - `IRQ4`（`0x0E882`）：`EXINT0_7`
    - `IRQ5`（`0x0E888`）：`EXINT8_15`
    - `IRQ6`（`0x0ED32`）：`DTIM / QPRC`
    - `IRQ7..22`（`0x1046C..0x1053E`，步长 `0x0E`）：`MFS0..MFS7` 收发中断
    - `IRQ25..27`（`0x0F3DC/0x0F48C/0x0F53C`，步长 `0xB0`）：`ADC0/1/2`
    - `IRQ31`（`0x11740`）：`BT0_7`（基本定时器）
  - 从 `0xAC8C` 连续反汇编，`0xACA8` 与 `0xAD74` 的 `4000F025`、`4000F020` 均为 Thumb-2 条件 `BIC` 指令，用于清除符号位。`0xAC64` 则是 `0xAAA2` 加载的单精度浮点常量。

| 外设 | 基址 | 观察到的用途 |
| --- | --- | --- |
| `CRG` | `0x40010000` | 主晶振、PLL、总线分频 |
| `HW_WDT` | `0x40011000` / `0x40011C00` | 硬件看门狗（魔数 `0x1ACCE551`） |
| `DTIM` | `0x40015000` | 双定时器 |
| `MFT0` | `0x40020000` | 多功能定时器（SR 电机 PWM） |
| `BT0–BT9` | `0x40025000` | 基本定时器（`BT0/BT3/BT8/BT9`，`BTSEL` `0x40025FFC`） |
| `ADC0` | `0x40027000` | 陀螺仪 / 霍尔 / 热敏电阻 ADC |
| `CR_TRIM` | `0x4002E000` | CR 振荡器校准（魔数 `0x1ACCE554`） |
| `EXTI` / `INTREQ` | `0x40030000` / `0x40031000` | 外部中断与握手 |
| `GPIO` | `0x40033000` | `PDIR4` `0x40033310`（T100 版本）、MSHS 引脚（`0x40033314` b2/b6、`0x40033401` b7） |
| `MFS4` | `0x40038400` | 主副核串口/CSIO 通信（`TDR/RDR` `0x40038408`、`SSR.RDRF` `0x40038405` b2） |

### Flash 布局（`fw/subcpu_arm.bin`，256 KiB）

| 范围 | 内容 |
| --- | --- |
| `0x00000–0x15AB3` | 向量表、代码、只读数据、内嵌 `__func__` 名称表（`0x14C94–0x159CD`） |
| `0x15AB4–0x15AE3` | 三条运行时 RAM 初始化记录 |
| `0x15AE4–0x1614F` | 压缩的 RAM 初始数据区，含末尾对齐 |
| `0x16150–0x2FFFF` | 全 `0xFF` 擦除填充 |
| `0x30000–0x3050B` | **固件升级 / 自编程桩代码**（1,292 字节；使用 `MFS4` 位带地址 `0x427080A4`/`0x427080A8` 及 RAM 缓冲 `0x1FFFD300`） |
| `0x3050C–0x3FF7F` | 全 `0xFF` 擦除填充 |
| `0x3FF80–0x3FF8F` | 容器尾部标识及填充 |
| `0x3FF90–0x3FFFF` | 版权尾标（`PENTAX K-5 II s`） |

SRAM 跨越 Cortex-M3 `0x20000000` 边界（10 个标定块的起始地址为 `0x1FFFD170–0x1FFFD2F4`；初始 SP 为 `0x200037B8`）。

## 3. 启动流程与子系统

向量 `0x231` 指向 `0x230` 的 Thumb 代码。`0x12D0C` 初始化时钟后，`0x12C → 0x134` 使用 `0x15AB4` 的三条记录，把 4,484 字节解压到 `0x1FFFC000`，复制 1,292 字节到 `0x20003800`，并将 `[0x1FFFD184,0x200037B8)` 的 26,164 字节清零。[复位测试](../tests/test_emulate_subcpu.py)在 `0x210` 停下核对两个不同预填值的执行结果。[三核联调](composition-link.zh-CN.md)继续执行到主循环、定时器中断和三轴回读。

- **启动（`0x00013118`，`main`）**：初始化 GPIO/串口/ADC，打印 `KB536-CPU. FW-Ver %02d.%02d.%02d.%02d`（版本函数 `0x12BDC..0x12BE8` 返回 `01, 07, 18, 10`，与主固件头 BCD `01 07 18 10` 完全一致），打印 `SystemClock %dMHz.`，检查定时器与 `T100 ver`（`0x0000E820` 读取 `(PDIR4 & 0x3C) >> 2`），执行 `FirstDspCommunication`（`0x00001000`），初始化防抖（`Flash_Data_Copy` `0x00008076`，10 个校准块经由 `0x000086BC`）与水平仪/天体追踪（`AhService_Initialize` `0x0000D7B6`），随后进入基于 MSHS 轮询的主循环。
- **防抖（SR）**：PID 闭环（`ee_pid_k`、`ee_pid_ti`、`ee_pid_td`）、陀螺/霍尔零点（`ee_gyro0`、`ee_hall0`）、PWM 限幅（`ee_is_pwmmax`）、`SR Centering ON/OFF` 及工厂测试（`SrService_SrTestProcess`）。
- **除尘（DR）**：输出 `DUST-0 end.` / `DUST-1 end.` 调试信息。
- **电子水平仪与天体追踪（`AhService_*`）**：I2C 加速度计（`Acc init OK.(DeviceID %2X)`）、GPS 追踪（`GPS DATA FULL.`、`%02X:Calc Astor trace data.`）及单精度轨迹计算（入口 `0xAA0C`）。
- **在线升级（`UserFirmUpEntry`，`0x0000164C`）**：由 IPC 命令 `0x7F` 触发，等待 MSHS、读取 16 字节包头后跳转至 RAM 升级桩（`0x20003C10`）。

## 4. 机身 FR 与 FM3 的 IPC 协议（`0x00001000`、`0x000009E2`）

- **传输层**：经 `MFS4`（`0x40038408`）发送/接收固定 16 字节 CSIO/SPI 帧，由 `MSHS` 握手 GPIO（`0x40033314` b2/b6、`0x40033401` b7）同步。`FUN_000009E2` 先发送 16 字节，拉高握手（`0x0E82E(1)`），再接收 16 字节应答。
- **命令分发表（`0x00014BD4`，23 项，步长 8，`-1` 结尾）**：

| 命令字 | 处理函数 | 说明 |
| --- | --- | --- |
| `0x01`–`0x04` | `0x010A0`–`0x01318` | 基础 SR / 状态交互 |
| `0x05` | `0x0DE7C` | `AhService`（水平仪 / 加速度计 / 天体追踪） |
| `0x06` | `0x018AC` | 控制命令 |
| `0x10`, `0x1F` | `0x0132E`, `0x0197E` | 模式 / 经 `0x94A8` 接收 11 组标定数据 |
| `0x4E` | `0x00CA0` | `ReplyCpuInfo` |
| `0x59` | `0x00EEC` | `CameraBasicInfo`（通过 `0x00D48` 构造 `0x59` 开头的 16B 状态帧） |
| `0x5B` | `0x00FBE` | 状态 / 遥测 |
| `0x60`, `0x61`, `0x73`, `0x7D` | `0x01362`–`0x0191C` | SR / 系统控制 |
| `0x7F` | `0x0164C` | `UserFirmUpEntry`（进入 RAM Flash 升级流程） |
| `0x80`, `0x87` | `0x0182C`, `0x01976` | 工厂 / 调试控制 |
| `0x94` | `0x0197A` | `CMD:94h` SR 测试 |
| `0x95`, `0x9A` | `0x093D8`, `0x09A58` | SR 调整（`SR-ADJUST 0–9`） |
| `0x99` | `0x0A1EE` | 内存读写（`MEM C to D` / `MEM D to C`） |
| `0x9C` | `0x09CA4` | `CMD:9Ch(Write)` SR 参数写入 |

## 5. 验证

通过 Ghidra 12.2（`ARM:LE:32:Cortex`，`subcpu_arm.bin`）静态反编译与 Unicorn（`UC_ARCH_ARM | UC_MODE_THUMB`）动态模拟验证：

```bash
.venv/bin/python tools/emulate_subcpu.py
.venv/bin/pytest tests/test_emulate_subcpu.py tests/test_composition_link.py -v
```

模拟验证结果（无实机）：
- `probe_version()` → `(0x01, 0x07, 0x18, 0x10)`（与主固件头 BCD 一致）
- `probe_calib_blocks()` → 10 个有效 SRAM 指针（`0x1FFFD170–0x1FFFD2F4`），越界索引 10 返回 0
- `probe_t100_hw_ver()` → 与 `(PDIR4 & 0x3C) >> 2` 一致
- `probe_mfs4_txrx()` → 16 字节收发序列完全一致
- `probe_astro_constants()` → **X = `0.932 µm/LSB`（`5.129 LSB/px`，Q8 = `1313`）**、**Y = `0.921 µm/LSB`（`5.190 LSB/px`，Q8 = `1329`）**，AstroTracer `0x0AC64` 使用**太阳日 `2π/86400`**（系统性 **`−0.2731%` 欠追踪**）。

## 6. 像素位移（RRS）可行性与已证实 FM3 Bug（Track S4）

- **4 帧像素位移超分（RRS）**：物理可行（`~0.19 px/LSB` 精度），可通过 `cmd=0x61`（`MEM D to C`）向 `0x1FFFCFF0`/`F4`/`D070` 写入静态 Q8 目标值 `1313`/`1329`。
- **天文微抖动**：经 `cmd=0x05` 可直接实现 ±24 步（约 13 px/步）。
- **AstroTracer 300 s 上限与 Bug**：上限位于 FM3（`0x0AC3E`/`0x03ED2`/`0x04026`）。Unicorn 实跑 `0x0AA0C` 与 `0x03EAC`/`0x03F0C` 进一步证实 `table[0] == (0, 0, 0)`（对应 `t = 0.0 s`），而原厂回放读取 `table[sec - 1]`，导致每次追星曝光**前 `2.000 s`（`0..1999 ms`）传感器完全静止不动**，且全程滞后 `1~2 s` 并以 `1 Hz` 阶梯跳变（**S4-B4**）。全部 5 项追星/GPS Bug（**S4-B1..B5**）已在 [`mods/bugfix`](../docs/mods/bugfix.zh-CN.md) 模块中默认修复（含 `0x016200` 毫秒级 Q8 线性插值器）并通过 `.venv/bin/python tools/emulate_subcpu.py --verify-astro-patched` 动态验证；详见 [firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)。

符号表：[subcpu-names.tsv](subcpu-names.tsv)。
