[English](firmware-bugs-and-audit.md) | 简体中文

# 三核原厂固件 Bug 全量审计报告（PENTAX K-5 IIs 1.07）

> 来源说明：基于 FR80（`fw/fwdc218b_dec.bin`）、机身控制 CPU（`fw/bodycpu_fr.bin`）与 FM3 防抖副核（`fw/subcpu_arm.bin`）只读静态反汇编，其中 **S1-B1** 与 **S3-B1** 已在 FrEmulator 实跑复现（`tools/fremu/build.sh --imx071-probe`），**S4-B2** 已在 Unicorn 验证（`tools/emulate_subcpu.py`）。

## 1. 汇总表（46 项已证实 Bug、瑕疵与死代码）

| 编号 | 处理器 | 严重度 | 精确 VA | 根因与验证修复 |
| --- | --- | --- | --- | --- |
| **S1-B1** | FR80 | **HIGH** | `0x106AEAC0` (`0x106AEAEA`) | 有符号 `CMP #0x100,R5; BGT`（`ed 29`）放行 `reg == 0x100` **及负数**。**FrEmulator 实跑复现**：发出 `[02:00:42]` 并覆写 `spi_dev.hw_ptr`（`C0910000 -> 00420000`）。修复：`0x6AEAEA` `ed -> e5`（`BNC` 无符号 `>= 0x100`，1 B）。 |
| **S1-B2** | FR80 | **HIGH** | `0x106AEB46` (`0x106AEB80/8C`) | `cis_spi_write_range` 有符号 `CMP #0x100; BLE`（`ec 04`）越界。修复：`0x6AEB80` 与 `0x6AEB8C` `ec -> e4`（`BC` 无符号 `< 0x100`，2 B）。 |
| **S1-B3** | FR80 | MED | `0x106ADB88` / `0x106ADB9C` | `cis_set_staged_reg` / `cis_get_committed_reg` 同款有符号越界。修复：`0x6ADB88` 与 `0x6ADB9C` `ed -> e5`（`BNC`，2 B）。 |
| **S1-B4** | FR80 | MED | `0x106AE420/37` 与 `0x106AE46A/81` | `LSL #3` 后位掩码笔误 `#0xF1`/`#0xFFFFFF0E`（丢弃 bit 3 并破坏 bits `[2:1]`）。修复：`cf1c->cf8c` 与 `0e->07` ×2（4 B）。 |
| **S1-B5** | FR80 | MED | `0x10698744` (`0x698747`) | `CCisDriver::apply_cfg` 模式 `0x14`（`HFul 4860×1072`）复制粘贴错误：把 `SVR`（`+0x4E0`）装入 `SHR`（`+0x0C`）。修复：`0x698747` `e0 -> e2`（1 B）。 |
| **S1-B6** | FR80 | MED | `0x106984E2..0x10698874` | 共享 `this+0x4A4` `mode_struct` 在模式切换时残留 `reg 0x01[6]` 与 `0x08..0x0B`。 |
| **S1-B7** | FR80 | LOW-MED | `0x106AE684` (`0x106AE6B4`) | 缺失 `else` 导致 `0x4E` 分支（`DF=0xE8, E4=0x02`）跌落覆写为 `(0xE0, 0x20)`。修复：`0x6AE6B4` `8b 94 -> e0 19`（`BRA 0x106AE6E8` 共用尾，2 B）。 |
| **S1-B8** | FR80 | LOW | `0x10697524` / `0x106AE8B6` | `pgc==0` 得到 `idx=1`；整字节写 `0x8F` 覆盖 `0x8F[0]` 降增益位。 |
| **S1-B9** | FR80 | LOW | `0x106AE80A` / `0x106974BC` | 丢弃 `mode_struct+0x14`；`SVR`/`SHR` 缺乏钳位；`CHANGE_CIS_AD_TIMING` 缺 `< 3` 保护。 |
| **S2-B1** | FR80 | MED | `0x1050F96C..0x1050F9AC` | **水平暗角校正（`R8+0x51`）是死代码**：全分支恒写 `0`。 |
| **S2-B2** | FR80 | MED | `0x1052C0CA..0x1052C0EE` | `ENABLE_STILL_WINDOW_MODE` 无符号下溢（与 `CAPTURE_ALL_PIXEL` 叠加时 `1 - 60 = 0xFFC5`）。 |
| **S2-B3** | FR80 | LOW | `0x1050FB78` (`0x50FB78`) | `SET_STILL_CLAMP_LEVEL` 用有符号 `BLE`（`ec`）比较无符号 `LDUH` 与 `0x3E8`（`1000`）。修复：`0x50FB78` `ec -> ee`（`BLS`，1 B）。 |
| **S2-B4** | FR80 | LOW | `0x1052C732..0x1052C760` | `CAPTURE_ALL_PIXEL_V` 会静默把 `CAPTURE_ALL_PIXEL` 宽度从 `5056` 覆写为 `4976`。 |
| **S2-B5** | FR80 | LOW | `0x10520998..0x105209A4` | `EXTUH`（上限 `0xFFFF`）后的 `CMP #0x7FFFF` 死钳位。 |
| **S3-B1** | FR80 | MED | `0x1069E314` (`0x1069E31C`) | 从 bit-6 读取器 `0x1069E2FE` 复制时漏改 `0x1069E31C` 的 `AND #0x40`（`c4 00`），与后续 `SUBN #0x80` 矛盾导致**恒返回 `0`**（对应置位器为 `0x1069E2D0` `OR #0x80`）。修复：`0x69E31C` `c4 -> c8`（1 B）。 |
| **Row3-V** | FR80 | MED | `0x107C5552` (`0x7C5552`) | `TimingMgr` Row 3（`48.00 fps`，`VD = 8789×64`）从 Row 1（`24.00 fps`）误抄 `V_lines = 2176`（`0x0880`），实为 `1088`（`0x0440`）。修复：`08 80 -> 04 40`（2 B）。 |
| **S3-B2** | FR80 | MED | `0x104CB6B4..0x104CB716` | M-JPEG 动态 Q 值码控 `95..105%` 边缘带 `max(100)` / `min(10000)` 写反。 |
| **S3-B3** | FR80 | MED | `0x10556D00..0x10556D30` | `LV_INTEG_TIME` 除非同时开启 `DebugMode 3` 与 `ENABLE_PHASE_CTL_GUI` 否则被跳过。 |
| **S3-B4** | FR80 | LOW | `0x10621B32..0x10621B6A` | `audio_reg_bit_a/b` 非对称整寄存器覆写。 |
| **S4-B1** | FM3 | **HIGH** | `0x018AC` (`0x018B2`) | GPS `cmd=0x06` 仅判断 `seq == 12` 而非 `<= 12`，`seq >= 13` 时立即覆写 `0x200027A0`（地磁/加速度计解算区），最多可向 `0x200037B8`（MSP）越界写 `3,315 B`。修复：`0x018B2` 12 B 原地无符号 `cmp r3, #12; bhi #0x190c` 防护。 |
| **S4-B2** | FM3 | **HIGH** | `0x0AC64` | **AstroTracer 太阳日角速度 Bug**：使用 `2π/86400` 而非恒星日 `2π/86164.0905`，产生 **`−0.2731%` 系统性欠追踪**（赤道 300 s 漂移 ~4.9″）。修复：`5a 82 -> 40 ed`（`0x3898ED40`，2 B）。 |
| **S4-B3** | FM3 | MED | `0x03EBA` / `0x04014` | AstroTracer 2.5 MHz 有符号 `sdiv` tick 在 **`858.99 s`（~14.3 分钟）** 溢出翻负。修复：无符号 `udiv` + 进位饱和（`1,717.98 s`）。 |
| **S4-B4** | FM3 | **HIGH** | `0x03EAC` / `0x0400A` | **首 2 秒完全静止死区 + 1.5 秒滞后 + 1 Hz 阶梯跳变**：`table[0] == (0,0,0)`（`t=0`），原厂在 `0..1999 ms` 恒输出 `(0,0,0)`（200 mm 镜头拉出 ~2.76 px 蝌蚪头）。修复：`0x016200` 毫秒级 Q8（`32/125`）线性插值器同步接管 `0x03EAC` 与 `0x0400A`。 |
| **S4-B5** | FM3 | MED | `0x04114` (`0x04116`) | 测试生成器向 300 项缓冲 `0x1FFFF300` 写入 `301` 项（越界覆写 `0x1FFFFA08` 6 B）。修复：`2d -> 2c`（`300`，1 B）。 |
| **S4-B6** | FM3 | **HIGH** | `0x01362` / `0x01464` | `MEM C->D` / `D->C` 无地址白名单任意读写；`dst==NULL` 在 `0x01540` 死循环。 |
| **S4-B7** | Body | MED | `0x000D6AD0` / `0x000D6C96` | K 卡口镜头 `0x000F5FA4`（实为 21 张连续表中 `0x00..0x3F` 段）缺少越界检查，越界会跳入无关状态机表。 |
| **S4-B8** | Body | LOW | `0x000D6C00..0x000D6C06` | 开漏总线 `0xFF` 超时与合法应答 `0x00` 碰撞；硬编码 2 次重试即断连。 |
| **W3A-B1** | FR80 | MED | `0x104C6EE2` / `0x104C6EF2` | 1× 步长 DPC 插值器 `0x104C6EB6` 越界检查误用 `BLS`（`ee 04`，`<=`）而非 `BC`（`e4 04`，`<`）。修复：`ee -> e4` ×2（2 B）。 |
| **W3A-B2** | FR80 | MED | `0x104C6DC4..0x104C6E58` | DPC 插值器无邻域坐标钳位且 `DIV0U` 前无零保护；Bayer 外环仅检查 6/8 槽。 |
| **W3A-B3** | FR80 | LOW | `0x104C0342..0x104C0362` | `(BayerFrameOperation)` 先填 `0x9E080` 个 `0x0080` 再对 `@0xC005D3D0` 做 32 B 对齐。 |
| **W3A-B4** | FR80 | LOW | `0x1052FB48..0x1052FB82` | 死函数 `0x1052FAB2` 中判零在 `LSR R1` 之前，存在潜在除零。 |
| **W3A-B5** | FR80 | MED | `0x1052FD68..0x1052FF0C` | Slice Bulb 硬编码 `1.43f`（忽略 `ENABLE_DARK_FRAME_TV_RATIO`）、冷却 `ΔT` 钳 `0`、无上限防 `int32` 溢出、仅用 R 通道系数。 |
| **W3A-B6** | FR80 | LOW | `0x10530470..0x10530556` | Slice Bulb 两次独立截断 `ASR #12`（±1 LSB 偏差）并硬钳负值为 `0`。 |
| **W3A-B7** | FR80 | INFO | `0x1052A232` / `0x105354FC` | `ENABLE_ROLLING_STILL` 无静音电子快门 / EFCS 旁路。 |
| **W3A-B8** | FR80 | INFO | 多处 | 已证实 0 调用死函数：`0x104C6372`、`0x104F9B20`、`0x104C64CE`、`0x1052FAB2`、`0x1053061A`、`0x1053511E`。 |
| **W3B-B1** | FR80 | MED | `0x105526B2..0x105526B4` | `param 0x111 == 0`（`24p`）默认映射到 3:2 `0x01`（`1620×1072`）而非 16:9。 |
| **W3B-B2** | FR80 | LOW | `0x1035488E..0x1035489E` | 剩余时间估算器将 `0x111` 折叠为 `== 2 ? 30 : 25`。 |
| **W3B-B3** | FR80 | INFO | `0x1052B94E..0x1052B96A` | `60 fps` / Row 5 存在于 AVI 与时序表，但在核心 FPS/LV/CCis 分发中缺失。 |
| **W3B-B4** | FR80 | LOW | `0x1055314A/72` | 预分配 32 MiB `4:2:2` YUV 池却硬编码 `4:2:0`（闲置 8 MiB，可直接 8 B 零开销解锁 `4:2:2`）。 |
| **W3C-B1** | FR80 | LOW-MED | `0x1050F8CA..0x1050F910` | V-Shading 阈值（`sv8 > 0x40`）漏减高光矫正（`R8+0x52`）的 `-8`（`-1 EV`）偏移。 |
| **W3C-B2** | FR80 | INFO | `0x1051805C` | 恒返回 `0` 的空桩函数（`id 0xD3` 路径 4 处调用）。 |
| **W3D-B1** | Body | **MED-HIGH** | `0x000A6744..0x000D40BE` | FR80 若反复回显 `0x40..0x5F` 操作码会触发 Body-CPU 无界互递归（SRAM 栈溢出风险）。 |
| **W3D-B2** | FR80 | *误报勘误* | `0x1045C950..0x1045C9D0` | *已排除（非 Bug）*：`0x1045C952: BNE:D 0x1045C9A6` 在延迟槽内执行了 `0x1045C954: CMP #1,R0`，属于合法 GCC `fcc911` 延迟槽调度，严禁修改。 |
| **W3D-B3** | FR80 | LOW | `0x1049DC54..0x1049DC7C` | 19 项标志表 `0x1077F6DC` 缺少越界检查（仅判 `!= 0x10`）。 |
| **W3D-B4** | Body | LOW-MED | `0x000B74B8/D8`、`0x000E647C` | SAFOX X 色彩通道标定与 `COLOR CORT` 换算存在未判零除法风险。 |
| **W3D-B5** | Body | LOW | `0x0009B400..0x0009B436` | 6 字节 1/3-EV 查找表（`0xEF09C/A2/A8`）缺少索引越界检查。 |
| **W3D-B6** | Body | INFO | `0x000D6CA6..0x000D6CAA` | `uint8_t` 镜头块计数器 `0x35E0D` 静默回绕。 |

全部 **10 项已核验 FR80 原地字节修复（合计 `18` 个变更字节：S1-B1、S1-B2、S1-B3、S1-B4、S1-B5、S1-B7、S2-B3、S3-B1、Row3-V、W3A-B1）** 已统一集成至 [../tools/build_filmsim_fw.py](../tools/build_filmsim_fw.py)（`--stage s3-filmsim-bugfix`）与 [../tools/build_iq_video_fw.py](../tools/build_iq_video_fw.py)，并通过 FrEmulator 动态回归校验；此外全部 **5 项 FM3 追星与 O-GPS1 修复（`S4-B1..B5`）** 已集成至 [../tools/build_filmsim_fw.py](../tools/build_filmsim_fw.py)（`--stage s4-filmsim-astro`）并通过 Unicorn（[../tools/emulate_subcpu.py](../tools/emulate_subcpu.py) `--verify-astro-patched`）动态验证。结构化查询：`python3 tools/inspect_imx071_modes.py bugs-summary --json`。
