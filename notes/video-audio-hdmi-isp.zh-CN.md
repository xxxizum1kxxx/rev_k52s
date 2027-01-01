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

`(ContrastAfService)`（`0x106389E2..0x10638CA2`）、`(ContrastAfDetection)`（`0x1063DBA2`）、`(TrackObjectPipeService)`（`0x106378BC`）与 `(FaceDetectPipeService)`（`0x106406C6`）已提供完整的 Live View 反差对焦评分与目标跟踪；镜头对焦马达指令经 FR80 → 机身控制 CPU IPC 下发（[lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md)）。要落地平滑 A → B 拉焦，需进一步定名机身控制 CPU `0x000F5FA4` 镜头分发表（连续 342 个指针中的前 64 项）中的对焦马达指令码。

## 5. Wave 2.5 更新：Wolfson `WM8978` 音频编解码器与低有效 Clean HDMI

- **外置音频编解码芯片已破译（`0x106A7E32`，虚表 `0x107C4CE0`）**：58 个影子寄存器（`0x00..0x39`），16 位串行帧 `(reg << 9) | (val & 0x1FF)`（`0x106AA9F8`），与 **Wolfson `WM8978` 系列**逐位吻合：
  - **AGC/ALC（`R0x20`）**：`b[8:7]` = `ALCSEL`（`0x038` = **关闭 / 手动**、`0x138` = 仅左声道、`0x1B8` = L+R）。
  - **手动麦克风 PGA（`R0x2D`/`R0x2E`）**：`-12..+35.25 dB`（`0.75 dB/LSB`；原厂录影 `0x198` = `+6 dB`，测试 `0x1B3` = `+26.25 dB`）。**实机验证 Boost 混音通路要求（`R0x2F`/`R0x30`）**：全手动档必须与原厂初始化（`0x106A9CA6`）一致保持 `PGABOOSTL/R = 0x100` 常通；若写 `0x000` 会物理断开麦克风 PGA 到 ADC Boost Mixer 的通路（实测跌至 `-91.2..-60.9 dBFS`）。保持 `R0x20 = 0x038`（ALC OFF）+ `R0x2F/30 = 0x100` + 手动 `R0x2D/2E`（`0x190..0x1B8`）实拍 32 kHz PCM 测得 **`-17.99 dBFS RMS`（峰值 `-3.11 dBFS`）** 与 **`-28.32 dBFS RMS`（底噪 `-51.84 dBFS`）**，`0.0 ms` 音画零漂移且无 AGC 呼吸感。
  - **HPF / 防风切低切（`R0x0E`）**：原厂录影 RMW `|= 0x1D0`（`HPFEN=1, HPFAPP=1, HPFCUT=101`）。
  - **编解码器原生支持 48 kHz（`0x106A812A`，跳转表 `0x107C4DC0`）**：`idx 0 = 48 kHz (R0x07=0x001)`、`idx 1 = 32 kHz (0x003，原厂默认)`。芯片工作在从机模式（`R0x06=0x000`），启用完整 48 kHz 录影音轨仍需同步匹配 SoC I2S MCLK/BCLK（`12.288 MHz`）。
- **Clean HDMI 极性勘误（FrEmulator 实测验证）**：`lcd_dma_enable_osd`（`0x1069CA0E` → `0x400400C0`）与 `hdmi_alpha_enable`（`0x1069F1D4` → `0x400408C0`）均为**低有效（active-low）**（`R5=1` 写 **`0x0000` = 开启**；`R5=0` 写 **`0x8000` = 关闭 / Clean HDMI**）。4 处精确调用点：`0x104A9620`、`0x104ABC72`、`0x104AEE12`、`0x104AF078`。详见 `tools/inspect_video_tables.py hdmi-regs` / `wm8978-audio`。

## 6. Wave 3 SoC I2S 时钟树与动态 AVI `auds`/`strf`

- **不存在 `0x4000xxxx` 音频时钟寄存器**：`AudioMgr`、`AudioService` 与 `WM8978` 仅访问片上外设 **`0x5C009000`**（`audio_mgr_ctor @ 0x10621814`，中断 `0x106833DC`）。候选时钟/格式寄存器为 `0x5C009000 = 0x4600`（`0x106214CE` + `0x106214DE`）和 `0x5C009004 = 0x0005`（`0x106214BC → 0x10621BE2`）。精确 `8.192 → 12.288 MHz` 分频位（或改用 `WM8978` 内部 PLL 主机模式 `R0x06/R0x24..27`）需实机示波探测确认。
- **AVI `auds`/`strf` 头部写入 100% 动态化**（`0x1062874C..D2`、`0x10628D00..DB0`）。切换 `48 kHz` 需同步更新 `0x7D00`/`0xFA00`/`0x1F400` 常量（含 `0x1063E978`、`0x1063EA04` 与 `AudioService` 环形缓冲 `0x1F400 B` @ `0x1063E856`、`0x1063EC34`、`0x1063F516`、`0x1063F534`，避免缓冲时长由 `1.0 s` 缩至 `0.667 s`）。
