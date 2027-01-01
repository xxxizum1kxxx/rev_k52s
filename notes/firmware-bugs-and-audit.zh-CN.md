[English](firmware-bugs-and-audit.md) | 简体中文

# 三核原厂固件 Bug 全量审计报告（PENTAX K-5 IIs 1.07）

> 来源说明：基于 FR80（`fw/fwdc218b_dec.bin`）、机身控制 CPU（`fw/bodycpu_fr.bin`）与 FM3 防抖副核（`fw/subcpu_arm.bin`）只读静态反汇编，全部 **20 项已修复 Bug** 均已通过 FrEmulator（`tools/fremu/build.sh --verify-bugfix`）与 Unicorn Cortex-M3（`tools/emulate_subcpu.py --verify-astro-patched`）实机指令级验证。

## 1. 汇总表（47 项全量台账 — 已收官）

| 编号 | 处理器 | 严重度 | 精确 VA | 状态 | 根因、已验证修复或 `WONTFIX`（无意修复）原因 |
| --- | --- | --- | --- | --- | --- |
| **S1-B1** | FR80 | **HIGH** | `0x106AEAC0` (`0x106AEAEA`) | **已修复** (`bugfix:fr80-inplace`) | 有符号 `CMP #0x100,R5; BGT`（`ed 29`）放行 `reg == 0x100` 及负数并覆写 `spi_dev.hw_ptr`（`C0910000 -> 00420000`）。修复：`0x6AEAEA` `ed -> e5`（`BNC`，1 B）。 |
| **S1-B2** | FR80 | **HIGH** | `0x106AEB46` (`0x106AEB80/8C`) | **已修复** (`bugfix:fr80-inplace`) | `cis_spi_write_range` 有符号 `CMP #0x100,R9/R11; BLE`（`ec 04`）放行 `== 0x100` 及负数越界。修复：`0x6AEB80` 与 `0x6AEB8C` `ec -> e4`（`BC`，2 B）。 |
| **S1-B3** | FR80 | MED | `0x106ADB88` / `0x106ADB9C` | **已修复** (`bugfix:fr80-inplace`) | `cis_set_staged_reg` / `cis_get_committed_reg` 有符号 `CMP #0x100,R5; BGT`（`ed`）越界。修复：`0x6ADB88` 与 `0x6ADB9C` `ed -> e5`（`BNC`，2 B）。 |
| **S1-B4** | FR80 | MED | `0x106AE420/37` 与 `0x106AE46A/81` | **已修复** (`bugfix:fr80-inplace`) | `LSL #3` 后位掩码笔误 `#0xF1`/`#0xFFFFFF0E`，应为 `#0xF8`/`#0xFFFFFF07`（丢弃 bit 3 并破坏 bits `[2:1]`）。修复：`cf1c->cf8c` 与 `0e->07` ×2（4 B）。 |
| **S1-B5** | FR80 | MED | `0x10698744` (`0x698747`) | **已修复** (`bugfix:fr80-inplace`) | `CCisDriver::apply_cfg` 模式 `0x14`（`HFul 4860×1072`）误将 `SVR`（`+0x4E0`）装入 `SHR`（`+0x0C`）。修复：`0x698747` `e0 -> e2`（`+0x4E2`，1 B）。 |
| **S1-B6** | FR80 | MED | `0x106984E2..0x10698874` | `无意修复` (`WONTFIX`) | 共享 `this+0x4A4` `mode_struct` 在模式切换时残留 `reg 0x01[6]` 与 `0x08..0x0B`。**原因**：原厂切换路径均经全量初始化或由 `TimingMgr` 重写 `0x08..0x0B`，盲目清零有破坏 LV 放大/CDAF 状态位的风险，实拍无收益。 |
| **S1-B7** | FR80 | LOW-MED | `0x106AE684` (`0x106AE6B4`) | **已修复** (`bugfix:fr80-inplace`) | 缺失 `else` 导致 `0x4E` 分支（`DF=0xE8, E4=0x02`）跌落覆写为 `(0xE0, 0x20)`。修复：`0x6AE6B4` `8b 94 -> e0 19`（`BRA 0x106AE6E8`，2 B）。 |
| **S1-B8** | FR80 | LOW | `0x10697524` / `0x106AE8B6` | `无意修复` (`WONTFIX`) | `pgc==0` 得到 `idx=1`；整字节写 `0x8F` 覆盖 `0x8F[0]` 降增益位。**原因**：`ISO 100` 基线 `reg 0x8F` `idx=1` 已固化在原厂测光与出厂 `ADJ` 标定中，强改会偏移基线曝光。 |
| **S1-B9** | FR80 | LOW | `0x106AE80A` / `0x106974BC` | `无意修复` (`WONTFIX`) | 丢弃 `mode_struct+0x14`（`0x23[4]`）；`SVR`/`SHR` 缺乏 `0..0xFFF` 钳位；`CHANGE_CIS_AD_TIMING` 缺 `< 3` 保护。**原因**：原厂时序表恒在 12-bit 合法范围内，后者属调试 `SYSPARAM` 隐藏项，正常拍摄不可达。 |
| **S2-B1** | FR80 | MED | `0x1050F96C..0x1050F9AC` | `无意修复` (`WONTFIX`) | 水平暗角校正（`R8+0x51`）是死代码（全分支恒写 `0`）。**原因**：机身出厂未写入 IMX071 H-Shading 标定曲线，无标定数据强开会引入水平条带伪影。 |
| **S2-B2** | FR80 | MED | `0x1052C0CA..0x1052C0EE` | `无意修复` (`WONTFIX`) | `ENABLE_STILL_WINDOW_MODE` 无符号 `+0x7A` 下溢（与 `CAPTURE_ALL_PIXEL` 叠加时 `1 - 60 = 0xFFC5`）。**原因**：仅在工程调试卡同时强开两个互斥隐藏调试开关时触发，正常用户模式不可达。 |
| **S2-B3** | FR80 | LOW | `0x1050FB78` | **已修复** (`bugfix:fr80-inplace`) | `SET_STILL_CLAMP_LEVEL` 用有符号 `BLE`（`ec`）比较无符号 `LDUH` 与 `0x3E8`（`1000`）。修复：`0x50FB78` `ec -> ee`（`BLS`，1 B）。 |
| **S2-B4** | FR80 | LOW | `0x1052C732..0x1052C760` | `无意修复` (`WONTFIX`) | `CAPTURE_ALL_PIXEL_V` 静默将 `CAPTURE_ALL_PIXEL` 宽度从 `5056` 覆写为 `4976`。**原因**：两个工厂 OB 调试开关的优先级覆盖细节，正常拍摄完全不可达。 |
| **S2-B5** | FR80 | LOW | `0x10520998..0x105209A4` | `无意修复` (`WONTFIX`) | `EXTUH`（上限 `0xFFFF`）后的 `CMP #0x7FFFF` 死钳位。**原因**：恒真冗余检查，零运行时危害；改动字段位宽反而影响 16-bit 结构体 ABI。 |
| **S3-B1** | FR80 | MED | `0x1069E314` (`0x1069E31C`) | **已修复** (`bugfix:fr80-inplace`) | 从 bit-6 读取器 `0x1069E2FE` 复制时漏改 `0x1069E31C` 的 `AND #0x40`（`c4 00`），与 `0x40040800` 上的 `SUBN #0x80` 矛盾导致恒返回 `0`。修复：`0x69E31C` `c4 -> c8`（1 B）。 |
| **Row3-V** | FR80 | MED | `0x107C5552` | **已修复** (`bugfix:fr80-inplace`) | `TimingMgr` Row 3（`48.00 fps`，`VD = 8789×64`）误抄 `V_lines = 2176`（`0x0880`），实为 `1088`（`0x0440`）。修复：`08 80 -> 04 40`（2 B）。 |
| **S3-B2** | FR80 | MED | `0x104CB648..0x104CB65C`, `0x104CB71C..0x104CB73E` | `无意修复` (`WONTFIX`) | [JPEG 质量下溢](jpeg-feedback.zh-CN.md)。目标与估计长度之比低于 90% 时，质量 100–199 减 200 会回绕，出口将结果限制到 10000。95–105% 区间保持原值。任务 21 已用模拟长度复现，实机是否会产生同一组输入尚无证据。 |
| **S3-B3** | FR80 | MED | `0x10556D00..0x10556D30` | `无意修复` (`WONTFIX`) | `LV_INTEG_TIME` 除非同时开启 `DebugMode 3`（`0x5AA5A55A`）与 `ENABLE_PHASE_CTL_GUI != 0` 否则被跳过。**原因**：工厂台架测试双重门控，零售模式无 UI，强开会干扰正常 LV 测光。 |
| **S3-B4** | FR80 | LOW | `0x10621B32..0x10621B6A` | `无意修复` (`WONTFIX`) | `audio_reg_bit_a`（`+0xC0`）/ `audio_reg_bit_b`（`+0xC8`）非对称整寄存器覆写。**原因**：未公开音频 AFE/Codec 初始化时序依赖，无芯片手册盲改位掩码有爆音或静音回归风险。 |
| **S4-B1** | FM3 | **HIGH** | `0x018AC` (`0x018B2`) | **已修复** (`bugfix:fm3-astro`) | GPS `cmd=0x06` 仅判 `seq == 12` 而非 `<= 12`，`seq >= 13` 时覆写 `0x200027A0` 最多 `+3,315 B` 直逼 MSP `0x200037B8`。修复：`0x018B2` 12 B 原地 `cmp r3, #12; bhi #0x190c`。 |
| **S4-B2** | FM3 | **HIGH** | `0x0AC64` | **已修复** (`bugfix:fm3-astro`) | 太阳日角速度 `0x3898825A = 2π/86400` 替代恒星日 `2π/86164.0905`（`−0.2731%` 系统性欠追踪）。修复：`5a 82 -> 40 ed`（`0x3898ED40`，2 B）。 |
| **S4-B3** | FM3 | MED | `0x03EBA` / `0x04014` | **已修复** (`bugfix:fm3-astro`) | 2.5 MHz 有符号 `sdiv` tick 在 `858.99 s` 溢出翻负。修复：FM3 cave `0x016200` 内无符号 `udiv` + 进位饱和（`1,717.98 s`）。 |
| **S4-B4** | FM3 | **HIGH** | `0x03EAC` / `0x0400A` | **已修复** (`bugfix:fm3-astro`) | 首 2 秒静止死区（`0..1999 ms`）+ 1.5 s 滞后 + 1 Hz 阶梯跳变。修复：`0x016200` 毫秒级 Q8（`32/125`）线性插值器接管 `0x03EAC` 与 `0x0400A`。 |
| **S4-B5** | FM3 | MED | `0x04114` (`0x04116`) | **已修复** (`bugfix:fm3-astro`) | 自检生成器向 300 项缓冲 `0x1FFFF300` 写入 `301` 项（`0x12D`，在 `0x1FFFFA08` 处越界 6 B）。修复：`2d -> 2c`（`300`，1 B）。 |
| **S4-B6** | FM3 | **HIGH** | `0x01362` / `0x01464` | `无意修复` (`WONTFIX`) | `MEM C->D` / `D->C` 无地址白名单任意读写；`dst==NULL` 在 `0x01540` 死循环。**原因**：工厂底层串口/SPI 诊断指令，正常拍摄与 GPS/追星完全不会调用，保留原样兼容硬件诊断。 |
| **S4-B7** | Body | MED | `0x000D6AD0` / `0x000D6C96` | `无意修复` (`WONTFIX`) | K 卡口镜头 `0x000F5FA4`（`0x00..0x3F`）缺少越界检查。**原因**：位于无独立双区恢复 BootROM 的 Body-CPU Section C（严守 0 字节改动防变砖红线），仅物理触点返回损坏码时才可能触发。 |
| **S4-B8** | Body | LOW | `0x000D6C00..0x000D6C06` | `无意修复` (`WONTFIX`) | 开漏总线 `0xFF` 超时与合法应答 `0x00` 碰撞；硬编码 2 次重试。**原因**：位于 Body-CPU Section C（0 字节改动红线），属 KAF 老镜头串行协议历史兼容约定。 |
| **W3A-B1** | FR80 | MED | `0x104C6EE2` / `0x104C6EF2` | **已修复** (`bugfix:fr80-inplace`) | 1× 步长 DPC 插值器 `0x104C6EB6` 越界检查误用 `BLS`（`<=`）而非 `BC`（`<`）。修复：`ee -> e4` ×2（2 B）。 |
| **W3A-B2** | FR80 | MED | `0x104C6DC4..0x104C6E58` | `无意修复` (`WONTFIX`) | DPC 插值器无邻域坐标钳位且 `DIV0U` 前无零保护；Bayer 外环检查 6/8 槽。**原因**：出厂 `ADJ` 坏点表天然排除 2 px 外框并保证有效同色邻点，6 邻域核为抗拉链伪影设计取舍。 |
| **W3A-B3** | FR80 | LOW | `0x104C0342..0x104C0362` | `无意修复` (`WONTFIX`) | `(BayerFrameOperation)` 先填 `0x9E080` 个 `0x0080` 再做 32 B 对齐。**原因**：`@0xC005D3D0` 分配时已预留 `+32 B` 对齐余量（无堆越界），且仅用于工程测试帧填充路径。 |
| **W3A-B4** | FR80 | LOW | `0x1052FB48..0x1052FB82` | `无意修复` (`WONTFIX`) | 死函数 `0x1052FAB2` 中判零在 `LSR R1` 之前。**原因**：位于已证实 0 调用的废弃死函数（已被 `0x1052FD68` 取代），修改无运行时意义。 |
| **W3A-B5** | FR80 | MED | `0x1052FD68..0x1052FF0C` | **已修复** (`bugfix:fr80-cave`) | Slice Bulb `K` 硬编码 `1.43f`、冷却 `ΔT` 钳 `0`、`K < 1.0f` 时跳过写入 `+0xCCC..+0xCD8`（`0x1052FEE4: BC`）、缺上限防溢出且仅用 R 通道系数。修复：`0x52FDA4` NOP 放开冷却衰减 + Cave `0x107D2000` 读取 `sysparam 0x34/+0x12E` 或精确 `10/7`、无条件四舍五入钳位 `[1, 65535]` 写入并启用四通道独立 `K_q12`。 |
| **W3A-B6** | FR80 | LOW | `0x10530470..0x10530556` | **已修复** (`bugfix:fr80-cave`) | Slice Bulb 两次独立截断 `ASR #12`（±1 LSB 偏差）。修复：Cave `0x107D2000` 对全部四通道 Q12 乘法统一 `+0x800` 最近邻四舍五入，同时严格保留 `>= 0` 下限保护，防止下游无符号 `BLS` `12/14-bit` 打包器（`0x10530830/A4`）将 `-1` 回绕成满白噪点（`0x3FFF`）。 |
| **W3A-B7** | FR80 | INFO | `0x1052A232` / `0x105354FC` | `架构说明` (`INFO`) | `ENABLE_ROLLING_STILL` 无静音电子快门 / EFCS 旁路，属硬件架构限制而非固件缺陷。 |
| **W3A-B8** | FR80 | INFO | 多处 | `架构说明` (`INFO`) | 已证实 0 调用历史死函数：`0x104C6372`、`0x104F9B20`、`0x104C64CE`、`0x1052FAB2`、`0x1053061A`、`0x1053511E`。 |
| **W3B-B1** | FR80 | MED | `0x105526B2..0x105526B4` | **已修复** (`bugfix:fr80-cave`) | `param 0x111 == 0`（`24p`）使用 `LV 0x01` 但下游仍走 3:2 构图而非 16:9。修复：保留 `LV 0x01 -> CIS 0x09`（全固件**唯一** `24.00 fps` 传感器读出时序），同步修正 `LV_MODE_JTBL[0]`（`0x7900A0`）、画幅表 `[0]`（`0x78FF44`）及 4 处裁切/黑边钩子（`0x10551E1C`、`0x1054AF24`、`0x1054AFE4`、`0x10555278`）至 16:9。 |
| **W3B-B2** | FR80 | LOW | `0x1035488E..0x1035489E` | **已修复** (`bugfix:fr80-cave`) | 剩余时间估算器将 `0x111` 折叠为 `== 2 ? 30 : 25`。修复：Cave 钩子 `@0x1035488E` 精确映射 `0->2400`、`1->2500`、`2->3000` 并保留延迟槽 `ADDN2 #-1, R10`。 |
| **W3B-B3** | FR80 | INFO | `0x1052B94E..0x1052B96A` | `架构说明` (`INFO`) | `60 fps` / Row 5 存在于 AVI 与时序表但未接入核心 FPS/LV/CCis 分发，属未启用特性残表。 |
| **W3B-B4** | FR80 | LOW | `0x1055314A/72` | `无意修复` (`WONTFIX`) | 预分配 32 MiB `4:2:2` YUV 池却硬编码 `4:2:0`（闲置 8 MiB）。**原因**：多占 8 MiB 空闲 SDRAM 不影响稳定性；切为 `4:2:2` 属于可选视频增强特性（`mods/build_fw.py build --enable-422 --out /tmp/k5iis_422.bin`），不属于原厂缺陷修复。 |
| **W3C-B1** | FR80 | LOW-MED | `0x1050F8CA..0x1050F910` | **已修复** (`bugfix:fr80-cave`) | V-Shading 阈值（`sv8 > 0x40`）漏减高光矫正（`R8+0x52`）的 `-8`（`-1 EV`）偏移。修复：Cave 钩子 `@0x1050F906` 幂等调用 `hl_corr_eval`（`0x1050F9AE`）刷新当次 `R8+0x52`，减 `8` 后再与 `0x40` 比较。 |
| **W3C-B2** | FR80 | INFO | `0x1051805C` | `架构说明` (`INFO`) | 恒返回 `0` 的空桩函数（`id 0xD3` 路径 4 处调用），属刻意关闭门控桩。 |
| **W3D-B1** | Body | **MED-HIGH** | `0x000A6744..0x000D40BE` | `无意修复` (`WONTFIX`) | FR80 若向 `0x342CE` 反复回显 `0x40..0x5F` 操作码会触发 Body-CPU 无界互递归。**原因**：位于 Body-CPU Section C（0 字节改动安全红线）；主控在原厂及补丁固件下均不会向 `0x342CE` 回显该段操作码。 |
| **W3D-B2** | FR80 | *误报勘误* | `0x1045C950..0x1045C9D0` | `误报勘误` (`FALSE_POSITIVE`) | 已排除（非 Bug）：`0x1045C952: BNE:D 0x1045C9A6` 在延迟槽内执行了 `0x1045C954: CMP #1,R0`，属合法 GCC `fcc911` 调度，严禁修改。 |
| **W3D-B3** | FR80 | LOW | `0x1049DC54..0x1049DC7C` | `无意修复` (`WONTFIX`) | 19 项标志表 `0x1077F6DC` 缺少越界检查（仅判 `!= 0x10`）。**原因**：全固件调用点均传入编译期固定合法常量（`0x00..0x12`）。 |
| **W3D-B4** | Body | LOW-MED | `0x000B74B8/D8`、`0x000E647C` | `无意修复` (`WONTFIX`) | SAFOX X 色彩通道标定与 `COLOR CORT` 换算存在未判零除法风险。**原因**：位于 Body-CPU Section C（0 字节改动安全红线），分母来自非零出厂 `KB541CPU.ADJ` 标定常数。 |
| **W3D-B5** | Body | LOW | `0x0009B400..0x0009B436` | `无意修复` (`WONTFIX`) | 6 字节 1/3-EV 查找表（`0xEF09C/A2/A8`）缺少索引越界检查。**原因**：位于 Body-CPU Section C（0 字节改动安全红线），上游 APEX 量化器已将余数约束在 `0..5`。 |
| **W3D-B6** | Body | INFO | `0x000D6CA6..0x000D6CAA` | `架构说明` (`INFO`) | `uint8_t` 镜头块计数器 `0x35E0D` 静默回绕，属 Body-CPU 纯诊断计数。 |

## 2. 最终收官统计（`mods/bugfix` — 默认强制启用）

- **20 项 `FIXED`（已修复）**：
  - `bugfix:fr80-inplace`（**10** 项 FR80 原地字节修复，`18 B`）：`S1-B1`、`S1-B2`、`S1-B3`、`S1-B4`、`S1-B5`、`S1-B7`、`S2-B3`、`S3-B1`、`Row3-V`、`W3A-B1`
  - `bugfix:fm3-astro`（**5** 项 FM3 副核修复，Cave `0x016200`）：`S4-B1`、`S4-B2`、`S4-B3`、`S4-B4`、`S4-B5`
  - `bugfix:fr80-cave`（**5** 项 FR80 最终修复，Cave `0x107D2000`，`780 B`）：`W3C-B1`、`W3B-B1`、`W3B-B2`、`W3A-B5`、`W3A-B6`
- **21 项 `WONTFIX`（无意修复）**：已逐项注明具体工程原因（`S1-B6/B8/B9`、`S2-B1/B2/B4/B5`、`S3-B2/B3/B4`、`S4-B6/B7/B8`、`W3A-B2/B3/B4`、`W3B-B4`、`W3D-B1/B3/B4/B5`）。
- **1 项 `FALSE_POSITIVE`（误报勘误）**：`W3D-B2`。
- **5 项 `INFO`（架构与死代码备注）**：`W3A-B7`、`W3A-B8`、`W3B-B3`、`W3C-B2`、`W3D-B6`。

全部 **20 项修复** 已作为核心必选底座模块归口至 [`mods/bugfix/`](../mods/bugfix/module.py)（Cave 汇编 [../mods/bugfix/fr80_cave.s](../mods/bugfix/fr80_cave.s)，模块文档 [../docs/mods/bugfix.zh-CN.md](../docs/mods/bugfix.zh-CN.md)），在 [`mods/build_fw.py`](../mods/build_fw.py) 的任何自定义构建中默认强制启用，并自动串联 **FrEmulator（`--verify-bugfix`）** 与 **Unicorn（`--verify-astro-patched`）** 双重动态门禁。结构化状态查询：`python3 tools/inspect_imx071_modes.py bugs-summary --json`。
