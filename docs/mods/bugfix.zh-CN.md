[English](bugfix.md) | 简体中文

# 模块 1：原厂固件 Bug 修复（`mods/bugfix` — 默认强制启用）

`bugfix` 是 [`mods/build_fw.py`](../../mods/build_fw.py) 的核心必选底座模块，在任何自定义固件构建中**默认强制启用、不可关闭**。它完整集成了三核 47 项固件审计台账（[../../notes/firmware-bugs-and-audit.zh-CN.md](../../notes/firmware-bugs-and-audit.zh-CN.md)）中收官的全部 **20 项经指令级验证的原厂 Bug 修复**。

## 1. 修复清单（按实际拍摄子系统分类，共 20 项）

### A. FM3 防抖副核：天体追踪（AstroTracer）与 O-GPS1 修复（`5` 项 — Section S `0x016200`）

| 编号 | 原厂缺陷与实拍影响 | `mods/bugfix` 精准修复方案 |
| --- | --- | --- |
| **S4-B1** | O-GPS1 数据上传 `cmd=0x06` 仅判断 `seq == 12` 而未检查 `<= 12`；异常 `seq >= 13` 包会向 `0x200027A0` 后越界覆写最多 `+3,315 B` 直逼主栈 `MSP` | FM3 `0x018B2` 原地 12 字节无符号 `cmp r3, #12; bhi` 边界防护 |
| **S4-B2** | 追星轨迹生成误用**平太阳日**角速度 $2\pi / 86400$ 替代地球自转**恒星日**角速度 $2\pi / 86164.0905$，导致长焦追星出现 **$-0.2731\%$ 系统性欠追踪拖线** | FM3 `0x0AC64` 修正为精确单精度恒星日常数 `0x3898ED40`（`2 B`） |
| **S4-B3** | 2.5 MHz 硬件定时器使用有符号 `sdiv`，在 **`858.99 s`**（约 14.3 分钟）发生 32 位符号翻转溢出 | FM3 Cave `0x016200` 改用无符号 `udiv` + 进位饱和保护（安全上限提升至 `1,717.98 s`） |
| **S4-B4** | `table[0] == (0,0,0)` 而原厂回放索引 `table[sec - 1]`，导致每次追星曝光**前 `2.000 s`（`0..1999 ms`）传感器完全静止不动**，随后全程滞后 1.5 s 并以 1 Hz 阶梯跳变 | 在 FM3 空闲区 `0x016200` 植入毫秒级 Q8（`32/125`）三轴线性插值器 `astro_interp_q8_update`，同时接管 `0x03EAC` 与 `0x0400A` 两条回放路径 |
| **S4-B5** | 追星自检轨迹生成器（`0x04106`）向 300 项缓冲区 `0x1FFFF300` 写入 `301` 项（越界 6 B） | FM3 `0x04114` 循环上限修正 `301 -> 300`（`1 B`） |

### B. 长曝 Slice Bulb 暗场扣除、RAW ISP 与坏点插值修复（`5` 项 — FR80 + Cave `0x107D2000`）

| 编号 | 原厂缺陷与实拍影响 | `mods/bugfix` 精准修复方案 |
| --- | --- | --- |
| **W3A-B5** | `slice_bulb_calc_k` 硬编码 `1.43f`（无视 `ENABLE_DARK_FRAME_TV_RATIO`）、将传感器降温 $\Delta T < 0$ 强钳为 `0`、**当 $K < 1.0$ 时漏写 `K_q12`**（`0x1052FEE4: BC`）、缺少上限钳位且四通道共用 R 通道系数 | `0x52FDA4` NOP 放开冷却衰减 + `0x107D2000` Cave 遵循 `sysparam 0x34/+0x12E` 或精确 `10.0/7.0`、无条件四舍五入钳位 `[1, 65535]` 写入并启用 `[R, Gr, Gb, B]` 四通道独立缩放 |
| **W3A-B6** | Slice Bulb 暗帧扣减两次独立截断 `ASR #12` 产生 $\pm 1\text{ LSB}$ 系统偏差 | Cave 对 OB 偏置、Bayer 像素循环与 BT.601 块统计统一在 `ASR #12` 前加 `+0x800` 最近邻四舍五入，并严守 `>= 0` 下限防止下游无符号 `BLS` 12/14-bit 打包器将 `-1` 回绕为 `0x3FFF` 满白噪点 |
| **W3C-B1** | 垂直暗角校正阈值（`sv8 > 0x40`）在开启高光矫正（`R8+0x52`）时漏减 `-8`（`-1 EV`）ISO 偏移 | `0x1050F906` Cave 钩子幂等刷新 `hl_corr_eval`（`0x1050F9AE`）并减去 `8` 后再比较阈值 |
| **W3A-B1** | 1× 步长坏点插值器（`0x104C6EB6`）边界检查误用 `BLS`（`<=`）而非 `BC`（`<`），放行 `x == width` / `y == height` | `0x4C6EE2` 与 `0x4C6EF2` 原地修正 `BLS -> BC`（`2 B`） |
| **S2-B3** | `SET_STILL_CLAMP_LEVEL` 用有符号 `BLE` 比较无符号 `LDUH` 与 `1000`（`0x3E8`） | `0x50FB78` 原地修正 `BLE -> BLS`（`1 B`） |

### C. IMX071 传感器 SPI 驱动与时序表修复（`7` 项 — FR80 原地修复）

| 编号 | 原厂缺陷与实拍影响 | `mods/bugfix` 精准修复方案 |
| --- | --- | --- |
| **S1-B1..B3** | `cis_spi_write_reg`、`cis_spi_write_range`、`cis_set_staged_reg`、`cis_get_committed_reg` 使用有符号 `CMP #0x100; BGT/BLE`，放行 `reg == 0x100` 及负数并覆写 `spi_dev.hw_ptr`（`+0x410`） | 5 处原地修正为无符号 `BNC`/`BC`（`0x6AEAEA`、`0x6AEB80/8C`、`0x6ADB88/9C`，`5 B`） |
| **S1-B4** | IMX071 寄存器 `0x24`/`0x25` 设置函数 `LSL #3` 后掩码笔误为 `0xF1`/`~0xF1`（`0xFFFFFF0E`，丢弃 bit 3 并破坏 bits `[2:1]`） | A/B 两处函数同步修正为 `0xF8`/`0xFFFFFF07`（`0x6AE420/37`、`0x6AE46A/81`，`4 B`） |
| **S1-B5** | `CCisDriver::apply_cfg` 模式 `0x14`（`HFul 4860×1072`）复制粘贴笔误，将 `SVR`（`+0x4E0`）装入 `SHR`（`+0x0C`） | `0x698747` 原地修正偏移 `+0x4E0 -> +0x4E2`（`1 B`） |
| **S1-B7** | `set_reg_44_df_e4` 漏写 `else` 导致 `0x4E` 分支（`DF=0xE8, E4=0x02`）跌落覆写为 `(0xE0, 0x20)` | `0x6AE6B4` 改为 `BRA 0x106AE6E8` 共用写寄存器尾块（`2 B`） |
| **Row3-V** | `TimingMgr` Row 3（`48.00 fps`）误抄 `V_lines = 2176`（`0x0880`），实际有效行数为 `1088`（`0x0440`） | `0x7C5552` 原地修正 `08 80 -> 04 40`（`2 B`） |

### D. 视频 24p 16:9 构图、剩余时间估算与 HDMI 状态位修复（`3` 项 — FR80 + Cave `0x107D2000`）

| 编号 | 原厂缺陷与实拍影响 | `mods/bugfix` 精准修复方案 |
| --- | --- | --- |
| **W3B-B1** | 选择 `24p` 视频（`param 0x111 == 0`，`LV 0x01`）虽启用了全固件唯一真 `24.00 fps` 传感器时序（`CIS 0x09`），但下游取景与 LCD 黑边误走 3:2 静态照片分支而非 16:9 | 保留 `CIS 0x09` 真 `24.00 fps`，同步修正 `LV_MODE_JTBL[0]`（`0x7900A0`）、画幅表 `[0]`（`0x78FF44`）及 4 处取景/上下黑边钩子（`0x10551E1C`、`0x1054AF24`、`0x1054AFE4`、`0x10555278`）至 16:9 |
| **W3B-B2** | 视频剩余可录时间估算器将帧率枚举粗暴折叠为 `== 2 ? 30 : 25`，导致 `24p` 剩余时长低估约 4.2% | `0x1035488E` Cave 钩子精确映射 `0 -> 2400`、`1 -> 2500`、`2 -> 3000` 并保留延迟槽指令 |
| **S3-B1** | `0x40040800` bit-7 HDMI 状态读取函数误抄 `AND #0x40` 后接 `SUBN #0x80`，导致恒返回 `0` | `0x69E31C` 原地修正掩码为 `AND #0x80`（`1 B`） |

## 2. 模块代码与双重模拟器门禁

- 模块源码：[`mods/bugfix/module.py`](../../mods/bugfix/module.py) 与 [`mods/bugfix/fr80_cave.s`](../../mods/bugfix/fr80_cave.s)。
- 每次构建（无论是否启用其他模块）均自动执行：
  1. `tools/fremu/build.sh --verify-bugfix <patched_fr80_dec.bin>` 调用 `K5Imx071Harness --verify-patched --verify-cave-bugfixes`，在 Nikon FrEmulator 中逐项动态验证全部 15 项 FR80 修复。
  2. `tools/emulate_subcpu.py --verify-astro-patched <patched_subcpu.bin>`：在 Unicorn Cortex-M3 中动态验证全部 5 项 FM3 追星与 O-GPS1 修复。
