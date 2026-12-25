[English](iq-video-enhancement-guide.md) | 简体中文

# 单帧画质、视频画质与原厂 Bug 修复增强指南（K-5 IIs 1.07）

> **安全声明**：全部 11 套 `SYSPARAM.TXT` 预设均为 **免刷机（Zero-Flash）**（删文件或拔卡即 100% 恢复原厂）。`tools/build_iq_video_fw.py` 仅做离线打包且对 `fw/` 严格只读。在完成 Stage S0 全量备份（`KB541CPU.BIN`、`KB541DSP.BIN`、`KB541.ADJ`、`KB541CPU.ADJ`、`KB541CAM.LOG`）并确保满电之前，切勿向实机刷入任何修改映像。

## 1. 免刷机 `SYSPARAM.TXT` 预设套件（11 套已通过 FrEmulator 仿真）

[../tools/make_sysparam.py](../tools/make_sysparam.py) 中全部 11 套预设均已通过真实 FR80 `SysParam_load`（`0x104A5ED2`）仿真验真（`ret=1`），**不含任何 `calib-dangerous` 键或 `LIVEVIEW_TEMPERATURE_FREE`**。

| 预设名 | 键值 | 核心作用与适用场景 |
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

## 2. 离线 DNG / RAW / VFPND 画质验收（`tools/analyze_imx071_raw.py`）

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

## 3. 离线分阶段固件打包器（`tools/build_iq_video_fw.py`）

与现有 `FilmSim` 完全隔离共存（严格保护 `0x7CD800..0x7CEFFF` 为 0 字节差异；新增强洞穴位于 **`0x107CF000..0x107D1FFF`**，SRAM **`0x6A017900`**）：

```bash
python3 tools/build_iq_video_fw.py build --stage s0-stock --out /tmp/iqv_s0.bin
python3 tools/build_iq_video_fw.py build --stage s1-bugfix-trueraw --out /tmp/iqv_s1.bin
python3 tools/build_iq_video_fw.py build --stage s1-bugfix-trueraw --unlock-1080p30 --enable-422 --out /tmp/iqv_s1_vid.bin
python3 tools/build_iq_video_fw.py build --stage s2-iq-video-cave --out /tmp/iqv_s2.bin
```

`s1-bugfix-trueraw` 仅修改 **20 字节**（修复 Bug S1-B1/B2/B3/B5、S3-B1、可选 True-RAW 旁路、低电平有效 Clean HDMI `0x400408C0` 与 `0x9FFFEC` 零字和校验）。叠加 **`--unlock-1080p30`**（+4 B，将 `1080p25` 槽位替换为原生 `TimingMgr Row 4 30.00 fps`）与 **`--enable-422`**（+8 B，零额外内存激活已预分配的 `4:2:2` 缓冲池与硬件缩放/JPEG 编码）仅增加 **12 字节**。

## 4. 技术详述索引

- [../notes/imx071-sensor-modes.zh-CN.md](../notes/imx071-sensor-modes.zh-CN.md) — IMX071 256 寄存器映射、PGA 公式、23 行时序与 18 种 LV 模式
- [../notes/still-iq-and-raw-pipeline.zh-CN.md](../notes/still-iq-and-raw-pipeline.zh-CN.md) — `BayerPreFilter` 矩阵、7 级增益链、OB 钳位、过扫描、B 门/DFS 与 JPEG
- [../notes/firmware-bugs-and-audit.zh-CN.md](../notes/firmware-bugs-and-audit.zh-CN.md) — 三核 25+ 项已证实 Bug 审计与修复表
- [../notes/subcpu-arm.zh-CN.md](../notes/subcpu-arm.zh-CN.md) — FM3 霍尔精度 `0.932/0.921 µm/LSB`、像素位移 RRS 与 AstroTracer `−0.2731%` 太阳日 Bug
- [../notes/video-mjpeg-and-limits.zh-CN.md](../notes/video-mjpeg-and-limits.zh-CN.md) — 精确 M-JPEG 码率表（`1080p25 ★★★ = 82.46 Mbps`）、4:2:0 硬编码与真实 1D Gamma/色调曲线库
- [../notes/video-audio-hdmi-isp.zh-CN.md](../notes/video-audio-hdmi-isp.zh-CN.md) — Wolfson `WM8978` 音频编解码器（`R0x20` ALC、`R0x2D/2E` 手动增益、`48 kHz`）与低有效 Clean HDMI
- [../notes/video-sensor-and-raw.zh-CN.md](../notes/video-sensor-and-raw.zh-CN.md) — IMX071 `SVR`/`SHR` 公式与快门角度表（`1080p25 1/50s = (0,1000)`）
