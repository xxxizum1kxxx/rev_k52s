[English](custom-image-and-filmsim.md) | 简体中文

# Custom Image 三层 ISP、MakerNote `0x021A`/`0x021B`、`PDCU-MOD` 等价性与虚拟胶卷仓

> 来源说明：基于 `fw/fwdc218b_dec.bin` 的静态反汇编（`0x104EAE70..0x104F0600`、`0x1056E1EC..0x1056E2D4`、`0x1058BA44..0x1058D350`、`0x10635F56..0x10636B40`），与开源项目 `KimHoLau/PDCU-MOD` DNG 数据交叉验证，并在 Nikon FrEmulator 中运行实测（`tools/fremu/build.sh --filmsim-demo`）。磁盘固件文件全程零改动。

## 1. PRIME II 三层 Custom Image ISP 架构

K-5 IIs 1.07 在 C++ 静态构造阶段将自定义影像色彩管线构建为三组 SDRAM 描述符：

| 层级 | 初始化函数 | SDRAM 描述符地址 | ROM 表地址 | 格式说明 |
| --- | --- | --- | --- | --- |
| 1. 色彩矩阵（CCM） | `custom_image_ccm_init` (`0x106360BC`) | `0xC006CA74..0xC006CC83`（12 × `0x2C` B；9 个有效槽位于 `0xC006CAA0..0xC006CC58`） | `0x107AE890..0x107AEB20` | 大端有符号 `int16_t` `3×3` Q13（`8192 = 1.0`），BT.601 亮度权重位于 `0x107AE87E`（`77, 150, 29`） |
| 2. 8 轴 HSV 曲线 | `custom_image_hsv_init` (`0x10635F56`) 与 `0x1063604E` | `0xC006C904..0xC006CA68` | `0x107ADD70..0x107AE86F` | 以 `0x80` 为中性点的八分圆色相/饱和度 LUT |
| 3. 1D 色调/反差参数 | `custom_image_tonecurve_init` (`0x106364DC`) | `0xC006CC84..0xC006CF00` | `0x107AEBFA..0x107B0DFA` | 每块 256 字节（`128 × be uint16_t`）色调/反差增益表 |

### 核心总闸门 Hook 点

- **`custom_image_get_ccm_desc(this, mode_idx)`（`0x104F04F8`）**：经跳转表 `0x10789160` 将 `mode_idx`（`0..8`）分发到 `0xC006CAA0..0xC006CC2C`。同时服务于静态 JPEG / 机内 RAW 展开（`0x104EDD70`）、Live View / 视频（`0x104EEDD6`）及 MakerNote `0x021B` 导出（`makernote_get_021b_matrix`，`0x104EBBD0`）。
- **`custom_image_setup_isp_stage`（`0x104F03EA`）**：一次性装载 HSV（`+0x00`）、ToneCurve（`+0x04`）、CCM（`+0x20`），后续 `custom_image_apply_sliders`（`0x104F0550`）仍在其上叠加用户饱和度/色相/对比度/锐度微调。
- **`custom_image_matmul_q13(this, dst, A, B)`（`0x104EAE70`）**：定点 Q13 矩阵乘法 `dst[r,c] = (sum_k A[r,k]*B[k,c] + 0x1000) >> 13`，随后由 `0x104EBD04..0x104EBD4E` 做对角线归一化确保行和恒为 `0x2000`（`8192`）。

## 2. 与 `PDCU-MOD` 的逐位等价性验证（K-5 IIs vs K-1 / KF）

ROM `0x107AE890` 起始即为 K-5 IIs 机身基准阵：

- `M[0]`（`0x107AE890`）：`(12512, -4352, 32, -1728, 12832, -2912, 288, -3392, 11296)` — 与 `PDCU-MOD` 的 K-5 II / K-5 IIs `BASE_MATRIX` **逐字节一致**。
- `M[3..11]`（`0x107AE8C6..0x107AE956`）为保白点纯风格阵 `R_style`（每行行和恒为 `8192`）。与 `KimHoLau/PDCU-MOD` 中 KF 矩阵推导的 `round(M_KF[k] @ inv(M_KF[0]) * 8192)` 对比：

| ROM 槽位 | 地址 | 模式 | 与 KF `R_style` 最大差值 |
| --- | --- | --- | --- |
| `M[3]` | `0x107AE8C6` | 鲜艳（Bright） | **1 LSB**（`[0,0]` 为 `9190` vs `9191`） |
| `M[5]` | `0x107AE8EA` | 风景（Landscape） | **0 LSB**（完全一致） |
| `M[6]` | `0x107AE8FC` | 雅（Vibrant） | **0 LSB**（完全一致） |
| `M[9]` | `0x107AE932` | 淡雅（Muted） | **0 LSB**（完全一致） |
| `M[10]` | `0x107AE944` | 反转片（Reversal Film） | **0 LSB**（完全一致） |
| `M[11]` | `0x107AE956` | 留银冲洗（Bleach Bypass） | **0 LSB**（完全一致） |

### 从固件解开的历史谜题

1. **MakerNote `0x021A`（`1068 B` 与 `390 B` 尾部填充）**：`makernote_build_021a_cache`（`0x1058D1C0`）在 `*(0xC00068D4)` 预分配 `0x42C`（`1068 B`），写入 28 字节头部（`12` 参数 `1..10, 0x80, 0x81`，容量 `0x28 = 40` 条），仅激活 25 条记录（`28 + 40 × 26 = 1068 B`，剩余 `15 × 26 = 390 B` 全零填充）。
2. **MakerNote `0x021B`（`328 B`，`#9..#17`“三行相同神秘矩阵”）**：`makernote_write_021b`（`0x1058BA60`）循环 `0..17` 调用 `makernote_get_021b_matrix`（`0x104EBBD0`）。`#9..#17` 实为 `Monotone`（`0xC006CB7C` → `0xC0007944`）的 **9 档黑白滤镜亮度权重矩阵**。
3. **机内 RAW 展开不会回读 `PDCU-MOD` 的 DNG 补丁**：`0x1058BA44` / `0x1058BA60` 仅是向桌面端 PDCU 单向导出的序列化器，机内展开始终走 9 档硬编码表 `0x104F04F8`（`CMP #0x9, R5`）。
4. **世代硬件边界（`0x021F`）**：`makernote_emit_tag_021x`（`0x1056E2C0`）将 `0x021F` 长度固定为 `0x13`（`19 B`）。K-1 / K-3 III 世代 PRIME IV 的 `4,984 B` 动态场景耦合块与 `17³` 3D LUT 不存在于 PRIME II。

### 校准至 K-5 IIs Q13 空间的扩展 / Limited `R_style` 矩阵（行和均为 `8192`）

| 风格 | Mode ID | `R_style`（`9 × int16_t` Q13） |
| --- | --- | --- |
| `HARUBENI`（春红） | 29 | `(8969, 1010, -1787, -735, 10060, -1133, -1238, 2711, 6719)` |
| `KATEN`（夏至） | 30 | `(9436, -894, -350, 154, 9509, -1471, 442, -821, 8571)` |
| `KYUSHU`（九秋） | 31 | `(8939, -1642, 895, 1247, 5915, 1030, 57, 2165, 5970)` |
| `FUYUNO`（冬日） | 32 | `(5924, 2000, 268, 325, 7046, 821, 401, 2237, 5554)` |
| `SATOBI`（里び） | 28 | `(7198, 1159, -165, 1119, 6130, 943, 810, 1588, 5794)` |
| `FLAT` | 27 | `(8224, 67, -99, 620, 7664, -92, 268, 194, 7730)` |
| `GOLD` | 33 | `(7736, 385, 71, -118, 8011, 299, -186, 175, 8203)` |

镜头 ID（`[LENS KIND]`/`[LENS NO.]`）完全不参与 ISP 色彩计算，因此挂载任何镜头均可使用上述风格。

## 3. 面向实机的“虚拟胶卷仓”架构（FrEmulator 已验证）

针对原厂 **9 槽位不够用** 与 **四向键被占用（下键闪光灯等）** 两大痛点：

- **12 槽虚拟胶卷仓**置于 ROM 洞穴 `0x107CD800..0x107CEFFF`（204.1 KiB `0xFF` 填充区 `0x107CCF7E..0x107FFFF7`）：`00 NATIVE` + 四季 + `SATOBI`/`FLAT`/`GOLD` + 4 款经典胶片模拟（`CLASSIC CHROME`、`VELVIA 50`、`KODACHROME 64`、`PORTRA 400`）。
- **状态机与动态描述符**置于全固件零引用的片上 SRAM `0x6A017800..0x6A0178FF`（复位栈从 `0x6A017000` 向下增长，RTOS 栈位于 `0x6A010800`，10 MB 固件内无任何 `> 0x6A017000` 的 `LDI:32` 引用）。
- **宿主槽位复用（默认 `MOUNT: MUTED` / 可切 `MOUNT: GLOBAL`）**：`MUTED` 模式下完整保留其余 8 个原厂风格，仅让 `Muted (5)` 承载所选胶卷；按 `INFO (0x09)` 切换全局强挂，按 `GREEN (0x16)` 一键 A/B 对比 `NATIVE`。切换胶卷（`00 NATIVE` 至 `11 PORTRA 400`）时将 `film_table + 0x26..0x2F` 默认值同步写入 `ModeParam[5]`（`0xC005D464`）、客户端快照 `uset + 0x14` 与全系统共享主设置区 `*(uset + 0x0C)`（`0xC005A790`），刷新六轴色盘多边形（`0x1023D4F8`）并通过 `0x10237818`（`0x01120052` `cmd=0x1C`）实时重冲印非 LV 下的上一张照片预览。首次在任意 `USER` 档位（`0..5`）挂载模拟胶片 `01..11` 前，会先将原 `Muted` 滑块快照至 SRAM（`0x6A0178C0..0x6A0178F6`），并由 `0x1048B4F6` 处的 4 字节 NVRAM 保存保护钩子（`0x10482F62` → `filmsim_nvram_save_hook`）在写入 NOR Flash（`0x10004000`）期间临时将受覆盖档位换回干净的 `Muted` 滑块、写完后立刻恢复运行态胶片滑块——因此**任意非 `MUTED` 状态下关机重启均绝不污染 NVRAM 中的 `Muted`**，同时手动切回 `00 NATIVE` 也始终恢复 `Muted` 原厂默认（`Key +4 / Contrast -3 / Sharpness -2`）。
- **零冲突唤出与模态按键吞噬（`key_is_pressed` @ `0x104B73A2`）**：使用拍摄待机态闲置的 **`ERASE (0x26)`** 键开合菜单；菜单打开期间，导航与控制键（`4WU/4WD/4WL/4WR/OK/MENU/INFO/GREEN/ERASE/FDL/RDL`）对原厂 UI 强制返回 `0`（绝不误触闪光灯/白平衡），`SWS (0x00)`/`SWR (0x01)` 半按/全按快门永不吞噬并瞬时自动关菜单抓拍。
- **配套工具与 PoC**：
  - `tools/inspect_custom_image.py`（`summary`、`matrices`、`curves`、`profiles`、`fit-sliders`、`preview`）。
  - `mods/filmsim/filmsim.s` + `tools/fremu/K5FilmSimHarness.java`（`tools/fremu/build.sh --filmsim-demo --out-dir <dir>`；模块化固件说明见 [../docs/mods/filmsim.zh-CN.md](../docs/mods/filmsim.zh-CN.md)）。

刷机前应急恢复引导与同版本校验审计见 [code-exec-and-patching.zh-CN.md](code-exec-and-patching.zh-CN.md)。
