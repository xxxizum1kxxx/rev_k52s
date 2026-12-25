[English](bodycpu-fr.md) | 简体中文

# 机身控制 CPU（`KB541CPU.BIN`，富士通 FR `MB91Fxxx`）

> 数据来源：静态反汇编 / Ghidra 分析（`ghidra/K5IIs_BodyCPU.gpr`、`fw/bodycpu_fr.bin`、`fw/fwdc218b_dec.bin`）与 FrEmulator 动态验证（`tools/fremu/K5BodyCpuHarness.java`）。本文未在实机上验证。

## 1. 映像布局与 Ghidra 统计

可使用 `python3 tools/pentax_fw.py extract-body fw/fwdc218b.bin fw/bodycpu_fr.bin` 直接提取：
- 大小：`0x80000`（512 KiB），SHA-256：`35c19573aa98750a09976c774ac7077254d4037b2f94a17254fc8d9d1293d843`。
- 头部（`0x0000–0x007F`）：魔数 `OIOSMUO`、版权串、机型名 `PENTAX K-5II s`、`0x60` 机型码 `541`（`0x021D`）、`0x64` 脚本编号 `77681`（`0x12F71`）、`0x70` 标记 `0x021D021D A55A5AA5`。
- 线性映射：**`0x00080000–0x000FFFFF`**（大端富士通 FR `MB91Fxxx`）。
- 实机校准区：`0x78000–0x7BFFF`（`0x000F8000–0x000FBFFF`，16 KiB **`KB541CPU.ADJ`**，头 `[0x00000006, 0x002F0000]`）。升级回读校验 `FUN_104B5022` 跳过字索引 `0x1E000..0x1EFFF` 即为保护该区不被覆盖。
- Ghidra 12.2（`fr81:BE:16:default`、`fcc911`、2,524 种子）：**`3,190` 个函数**、**`179,193` 条指令**、仅 **`1` 处错误书签**。
- 高频内部 IO 寄存器：`0xFFFFFF3E`（59）、`0xFFFFFF7F`（52）、`0xFFFFFF66`（23）、`0xFFFFFF0F`（19）、`0xFFFFFF4E`（19）、`0xFFFFFF64`（12）、`0xFFFFFE52`（11）、`0xFFFFFE88`（11）、`0xFFFFF942`（9）。

## 2. 中断向量表（`TBR @ 0x000FFC00`）与复位执行

硬件默认 `TBR`（`0x000FFC00`，文件偏移 `0x7FC00`）包含 66 项有效 ROM 向量，其中 **14 个独立非默认 ISR**（默认桩 `0x000C7DE8`）：

| 向量 / INT | 处理入口 | 向量 / INT | 处理入口 |
| --- | --- | --- | --- |
| `0x00`（复位） | `0x0008B55C` | `0x29` | `0x000C7CF0` |
| `0x11` | `0x000C7BC0` | `0x2D` | `0x000C7B7A` |
| `0x12` | `0x000C7C2A` | `0x33` | `0x000C7AA2` |
| `0x13` | `0x000C7C92` | `0x35` | `0x000C7AC6` |
| `0x14` | `0x000C7D6C` | `0x36` | `0x000C7AF4` |
| `0x26` | `0x000C7B26` | `0x38` | `0x000C7B22` |
| `0x39` | `0x000C7B24` | `0x3A` | `0x000C7A44` |

### FrEmulator 动态验证（`tools/fremu/build.sh --body-cpu`）

`K5BodyCpuHarness.java` 将 `fw/bodycpu_fr.bin` 装入 `0x00080000`，映射可执行内部 RAM `0x00030000–0x00047FFF`，预置 BSS 哨兵（`0x0003FFBC = 0xDEADBEEF`），从复位向量 `0x0008B55C` 直接执行：
```text
Body-CPU magic="OIOSMUO" model="PENTAX K-5II s" code=541 (0x21D) scriptId=77681
TBR=0x000FFC00 reset=0x0008B55C uniqueNonDefaultISRs=14
ADJ@0x000F8000 hdr=[0x00000006, 0x002F0000]
Reset slice steps=40827 stopPc=0x0003E30A sp=0x0003FFE4 bss_word=0x00000000
PASS: Body-CPU FR image verified and reset slice executed in FrEmulator.
```
复位代码依次设置 `SP = 0x0003FFFC`、清零 BSS（`0xDEADBEEF → 0x00000000`）、自 `0x000FCA54` 拷贝初始化数据，随后跳入驻留 RAM 的引导桩 `0x0003E30A`（`RP = 0x000C68CA`）。

## 3. FR80 ↔ 机身控制 CPU IPC 协议（62 个包装函数，`cmd 0x00–0x3C`）

主核 `body_ipc_send`（`0x1049D3EA`）通过两张步长 2 字节的表构造报文：
- **组头表（`0x1077F418`，16 项，按 `R6` 索引）**：`[0]=0x80`、`[1]=0x81`、`[2]=0x82`、`[3]=0x83`、`[4]=0x84`、`[5]=0x85`、`[6]=0x86`、`[7]=0x87`、`[8]=0x88`、`[9]=0x90`、`[10]=0x91`、`[11]=0x92`、`[12]=0x93`、`[13]=0x94`、`[14]=0x95`、`[15]=0x99`。
- **子命令/长度表（`0x1077F43A`，62 项，按 `R7 = 0x00..0x3D` 索引）**：成对保存 `(subcmd, wire_len)`（较长载荷：`0x04` → `0x27`/39 B、`0x38` → `0x1A`/26 B、`0x2B` 与 `0x34` → `0x07`/7 B）。

全部 62 个 FR80 包装函数（`0x1049C11A..0x1049CBF6`）分组汇总：

| 分组（`R6`） | 组头（`0x1077F418`） | 命令 ID（`R7`） | FR80 包装函数范围 | 代表指令 |
| --- | --- | --- | --- | --- |
| `0x02` | `0x82` | `0x00..0x07`（8） | `0x1049C11A..0x1049C258` | `0x04`（39 B 载荷）、`0x05`（4 B） |
| `0x03` | `0x83` | `0x08..0x0B`（4） | `0x1049C286..0x1049C30E` | `0x0A`（3 B） |
| `0x04` | `0x84` | `0x0C..0x10`（6 包装；`0x10` ×2） | `0x1049C334..0x1049C432` | `0x10`（4 B） |
| `0x05` | `0x85` | `0x11..0x26`（22） | `0x1049C45A..0x1049C7F2` | **`0x24`**（`body_ipc_af_mode`, `0..3`）、**`0x25`**（`body_ipc_af_corr`, BE16 µm） |
| `0x06` | `0x86` | `0x27..0x29`（3） | `0x1049C824..0x1049C880` | `0x27/0x28`（2 B） |
| `0x07` | `0x87` | `0x2A..0x39`（16） | `0x1049C8A6..0x1049CB58` | `0x2B/0x34`（7 B）、`0x2D/0x33`（5 B）、`0x38`（26 B） |
| `0x08` | `0x88` | `0x3A..0x3C`（3） | `0x1049CB86..0x1049CBF6` | 各 1 B（`0x3C` @ `0x1049CBD6`，调用点 `0x105D5016`） |

经 `K5BodyCpuHarness --disasm` 勘误，机身 CPU 侧 `0x000EC658`（60 项）实际为 3×3 邻域均值滤波/阵列处理表（见 [bodycpu-names.tsv](bodycpu-names.tsv)）；真正的序言函数分发表（`0x000EF0B0` 40 项、`0x000F0B0C` 22 项、`0x000F5FA4` 342 项 K 卡口镜头串行/命令分发表）与镜头/`KB541ADJ.CSV` 协议见 [lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md)。已证实的机身 CPU Bug（**S4-B7** 未校验 `0x000F5FA4` 索引、**S4-B8** `0xFF→0x00` 总线超时碰撞）详见 [firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)。

## 4. 主要 ROM 指针表

扫描 `0x00080100..0x000F7FFF` 共发现 29 张 ≥16 项的 ROM 指针表，规模最大的包括：
- `0x000EC658`（60 项 — `0x00..0x3B` 命令表）
- `0x000EC908`（545 项）、`0x000EF804` / `0x000EFC04`（紧邻的两张 256 项 TX/RX IPC 组帧表）、`0x000F1724`（1,756 项）、`0x000F68A0`（809 项）。Wave 3 SAFOX X `COLOR CORT`（`0x000E5EE6`）与 **`W3D-B1/B4/B5/B6`** 详见 [lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md) 与 [firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)。
