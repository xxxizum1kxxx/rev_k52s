# PENTAX K-5 IIs 1.07 逆向路线图与完成状态（`followup_roadmap.md`）

> 本文件跟踪 **早期 → 中期 Magic Lantern 成熟度** 各阶段逆向课题的执行状态。Phase 1（除外部样本阻塞的 **P2-6** 外）、Phase 2（**T1–T6**）、Phase 3（**V1–V7**）、Phase 4（**F1–F5**）与 **Phase 5：IMX071 传感器隐藏模式、单帧/视频画质与三核原厂 Bug 深度挖掘（S1–S4 + Wave 2.5 + Wave 3 W3A–W3D）** 均已完成并通过静态/仿真器/自动化测试验证。三核累计唯一已验证符号：**`989` 个**（FR80 **`804`** + 机身控制 CPU **`128`** + FM3 副核 **`57`**）。

---

## 负一、Phase 5：IMX071 隐藏模式、单帧/视频画质与三核 Bug 深度挖掘（已完成）

| 编号 | 课题 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- |
| **S1** | IMX071 256 寄存器 SPI、4 通道 PGA、23 行时序与 9 项 Bug | **已完成** | [notes/imx071-sensor-modes.zh-CN.md](notes/imx071-sensor-modes.zh-CN.md)、`tools/inspect_imx071_modes.py`、`--imx071-probe`（复现 S1-B1 越界覆写与 4 通道 PGA） |
| **S2** | `BayerPreFilter`（Star Eater）、7 级增益链、OB 钳位、过扫描与 B 门/DFS | **已完成** | [notes/still-iq-and-raw-pipeline.zh-CN.md](notes/still-iq-and-raw-pipeline.zh-CN.md)、`tools/analyze_imx071_raw.py`、11 套安全 `SYSPARAM.TXT` 预设（[docs/iq-video-enhancement-guide.zh-CN.md](docs/iq-video-enhancement-guide.zh-CN.md)） |
| **S3** | 18 种 LV/视频模式、`LV_MODE` 覆盖、低有效 Clean HDMI 与 4 项 Bug | **已完成** | [notes/imx071-sensor-modes.zh-CN.md](notes/imx071-sensor-modes.zh-CN.md)、`tools/inspect_video_tables.py`（`fps-table`/`hdmi-regs`/`exp-luts`），实测证实 `0x400408C0` 低有效极性 |
| **S4** | FM3 霍尔精度/RRS/AstroTracer Bug、Body-CPU 62 包装与 PRIME II 哈夫曼 | **已完成** | [notes/subcpu-arm.zh-CN.md](notes/subcpu-arm.zh-CN.md)、[notes/firmware-bugs-and-audit.zh-CN.md](notes/firmware-bugs-and-audit.zh-CN.md)、`emulate_subcpu.py` `probe_astro_constants()`、15/15 哈夫曼表验证 |
| **Wave 2.5** | `WM8978` 音频编解码、精确 M-JPEG 码率/Gamma、`SVR/SHR` 公式与 SAFOX X | **已完成** | [notes/video-mjpeg-and-limits.zh-CN.md](notes/video-mjpeg-and-limits.zh-CN.md)、[notes/video-audio-hdmi-isp.zh-CN.md](notes/video-audio-hdmi-isp.zh-CN.md)、[notes/video-sensor-and-raw.zh-CN.md](notes/video-sensor-and-raw.zh-CN.md)、`tools/build_iq_video_fw.py`、`--iq-video-demo` |
| **Wave 3 (W3A–D)** | DPC/Slice Bulb、**`1080p30` (4 B) / `4:2:2` (8 B)**、镜头矫正/HDR/D-Range 与双向 IPC/`COLOR CORT` | **已完成** | 新增 20 项 Bug（总计 **46 项**）；`--unlock-1080p30` & `--enable-422` 集成至 `tools/build_iq_video_fw.py`；解出 Body-CPU `0x000E5EE6` `COLOR CORT` 与 15 符号 PRIME II 哈夫曼表 |

---

## 零、Phase 4：Custom Image 胶片模拟与 Pentax Limited 虚拟胶卷仓（F1–F5，已完成）

| 编号 | 课题 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- |
| **F1** | Custom Image 三层 ISP、MakerNote `0x021A`/`0x021B` 与 `PDCU-MOD` 等价性 | **已完成** | [notes/custom-image-and-filmsim.zh-CN.md](notes/custom-image-and-filmsim.zh-CN.md)：证实 `0x107AE890` `M[5/6/9/10/11]` 与 `PDCU-MOD` KF `R_style` **0 LSB 误差**，解开 `#9..#17` 黑白滤镜阵与 `0x021A` `390 B` 填充之谜；新增 23 个 FR80 符号 |
| **F2** | Q13 参数提取、原厂滑块拟合与 12 宫格 ISP 预览工具 | **已完成** | [tools/inspect_custom_image.py](tools/inspect_custom_image.py)：`summary`/`matrices`/`curves`/`profiles`/`fit-sliders`/`preview`（纯标准库 PNG 渲染 12 宫格色卡与渐变对比图，已人工目视核验） |
| **F3** | FrEmulator 12 槽虚拟胶卷仓全交互 PoC | **已完成** | [tools/fremu/ml_filmsim_poc.s](tools/fremu/ml_filmsim_poc.s)、[tools/fremu/K5FilmSimHarness.java](tools/fremu/K5FilmSimHarness.java)（`--filmsim-demo`）：`1,904 B @ 0x107CD800` + 状态 `@ 0x6A017800`，通过 `ERASE` 唤出、`4WD` 模态吞噬（`standby=1`/`modal=0`）、`MUTED`/`GLOBAL` 挂载、`0x104EAE70` 实算 `KYUSHU`（`pdcuDiff=1 LSB`）与 `SWS` 半按快门瞬时逃生，三页 PNG 已目视核验 |
| **F4** | 实机刷入、应急恢复引导与 UI 线程 OSD 挂载点审计 | **已完成** | [notes/code-exec-and-patching.zh-CN.md](notes/code-exec-and-patching.zh-CN.md)：审计 `boot_recovery_updater`（`0x100F0CA4`）、`fwup_version_check`（`0x101F7280`，确认放行 `1.07 → 1.07` 同版本重刷）、`lcd_dma_set_osd_addr` 唯一调用点 `0x104AF650` 及 `KB541.USR`/`PC VENDOR` |
| **F5** | 自动化测试、双语索引与可视化核验 | **已完成** | [tests/test_inspect_custom_image.py](tests/test_inspect_custom_image.py)（含合成测试、真固件 `PDCU-MOD` 0 LSB 断言与 `--filmsim-demo` 集成测试） |

---

## 一、Phase 3：视频录制增强完成度总表（V1–V7，已完成）

> **客观硬件边界**：K-5 IIs 基于 **Sony IMX071 16MP CMOS + PRIME II（FR80）硬件 M-JPEG（`MJPG`）编码引擎**（OpenDML AVI 封装），**无硬件 H.264/AVC 编码器**；1080p25 / 720p30 受限于 `ESensorMode`（`0:HBin` / `1:HFul` / `2:9Mix`）与 SDHC 写入吞吐。所有分析与 PoC 均只在本地只读固件 + FrEmulator 内存中运行。
>
> **已排除误报**：`0x10796BB0`（`1500`）与 `0x1077695C`（`45000`）属于阶梯查找表而非 25 分钟录影上限；`0x10520000..0x10528000` 为中层编解码服务，底层 `0x400xxxxx` MMIO 驱动位于 `0x1069xxxx`；`0x1062B1E2` 实为 `align16`。

| 编号 | 课题 | 波次 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- | --- |
| **V1** | M-JPEG 硬件编码、码率上限与自定义量化表 | Wave 1 | **已完成** | [notes/video-mjpeg-and-limits.zh-CN.md](notes/video-mjpeg-and-limits.zh-CN.md)：还原 `0x10521328` IJG 缩放公式（`Q×100`）、`0x1078E2B8/F8` Luma/Chroma 量化表、`0x1078E436` DHT AC 表、12 项分辨率表 `0x107813EC`、`1920×1088` MCU 对齐尺寸与 PRIME II `0x40030000`/`0x40150000` MMIO |
| **V2** | 解除 25 分钟限时、4 GB 上限、过热与自动续录 | Wave 1 | **已完成** | [notes/video-mjpeg-and-limits.zh-CN.md](notes/video-mjpeg-and-limits.zh-CN.md)：定位真实 **`0x0016E360` ms（25 min）** 上限（`0x1062C028` / `0x1062C328`）、**`0xFCE00000`（4 GiB − 50 MiB）** 检查函数 `0x10629B06`、`0xDBC00` 暂存缓冲（`0x1062C108`）、`movie_lv_event_log`（`0x10420764`）与 `LIVEVIEW_TEMPERATURE_FREE` |
| **V3** | LiveView/CMOS 曝光、帧率时序、裁切与 `C:\MOV%04d.RAW` | Wave 2 | **已完成** | [notes/video-sensor-and-raw.zh-CN.md](notes/video-sensor-and-raw.zh-CN.md)：还原 `lv_raw_dump_movie`（`0x10552BDE`，环形缓冲 `obj+0x138C`）与 `lv_raw_dump_pch`（`0x10552AFE`）、`lv_cis_config_lookup/mode_apply`、`ESensorMode`/`[Zoom]` 与 10 项 LV/曝光 `SYSPARAM` 钩子 |
| **V4** | 音频链路、手动麦克风增益、AGC 与 VU 数据源 | Wave 3 | **已完成** | [notes/video-audio-hdmi-isp.zh-CN.md](notes/video-audio-hdmi-isp.zh-CN.md)：还原 `audio_mgr_ctor`（`0x106217F8`）、Audio RAM `0x5C009000` DMA 描述符、8 个片上寄存器 setter 与 12 处 RMW 清位掩码 |
| **V5** | LCD / HDMI 显示 DMA 与 Clean HDMI | Wave 3 | **已完成** | [notes/video-audio-hdmi-isp.zh-CN.md](notes/video-audio-hdmi-isp.zh-CN.md)：映射 **127** 个 `0x40040000..0x40040C00` 寄存器，证实机身 LCD `[Y/Cb/Cr/Ab]` 与外接 HDMI DMA 寄存器组物理分离，具备 Clean HDMI 架构可行性 |
| **V6** | 视频色彩管线、Flat/Log 曲线与实时滤镜 | Wave 3 | **已完成** | [notes/video-audio-hdmi-isp.zh-CN.md](notes/video-audio-hdmi-isp.zh-CN.md)：定位 `(MovieDigitalFilterParamServer)`（`0x106BAB54`、`0x12FC`/`0x430` 缓冲）及 `DISABLE_ALL_NR`/`DIS_ISO_ADJ_GAIN`/`DIS_RGB_ADJ_GAIN` |
| **V7** | FrEmulator 视频辅助 HUD PoC 与 Rack Focus 评估 | Wave 4 | **已完成** | [tools/fremu/ml_video_hud_poc.s](tools/fremu/ml_video_hud_poc.s)、[tools/fremu/K5VideoHudHarness.java](tools/fremu/K5VideoHudHarness.java)（`tools/fremu/build.sh --video-hud`）：`596 B @ 0x107CD400` 纯内存执行 `1,700,083` 周期渲染 2.35:1 遮幅、Zebra、Focus Peaking、双声道 VU 与原厂字体 HUD（已人工目视核验 PNG） |

**Phase 3 已落地工具与符号更新**：
- [tools/inspect_video_tables.py](tools/inspect_video_tables.py) + [tests/test_inspect_video_tables.py](tests/test_inspect_video_tables.py)（子命令：`summary`、`resolutions`、`qtables`、`avi-templates`、`audio-regs`、`bitrate-budget`）。
- [tools/names.tsv](tools/names.tsv) + [tools/gen_stubs.py](tools/gen_stubs.py) → [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)（扩至 **`565`** FR80 符号；三核共 **`703`** 个）。

---

## 二、Phase 2 课题完成度总表（T1–T6，已完成）

| 编号 | 课题 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- |
| **T1** | `BOARD TEST`（10–38）硬件 MMIO 罗塞塔石碑与完整 μITRON 4.0 定名 | **已完成** | [notes/board-test-and-mmio.zh-CN.md](notes/board-test-and-mmio.zh-CN.md)：映射全部 28 项板级自检（RTC、SD、SDRAM Ch0/Ch1、Flash、CPU Port、DPU、Audio IC、SRIC/FM3、AFE、O300/SDLED、FLASH INIT、CPU ADJ INIT）、全部 **50** 个 `INT #0x40` 内核入口与 **28** 个 `acre_tsk` 动态任务创建点；已同步 `notes/mmio-and-interrupts.*` 与 `notes/rtos-and-boot.*` |
| **T2** | `(DebugMapper)` AE/AF/镜头遥测、64 个 C++ 服务类与 Movie/AVI/LiveView 管线 | **已完成** | [notes/telemetry-and-services.zh-CN.md](notes/telemetry-and-services.zh-CN.md)：完整编目命名内存池分配器 `0x1062E686`（306 处调用）、**64** 个带括号 C++ 服务标签、全部 **55** 个 `DebugMapper` 遥测字段与 `ENABLE_SR_EVALUATION`（`C:\SR%04d.bin`）；`notes/imaging-and-liveview.*` 补充 OpenDML **M-JPEG（`MJPG`）** AVI 复用器与 `C:\MOV%04d.RAW` |
| **T3** | 机身控制 CPU 真实分发表、K 卡口镜头协议与 `KB541ADJ.CSV` 格式 | **已完成** | [notes/lens-and-body-ipc.zh-CN.md](notes/lens-and-body-ipc.zh-CN.md)、`K5BodyCpuHarness --disasm` 勘误 `0x000EC658` 并定位真实序言分发表（`0x000EF0B0`、`0x000F0B0C`、`0x000F5FA4` 342 项等）、还原 `KB541ADJ.CSV`/`TST.CSV` 与 `LENSEEP.LNS`/`BACKUP.LNS`/`LENSCPU.bin`/O-GPS1 协议；`notes/bodycpu-names.tsv` 扩至 **`93`** 符号 |
| **T4** | USB 传输层（`CUsbDeviceProtocolFactory` / PTP）与 `AUTORUN.541` `0x82` 解锁路径 | **已完成** | 解开 `AutorunSlot20_init` 间接引用 **`*(settings_c + 0x08)`** 及开机同步函数 `0x105E7D76`（`0x1079B4FC`/`0x1079B50C`），证明仅 **`boot_class == 2`** 同时满足双层门禁（`field 0 == 1`, `field 2 == 3`）；补全 `LMTPClassDriver`、`CUsbDeviceProtocolFactory`、`PtpFileService`（`0xDBC00`）并更新 `notes/autorun.*` 与 `notes/usb-vendor-protocol.*` |
| **T5** | UI 精灵两级管线（软件 Zero-RLE + PRIME II 硬件解码）与 903×21 多语言字符串解码器 | **已完成** | [tools/dump_ui_assets.py](tools/dump_ui_assets.py)、[tests/test_dump_ui_assets.py](tests/test_dump_ui_assets.py)、[notes/ui-assets-and-strings.zh-CN.md](notes/ui-assets-and-strings.zh-CN.md)：`903×21` 字符串表解码验证；Table 0（`798/798`）与 Table 1（`157/157`）共 **`955/955`** 精灵 Stage-1 Zero-RLE 100% 匹配，并定位 Stage-2 **PRIME II 硬件编解码器 @ `0x40090000`** |
| **T6** | FR80 符号化微汇编器与多页交互式 ML OSD 菜单 PoC | **已完成** | [tools/fr80_asm.py](tools/fr80_asm.py)、[tests/test_fr80_asm.py](tests/test_fr80_asm.py)、[tools/fremu/ml_menu_poc.s](tools/fremu/ml_menu_poc.s)、[tools/fremu/K5MenuDemoHarness.java](tools/fremu/K5MenuDemoHarness.java)（`tools/fremu/build.sh --menu-demo`）：`508 B @ 0x107CD000` 纯内存运行，响应 `key_is_pressed`（`4WR`/`4WD`）并用原厂 `sprintf` + `osd_draw_string` 渲染两页 PNG（已人工目视核验，`pixelDiff=32838`） |

---

## 三、Phase 1 归档完成度（P0-1..P2-6）

| 编号 | 课题 | 状态 | 关键产出 |
| --- | --- | --- | --- |
| **P0-1** | 机身控制 CPU FR（`KB541CPU.BIN`）Ghidra 分析与 FrEmulator 复位 | **已完成** | `tools/pentax_fw.py`（`extract-body`）、`ghidra/K5IIs_BodyCPU.gpr`、`notes/bodycpu-fr.*`、`K5BodyCpuHarness.java` |
| **P0-2** | OSD / VRAM 帧缓冲与 `24×48` 字库 HUD PNG PoC | **已完成** | `notes/osd-and-vram.*`、`K5OsdRenderHarness.java`（`--osd-demo`） |
| **P1-3** | FR80 `TBR @ 0x10001C00`、μITRON 对象池与复位探测 | **已完成** | `notes/mmio-and-interrupts.*`、`K5BootProbeHarness.java`（`--boot-probe`） |
| **P1-4** | `0x10100000` 定性与成像 / LiveView 锚点 | **已完成** | `tools/inspect_blob_101.py`、`tests/test_inspect_blob_101.py`、`notes/imaging-and-liveview.*` |
| **P2-5** | USB `PC VENDOR` 协议（`0x105CDCDE`）与 `AUTORUN` 状态管理器 | **已完成** | `notes/usb-vendor-protocol.*` |
| **P2-6** | K-5 1.16（`k5_v116m.zip`）跨代符号移植 | **阻塞（缺本地样本）** | 本地 `fw/` 与 `~/Downloads/` 未存放官方 `k5_v116m.zip` |

---

## 四、已落地符号表与核心工具

- FR80 符号与 C 桩头文件：[tools/names.tsv](tools/names.tsv) → [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)（**`804`** 个已验证符号）。
- 机身控制 CPU 符号表：[notes/bodycpu-names.tsv](notes/bodycpu-names.tsv)（**`128`** 个唯一符号）。
- FM3 副核符号表：[notes/subcpu-names.tsv](notes/subcpu-names.tsv)（**`57`** 个唯一符号）。
- 全套 FrEmulator 验证模式：`tools/fremu/build.sh` 支持 `--sysparam`、`--autorun --probe-handshake`、`--hook-demo`、`--osd-demo`、`--body-cpu`、`--boot-probe`、`--menu-demo`、`--video-hud`、`--filmsim-demo`、`--imx071-probe`、`--iq-video-demo`。

---

## 五、后续开放方向

1. **K-5 1.16 跨代移植（P2-6）**：本地导入 `k5_v116m.zip` 后，执行 `tools/port_names.py` 移植 FR80 符号。
2. **仅剩需实机硬件验证项**：`WM8978` 从机 48 kHz 对应的 `0x5C009000/04` 分频位（或内部 PLL 主机模式）、`--unlock-1080p30` 与 `--enable-422` 实拍 `SOF0`/`SDHC` 吞吐、`LV_SVR_SHR_SETTING` 下 `SHR=V_fw` 与 `SHR=0` 边界、11 套零刷机 `SYSPARAM.TXT` 预设实拍 DNG 评估、`boot_class == 2` 触发路径与 `s1/s2` 实机行为。
3. **机身 CPU 底层线圈驱动与间隔/多重曝光上限**：物理驱动螺杆/SDM/光圈拨杆/EFCS 线圈例程及间隔拍摄/多重曝光（`2..9`）运行时钳位。
4. **低优先级静态余项**：`*(lens_obj)->vtable+0x18`（参数 `0x09`）具体镜头 ID 畸变/色差表实现、以及 `store` 级 `14b` DNG/PEF 打包循环。

---

## 六、交付与安全规范

1. **双语同步**：`docs/` 与 `notes/` 下每份文档保持 `*.md` 与 `*.zh-CN.md` 成对更新，顶部互链。
2. **自动化校验**：每次变动后执行 `.venv/bin/ruff check tools/ tests/`、`python3 tools/gen_stubs.py --verify fw/fwdc218b_dec.bin` 与 `.venv/bin/pytest -v`。
3. **版权、隐私与安全红线**：不提交 `fw/*`、`ghidra/*`、`backups/*`、`*.zip`、`notes/dec_*.c` 或任何实机序列号、快门次数、校准字节；所有 Hook 与渲染 PoC 均仅限仿真器内存中运行，绝不修改磁盘固件。
