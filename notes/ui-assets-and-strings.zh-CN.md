[English](ui-assets-and-strings.md) | 简体中文

# UI 精灵管线（软件 Zero-RLE + PRIME II 硬件解码）与 903×21 字符串表

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态反汇编与 `.data` 初始化核验，并经 `tools/dump_ui_assets.py` 离线校验。本文未在实机上验证。

## 1. 两级 UI 精灵解压管线

从 `ui_sprite_get_desc`（`0x104054D2`）向下追踪后台工作线程，确认固件采用**软件 + 硬件 ASIC 两级解压架构**：

| 阶段 / 表 | 函数 / 外设 | 机制说明 |
| --- | --- | --- |
| Table 0 | 描述符 `0x10100008`（799 项，ID `0..798`），像素块 `0x10103E78` | 由 `.data`（`0x1000AC08`）初始化到 `0xC000465C` |
| Table 1 | 描述符 `0x10929DC8`（158 项，ID `1000..1157`），像素块 `0x1092AA38` | 由 `.data` 初始化到 `0xC0004660` |
| **Stage 1（软件）** | `0x10405382` | **Zero-RLE**：`0x00 <count>` 展开为 `<count>` 个零字节；其余非零字节原样拷贝，直至 `out_len == desc.data_size`。 |
| **Stage 2（硬件）** | `0x104053CC` → 工作线程 `0x104CD90E`（操作码 `4`）→ `0x104CDF1C` → `0x1052467A` → `0x1069537C..0x1069569A` | **PRIME II 硬件编解码 ASIC @ `0x40090000`**：复位位 `0x8000`（`0x40090000`）、模式位 `0x0C`（`0x08` = 解压，`0x40090002`）、16 字节对齐源/目的 DMA 地址（`0x40090010` / `0x40090014`，掩码 `0x3FFFFFF0`），等待中断事件 `0x20001`。 |

FR80 ROM 中**不存在**纯软件的 Stage-2 解码实现；Table 0 中 653/798 项、Table 1 中 138/157 项的 Stage-1 输出均以硬件编解码头 `0xDF 0xE0` 开头。

### Stage-1 全量校验汇总（`tools/dump_ui_assets.py sprites`）

| 表 | 描述符地址 | 数据块地址 | 总项数 | 非空 | `w*h == decoded` | Stage-1 精确匹配 | `0xDF E0` 头 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Table 0 | `0x10100008` | `0x10103E78` | 799 | 798 | 794 | **798 / 798** | 653 |
| Table 1 | `0x10929DC8` | `0x1092AA38` | 158 | 157 | **157 / 157** | **157 / 157** | 138 |

## 2. 多语言 UI 字符串表（`0x1001915C..0x1002B9A8`，903×21）

- 布局：**`903` 行 × `21` 语言列**的大端 `uint32_t` ROM 指针表（每行 `84` 字节）。
- 编码：
  - 单字节拉丁语列（`0` 英、`1` 法、`2` 德、`3` 西、`4` 葡、`5` 意、`6` 瑞、`7` 荷、`14` 丹、`15` 芬、`16` 波、`17` 捷、`18` 匈、`19` 土）按 `-9` 混淆，解码规则为 **`(byte + 9) & 0xFF`** 直至 `0x00`。
  - 列 `8`、`20` 使用自定义单字节编码；列 `9..13` 存放 16 位字形/CJK 编码。
- 代表验证条目（英文列 `0`）：第 `0` 行 `"Initial Setting"`、第 `1` 行 `"Exit"`、第 `896` 行（`0x1002B75C`）`"TEST MODE"`、第 `902` 行 `"+"`。

## 3. 工具用法

```bash
.venv/bin/python tools/dump_ui_assets.py strings fw/fwdc218b_dec.bin --lang 0 --limit 20
.venv/bin/python tools/dump_ui_assets.py strings fw/fwdc218b_dec.bin --lang 0 --search "TEST MODE"
.venv/bin/python tools/dump_ui_assets.py sprites fw/fwdc218b_dec.bin --table all
.venv/bin/python tools/dump_ui_assets.py sprites fw/fwdc218b_dec.bin --table 0 --ids 1,8,9 --dump-stage1 /tmp/s1
```
