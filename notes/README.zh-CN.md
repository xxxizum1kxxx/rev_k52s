[English](README.md) | 简体中文

# Pentax K-5 IIs 固件 1.07 分析记录

## 样本

固件本体**不包含**在本仓库中。请从理光官网获取，再用 `tools/firmware_setup.py` 准备 `fw/` 目录（见根目录 README）。工具会校验以下哈希：

| 文件 | SHA-256 |
| --- | --- |
| `k5_2s107.zip`（官方下载） | `c2352d91669c8dce47fe84298baa47dedaa438b156a834a8a8a130f84e14db1f` |
| `fw/fwdc218b.bin`（原始，加扰） | `36b626a9ecd02e22161a1f3ef4e764f7641c2565bb82c866977aeb9eaad5ac97` |
| `fw/fwdc218b_dec.bin`（pfwtool 解密） | `8379b15c058dfa6cb597ef159b3920c50722c033c7e83a0e8a55a46a91ffecd1` |
| `fw/fwdc218b_full_dec.bin`（三段完整解密） | `a31b6c8e88fefc634280235a3540486475aa349927b93137f0cfdf287eb4f4d3` |
| `fw/subcpu_arm.bin`（S 段，FM3 Cortex-M3） | `8d105c94b344ff11bb9ba159ac72e8ad4fe489e593af96bb70c14d1e971a4b84` |

大小 0xAC0000。头部 `HOKKTKIYHTNTMU`，`Copyright` 位于 0x24，对应 pfwtool 的大端分支：
`[0x100, 0xA00000)` 和 `[0xA00100, 0xA80000)` 两段用 IV@0 去混淆。
`0xA80000` 起的尾段是 ARM 副处理器映像，已由 `tools/pentax_fw.py` 解密，见 [memory-map.zh-CN.md](memory-map.zh-CN.md)。

## 加载
- 语言：`fr81:BE:16:default`，编译器规格 `fcc911`（FR81 = FR80 + FPU 的超集）
- 基址：**文件偏移 0 对应 0x10000000**（整个映像线性映射）
  - 证据 1：`LDI:32 #imm,Ri` 后接 `CALL @Ri` 共 128,493 处，目标地址减去 0x10000000 后，有 99,755 处（78%）正好落在 FR 函数序言上（`ST RP,@-R15` / `ENTER` / `STM1`）。其他候选基址都不超过 20%。
  - 证据 2：字符串引用语义正确，例如 `0x10245F6A` 引用 `"DEBUG MODE"`（0x10710AD8）。
  - 另有候选 0x0F87A000 / 0x0F86D000，命中数虽高，但属于假命中：这些立即数实际指向 0x102xxxxx 的函数，只是碰巧落在文件 0x97xxxx 一带的字符串密集区。
- 大致布局（按文件偏移）：
  - `0x000000`：文件头（含位于 `0x10001C00` 的 FR80 `TBR` 中断向量表，256 项 / 51 个唯一 ISR）
  - `0x100000–0x1DFFFF`：打包数据/表区（Ghidra 解码错误主要集中在此；主代码 `0x10200000–0x106FFFFF` 仅有 6 处 `LDI:32` 引用指向 `0x101B4F4C..0x101B4F7C`）
  - `0x1E0000–0x1FFFFF`：RTOS 封装函数簇与运行库（含 495 个 FR 函数序言）
  - `0x200000–0x6FFFFF`：主代码
  - `0x700000+`：字符串、资源及两块大体积 `0xFF` 空白区（`0x107CCF7E` 204.1 KiB、`0x109E5F40` 104.2 KiB）
- 外设和 IO 地址：代码中大量出现 `0xFFFxxxxx` 和 `0xC000xxxx`（例如 `_DAT_c000468c` 是 0/1/2 的模式值，决定标签显示 `DEBUG MODE` 还是 `PC VENDOR`，并不是调试模式开关，见 [debug-mode-consumers.zh-CN.md](debug-mode-consumers.zh-CN.md) 第 5 节）。`SetupK5MemoryAndNames.java` 已自动建立 `IO_LO`、`SRAM`、`SDRAM_POOLS`、`SDRAM_WORK`、`IO_HI` 内存块并从 `tools/names.tsv` 导入符号。

## Ghidra 分析结果（`notes/ghidra_report.txt`）
- `tools/gen_seeds.py` 生成了 [9809 个种子地址](seed_functions.txt)。连续的 `LDI:32` 过去会漏掉后一条，部分函数在保存 RP 前还会先压入一个寄存器。修正后增加 295 个候选，保留原有 9,514 个。Ghidra 12.2 在独立项目中以 `-noanalysis` 执行 `SeedFunctions.java`，成功建立全部 9,809 个入口。以下是历史记录。Ghidra 12.2 的一次分析记录了 **33,933 个函数**、**1,545,252 条指令**。仓库中保存的[另一份统计快照](ghidra_report.txt)包含 33,927 个函数和 1,537,956 条指令，下列错误计数来自该快照。
- `SetupK5MemoryAndNames.java` 建立 `IO_LO`、`SRAM`、`SDRAM_POOLS`、`SDRAM_WORK`、`IO_HI` 内存块，当前 [FR80 符号表](../tools/names.tsv) 有 1402 个条目。第三列标为 `data` 的 68 处 ROM 数据只创建标签，生成的 C 头文件用 `NSTUB_DATA` 表示它们。
- 解码失败 2,381 处，其中 2,363 处在 `0x10100000–0x101DFFFF` 打包数据区，属于把数据误当成代码。主代码区 `0x10200000–0x106FFFFF` 只有 2 处。
  独立项目中 1334 个函数名和 68 个数据标签均与符号表相符。反编译输出仍需结合指令核对，例如 `0x101F531A` 是分支可到达的延迟槽，`0x101F52B4` 的 R5 字节数参数也可能被省略。
- 反编译正常，例如：
  - `FUN_10245f40`：`ui_show_debug_mode_label`，`_DAT_c000468c` 为 0 时显示 `"DEBUG MODE"`，否则显示 `"PC VENDOR"`
  - `FUN_1060f57a`：用 `C:\%08d.%03d` 拼出调试脚本文件名

## 文档索引

- [memory-map.zh-CN.md](memory-map.zh-CN.md)：容器布局、三 CPU 概览、地址空间、系统标志
- [bodycpu-fr.zh-CN.md](bodycpu-fr.zh-CN.md)、`bodycpu-names.tsv`：富士通 FR（`MB91Fxxx`）机身控制 CPU（`KB541CPU.BIN`）Ghidra 分析、101 个 IPC 入口、100 个子命令及 FrEmulator 复位执行（`tools/fremu/K5BodyCpuHarness.java`）
- [subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)、`subcpu-names.tsv`：富士通 FM3（ARM Cortex-M3）SR/DR/AH/天体追踪副处理器分析、霍尔分辨率（`0.932/0.921 µm/LSB`）、像素位移可行性与 Unicorn 验证（`tools/emulate_subcpu.py`）
- [rtos-and-boot.zh-CN.md](rtos-and-boot.zh-CN.md)：三 CPU 启动流程、单例初始化中枢、勘误后的 μITRON `INT #0x40` 系统调用表与堆函数
- [mmio-and-interrupts.zh-CN.md](mmio-and-interrupts.zh-CN.md)：FR80 `TBR @ 0x10001C00`（51 个唯一 ISR）、μITRON SRAM 对象池、`IO_HI` 寄存器分布与 FrEmulator 早期复位探测（`tools/fremu/K5BootProbeHarness.java`）
- [rtos-scheduling.zh-CN.md](rtos-scheduling.zh-CN.md) 记录 60 个任务、36 个邮箱循环、两条 ISP 队列和 15 次设备中断。
- [双核通信实验](cpucom.zh-CN.md) 在原厂调度器上验证 26 帧启动交互、两次镜头短更新和三条错误路径。
- [三核构图联调](composition-link.zh-CN.md) 追踪 FM3 从复位、22 帧标定、定时器更新到主核读回三轴值的过程。
- [模拟拍摄](still-capture.zh-CN.md)追踪两次取数、RAW 与镜头任务调度，以及 PEF/DNG 文件头的原厂读回。
- [间隔拍摄](interval-shooting.zh-CN.md)从菜单追踪到机身的计时器和剩余张数回传。
- [多重曝光](multi-exposure.zh-CN.md)追踪菜单张数、机身倒数、RAW 合成系数和提前停止后保留在 `0205` 里的剩余张数。
- [JPEG 长度反馈与文件写入](jpeg-feedback.zh-CN.md)核对两套量化表、质量下溢、编码重试、文件头和写入失败的处理。
- [时钟和日期菜单](rtc-calendar.zh-CN.md)复现 RTC 写入失败后仍设置有效标记的路径。
- [机身设置与 ISO 回读](body-settings.zh-CN.md) 比对 117 个字段，用另外 20 帧追踪 ISO 请求、通知和回读。
- [board-test-and-mmio.zh-CN.md](board-test-and-mmio.zh-CN.md)：`BOARD TEST`（10–38）硬件外设映射、50 项 μITRON 服务与 110 处 `INT #0x40` 指令
- [gui-and-input.zh-CN.md](gui-and-input.zh-CN.md)：OSD/界面框架、完整 54 项按键矩阵、16 项模式拨盘跳转表
- [osd-and-vram.zh-CN.md](osd-and-vram.zh-CN.md)：`osd_draw_string`（`0x1048354A`）/ `24×48` 2-bpp 点阵字库引擎与 FrEmulator HUD PNG 渲染 PoC（`tools/fremu/K5OsdRenderHarness.java`）
- [ui-assets-and-strings.zh-CN.md](ui-assets-and-strings.zh-CN.md)：UI 精灵两级管线（`955/955` 软件 Zero-RLE + PRIME II 硬件解码 @ `0x40090000`）与 `903×21` 多语言字符串表（`tools/dump_ui_assets.py`）
- [imaging-and-liveview.zh-CN.md](imaging-and-liveview.zh-CN.md)：`0x10100000` UI 精灵包（`tools/inspect_blob_101.py`）、OpenDML `MJPG` AVI 复用器、Live View / RAW 锚点、`LV_DEBUG_SW` 与 `ENABLE_PHASE_CTL_GUI`
- [video-mjpeg-and-limits.zh-CN.md](video-mjpeg-and-limits.zh-CN.md)：Phase 3 V1–V2 M-JPEG IJG 量化表缩放（`0x10521328`）、PRIME II 编解码 MMIO（`0x40030000`/`0x40150000`）、`25 分钟`（`0x16E360` ms）与 `4 GiB − 50 MiB`（`0xFCE00000`）上限（`tools/inspect_video_tables.py`）
- [video-sensor-and-raw.zh-CN.md](video-sensor-and-raw.zh-CN.md)：Phase 3 V3 `C:\MOV%04d.RAW` / `C:\Pch%04d.raw` 转储函数、IMX071 `ESensorMode` / 驱动模式与 `SYSPARAM` LV 曝光开关
- [video-audio-hdmi-isp.zh-CN.md](video-audio-hdmi-isp.zh-CN.md)：Phase 3 V4–V7 音频控制器（`0x5C009000`）、LCD/HDMI DMA（`0x40040000..0x40040C00`，Clean HDMI 可行性）、`(MovieDigitalFilterParamServer)`、Rack Focus 可行性与 FrEmulator 视频辅助 HUD PoC（`--video-hud`）
- [custom-image-and-filmsim.zh-CN.md](custom-image-and-filmsim.zh-CN.md)：Phase 4 F1–F5 Custom Image 三层 ISP、MakerNote `0x021A`/`0x021B`、`PDCU-MOD` 0 LSB 等价性、12 槽虚拟胶卷仓 PoC（`--filmsim-demo`）与 `tools/inspect_custom_image.py`
- [imx071-sensor-modes.zh-CN.md](imx071-sensor-modes.zh-CN.md)：Sony IMX071 256/256 SPI 默认值、4 通道 PGA 公式、23 行时序表与全部 18 种 LiveView 读出模式（`tools/inspect_imx071_modes.py`、`--imx071-probe`）
- [still-iq-and-raw-pipeline.zh-CN.md](still-iq-and-raw-pipeline.zh-CN.md)：`BayerPreFilter`（"Star Eater"）矩阵、7 级增益链、默认 OB 钳位表、`5056×3346` 过扫描与 B 门/DFS 管线（`tools/analyze_imx071_raw.py`）
- [lens-correction.zh-CN.md](lens-correction.zh-CN.md) 记录镜头参数来源、构图微调在三颗处理器之间的传递、网格算法和设备完成回调。
- [still-raw-storage.zh-CN.md](still-raw-storage.zh-CN.md) 记录两组原厂帧尺寸、Slice Bulb 的两种写法、PRIME II 哈夫曼表、PEF/DNG 压缩标签与回退条件。
- [firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)：三核 47 项原厂固件 Bug 审计台账（其中 20 项已在 [`mods/bugfix`](../docs/mods/bugfix.zh-CN.md) 默认修复）
- [../docs/re/sysparam-and-raw-diagnostics.zh-CN.md](../docs/re/sysparam-and-raw-diagnostics.zh-CN.md)：零刷机 `SYSPARAM.TXT` 预设（11 套已模拟验证）与离线 DNG/RAW 诊断器（`tools/analyze_imx071_raw.py`）
- [telemetry-and-services.zh-CN.md](telemetry-and-services.zh-CN.md)：命名内存池 `0x1062E686`（306 处调用）、全部 64 个 C++ 服务标签、全部 55 个 `(DebugMapper)` 字段与 `ENABLE_SR_EVALUATION`（`C:\SR%04d.bin`）
- [lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md)：机身 CPU 真实序言分发表（`0x000EF0B0`、`0x000F0B0C`、`0x000F5FA4`）、`KB541ADJ.CSV`/`TST.CSV`、K 卡口 `LENSEEP.LNS`/`LENSCPU.bin` 与 O-GPS1 升级器
- [usb-vendor-protocol.zh-CN.md](usb-vendor-protocol.zh-CN.md)：完整 USB `PC VENDOR` 处理函数表、外层 `LMTPClassDriver`/`CUsbDeviceProtocolFactory`/`PtpFileService` 层与 `AUTORUN` 状态管理器（`0x1049319E`）
- [camera-subsystems.zh-CN.md](camera-subsystems.zh-CN.md)：中央设置库、Flash 分区、`InternalCmdBroker`、USB/`PC VENDOR` 代理、机身 CPU IPC、拍摄/LV/SR 挂钩点
- [code-exec-and-patching.zh-CN.md](code-exec-and-patching.zh-CN.md)：SD/USB 代码加载面审计、签名审计、ROM 空白区、纯内存 Hook PoC（`--hook-demo`）与符号化 FR80 微汇编器 + 双页交互式 ML OSD 菜单 PoC（`tools/fr80_asm.py`、`--menu-demo`）
- [camera-logs-and-adj.zh-CN.md](camera-logs-and-adj.zh-CN.md)：`KB541CAM.LOG`、`KB541.ADJ` 与 `KB541CPU.ADJ` 结构与只读解析工具（`tools/parse_cam_log.py`）
- [k5iis_107_stubs.h](k5iis_107_stubs.h)：由 `tools/gen_stubs.py` 从 `tools/names.tsv`（**1402** 个已验证 FR80 符号；按处理器分别去重后共 **1725** 个已命名地址）生成的 Magic Lantern 风格 C 桩头文件
- [sd-file-entrypoints.zh-CN.md](sd-file-entrypoints.zh-CN.md)：全部 SD 卡入口文件（`KBCHG.BIN`、`NOWAIT`、`C:\%08d.bin`/`.jpg`、`WRITE_CF_VNDR`）
- [debug-script.zh-CN.md](debug-script.zh-CN.md)：工厂脚本的文件名、进入条件、命令表、执行语义
- `notes/emulate_parse_all.txt`：P-code 模拟验证结果
- [../docs/re/debug-mode-guide.zh-CN.md](../docs/re/debug-mode-guide.zh-CN.md)：用户指南和实机测试记录表
- [debug-mode-consumers.zh-CN.md](debug-mode-consumers.zh-CN.md)：DEBUG_MODE 的全部读取点、TEST MODE 菜单页（`0x65`/`0x67` 提交逻辑）、菜单内退出方式
- [firmware-checksum.zh-CN.md](firmware-checksum.zh-CN.md)：升级器的机型标记检查、字和为 0 规则、`pentax_fw.py checksum/fix`
- [k5-vs-k5iis.zh-CN.md](k5-vs-k5iis.zh-CN.md)：与 K-5 1.16 的对比和函数名移植（`tools/port_names.py`）
- [fremulator-eval.zh-CN.md](fremulator-eval.zh-CN.md)、`notes/fremulator_parse_all.txt`：Nikon FrEmulator 运行 `parse_command` 的评估（`tools/fremu/`）
- [sysparam.zh-CN.md](sysparam.zh-CN.md)、[fremulator_sysparam_all.txt](fremulator_sysparam_all.txt)：经 FrEmulator 验证的全部 93 个 `SYSPARAM.TXT` 键表、getter 跳转表与高价值消费方
- [autorun.zh-CN.md](autorun.zh-CN.md)、[fremulator_autorun_probe.txt](fremulator_autorun_probe.txt)：经 FrEmulator 验证的全部 25 个 `AUTORUN.541` 关键字、错误码、`0x82` 握手根因与探测输出
- 工具：
  - 卡文件与模拟：`tools/make_debug_card.py`、`tools/make_sysparam.py`、`tools/make_autorun.py`、`tools/hw_test.py`、`tools/emulate_parse.py`、`tools/emulate_subcpu.py`
  - 固件与日志：`tools/firmware_setup.py`、`tools/pentax_fw.py`（`extract-body`、`extract-sub`）、`tools/parse_cam_log.py`、`tools/inspect_blob_101.py`、`tools/inspect_video_tables.py`、`tools/inspect_custom_image.py`、`tools/inspect_imx071_modes.py`、`tools/analyze_imx071_raw.py`、`tools/verify_video_clips.py`（模块化固件打包器已独立至 [`mods/`](../docs/mods/README.zh-CN.md)）
  - 分析辅助与桩生成：`tools/port_names.py`、`tools/containing.py`、`tools/dump_decomp.py`、`tools/gen_stubs.py`、`tools/ghidra_scripts/SetupK5MemoryAndNames.java`
  - FrEmulator 构建与 PoC：`tools/fremu/build.sh`（`--autorun --probe-handshake`、`--hook-demo`、`--osd-demo`、`--body-cpu`、`--boot-probe`、`--menu-demo`、`--video-hud`、`--filmsim-demo`、`--imx071-probe`、`--iq-video-demo`）

原始反编译输出（`notes/dec_*.c`）属于受版权保护固件的派生内容，不提交到仓库，可以用 `tools/dump_decomp.py` 在本地重新生成。

## 后续线索
- 已通过静态分析 / FrEmulator 解决（待按需实机验证）：
  - `C:\%08d.bin`（`DAC_DUMP`）与 `C:\%08d.jpg`（`DAC_STORE_IMG`）— 见 [sd-file-entrypoints.zh-CN.md](sd-file-entrypoints.zh-CN.md)。
  - `AUTORUN.541` 初始化握手 `0x1060B090` → `0x1060B7BA(0x20, 0x08)` 返回 `0x82` 的根因（内层闸门 `0x1049E2F8(mgr,0) == 1`，外层闸门 `mgr[2] ∈ {2,3}`），已在 FrEmulator 中通过 `--probe-handshake` 动态验证，且无数据线 `boot_class` 路径已在实机确认 — 见 [autorun.zh-CN.md](autorun.zh-CN.md)。
  - `ENABLE_RELEASE_LAP_TIME_DISPLAY` 消费方（`0x102AA564`，条件 `obj+0x350 == 1`）— 见 [sysparam.zh-CN.md](sysparam.zh-CN.md)。
- 仍待深入的方向（详表见 [../docs/re/roadmap.zh-CN.md](../docs/re/roadmap.zh-CN.md)）：
  - **P2-6**：K-5 1.16（`k5_v116m.zip`）跨代符号移植（阻塞：本地未存放 `k5_v116m.zip`）。
  - 确定已映射的机身 CPU 命令在常规流程中的可达性及实际动作，并确定 `0x6A010F68` 的十个 28 字节记录由谁使用。
  - 解码 `0x10103E78` 处 799 项 UI 精灵包的压缩格式以批量导出 PNG 图标。
  - 在有实机条件时验证其余 `SYSPARAM.TXT`、`AUTORUN.541` 和 `TEST MODE` 路径。

## 环境与使用
- Ghidra 12.1.x / 12.2+（`tools/ghidra-mcp-headless.sh` 与 `tools/fremu/build.sh` 会在 macOS Homebrew Caskroom、`~/tools/`、`/opt/` 下自动探测 `GHIDRA_HOME` 和 JDK 21+ `JAVA_HOME`），需安装扩展 `ghidra-fr60`（FR60 和 FR81）和 `GhidraMCP` 7.0+（按对应 Ghidra 版本从源码编译）。
- GhidraMCP 源码（`tools/ghidra-mcp`，tag v7.0.0-rc.3）在本地改过 `build.gradle`：把 Java 21 toolchain 换成 `options.release = 21`，这样可以用本机的 JDK 25 编译。重新编译时要保留这处修改。
- Ghidra 项目：`ghidra/K5IIs.gpr`，程序名 `fwdc218b_dec.bin`。项目里嵌有固件字节，已加入 git 忽略列表。
- AI 对接（`.cursor/mcp.json` → `bridge-mcp-ghidra` → `127.0.0.1:8089`），两种方式二选一：
  - 无 GUI：`tools/ghidra-mcp-headless.sh`
  - GUI：运行 `$GHIDRA_HOME/ghidraRun`，打开项目，在 `File > Configure > Utility` 勾选 GhidraMCPPlugin
  - 两者不能同时打开同一项目（项目锁）。
- 重新导入和分析（约 30 分钟）：

```sh
# 主固件 FR80（macOS 下约 25 分钟）
GHIDRA_HEADLESS_MAXMEM=8G $GHIDRA_HOME/support/analyzeHeadless ghidra K5IIs \
  -import fw/fwdc218b_dec.bin -overwrite -loader BinaryLoader -loader-baseAddr 0x10000000 \
  -processor fr81:BE:16:default -cspec fcc911 -scriptPath tools/ghidra_scripts \
  -preScript SeedFunctions.java notes/seed_functions.txt \
  -postScript SetupK5MemoryAndNames.java tools/names.tsv \
  -postScript ReportStats.java ghidra/report_dig.txt -analysisTimeoutPerFile 7200

# 副处理器 FM3 ARM Cortex-M3（约 1 分钟）
GHIDRA_HEADLESS_MAXMEM=4G $GHIDRA_HOME/support/analyzeHeadless ghidra K5IIs_SubCPU \
  -import fw/subcpu_arm.bin -overwrite -loader BinaryLoader -loader-baseAddr 0x00000000 \
  -processor ARM:LE:32:Cortex -analysisTimeoutPerFile 1200
```
