[English](sysparam-and-raw-diagnostics.md) | 简体中文

# 免刷机 `SYSPARAM.TXT` 预设与离线 RAW 画质诊断指南（K-5 IIs 1.07）

> **零刷机保证**：本指南中的全部预设均仅通过 SD 卡上的 `SYSPARAM.TXT` 在开启 `DEBUG_MODE` 时生效（前置方法见 [debug-mode-guide.zh-CN.md](debug-mode-guide.zh-CN.md)）。删除 `SYSPARAM.TXT` 或拔出 SD 卡即 100% 恢复原厂行为，不修改任何固件字节。

## 1. 经 FrEmulator 仿真的 `SYSPARAM.TXT` 预设套件（11 套）

[../../tools/make_sysparam.py](../../tools/make_sysparam.py) 中全部 11 套预设均已通过真实 FR80 `SysParam_load`（`0x104A5ED2`）仿真验真（`ret=1`），**不含任何 `calib-dangerous` 键或 `LIVEVIEW_TEMPERATURE_FREE`**。

| 预设名 | 键值 | 核心诊断与管线作用 |
| --- | --- | --- |
| `laptime` | `[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@` | 连拍快门间隔诊断（显示安全） |
| `true-raw-astro` | `DISABLE_BAYER_ALL_FILTER=1`, `DISABLE_CIS_GAIN_DOWN=1`, `DISABLE_BULB_ALG=1` | 消除 ISO > 1600 强制 RAW 涂抹（`BayerPreFilter`）、关闭热降增益、保障 B 门严格线性 |
| `pure-diag-raw` | `DISABLE_BAYER_ALL_FILTER=1`, `DISABLE_V_SHADING_CORR=1`, `DISABLE_CIS_GAIN_DOWN=1`, `ENABLE_SET_FLAVOR_OFFSET=1,0`, `ENABLE_SET_ADDTIONAL_OB=1,0`, `SET_STILL_CLAMP_LEVEL=1,64` | 最纯净诊断 RAW 基准（固定 64 ADU 钳位） |
| `overscan-full` | `CAPTURE_ALL_PIXEL=1` | 解锁 **`5056 × 3346`** 全像素过扫描（含 Virtual Dummy 与 Optical Black 暗区）。*切勿与 `CAPTURE_ALL_PIXEL_V` 或 `ENABLE_STILL_WINDOW_MODE` 混用（Bug S2-B2/B4）。* |
| `dfs-fast-50` | `ENABLE_DARK_FRAME_TV_RATIO=1,50` | 长曝暗场扣除时长设为 **50%**（原厂默认 **70%**） |
| `fine-sharpness` | `FORCE_FINE_SHARPNESS=1` | 强制开启 JPEG 精细锐度（`R8+0x48 = 1`） |
| `analog-pure-iso` | `DIS_ISO_ADJ_GAIN=1`, `DIS_RGB_ADJ_GAIN=1`, `DISABLE_BAYER_ALL_FILTER=1` | 去除数字 ISO/RGB 微调缩放（消除直方图梳状断层） |
| `lv-hful-1to1` | `LV_MODE=1,2` | LiveView 强制切换 **`0x11`（`HFul 4860×1072`）** 水平 1:1 全读出 |
| `lv-hbin-2to1` | `LV_MODE=1,3` | LiveView 强制切换 **`0x10`（`2:1 HBin 2432×912`）**（水平分辨率高于原厂 `1620×912`） |
| `lv-9mix-night` | `LV_MODE=1,0` | LiveView 强制切换 **`0x0A`（`9Mix 512×448`）** 3×3 像素合并暗光取景 |
| `lv-manual-phase` | `ENABLE_PHASE_CTL_GUI=1`, `KILL_LV_AE=1,10000,8192`, `LV_INTEG_TIME=1,40000` | 锁定 LV AE 并指定 1/25 s 积分时间（需 DebugMode slot 3） |

写入并仿真校验：

```bash
python3 tools/make_sysparam.py write "<SD_ROOT>" --preset true-raw-astro
python3 tools/make_sysparam.py check "<SD_ROOT>/SYSPARAM.TXT" --emulate
```

## 2. 离线 DNG / RAW / VFPND 画质诊断（`tools/analyze_imx071_raw.py`）

纯 Python 标准库对比原厂与 `SYSPARAM.TXT` 调优后的暗场或高感 DNG：

```bash
python3 tools/analyze_imx071_raw.py analyze baseline.dng
python3 tools/analyze_imx071_raw.py compare baseline.dng tuned.dng
python3 tools/analyze_imx071_raw.py vfpn VFPND.csv
```

关键判定指标：
- `bayer_nr_suspected`：`True -> False`（`lag2_corr` 降至 `0` 附近）证实高感 RAW 空间涂抹已消除；
- `black_clipping_suspected`：`True -> False` 证实负噪声截断消失；
- `combing_suspected`：`True -> False` 证实数字增益梳状断层消除；
- `overscan_unlocked == True` 证实已成功导出 `5056 × 3346` 含顶部虚拟/暗区数据。

## 3. 对应逆向分析笔记

- [../../notes/sysparam.zh-CN.md](../../notes/sysparam.zh-CN.md) — 全部 93 个 `SYSPARAM.TXT` 键表、getter 跳转表与消费方
- [../../notes/imx071-sensor-modes.zh-CN.md](../../notes/imx071-sensor-modes.zh-CN.md) — IMX071 256 寄存器映射、PGA 公式、23 行时序与 18 种 LV 模式
- [../../notes/still-iq-and-raw-pipeline.zh-CN.md](../../notes/still-iq-and-raw-pipeline.zh-CN.md) — `BayerPreFilter` 矩阵、7 级增益链、OB 钳位、过扫描、B 门/DFS 与 JPEG
- [../../notes/video-mjpeg-and-limits.zh-CN.md](../../notes/video-mjpeg-and-limits.zh-CN.md) — M-JPEG 码率表（`1080p25 ★★★ = 82.46 Mbps`）、`4:2:0`/`4:2:2` 缓冲池与 1D Gamma/色调曲线库
- [../../notes/video-audio-hdmi-isp.zh-CN.md](../../notes/video-audio-hdmi-isp.zh-CN.md) — Wolfson `WM8978` 音频编解码器与低有效 Clean HDMI DMA 寄存器
- [../../notes/video-sensor-and-raw.zh-CN.md](../../notes/video-sensor-and-raw.zh-CN.md) — IMX071 `SVR`/`SHR` 公式、快门角度表与 `C:\MOV%04d.RAW`
