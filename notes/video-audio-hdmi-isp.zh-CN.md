[English](video-audio-hdmi-isp.md) | 简体中文

# 音频控制器、LCD/HDMI DMA（Clean HDMI）、视频 ISP 与 ML 视频辅助 HUD PoC（V4–V7）

> 来源说明：基于 `fw/fwdc218b_dec.bin` 静态反汇编，以及 `tools/fremu/ml_video_hud_poc.s` 在 Nikon FrEmulator 中的真实 FR80 动态执行（`tools/fremu/build.sh --video-hud`）。绝不修改磁盘固件。

## 1. 音频子系统与寄存器映射（V4）

- **`audio_mgr_ctor`**（`0x106217F8`）：初始化音频管理对象，在 `*(audio_obj+0x08)` 挂载 `0x14` 字节 DMA 描述符（`*(desc+0x04)=0x107A1F88`、`*(desc+0x08)=0x107A1FB0`、`*(desc+0x10)=0x5C009000` **Audio RAM**），并调用 `0x106A7E32` 绑定片上音频控制器基址指针 `*(audio_obj+0x10)`。
- **`(AudioService)`**（`0x1063E852` / `0x1063E880`）：访问 MMIO `0xFFFFFCE8`、`0xFFFFFCFC`、`0xFFFFFE00..0xFFFFFE10`、`0xFFFFFEE8`，以及工厂测试 `audio_ic_test1/2/ctrl`（`0x1063EB5A/6C/7E` → `audio_drv_open` `0x106213E6`）。
- **片上音频寄存器写入函数**（相对 `*(audio_obj+0x10)`）：

| 函数 | 虚拟地址 | 偏移 | 操作 |
| --- | --- | --- | --- |
| `audio_reg_set_00` | `0x10621B82` | `+0x00` | `STH R5, @(0x00, base)`（PC 相对调用 `0x10621C30`、`0x10621C68`） |
| `audio_reg_set_02` | `0x10621B8A` | `+0x02` | `STH R5, @(0x02, base)` |
| `audio_reg_set_04` | `0x10621B9E` | `+0x04` | `STH R5, @(0x04, base)`（PC 相对调用 `0x10621BBA`、`0x10621BD8`、`0x10621BF8`） |
| `audio_reg_set_20` | `0x10621B6E` | `+0x20` | `STH R5, @(0x20, base)` |
| `audio_reg_set_22` | `0x10621B78` | `+0x22` | `STH R5, @(0x22, base)` |
| `audio_reg_set_28` | `0x10621B94` | `+0x28` | `STH R5, @(0x28, base)` |
| `audio_reg_bit_a` | `0x10621B32` | `+0xC0` | 读-改-写清零 `0x1001`（`& 0xFFFFEFFE`）或写入 `0x1001` |
| `audio_reg_bit_b` | `0x10621B52` | `+0xC8` | 读-改-写清零 `0x0001`（`& 0xFFFFFFFE`）或写入 `0x0001` |

`0x10621B00..0x10622000` 内含 **12** 处 16 位 RMW 清位掩码（`0xFFFFEFFE`、`0xFFFF3FFF`、`0xFFFF7FFF`、`0xFFFF8FFF`、`0xFFFFFBFF`、`0xFFFFFCFF`、`0xFFFFF7FF`、`0xFFFFEFFF`、`0xFFFFBFFF` 等），用于控制增益/路由/使能位。PCM 音轨在 AVI 中以 `01wb`（`auds`）封装，`0x5C009000` / DMA 描述符 `+0x10` 是零开销实时 VU 电平表的直接数据源。

## 2. LCD 与 HDMI 显示 DMA 映射（`0x40040000..0x40040C00`，V5）

三个 `CheckRegister()` 诊断函数共暴露 **127 个独立寄存器**，清晰区分机身 LCD 合成器与外接 Video/HDMI 合成器：

| 驱动 | 函数地址 | 寄存器范围 | 关键发现 |
| --- | --- | --- | --- |
| `CLcdDmaDriver::CheckRegister()` | `0x1069C0F4` | `0x40040000..0x400400C8`（32 个） | 4 层 DMA 独立寄存器组，对应 `[Y]`（`0x40040010..24`）、`[Cb]`（`0x40040040..58`）、`[Cr]`（`0x40040080..98`）及 **`[Ab]` Alpha/OSD**（`0x400400C0..C8`） |
| `CVideoCoreDriver::CheckRegister()` | `0x1069DF14` | `0x40040000..0x400400FC` 与 `0x40040800..0x40040B06`（55 个） | 共享核心时序 + 独立 HDMI/AV 输出控制组 |
| `CVideoDmaDriver::CheckRegister()` | `0x1069EDAE` | `0x40040810..0x40040C00`（31 个） | 独立外接视频 DMA 通道（`0x40040810..24`、`0x400408C0..C8`、`0x40040906..3A`、`0x40040A12..AC2`、`0x40040B07..B3A`，锁存 `0x40040C00`） |

**Clean HDMI 可行性结论**：由于机身 LCD 合成器（`0x40040010..0x400400FC`）与外接 Video/HDMI DMA 合成器（`0x40040800..0x40040C00`）使用**相互独立的硬件寄存器组**，在架构上**具备仅关闭 HDMI 通道 OSD Alpha 叠加而保留机身 LCD 显示**的可行性（待实机读取寄存器现场验证）。

## 3. 视频色彩管线与滤镜服务（V6）

- **`(MovieDigitalFilterParamServer)`**（`0x106BAB54`）：通过 `mem_alloc_named` 申请 `0x12FC` 字节参数表（`obj+0x320`）与 `0x430` 字节辅助块（`obj+0x324`），协同 20+ 个 `(DigitalFilter*)` 类（`0x1064A29A..0x106B7E10`）驱动视频滤镜参数。
- **降噪与增益开关**：`SYSPARAM` `DISABLE_ALL_NR`（`idx 0x10`, `+0x016`，12 处调用）、`DIS_ISO_ADJ_GAIN`（`idx 0x52`, `+0x176`，3 处）、`DIS_RGB_ADJ_GAIN`（`idx 0x53`, `+0x177`，2 处）、`ISO_NR`（`0x10780B12`）、`ISO_ADJ_GAIN`（`0x10780D98`）、`[AWB] GainR / GainB`（`0x107844D0`）及 `[LogCompY]`（`0x107845F4`）。

## 4. FrEmulator 视频辅助 HUD PoC 与 Rack Focus 可行性（V7）

`tools/fremu/ml_video_hud_poc.s`（经 `tools/fr80_asm.py` 汇编为 **`596 B`**，仅加载至仿真器内存 `0x107CD400`）在 `fw/fwdc218b_dec.bin` 上经 `tools/fremu/K5VideoHudHarness.java` 运行：

```bash
tools/fremu/build.sh --video-hud --out-dir /tmp/fremu/video_hud
```

实测输出（`1,700,083` 条 FR80 周期）：
```text
VideoHUD patch=596B@0x107CD400 steps=1700083 cropPx=2560 zebraRedPx=2864 peakGreenPx=2208 vuGreenPx=3612 textPx=14494
PASS: FR80 Video Assist HUD rendered cropmarks, zebra, peaking, VU bars, and text.
```

导出 PNG 经目视核验包含全部 5 项实时叠加：
- **2.35:1 电影遮幅参考线**（`y = 104` / `376`，琥珀色 `2,560 px`）。
- **Zebra 高光斑马纹**（`Y >= 235`），精准覆盖合成过曝高亮块。
- **Focus Peaking 峰值对焦**（`|Gx| + |Gy| >= 48`），精准勾勒中央对焦测试标靶全部锐利边缘。
- **L/R 双声道音频 VU 电平条**，从 64 帧大端 `int16_t` 交织 PCM 计算峰值（左声道冲入红色警戒区 `> 192 px`，右声道绿色正常）。
- **原厂字体文字渲染**：调用 `sprintf`（`0x106EEA1A`）+ `osd_draw_string`（`0x1048354A`）渲染 `"REC 1080p25 MJPG 2.35"`、`"ZEB:235 PEAK:48 VU:LR"` 与 `"AUDIO:L/R  HDMI:DMA"`。

*（开发踩坑记录：FR80 的 `ADDN` / `ADDN2` **不更新**条件标志位 `Z/N/C/V`，循环递减后必须显式 `CMP #0x0, Rx` 再执行 `BNE`。）*

### Rack Focus（A → B 预设拉焦）可行性

`(ContrastAfService)`（`0x106389E2..0x10638CA2`）、`(ContrastAfDetection)`（`0x1063DBA2`）、`(TrackObjectPipeService)`（`0x106378BC`）与 `(FaceDetectPipeService)`（`0x106406C6`）已提供完整的 Live View 反差对焦评分与目标跟踪；镜头对焦马达指令经 FR80 → 机身控制 CPU IPC 下发（[lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md)）。要落地平滑 A → B 拉焦，需进一步定名机身控制 CPU `0x000F5FA4` 主分发表（342 项）中的对焦马达指令码。
