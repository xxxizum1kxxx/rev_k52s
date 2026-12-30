[English](roadmap.md) | 简体中文

# PENTAX K-5 IIs 1.07 逆向工程路线图与完成状态

> 本文件专用于跟踪 PENTAX K-5 IIs（固件 1.07）三核逆向工程各阶段的完成状态与开放线索：FR80 主 SoC（**`1402`** 个已验证符号）+ 富士通 FR `MB91Fxxx` 机身控制 CPU（**`260`** 个已命名地址）+ 富士通 FM3 ARM Cortex-M3 防抖副核（**`63`** 个已命名地址），合计 **`1725` 个已命名地址（按处理器分别去重）**。基于上述逆向成果构建的模块化固件改进（Bug 修复、胶片模拟与视频增强）已独立归口至 [../mods/README.zh-CN.md](../mods/README.zh-CN.md)。

---

## 1. Phase 5：IMX071 传感器模式、单帧/视频画质管线与三核原厂 Bug 全量审计（已完成）

| 编号 | 课题 | 状态 | 关键逆向产出与验证 |
| --- | --- | --- | --- |
| **S1** | IMX071 256 寄存器 SPI、4 通道 PGA、23 行时序与 CIS 缺陷 | **已完成** | [../../notes/imx071-sensor-modes.zh-CN.md](../../notes/imx071-sensor-modes.zh-CN.md)、`tools/inspect_imx071_modes.py`、`--imx071-probe` |
| **S2** | `BayerPreFilter`（Star Eater）、7 级增益链、OB 钳位、过扫描与 B 门/DFS | **已完成** | [../../notes/still-iq-and-raw-pipeline.zh-CN.md](../../notes/still-iq-and-raw-pipeline.zh-CN.md)、`tools/analyze_imx071_raw.py`、11 套零刷机 `SYSPARAM.TXT` 预设（[sysparam-and-raw-diagnostics.zh-CN.md](sysparam-and-raw-diagnostics.zh-CN.md)） |
| **S3** | 18 种 LV/视频读出模式、`LV_MODE` 覆盖与低有效 Clean HDMI | **已完成** | [../../notes/imx071-sensor-modes.zh-CN.md](../../notes/imx071-sensor-modes.zh-CN.md)、`tools/inspect_video_tables.py`（`fps-table`/`hdmi-regs`/`exp-luts`） |
| **S4** | FM3 霍尔精度/RRS/AstroTracer 缺陷、机身 CPU 100 个子命令 与 PRIME II 哈夫曼 | **已完成** | [../../notes/subcpu-arm.zh-CN.md](../../notes/subcpu-arm.zh-CN.md)、[../../notes/firmware-bugs-and-audit.zh-CN.md](../../notes/firmware-bugs-and-audit.zh-CN.md)、`tools/emulate_subcpu.py` |
| **Wave 2.5–3** | `WM8978` 编解码、精确 M-JPEG/Gamma/`SVR-SHR`、DPC/Slice Bulb、SAFOX X `COLOR CORT` 与 47 项 Bug 台账收官 | **已完成** | [../../notes/firmware-bugs-and-audit.zh-CN.md](../../notes/firmware-bugs-and-audit.zh-CN.md)（20 项已在 `mods/bugfix` 修复、21 项 `WONTFIX`、1 项误报勘误、5 项 `INFO`）、`--iq-video-demo` |

---

## 2. Phase 4：Custom Image 三层色彩管线与矩阵逆向（F1–F5，已完成）

| 编号 | 课题 | 状态 | 关键逆向产出与验证 |
| --- | --- | --- | --- |
| **F1** | Custom Image 三层 ISP、MakerNote `0x021A`/`0x021B` 与 `PDCU-MOD` 0 LSB 等价性 | **已完成** | [../../notes/custom-image-and-filmsim.zh-CN.md](../../notes/custom-image-and-filmsim.zh-CN.md)（证实 `0x107AE890` `M[5/6/9/10/11]` 与 `PDCU-MOD` **0 LSB 误差**） |
| **F2** | Q13 参数提取、原厂滑块拟合与 12 宫格 ISP 预览工具 | **已完成** | [../../tools/inspect_custom_image.py](../../tools/inspect_custom_image.py)（`summary`/`matrices`/`curves`/`profiles`/`fit-sliders`/`preview`） |
| **F3** | FrEmulator 12 槽虚拟胶卷仓原生调用链仿真 Harness | **已完成** | [../../mods/filmsim/filmsim.s](../../mods/filmsim/filmsim.s)、[../../tools/fremu/K5FilmSimHarness.java](../../tools/fremu/K5FilmSimHarness.java)（`--filmsim-demo`） |
| **F4** | 应急恢复引导、同版本重刷门禁与 UI OSD DMA 提交点审计 | **已完成** | [../../notes/code-exec-and-patching.zh-CN.md](../../notes/code-exec-and-patching.zh-CN.md)（`0x100F0CA4`、`0x101F7280`、`0x104AF650`） |
| **F5** | 自动化测试与可视化核验 | **已完成** | [../../tests/test_inspect_custom_image.py](../../tests/test_inspect_custom_image.py)、[../../tests/test_build_fw.py](../../tests/test_build_fw.py) |

---

## 3. Phase 3：视频录制与显示管线逆向（V1–V7，已完成）

| 编号 | 课题 | 状态 | 关键逆向产出 |
| --- | --- | --- | --- |
| **V1** | PRIME II M-JPEG 硬件编码、IJG 量化表缩放（`0x10521328`）与 12 项分辨率表 | **已完成** | [../../notes/video-mjpeg-and-limits.zh-CN.md](../../notes/video-mjpeg-and-limits.zh-CN.md)、`tools/inspect_video_tables.py` |
| **V2** | `25 分钟`（`0x0016E360` ms）限时与 `4 GiB − 50 MiB`（`0xFCE00000`）边界（`0x10629B06`） | **已完成** | [../../notes/video-mjpeg-and-limits.zh-CN.md](../../notes/video-mjpeg-and-limits.zh-CN.md) |
| **V3** | LiveView CMOS 读出模式、`lv_raw_dump_movie`（`C:\MOV%04d.RAW`）与 `C:\Pch%04d.raw` | **已完成** | [../../notes/video-sensor-and-raw.zh-CN.md](../../notes/video-sensor-and-raw.zh-CN.md) |
| **V4–V6** | 音频 DMA（`0x5C009000`）、物理分离的 LCD/HDMI DMA（`0x40040000..0x40040C00`）与 `(MovieDigitalFilterParamServer)` | **已完成** | [../../notes/video-audio-hdmi-isp.zh-CN.md](../../notes/video-audio-hdmi-isp.zh-CN.md) |
| **V7** | FrEmulator 视频辅助 HUD PoC（2.35:1 遮幅、斑马纹、峰值对焦、双声道 VU） | **已完成** | `tools/fremu/ml_video_hud_poc.s`、`tools/fremu/K5VideoHudHarness.java`（`--video-hud`） |

---

## 4. Phase 1 & Phase 2 核心逆向基建（除缺外部样本的 P2-6 外均已完成）

- **T1–T6（Phase 2）**：`BOARD TEST`（10–38）硬件 MMIO 映射与全部 50 个 μITRON `INT #0x40` 系统调用（[../../notes/board-test-and-mmio.zh-CN.md](../../notes/board-test-and-mmio.zh-CN.md)）、64 个 C++ 服务类与 55 个 `(DebugMapper)` 字段（[../../notes/telemetry-and-services.zh-CN.md](../../notes/telemetry-and-services.zh-CN.md)）、机身 CPU 分发表与 `KB541ADJ.CSV`/`LENSEEP.LNS`（[../../notes/lens-and-body-ipc.zh-CN.md](../../notes/lens-and-body-ipc.zh-CN.md)）、USB `LMTPClassDriver`/`PtpFileService` 与 `AUTORUN` `0x82` 根因（[../../notes/usb-vendor-protocol.zh-CN.md](../../notes/usb-vendor-protocol.zh-CN.md)、[../../notes/autorun.zh-CN.md](../../notes/autorun.zh-CN.md)）、`903×21` 字符串表与 `955/955` Stage-1 Zero-RLE 精灵（[../../notes/ui-assets-and-strings.zh-CN.md](../../notes/ui-assets-and-strings.zh-CN.md)、`tools/dump_ui_assets.py`）以及 FR80 符号化微汇编器（`tools/fr80_asm.py`、`--menu-demo`）。
- [主核调度实验](../../notes/rtos-scheduling.zh-CN.md) 从复位跑到 60 个工作任务，验证镜头校正作业的邮箱、事件标志和设备中断。
- [静态拍摄联调](../../notes/still-capture.zh-CN.md)核对设置和报告的采集时机、RAW 完成中断，以及 PEF 的 162 项和 DNG 的 204 项文件头记录。
- [间隔拍摄](../../notes/interval-shooting.zh-CN.md)与[时钟测试](../../notes/rtc-calendar.zh-CN.md)覆盖跨日等待、张数回传和日期保存失败。
- [多重曝光](../../notes/multi-exposure.zh-CN.md)追踪菜单张数、机身倒数、RAW 合成系数和中途停止后的显影。
- [JPEG 长度反馈](../../notes/jpeg-feedback.zh-CN.md)核对两套量化表、质量下溢、编码重试和介质状态检查。
- **P0-1..P2-5（Phase 1）**：机身 CPU Ghidra/FrEmulator 复位（`--body-cpu`）、OSD `24×48` 字库引擎（`--osd-demo`）、`TBR @ 0x10001C00`（`--boot-probe`）、`0x10100000` UI 资源头（`tools/inspect_blob_101.py`）与 USB `PC VENDOR` 处理表。
- **P2-6（阻塞：缺本地样本）**：K-5 1.16（`k5_v116m.zip`）跨代符号移植（待本地存放 `k5_v116m.zip` 后运行 `tools/port_names.py`）。

---

## 5. 剩余开放逆向方向

1. **K-5 1.16 跨代移植（P2-6）**：本地导入 `k5_v116m.zip` 后执行 `tools/port_names.py`。
2. **实机台架测量项**：`WM8978` 从机 48 kHz 对应的 `0x5C009000/04` 分频位（需示波器/逻辑分析仪；`1080p30 / YUV 4:2:2 / 48p` 的 PRIME II 与 SDHC 吞吐极限、`WM8978` 手动 PGA + `R0x2F/30=0x100` ALC-OFF、`LV_SVR_SHR_SETTING` IMX071 硅片边界与 `AUTORUN.541` 无数据线 `boot_class` 路径均已**完成实机验证**，详见 [video-mjpeg-and-limits.zh-CN.md](../../notes/video-mjpeg-and-limits.zh-CN.md)、[video-audio-hdmi-isp.zh-CN.md](../../notes/video-audio-hdmi-isp.zh-CN.md)、[video-sensor-and-raw.zh-CN.md](../../notes/video-sensor-and-raw.zh-CN.md) 与 [autorun.zh-CN.md](../../notes/autorun.zh-CN.md)）。
3. **机身 CPU 底层驱动**　核对螺杆、SDM、光圈拨杆和快门的实际波形，追踪真实快门信号如何触发间隔拍摄和多重曝光计数。
4. [静态 RAW 封装](../../notes/still-raw-storage.zh-CN.md)已验证 PEF/DNG 目录、状态 1 的回退路径和 MakerNote 偏移。[镜头校正](../../notes/lens-correction.zh-CN.md)已从机身参数追至 FR80 网格及中断回调。后续可用相机生成的文件核对编码条带和镜头参数，并确认回退触发条件及实际插值结果。
