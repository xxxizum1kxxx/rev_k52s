[English](lens-and-body-ipc.md) | 简体中文

# 机身控制 CPU 分发表、K 卡口镜头协议与 `KB541ADJ.CSV` 格式

> 数据来源：对 `fw/fwdc218b_dec.bin` 与 `fw/bodycpu_fr.bin` 的静态分析（反汇编、`K5BodyCpuHarness --disasm` 校验指针表与格式字符串提取），第 5 节另有 FR 和 ARM 模拟器实验。本文未在实机上验证。

## 1. 重要勘误：`0x000EC658` 与真实机身 CPU 分发表

通过 `K5BodyCpuHarness --disasm` 反汇编 `0x0008FC1E..0x0008FE02` 证实：机身 CPU 的 `0x000EC658`（60 项）**并非** IPC 命令分发表，其处理函数（`0x0008FBE0..0x0008FFC4`）是对 3×3 邻域 `uint16_t` 单元求均值（`>> 3`）并与中心单元比较的空间滤波 / 测光 / AF 阵列例程。

重新扫描全 ROM 函数序言指针表，定位出 `fw/bodycpu_fr.bin` 内**真实**的分发表：

| 表地址 | 项数 | 唯一项 | 序言命中 | 代表目标 |
| --- | --- | --- | --- | --- |
| `0x000EF0B0` | 40 | 26 | 15/16 | `0x0009A4F8..` |
| `0x000F0B0C` | 22 | 22 | **16/16** | `0x000BB71E`、`0x000BB742`、`0x000BB766`、`0x000BB7FC`.. |
| `0x000F5FA4` | **342** | 258 | **16/16** | `0x000D6EEC..`（连续指针区，共 21 张表） |
| `0x000EE620` | 23 | 14 | 7/16 | `0x00093BCA..` |
| `0x000EEC78` | 24 | 14 | 7/16 | `0x00097644..` |

[机身 CPU 通信表](bodycpu-fr.zh-CN.md)覆盖 `body_ipc_send`（`0x1049D3EA`）的 101 个入口、100 个子命令（`R7=00..63`）和收发两套各 17 项的组头表。61 处绝对地址引用和 40 处相对调用都经 FrEmulator 执行。另有四个入口直接使用组头。

机身 CPU 侧 `0x000F5FA4`（调用点 `0x000D6AD0` / `0x000D6C96`）经 Wave 3 Track W3-D 细化：实为 **21 张连续的独立 ROM 跳转表**，K 卡口镜头串行分发仅占 `0x00..0x3F`（**Bug S4-B7** 影响更严重：索引 `0x40..0xFF` 会直接跳入无关状态机表）；`0x000EF804` 实为紧邻的两张 256 项组帧表：**`0x000EF804`**（TX 构造器）与 **`0x000EFC04`**（RX 应答处理）；开路总线 `0xFF` 超时与有效 `0x00` 应答碰撞（**Bug S4-B8**）。

## 2. 内置 `KB541ADJ.CSV` / `KB541TST.CSV` 文本格式

FR80 内置 CSV ↔ `0x4000` 字节 `KB541CPU.ADJ` 转换器（`0x1061708A`，调用点 `0x10610122` / `0x10610200` / `0x106102DE` / `0x106103BC`）：
- 文件名：`C:\KB%03dADJ.CSV`（`0x107A0338`）、`C:\KB%03dTST.CSV`（`0x107A0358`）。
- 表头（`0x107A11E8`、`0x107A1244`）：
  ```text
  ";        00   01   02   03   04 ...
  ";        ----------------------...
  ```
- 数据行（`0x107A12A0`、`0x107A12AC`、`0x107A12B4`）：
  ```text
  ":%04X", "%02X","%02X",...,"%02X"\r\n
  ```
  每行表示起始十六进制地址 `%04X` 处的 16 字节。`"**"`（`0x107A1338`）用作跳过/通配掩码。
- 错误提示（`0x107A149C..0x107A14DC`）：`Data Over...%d`、`Data Error...`、`Read Error...`、`Open Error...`、`File Not Found ...`。

## 3. K 卡口镜头 EEPROM、通信检查与固件升级协议

| 功能 / 文件 | FR80 地址 | 格式 / 说明 |
| --- | --- | --- |
| `LENS COM CHECK` | `0x10612072` | 菜单项，检测机身 CPU 与镜头触点总线通信（`0x107A0800..0x107A0850`） |
| `LENSEEP.LNS` / `BACKUP.LNS` | `0x10610DC2`、`0x10610E7C` → `0x10616406` / `0x106168C6` | `LENSROM_STORE` 导出 EEPROM；`LENSROM_LOAD` 先备份至 `C:\BACKUP.LNS`，再写入并校验 `Verify Address:%04X` / `Error  Address:%04X` / `R:%02X != W:%02X` |
| 镜头 EEPROM 十六进制格式 | `0x1061763A..0x10617716` | 表头 `ADDR : +0 +1 +2 +3 +4 +5 +6 +7 +8 +9 +A +B +C +D +E +F\r\n`，数据行 `%04X :` + ` %02X` |
| `LENSCPU.bin` 升级器 | `0x1060DAB4` / `0x1061975C` | `===LENS CPU F/W  UPDATE===`（`UPDATING`、`COMPLETE`、`VERIFY ERROR`、`POWER OFF`） |
| `VLENS CTRL` | `0x1060D5A6` | 虚拟镜头控制测试（`0x1079FAC0`） |
| 额外发现：GPS 升级器 | `0x1061999C` | `====  GPS F/W UPDATE  ====`（O-GPS1 外设固件升级路径） |
| 镜头遥测字段 | `0x104FD4B4..0x104FD5BC` | `(DebugMapper)` 输出 `[LENS KIND]`、`[LENS NO.]`、`[LC0]`、`[LC2]`、`[LC8]` |

## 4. Wave 3：双向 IPC、SAFOX X `COLOR CORT` 与包围曝光

- **FR80 RX 分发器（`0x1049513A`，`0x1077C5EA` → `0x1077EB74`）**：27 项越界保护表（`< 0x1B`），含 `0x56`（`'V'`，4 B → `SetICcdOffsetInformationData`）、`0x57`（`'W'`，5 B → `SetAfPintShiftInformationData`）、`0x58`（`'X'`，2 B → `SetPowerOnInformationData`）。`0x22/0x23/0x26`（`0x1049C72E/760/7F2`）三个包装函数均无静态调用者。
- **SAFOX X 运行时钨丝灯/荧光灯 AF 偏移（`COLOR CORT`）**：位于 **机身 CPU `0x000E5EE6..0x000E6124`**（非 FR80）——5 段连续分段线性曲线（峰值 `54 µm @ av=5`、`90 µm @ av=8`），经 `0x000E6444` 换算后实时从当前对焦点离焦量 `*(int16_t*)0x34F14`（`0x34F16[11]`）中扣除。
- **`TEST MODE` 标志位 ID 勘误（因 `0x1060FD58` `JMP:D` 延迟槽此前差 1）**：19 项表 `0x1077F6DC` 中 **`SR_BULB = 0x1C`**（`0x106111E4 → idx 0x0F`）、**`DIS_AF_F28 = 0x1D`**（`0x1061126A → idx 0x11`）、**`ONLY_AF_F28 = 0x1E`**（`0x106112EA → idx 0x12`）。
- **包围曝光（`0x1045B320`、`0x1039BAE0`）**：步长 `id=0x06/0x07`（`0..8 → 0.0..2.0 EV`）、张数 `id=0x4A`（`2, 3, 5`）、双张方向 `id=0x4B`（`+/-`）。

FR80 SAFOX X 对焦校准侧（Wave 2.5）：`0x10494C42`（`IccdPint4B`）与 `0x10494C9E`（`PintShift5B`）为正常的双缓冲加锁读取器（`R11` 在 `BEQ:D` 延迟槽内加载，无未初始化寄存器 Bug）。其写入器（`0x10495CE8`/`0x10495D42`/`0x10495D9C`）存在并发瑕疵：锁碰撞时调用 `assert(...)` 后仍直接跌落覆写竞争缓冲区。详见 [firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)（含 **W3D-B1..B6**）。

## 5. 镜头、构图与 AF 往返实验

[镜头校正与构图微调](lens-correction.zh-CN.md)追踪 `46` 完整与短报文、`5B` 状态、16 字节校正参数和 780 条网格命令。[机身 CPU 实验](bodycpu-fr.zh-CN.md)验证 AF 测试的 `85/13` 与 `85/14` 请求、`57` 回传及离焦量换算。[文件实验](still-raw-storage.zh-CN.md)核对 MakerNote 中保留的原始字节。
