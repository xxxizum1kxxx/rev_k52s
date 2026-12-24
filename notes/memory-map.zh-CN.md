[English](memory-map.md) | 简体中文

# 内存映射与基础 API

## 固件容器布局（`fw/fwdc218b.bin`，0xAC0000 字节）

| 文件范围 | IV 位置 | 内容 | 解密后 |
| --- | --- | --- | --- |
| `0x000000–0x0000FF` | - | 明文头：魔数 `HOKKTKIYHTNTMU`、0x10 处的机型码 541（`0x21D`）、0x14 处的脚本编号 77681（`0x12F71`）、0x18 处的版本 BCD `01 07 18 10`、版权和机型字符串、0xFC 处的 `69FDABE0` | - |
| `0x000100–0x9FFFFF` | 0x000000 | FR80 主固件（复位 `0x100F04AE`，`TBR` @ `0x10001C00`） | 映射到 `0x10000000` |
| `0xA00100–0xA7FFFF` | 0xA00000 | **机身控制 CPU**（C 段，512 KB，`KB541CPU.BIN`）：**富士通 FR 系列（`MB91Fxxx`，大端）**，魔数 `OIOSMUO`，`TBR` @ `0x000FFC00`（偏移 `0x7FC00`，66 项有效向量 / 14 个独立非默认 ISR），复位 `0x0008B55C`（`SP = 0x0003FFFC`）；`0x78000–0x7BFFF`（`0x000F8000–0x000FBFFF`）为 16 KB `KB541CPU.ADJ` | 映射到 `0x00080000` |
| `0xA80000–0xABFF7F` | 0xABFF80 | **SR / AH 副处理器固件**（S 段，256 KB）：富士通 FM3（`MB9BFxxx`），ARM Cortex-M3 小端 Thumb-2 | `fw/subcpu_arm.bin` |
| `0xABFF80–0xABFFFF` | - | 第三段的 IV | - |

解密和加密工具是 `tools/pentax_fw.py`（`decode` / `encode` / `selftest` / `extract-sub`）。
解密后再加密能逐字节还原原文件（selftest 结果 `roundtrip identical: True`）；前两段的结果与 pfwtool 完全一致。
完整解密映像 `fw/fwdc218b_full_dec.bin` 的 SHA-256 为 `a31b6c8e88fefc634280235a3540486475aa349927b93137f0cfdf287eb4f4d3`。

副处理器固件（`fw/subcpu_arm.bin`，富士通 FM3 Cortex-M3）开头是向量表：初始 SP 为 `0x200037B8`，复位向量为 `0x00000231`（Thumb）。
负责防抖（SR）、除尘（`DUST-0/1 end.`）、电子水平仪/加速度计与天体追踪（`AhService_*`）。完整外设映射、23 项 IPC 命令表、Flash 布局与 Unicorn 验证（`tools/emulate_subcpu.py`）见 [subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)。
`KB541CPU.BIN`（512 KB）对应 C 段机身控制 CPU，**不是** ARM 副处理器；其 `0x10000–0x6FFFF` 与 C 段逐字节一致。

升级加载函数（`fwup_load_image` @ `0x104B6A0E`）会校验文件大小：

| 文件 | 预期大小 |
| --- | --- |
| `FWDC218D.BIN` | 0xA00000 |
| `FWDC218C.BIN` | 0x80000 |
| `FWDC218B.BIN` | 0xA80000 或 0xAC0000 |

## 运行时地址空间（主 CPU，FR80）

| 地址 | Ghidra 内存块 | 说明 | 依据 |
| --- | --- | --- | --- |
| `0x00000000–0x00000FFF` | `IO_LO` | FR 内部 IO 寄存器，插件 pspec 已定义符号 | FR 架构惯例 |
| `0x10000000–0x10ABFFFF` | `ram`（映像） | 代码和只读数据；运行时直接读文件头（`DAT_10000010/14`）；`TBR` 向量表位于 `0x10001C00`（256 项、51 个唯一 ISR，`INT #0x40` 槽 `[0xBF] = 0x100F9442`），复位入口 `0x100F04AE` | 78% 的间接调用目标落在函数序言上 |
| `0x6A000000–0x6A017FFF` | （早期 SRAM） | 复位入口 `0x100F04AE` 初始化的早期启动栈（`LDI:32 #0x6A017000, R15`） | 复位向量反汇编 |
| `0xC0000000–0xC0FFFFFF` | `SDRAM_WORK` | 全局变量和单例，例如 `0xC006C090`（ScriptMode）、`0xC000468C`（0/1/2 模式值，选择 `DEBUG MODE`/`PC VENDOR` 标签文字，不是调试模式开关） | LDI:32 引用集中在 0xC000–0xC00F |
| `0xFFF00000–0xFFFFFFFF` | `IO_HI` | 外设寄存器，引用集中在 0xFFFFFxxx（6858 处） | LDI:32 引用分布 |

## RTOS 与基础库

- **勘误**：固件**确实**使用了 `INT #0x40`（富士通 μITRON 系统调用陷阱）。对 `fw/fwdc218b_dec.bin` 的静态扫描共发现 **112 处 `LDI:32 R12, target` + `INT #0x40` 调用点**（前向指令扫描，允许最多 3 个参数准备半字），其中核心内核入口共 **50** 个（`0x100F924E–0x100FDD0C`），由 `0x101F4B00–0x101F5A00` 封装函数簇调用（如 `mutex_lock` `0x101F5510` → `0x100FBFE4`、`mutex_unlock` `0x101F5524` → `0x100FC500`、`sleep_ms` `0x101F5780` → `0x100FA2B8`、`set_flg` `0x101F4E18` → `0x100FAD28`、`clr_flg` `0x101F4E30` → `0x100F9F20`）。完整表见 [rtos-and-boot.zh-CN.md](rtos-and-boot.zh-CN.md)。
- 代码是 C++ 风格：虚表格式为 `{int16 this_adj, int16 0, fnptr}`，单例通过 `*_instance()` 懒初始化。
- 已命名的函数（来源：`tools/names.tsv`，已写回 Ghidra 项目）：
  - 内存与字符串：`op_new`、`op_delete`、`sprintf`、`strcmp`
  - 文件系统：`fs_stat`、`FileSystem_instance`
  - 按键：`key_is_pressed` 和 `key_lookup`（按键码转成"字节下标 + 掩码"，表在 `0x1077C7B0`）
  - 固件头：`fwhdr_get_model_code`、`fwhdr_get_script_id`
  - 开机流程：`Boot_*`
  - 脚本模式：`ScriptMode_*`
  - 系统标志：`SysFlags_*` / `flags_*`

## 系统标志（持久化）

所有标志都位于同一个设置对象里，值为 `0x5AA5A55A` 表示开启，`0xFFFFFFFF` 表示关闭。修改后由 `SysFlags_commit` 写回存储。

| 偏移 | 标志 | 对应脚本命令 |
| --- | --- | --- |
| +0x04 | DEBUG_MODE | `[DEBUG_MODE EN/DIS]` |
| +0x08 | CFDOOR_OPEN | `[CFDOOR_OPEN EN/DIS]` |
| +0x0C | WRITE_CF_VNDR（推测） | `[WRITE_CF_VNDR EN/DIS]` |
| +0x10 | SCRIPT_EN_MODE | `[SCRIPT_EN_MODE EN/DIS]` |
| +0x18 | SW_DEBUG_MENU | `[SW_DEBUG_MENU EN/DIS]` |

## 辅助工具

| 工具 | 用途 |
| --- | --- |
| `tools/gh.py` | 调用 GhidraMCP HTTP 接口：反编译、交叉引用、字符串、反汇编清单（`lst` 需要 `GHIDRA_MCP_ALLOW_SCRIPTS=1`） |
| `tools/mkfunc.py` | 从任意地址往回找函数序言，并在 Ghidra 中建函数 |
| `tools/callers.py` | 搜索 32 位立即数和相对 CALL 形式的调用者，弥补 Ghidra 交叉引用缺失 |
