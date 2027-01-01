[English](still-iq-and-raw-pipeline.md) | 简体中文

# 单帧画质、True RAW、7 级增益链、OB 钳位与 B 门/DFS 管线

> 来源说明：基于 `fw/fwdc218b_dec.bin` 静态反汇编（Track S2）及 FrEmulator 实时验证（`tools/fremu/build.sh --imx071-probe`）。磁盘固件零改动。

## 1. 高感强制 RAW Bayer 空间滤波（“Star Eater”，`0x105103F4..0x105105D4`）

- 虚表 **`0x107C4450`**（`isp_bayer_nr_model_ctor @ 0x106A0FFA`）：
  - `BayerFilter`（`R8+0x3D`, `0x106A112A`）：K-5 IIs 1.07 上**恒返回 `0`**。
  - `BayerPreFilter`（`R8+0x3E`, `0x106A112E`）：**在 `sv8 > 0x40`（所有 ISO > 1600）无条件置 `1`**，与快门/温度无关；在 ISO 100–1600 按 `(sv8, tv8, temp_c, mode 9/12)` 条件触发。
  - 打包至 `*(isp+0x5C) = (BayerPreFilter << 16) | BayerFilter`（FR80 `LSL2 #0` = `LSL #16`）。
- FrEmulator 实测（20 °C 高速快门）：`ISO 100 → 0`、`ISO 1600 → 0`、**`ISO 3200 → 1`（强制开启）**。
- **`*(sysparam + 0x23)` 已破解**：非 `SYSPARAM.TXT` 键，而是 `UsbVendorBroker G03[0x00]`（`0x105CF5F0`）写入的调试/USB 主旁路标志。
- 覆盖优先级：`FORCEBAYFLT` (`0x13`) / `DISABLEBAYFLT` (`0x12`) / `FORCEBAYPREFLT` (`0x15`) / `DISABLEBAYPREFLT` (`0x14`) / `*(sysparam+0x23)` / `DISABLE_ALL_NR` (`0x10`) / `DISABLE_BAYER_ALL_FILTER` (`0x3B`)。

## 2. 7 级增益链（`0x1050FC02..0x10510130`，`Svd Gain` 表 `0x1078C364`）

112 项 `uint32_t`（`sv8 = 0x00..0x6F`，1/8 EV 步进，Q13 `0x2000 = 1.0×`）；`0x70..0x7F` 为函数指针。

| ISO | `sv8` | `Svd Gain` (Q13 / ×) | 模拟 PGA (`Cis Gain`) | 数字 (`Bayer Boost`) | 区间 |
| --- | --- | --- | --- | --- | --- |
| 80 | `0x1D` | `0x018AC` / `0.771×` | `0.771×` | `1.000×` | 拉低 |
| **100** | **`0x20`** | **`0x02000` / `1.000×`** | **`1.000×`** | `1.000×` | **Unity Gain** |
| 160 | `0x25` | `0x03159` / `1.542×` | `1.542×` | `1.000×` | 高光校正起点 (`sv8 - 8`) |
| 200 | `0x28` | `0x04000` / `2.000×` | `2.000×` | `1.000×` | 模拟 PGA |
| 400 | `0x30` | `0x08000` / `4.000×` | `4.000×` | `1.000×` | 模拟 PGA |
| 800 | `0x38` | `0x10000` / `8.000×` | `8.000×` | `1.000×` | 模拟 PGA |
| **1600** | **`0x40`** | **`0x20000` / `16.000×`** | **`16.000×` (上限)** | `1.000×` | **模拟 PGA 封顶** |
| 3200 | `0x48` | `0x40000` / `32.000×` | `16.000×` | **`2.000×`** | 数字放大起点 |
| 6400..51200 | `0x50..0x68` | `64×..512×` | `16.000×` | `4×..32×` | 数字放大 |

## 3. OB 钳位、过扫描与电子卷帘

- **默认 OB 钳位表（`0x1078C274..0x1078C364`）**：5×4×6 `uint16_t` 映射为 **`{64, 128, 256, 512, 1023}` ADU**。
- **`DISABLE_SUBSTRACT_OB` (`0x32`)** 跳过 OB 扣除；`ENABLE_SET_ADDTIONAL_OB` (`0x36`, `+0x132`) 与 `ENABLE_SET_FLAVOR_OFFSET` (`0x37`, `+0x136`) 以无符号 `LDUH` 直接读取（无上限钳位）。
- **`C:\VFPND.csv`（`0x1055D7BA`）**：诊断 CSV **写出器**（非加载器）。
- **`CAPTURE_ALL_PIXEL` (`0x4D`, `0x1052BF0C`)**：设为 `5056 × 3346`（行距 `5120`, `+0x7A=1`）。切勿与 `CAPTURE_ALL_PIXEL_V`（**S2-B4**）或 `ENABLE_STILL_WINDOW_MODE`（**S2-B2**）叠加。
- **`ENABLE_ROLLING_STILL` (`0x2D`)**：参数 2/3（`+0x152/+0x153`）未被读取；`0x1052A232` 仍调用机身 CPU IPC（`0x104965A8`/`0x104946E6`/`0x1055927C` → `0x104999AA`）。

## 4. `(CBS BULB)` 与 `ENABLE_DARK_FRAME_TV_RATIO`（`0x1050A5B8`）

- **默认暗场时长**：亮场曝光的 **`7/10`（`70%`）**。
- **`ENABLE_DARK_FRAME_TV_RATIO(1, percent)`**：覆写为 `t_light * percent / 100`。
- **`DISABLE_BULB_ALG` (`0x46`, `0x1050A43E`)**：清零 `R8+0xD0`，旁路 `(CBS BULB)` / `[Slice Bulb Operation]`。
- **热降增益**：普通模式 `0x1052F332`（0/1/2 档）与 Bulb 模式 `0x1052F418`（0..4 档），可被 `DISABLE_CIS_GAIN_DOWN` (`0x3C`) 关闭。

## 5. 零 getter `SYSPARAM` 键直接读取审计（Wave 3 修正）

- **实装（直接读结构体）**：`DISABLE_V_SHADING_CORR` (`+0x127`)、`DISABLE_H_SHADING_CORR` (`+0x128`，目标为死代码 **S2-B1**)、`CIS_DIRECT_GAIN` (`+0x058`, `+0x060..+0x06C`)、`DISABLENR` (`+0x090`，受 `sysparam_get_hw_flag_104A5AAE @ 0x104A5AAE` → `0x104F7936()` 门控，**非** `is_sysparam_loaded`)。
- **实装（经 getter）**：`FORCENR`（`idx 0x17` @ `0x1050F3F0`）、`DISABLENR`（`idx 0x18` @ `0x1050F40C`，覆盖 `FORCENR`）、`FORCE_FINE_SHARPNESS`（`idx 0x19` @ `0x10510706`）、`ENABLE_V_SHADING_COEF_FIXED`（`idx 0x38` @ `0x104C0708`）。
- **1.07 未引用**：`ENABLE_SUPER_HIGH_ISO_NR`（`idx 0x31`，0 消费方）、`ENABLE_SET_ADD_DFS_OFFSET`、`WAIT_CLOSING_CURTAIN`、`TESE0/1/2`、`STOREVFPNDATA`、`BULB_DEBUG`、`DA_TONE_FLAT`、`STORE_CIS_INFO`、`STOREDP`。

## 6. Wave 3：DPC、Slice Bulb、PEF/DNG、镜头矫正、HDR 与 D-Range

- **`(DpcService)`（`0x104C2E50..0x104C7452`）—— 无动态杀星滤波**：仅对 6 槽静态坏点表（`0x4F..0x54`，每槽上限 `0x2A94 = 10,900` 项，总计 `125,712 B`）做插值，关闭 `BayerPreFilter` 后**无额外动态热噪/中值滤波**。
- **`[Slice Bulb Operation]`（`0x1052FD68..0x10530A70`）**：精确系数 `K = 1.43 * 2^(max(0, dT*0.05) / 5.6)`（倍增温度 `5.6 °C`），截断为 `int(K * 4096)`；硬编码 `1.43f ≈ 10/7` 无视 `ENABLE_DARK_FRAME_TV_RATIO`，冷却 `ΔT < 0` 被钳为 `0`，且减法核仅用通道 0 系数（`R8+0xCCC`）套用全部 4 相位（**`W3A-B5/B6`**）。
- [RAW 写入与文件封装](still-raw-storage.zh-CN.md)追踪了两套静态配置的 14 位中间缓冲区，以及 15 项哈夫曼表从栈、寄存器到 MakerNote 和 DNG 头的变化。压缩时 PEF 和 DNG 分别写入 `0xFFFF` 和 `7`，回退时均写入 `1`。
- `uitron_mpl_region_table`（`0x106F1D90`）列出 `pool[0]=0xE0000000/512 MB`、`pool[1]=0xC0980000/502.5 MB`。`ENABLE_ROLLING_STILL` **无隐藏电子快门/EFCS**（**`W3A-B7`**）。
- [镜头信息](lens-correction.zh-CN.md)载荷第 2 号字节的 `0x20` 位允许畸变（`0x52`）、横向色差（`0x53`）两项校正。对应设置须等于 1。任一项生效都会开启精细锐度（`ISP+0x48`），两个校正标志也能在 MakerNote `0x007D` 中读到。
- **HDR**：`(DigitalFilterHdr)`（`0x1064F218`）为单帧 YUV 3×3 滤镜；**`(CombineHighDynamicRangeImage)`**（`0x1066ACC8`）才是真正的多帧对齐合成，运行在 **8-bit YUV422 平面**（软件 1/4 缩放自动对齐 `0x1066B40A`，无法输出 DNG/RAW）。
- **D-Range**：**高光矫正（`id 0x69`）**将最低 ISO 钳制为 `160` 并将 `SvdGain` 与 OB 钳位降低 **`-1 EV`（`sv8 - 8`）**（V-Shading 漏减 `8` → **`W3C-B1`**）；**阴影矫正（`id 0x6A`）**对 RAW 增益/OB 无任何影响。
- **MakerNote `0x022D`（`WBLevels`）**：异或混淆公式 `((val + 0x3039) ^ 0xFFFF) & 0xFFFF`（`0x1058D1B0`）。

延伸阅读：[imx071-sensor-modes.zh-CN.md](imx071-sensor-modes.zh-CN.md)、[firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)、[../docs/re/sysparam-and-raw-diagnostics.zh-CN.md](../docs/re/sysparam-and-raw-diagnostics.zh-CN.md)。
