[English](README.md) | 简体中文

# PENTAX K-5 IIs 固件 1.07：三核逆向工程与模块化固件改进

> [!IMPORTANT]
> **AI 生成内容声明。** 本仓库几乎所有的逆向分析、工具、补丁模块和文档，都是在仓库所有者的指导下由 AI 编程代理完成的。
> - **K-5 IIs（1.07）** 的实机测试覆盖了早期模块化固件和核心免刷机 SD 卡工厂调试流程（`devmenu`、`enable`、`TEST MODE`、`STRINGS DISP TEST`/`Icon Test`、`SWITCH TEST`、`camlog`、全部 4 项 `backup-*` 导出、`DEBUG MODE DISABLE` 以及 `OK + 回放` 四段版本画面）。
> - [FilmSim 和视频模块的新 SRAM 布局](notes/rtos-scheduling.zh-CN.md)与[视频增益修正](notes/imx071-sensor-modes.zh-CN.md)**仅通过模拟器验证**。已有实机测试早于这两项改动。
> - 运行代码前请先阅读代码，刷入任何自定义固件前务必完成本机全量备份，并将未实测路径视作假设。

> [!IMPORTANT]
> **无许可证（No license）。** 本仓库有意不附带任何许可证文件，作者保留全部权利。
> - 根据 GitHub 服务条款，你可以在 GitHub 上查看和 fork 本仓库。
> - 除此之外，不授予任何使用、复制、修改或再分发的许可。
> - 文中引用的第三方项目适用各自的许可证。

> [!WARNING]
> **不含任何理光 / PENTAX 固件。** 本仓库不包含以下任何内容：
> - 固件映像（`fwdc218b.bin` 等）及其解密、解压或打补丁后的二进制产物；
> - 由固件生成的 Ghidra 项目和原始反编译输出；
> - 相机 ROM 或校准数据导出（`KB541*.BIN`、`*.ADJ`、`KB541CAM.LOG`）。
>
> 这些文件归理光所有，受版权保护（官方下载页写明"転載禁止"）。仓库里提供的是原创逆向笔记、符号表、免刷机 SD 脚本，以及处理**你自己从理光官网下载的**官方固件的本地工具与模块化补丁脚本。

> [!CAUTION]
> **风险自负。** 工厂调试模式与自定义固件刷写可能清除校准数据、消耗快门寿命，甚至导致相机无法使用。
> - 本项目是独立研究，与理光映像株式会社（RICOH IMAGING COMPANY, LTD.）无关，也未获其认可。PENTAX 和 RICOH 是其各自所有者的商标。
> - 逆向与调试工具（`sdcard/`、`tools/make_*.py`）绝不修改固件；模块化固件改进独立置于 `mods/` 下，仅限在完成本机 S0 全量备份且电量充足的前提下自行评估使用，你对自己相机的操作负全部责任。

---

## 项目双主线架构：逆向与改进彻底分离

本仓库从目录结构、工具链到文档体系均清晰拆分为**「第一部分：固件逆向工程与免刷机诊断」**与**「第二部分：模块化固件改进（`mods/`）」**两大独立板块。

### 第一部分 — 固件逆向工程与工厂调试（只读 / 零刷机）

不修改任何固件字节，完整还原 K-5 IIs（1.07）三核软硬件架构并提供免刷机诊断工具：
- **三核全固件逆向基建（[`notes/`](notes/README.zh-CN.md)、[`docs/re/roadmap.zh-CN.md`](docs/re/roadmap.zh-CN.md)）**：涵盖富士通 FR80 PRIME II 主 SoC（[`notes/k5iis_107_stubs.h`](notes/k5iis_107_stubs.h) 含 `1402` 个已验证符号）+ 富士通 FR `MB91Fxxx` 机身控制 CPU（`260` 个已命名地址）+ 富士通 FM3 ARM Cortex-M3 防抖/追星副核（`63` 个已命名地址）共 **1725 个已命名地址（按处理器分别去重）**、50 个 μITRON 4.0 `INT #0x40` 系统调用、`BOARD TEST`（10–38）外设映射、64 个 C++ 服务类、Sony IMX071 256 寄存器 SPI 与 18 种 LV 读出模式、Custom Image 三层 Q13 色彩管线（`PDCU-MOD` 0 LSB 等价）、PRIME II M-JPEG/哈夫曼表与 `WM8978` 音频编解码，以及收官的**三核 47 项原厂固件 Bug 审计台账**（[`notes/firmware-bugs-and-audit.zh-CN.md`](notes/firmware-bugs-and-audit.zh-CN.md)）。
- **免刷机工厂调试与 RAW 诊断（[`docs/re/debug-mode-guide.zh-CN.md`](docs/re/debug-mode-guide.zh-CN.md)、[`docs/re/sysparam-and-raw-diagnostics.zh-CN.md`](docs/re/sysparam-and-raw-diagnostics.zh-CN.md)）**：SD 卡 `00077681.541` + `DEVELOP.MOD` 预置脚本（`sdcard/`）、隐藏 Development Menu 1–5、只读 ROM/ADJ 备份归档助手（`tools/hw_test.py`）、11 套经 FrEmulator 验真的 `SYSPARAM.TXT` 预设（`tools/make_sysparam.py`）、离线 DNG/RAW 画质诊断器（`tools/analyze_imx071_raw.py`）以及 FrEmulator / Unicorn 仿真套件（`tools/fremu/`、`tools/emulate_subcpu.py`）。
- [静态 RAW 文件封装](notes/still-raw-storage.zh-CN.md)、[镜头校正与构图微调](notes/lens-correction.zh-CN.md)、[机身通信](notes/bodycpu-fr.zh-CN.md)和[三核联调](notes/composition-link.zh-CN.md)记录了原厂指令在 FrEmulator 和 Unicorn 中的复现实验。
- [一次模拟拍摄](notes/still-capture.zh-CN.md)从三核报告追到 RAW 任务和 PEF/DNG 文件头，读回全部 101 个 MakerNote 标签。
- [间隔拍摄](notes/interval-shooting.zh-CN.md)与[时钟测试](notes/rtc-calendar.zh-CN.md)覆盖跨日等待、张数回传和日期保存失败。
- [多重曝光](notes/multi-exposure.zh-CN.md)追踪菜单张数、机身倒数、RAW 合成系数和提前停止后保留在 `0205` 里的剩余张数。
- [JPEG 长度反馈与文件写入](notes/jpeg-feedback.zh-CN.md)核对两套量化表、质量下溢、编码重试、文件头和写入失败的处理。

### 第二部分 — 模块化固件改进（[`mods/`](mods/build_fw.py)、[`docs/mods/`](docs/mods/README.zh-CN.md)）

统一打包器 [`mods/build_fw.py`](mods/build_fw.py) 在内存中组装模块。它会校验原厂文件的 SHA-256、保护区零差异、模块间无重叠、双段零字和及容器往返一致性。自定义构建默认还会运行 **FrEmulator 和 Unicorn Cortex-M3**。仅在离线排查时使用 `--skip-emu`，此时不会执行这两项模拟检查。

1. **模块 1：原厂 Bug 修复（[`mods/bugfix/`](docs/mods/bugfix.zh-CN.md) — 任何情况下默认强制启用）**：所有自定义固件的核心必选底座，完整包含已收官的 **20 项原厂 Bug 修复**——含 FR80 主控 **15 项**（IMX071 SPI `reg >= 0x100` 越界覆写 `hw_ptr` 防护、长曝 Slice Bulb 冷却衰减/四通道独立缩放/`+0x800` 四舍五入与 14-bit 防白点翻转、`24p` 视频 16:9 取景构图与精确剩余录制时间估算、高光矫正暗角 `-1 EV` 阈值偏移、DPC 1× 边界、Mode `0x14` `SHR`、Row 3 `V_lines`、HDMI bit-7 掩码）与 FM3 副核 **5 项**（O-GPS1 `seq <= 12` 越界写防护、追星恒星日角速度修正、`858.99 s` 无符号防溢出、`0x016200` 毫秒级 Q8 线性插值彻底消除曝光前 2 秒静止死区与 1 Hz 阶梯跳变、自检 `301 -> 300` 越界修复）。
2. **模块 2：12 槽虚拟胶片仓（[`mods/filmsim/`](docs/mods/filmsim.zh-CN.md) — 可选模块 `--enable filmsim`）**：在「自定义影像」`Screen 0x0113` 作用域内挂载 **12 槽、20 语种交互式虚拟胶片仓**（宾得四季春紅/夏茜/九秋/冬野 + `SATOBI`/`FLAT`/`GOLD` + `CLASSIC CHROME`/`VELVIA 50`/`KODACHROME 64`/`PORTRA 400`；`ERASE` 键唤出、`MUTED`/`GLOBAL` 挂载、`GREEN` 键 A/B 对比、实机 LCD 动态居中角标），对其他界面 100% 零影响。
3. **模块 3：视频增强（[`mods/video/`](docs/mods/video.zh-CN.md) — 可选模块 `--enable video`）**：三轴视频曝光锁定（`自动 P` / `固定 Av` / `电影 TAv` 180° 快门 + 补偿式自动 ISO / `全手动 M`，并支持实时 `ISO` / `ERASE` / `AE-L` 快捷键）、3 种自定义 24p 模式（全宽合并读出并修复 `3:2` 像素比的 `16:9 24p HQ` 1920×1080、`3x3 全开门` 1616×1072、`2.39:1 宽屏` 2176×912）、默认 `YUV 4:2:0` + `2.0 MiB` SD 缓冲 + 24 小时计时，以及「视频 2/2」页面（伽马、WM8978 麦克风增益、纯净 HDMI、4 GiB 无缝续录）。根据此前的实机测试，已移除 `48p`，`4:2:2` 和 `1080p30` 仅保留为实验开关。新 SRAM 布局和视频增益修正仅通过模拟器验证。
4. **独立实验性微调开关（`mods/tweaks.py`，CLI Opt-in，默认全关）**：保留 `--true-raw`、`--clean-hdmi`、`--no-25min`、`--unlock-1080p30`、`--enable-422` 五项独立可选参数（`--clean-hdmi` 与 `--no-25min` 已内置于 `--enable video`；`--enable-422` 与 `--unlock-1080p30` 在高分辨率下超出 PRIME II 实时吞吐）。

---

## 获取官方固件（运行模拟器与 `mods/` 构建所需）

仅使用 `sdcard/` 免刷机调试卡不需要下载固件。若要复现逆向分析、运行模拟器或使用 `mods/build_fw.py` 构建改进固件，请自行从理光官网下载 K-5 IIs 1.07 官方固件：

1. 阅读并同意理光官方软件许可条款后下载 `k5_2s107.zip`：
   - 英文页面：<https://www.ricoh-imaging.co.jp/english/support/digital/k-5_2_s.html>
   - 日文页面：<https://www.ricoh-imaging.co.jp/japan/support/download/digital/k5_2_s.html>
   - 运行 `python3 tools/firmware_setup.py open` 可直接在浏览器打开官方下载页。
2. 使用本地导入工具校验 SHA-256 并解密至已被 Git 忽略的 `fw/` 目录：

```bash
python3 tools/firmware_setup.py info
python3 tools/firmware_setup.py import ~/Downloads/k5_2s107.zip
python3 tools/firmware_setup.py status
```

---

## 快速上手

### 本地检查

在仓库根目录使用 Python 3.10 或更新版本。测试缺少必要的本地文件时会明确标记为跳过，写卡测试只用临时目录。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'pytest>=7' ruff unicorn
python -m pytest -q -ra
ruff check .
```

要跑完整测试，先按上文导入固件并准备含 `javac` 的 JDK（推荐 21 以上，已用 25 验证）。首次执行下面两条命令后，再运行测试。第一条命令只在缺少 FrEmulator 源码时下载第三方仓库，第二条为启动探测准备机身控制 CPU 映像。

```bash
bash tools/fremu/build.sh
python tools/pentax_fw.py extract-body fw/fwdc218b.bin fw/bodycpu_fr.bin
```

多个工作副本同时运行时，可分别设置不同的 `FREMU_OUT` 目录。分析视频样片还需要 `ffprobe` 和 `ffmpeg`。

### A. 免刷机工厂调试与本机全量备份（首次必做）

1. 完整阅读 [docs/re/debug-mode-guide.zh-CN.md](docs/re/debug-mode-guide.zh-CN.md)。
2. 将 `sdcard/devmenu/` 复制到已在相机内格式化的 SD 卡根目录，**保持卡仓门打开**开机进入 Development Menu 验证，按 `[MENU]` 退出。
3. 开启调试模式并依次执行 4 项 `backup-*` 预置，用 `tools/hw_test.py` 将本机 `KB541CPU.BIN`、`KB541DSP.BIN`、`KB541*.ADJ`、`KB541CAM.LOG` 安全归档至本地 `backups/`。
4. 如需体验免刷机画质/传感器调试开关，参阅 [docs/re/sysparam-and-raw-diagnostics.zh-CN.md](docs/re/sysparam-and-raw-diagnostics.zh-CN.md)。

### B. 模块化固件构建与刷写（`mods/build_fw.py`）

刷写前请先阅读 [docs/mods/README.zh-CN.md](docs/mods/README.zh-CN.md) 中的刷机安全五铁律：

```bash
python3 mods/build_fw.py modules                                          # 查看可用模块、12 款胶片预设及可选微调参数
python3 mods/build_fw.py build --out /tmp/k5iis_bugfix.bin                # 默认：构建纯 Bug 修复版固件（全部 20 项修复）
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_full.bin # 构建 Bug 修复 + 12 槽虚拟胶片仓固件
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_video.bin  # 构建 Bug 修复 + 视频增强固件
python3 mods/build_fw.py stock --out /tmp/FWDC218B.BIN                    # 导出未修改的原厂 1.07 应急回退包
```

---

## 目录结构

| 路径 | 所属板块 | 内容说明 |
| --- | --- | --- |
| [`docs/re/`](docs/re/debug-mode-guide.zh-CN.md) | 逆向与免刷机 | 工厂调试模式实机指南、免刷机 `SYSPARAM.TXT` 与 RAW 诊断指南、三核逆向路线图 |
| [`notes/`](notes/README.zh-CN.md) | 逆向与免刷机 | 42 篇双语逆向笔记及索引、三核符号表（`*.tsv`）、47 项原厂 Bug 审计报告与 C 桩头文件（`k5iis_107_stubs.h`） |
| `sdcard/` | 逆向与免刷机 | 现成的免刷机 SD 卡脚本预置（`devmenu`、`enable`、`disable`、`backup-*`、`sysparam-laptime`） |
| `tools/` | 逆向与免刷机 | 官方固件校验导入（`firmware_setup.py`）、容器编解码（`pentax_fw.py`）、调试卡生成与备份（`make_*.py`、`hw_test.py`）、只读二进制/RAW/视频检查器（`inspect_*.py`、`analyze_imx071_raw.py`、`verify_video_clips.py`、`dump_ui_assets.py`）、FR80 微汇编器（`fr80_asm.py`）、Ghidra 辅助脚本、FrEmulator 仿真套件（`tools/fremu/`）及 Unicorn 副核模拟器（`emulate_subcpu.py`） |
| [`mods/`](mods/build_fw.py) | 模块化固件改进 | 统一模块化固件打包与安全写卡器（`mods/build_fw.py`）、默认必开的 `mods/bugfix/`（20 项修复）、可选模块 `mods/filmsim/`（12 槽虚拟胶片仓）、可选模块 `mods/video/`（视频增强）及独立 CLI 微调 `mods/tweaks.py` |
| [`docs/mods/`](docs/mods/README.zh-CN.md) | 模块化固件改进 | 模块化固件总指南、Bug 修复模块说明（[`bugfix.zh-CN.md`](docs/mods/bugfix.zh-CN.md)）、虚拟胶片仓操作手册（[`filmsim.zh-CN.md`](docs/mods/filmsim.zh-CN.md)）与视频增强手册（[`video.zh-CN.md`](docs/mods/video.zh-CN.md)） |
| `tests/` | 自动化验证 | 单元测试、全仓双语成对与死链扫描、以及 FrEmulator + Unicorn 实跑门禁测试 |

全仓文档（`README*`、`docs/re/`、`docs/mods/`、`notes/`）均保持英文版（`*.md`）与简体中文版（`*.zh-CN.md`）成对同步。

## 逆向分析环境（可选）

以下外部工具按需另行安装，不包含在本仓库中：
- [Ghidra](https://github.com/NationalSecurityAgency/ghidra) 12.1.x / 12.2+、[desrdev/ghidra-fr60](https://github.com/desrdev/ghidra-fr60) 与 [bethington/ghidra-mcp](https://github.com/bethington/ghidra-mcp)
- [twang2218/pentax-firmware-tool](https://github.com/twang2218/pentax-firmware-tool)（`pfwtool`）
- [simeonpilgrim/nikon-firmware-tools](https://github.com/simeonpilgrim/nikon-firmware-tools)（`FrEmulator`）
- [Unicorn Engine](https://www.unicorn-engine.org/)、[Capstone](https://www.capstone-engine.org/) 与 `arm-none-eabi-objdump`

配置详情见 [notes/README.zh-CN.md](notes/README.zh-CN.md)。

## 相关项目

- [radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion](https://github.com/radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion)：理光 GR IV / GR IIIx 上的同一套工厂脚本机制
- [i-am-shodan/PHDK](https://github.com/i-am-shodan/PHDK)、[i-am-shodan/PentaxFirmwareTool](https://github.com/i-am-shodan/PentaxFirmwareTool)：PENTAX K-30 固件研究
