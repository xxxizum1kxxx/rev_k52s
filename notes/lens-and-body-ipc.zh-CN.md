[English](lens-and-body-ipc.md) | 简体中文

# 机身控制 CPU 分发表、K 卡口镜头协议与 `KB541ADJ.CSV` 格式

> 数据来源：对 `fw/fwdc218b_dec.bin` 与 `fw/bodycpu_fr.bin` 的静态分析（反汇编、`K5BodyCpuHarness --disasm` 校验指针表与格式字符串提取）。本文未在实机上验证。

## 1. 重要勘误：`0x000EC658` 与真实机身 CPU 分发表

通过 `K5BodyCpuHarness --disasm` 反汇编 `0x0008FC1E..0x0008FE02` 证实：机身 CPU 的 `0x000EC658`（60 项）**并非** IPC 命令分发表，而是对 3×3 邻域 `uint16_t` 单元求均值（`>> 3`）并与中心单元比较的空间滤波 / 测光 / AF 阵列例程。

重新扫描全 ROM 函数序言指针表，定位出 `fw/bodycpu_fr.bin` 内**真实**的分发表：

| 表地址 | 项数 | 唯一项 | 序言命中 | 代表目标 |
| --- | --- | --- | --- | --- |
| `0x000EF0B0` | 40 | 26 | 15/16 | `0x0009A4F8..` |
| `0x000F0B0C` | 22 | 22 | **16/16** | `0x000BB71E`、`0x000BB742`、`0x000BB766`、`0x000BB7FC`.. |
| `0x000F5FA4` | **342** | 258 | **16/16** | `0x000D6EEC..`（主状态 / 命令 / 事件分发表） |
| `0x000EE620` | 23 | 14 | 7/16 | `0x00093BCA..` |
| `0x000EEC78` | 24 | 14 | 7/16 | `0x00097644..` |

FR80 侧 `body_ipc_send`（`0x1049D3EA`）及其 61 个包装函数（`0x1049C11A..0x1049CBAE`，组头表 `0x1077F418`：`0x80..0x88, 0x90..0x95, 0x99`，子命令/长度表 `0x1077F43A`：`0x00..0x3B`）保持不变。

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
