[English](README.md) | 简体中文

# PENTAX K-5 IIs (1.07) 模块化固件改进总指南

本目录收录 PENTAX K-5 IIs（固件 1.07）模块化固件改进系统 [`mods/`](../../mods/build_fw.py) 的构建、刷写与使用文档。仓库内 `fw/` 原厂固件全程严格只读、绝不被修改。

> 如需查阅**免刷机**的 SD 卡工厂调试模式、原机 ROM/ADJ 备份与 `SYSPARAM.TXT` 诊断预设，请参阅逆向文档目录 [`docs/re/`](../re/debug-mode-guide.zh-CN.md)。

## 1. 模块化架构总览

改进固件由 [`mods/build_fw.py`](../../mods/build_fw.py) 按正交、零字节重叠的模块组装：

| 模块名 | 启用策略 | 功能范围与空间占用 | 详细文档 |
| --- | --- | --- | --- |
| **`bugfix`** | **默认强制启用**（任何自定义构建均必含，不可关闭） | 收官的全部 **20 项原厂固件 Bug 修复**：10 项 FR80 原地字节修复（`18 B`）+ 5 项 FR80 Cave 修复（`0x107D2000..0x107D27FF`，`780 B`）+ 5 项 FM3 副核追星/O-GPS1 修复（Section S `0x016200`） | [bugfix.zh-CN.md](bugfix.zh-CN.md) |
| **`filmsim`** | **按需启用**（`--enable filmsim`） | **12 槽、20 语种交互式「虚拟胶片仓」**：严格限定在「自定义影像」`Screen 0x0113` 作用域（`0x107CD800..0x107CEFFF` Cave + SRAM `0x6A017000` + 8 处界面钩子和 1 处 NVRAM 保存保护钩子） | [filmsim.zh-CN.md](filmsim.zh-CN.md) |
| **`video`** | **按需启用**（`--enable video`） | **视频增强套件**：三轴曝光锁定（`P` / `Av` / `电影 TAv` / `M` + 实时 `AE-L`）、3 种自定义 24p 模式（含 `3:2` PAR 修正的 `16:9 24p HQ`、`3x3 全开门`、`2.39:1 宽屏`）、默认 `YUV 4:2:0` + `2.0 MiB` SD 缓冲 + 24 小时计时，以及「视频 2/2」页面（`0x107CF000..0x107D1FFF` + `0x107D2800` LUT + SRAM `0x6A017100`） | [video.zh-CN.md](video.zh-CN.md) |

当**不传** `--enable filmsim` / `--enable video` 时，构建器默认产出**纯 Bug 修复版固件**，并强制校验胶片模拟的全部 ROM Cave（`0x7CD800..0x7CEFFF`）、多语言表 `STR_ROW_619`、9 处胶片钩子点，以及全部视频 Cave、数据表与钩子点为 **0 字节差异**。

启用任一可选模块时，构建器会从 SRAM 第 8 池的低地址端一次性预留 512 字节，池容量由 393 个单元降为 391 个。仅启用 `bugfix` 时池表不变。[新内存布局](../../notes/rtos-scheduling.zh-CN.md)和[视频增益修正](../../notes/imx071-sensor-modes.zh-CN.md)仅通过模拟器验证。已有样片和实机记录早于这两项改动。

备好本地原厂固件、Body FR 镜像和 FrEmulator 后，可运行 `python -m pytest -q tests/test_module_sram.py`。拍摄测试分别启动仅启用 FilmSim、仅启用 Video 和两者合用的镜像。每种配置都在内存中模拟三种情况，包括正常保存 JPEG + PEF、提前停止后保存 JPEG + DNG，以及 JPEG 写入失败。每次都对比启动后和输出结束时的全部 512 字节。

## 2. 刷机安全五铁律

1. **先完成本机全量备份**：首次刷入任何自定义固件前，请先按 [../re/debug-mode-guide.zh-CN.md](../re/debug-mode-guide.zh-CN.md)（`tools/hw_test.py` 步骤 `6a..6d`）将 `KB541CPU.BIN`、`KB541DSP.BIN`、`KB541.ADJ`、`KB541CPU.ADJ`、`KB541CAM.LOG` 完整归档至本地 `backups/` 目录（已被 `.gitignore` 忽略）。
2. **必须高电量/满电刷机（> 80%，推荐 100%）**：进度条 `UPDATING` 期间严禁关机或拔卡。由于 `bugfix` 同时修复了机身内 FM3 防抖/追星副处理器（Section S，`0xA80000..0xABFFFF`，主控 `FUN_104B506E` 执行全量 256 KiB 100% 逐字回读校验，失败自动重刷），稳定供电是硬性前提。
3. **硬件关键保护区强制 0 字节改动**：每次构建自动校验 FR80 BootROM/复位区（`0x000000..0x00FFFF`）、出厂 ADJ/应急恢复引导区（`0x030000..0x0FFFFF`）、机身控制 CPU Section C（`0xA00000..0xA7FFFF`）、FM3 中断向量表（`0xA80000..0xA801FF`）与 FM3 `0x30000` 自编程桩（`0xAB0000..0xAB050B`）为 **0 字节差异**。
4. **刷完立即清理 SD 卡**：看到 `COMPLETE` 后关机拔卡，立即在电脑上删除卡根目录的 `FWDC218B.BIN`。
5. **`MENU + 开机` 一键刷回原厂 1.07**：关机后按住 **`MENU`** 开机即可直接进入官方升级界面（`0x101F7280` 原生放行 `1.07 -> 1.07` 同版本重刷，且 `filmsim` 采用冷启动懒激活与 `MENU` 直通保护），随时可用 `stock` 子命令刷回逐字节一致的原厂 FR80 + FM3 固件。

## 3. 构建与安全写卡命令（`mods/build_fw.py`）

`build` 和 `write-sd` 在修改前后都核对原厂容器及工作映像的 SHA-256。在内存中重算 `main`（`0x9FFFEC`）与 `sub`（`0xABFFFC`）校验字，检查补丁范围、容器往返结果与双段零字和。默认对待输出映像的两个处理器分区运行 **FrEmulator 和 Unicorn Cortex-M3**。仅供离线排查的 `--skip-emu` 会跳过这两项模拟检查。

新文件先在目标目录暂存并回读，确认内容一致后才替换目标。`write-sd` 还会清理 macOS 的 `._FWDC218B.BIN`，回读整个目标文件并检查 SHA-256 和分区校验和。

```bash
# 查看可用模块、12 款胶片预设及独立实验性微调开关
python3 mods/build_fw.py modules

# 1. 构建/写卡「纯 Bug 修复版」固件（默认启用 bugfix 模块，不含胶片模拟）
python3 mods/build_fw.py build --out /tmp/k5iis_bugfix.bin
python3 mods/build_fw.py write-sd --sd-root "/Volumes/K-5 II s"

# 2. 构建/写卡「Bug 修复 + 12 槽虚拟胶片仓」固件（bugfix 默认必开 + 启用 filmsim 模块）
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_bugfix_filmsim.bin
python3 mods/build_fw.py write-sd --enable filmsim --sd-root "/Volumes/K-5 II s"

# 3. 构建/写卡「Bug 修复 + 视频增强」固件（再加 --enable filmsim 即可组合全部模块）
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_bugfix_video.bin
python3 mods/build_fw.py write-sd --enable video --sd-root "/Volumes/K-5 II s"

# 4. 导出/写卡未修改的原厂 1.07 回退包（0 字节差异）
python3 mods/build_fw.py stock --out /tmp/FWDC218B.BIN
python3 mods/build_fw.py stock --sd-root "/Volumes/K-5 II s"
```

实机刷入流程：将生成的 `FWDC218B.BIN` 写入已在机身格式化过的 SD 卡（卡槽 1），满电状态下按住 **`MENU`** 开机，确认 `Ver:1.07 -> Ver:1.07` 升级，出现 `COMPLETE` 后关机并在电脑上删除 `FWDC218B.BIN`。

## 4. 独立实验性微调开关（CLI Opt-in，默认全关）

在 `bugfix`、`filmsim`、`video` 主模块之外，构建器在命令行中保留了 5 个默认全关的非 Bug 类独立微调参数，可按需叠加。其中 `--clean-hdmi` 与 `--no-25min` 两项已内置于 `--enable video` 并在启用时自动去重；`--unlock-1080p30` 与 `--enable-422` 在高分辨率下超出 PRIME II 实时 M-JPEG 吞吐上限（详见 [video.zh-CN.md](video.zh-CN.md) 第 8 节），因此保留为独立可选实验开关：

| CLI 参数 | 改动字节数 | 作用说明 |
| --- | --- | --- |
| `--true-raw` | `4 B` (`0x6A112E`) | 旁路 `ISO > 1600` 强制开启的 `BayerPreFilter`（RAW “食星者”预滤波） |
| `--clean-hdmi` | `2 B` (`0x69F1D6`) | 强制将低有效 HDMI OSD 叠加寄存器 `0x400408C0` 置为 `0x8000`（关闭外接屏 OSD，机身 LCD 不受影响） |
| `--no-25min` | `8 B` (`0x62C028/328`) | 将单段视频 `25 分钟`（`0x0016E360` ms）计时上限提升至 `24 小时`（`0x05265C00` ms） |
| `--unlock-1080p30` | `4 B` (`0x40AC34/AD0E`) | 将菜单 `1080p25` 档位解锁为原生 `TimingMgr` Row 4 `30.00 fps`（超出 PRIME II 实时上限，会丢帧 ~25%） |
| `--enable-422` | `8 B` (`0x54AE58..F9C6`) | 利用原厂已预分配的缓冲池，将视频硬件缩放与 M-JPEG 编码从 `4:2:0` 切换为 `4:2:2`（高分辨率下超出 PRIME II 实时上限，会丢帧 20–50%） |
