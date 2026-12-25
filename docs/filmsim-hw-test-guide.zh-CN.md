# K-5 IIs (1.07) 虚拟胶片仓实机 SD 卡分阶段测试手册

[English](filmsim-hw-test-guide.md)

本手册说明如何使用 `tools/build_filmsim_fw.py` 安全地为 PENTAX K-5 IIs (1.07) 构建并分阶段刷写「虚拟胶片仓」测试固件。仓库内 `fw/` 原厂固件全程只读、绝不被修改。

## 刷机安全铁律

1. **必须满电刷机**：每次刷机前确保电池充满，进度条期间严禁关机或拔卡。
2. **妥善保管 Stage S0 本机备份**：确认 `KB541CPU.BIN`、`KB541DSP.BIN`、`KB541.ADJ`、`KB541CPU.ADJ`、`KB541CAM.LOG` 已完整保存在本地 `backups/`（已被 `.gitignore` 忽略）。
3. **严禁触碰 Bootloader、机身控制 CPU 与自编程桩**：`s0-stock..s3-filmsim-bugfix` 强制校验 `0x000000..0x0FFFFF` 与 `0xA00000..0xAC0000` 为 **0 字节差异**；`s4-filmsim-astro` 在此基础上仅开放 FM3 追星补丁白名单，仍强制锁定 FR80 BootROM（`0x000000..0x0FFFFF`）、机身控制 CPU（`0xA00000..0xA7FFFF` 含 `KB541CPU.ADJ`）、FM3 向量表（`0xA80000..0xA801FF`）与 FM3 `0x30000` 自编程桩（`0xAB0000..0xAB050B`）为 **0 字节差异**，并强制通过 `main` + `sub` 双段零字和检验。
4. **刷完立即删除卡根目录 `FWDC218B.BIN`**。
5. **`MENU + 开机` 一键回退保险**：Stage S2 采用冷启动懒激活及 `MENU + 开机` 直通保护。如遇任何异常，关机后按住 **`MENU`** 开机即可直接进入官方升级界面刷回原厂 `1.07`（`s0-stock`）。

## 三阶段渐进验证流程

### Stage S0 — 零刷机预检与原厂 1.07 回退通道确认

1. 确认已通过 `tools/hw_test.py` 完成 `6a..6d` 全量备份存档。
2. （建议首次执行一次）写入未修改的原厂 1.07 验证按住 `MENU` 开机可正常进入 `Ver:1.07 -> Ver:1.07` 升级界面：
   ```bash
   python3 tools/build_filmsim_fw.py write-sd --stage s0-stock --sd-root "/Volumes/K-5 II s"
   ```

### Stage S1 — 零代码 18 字节纯数据首刷测试（最低风险）

**仅替换**原厂「淡雅（Muted）」槽位位于 `0x107AE932` 的 18 字节 Q13 风格矩阵及 `0x9FFFEC` 处的 4 字节零字和校验字（全镜像最多 22 字节差异），**0 条指令改动**。

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s1-data-only --preset KYUSHU --sd-root "/Volumes/K-5 II s"
```

可选预设（`python3 tools/build_filmsim_fw.py presets` 查看全部）：`HARUBENI`（春紅）、`KATEN`（夏茜）、`KYUSHU`（九秋）、`FUYUNO`（冬野）、`SATOBI`（里び）、`FLAT`、`GOLD`、`CLASSIC CHROME`、`VELVIA 50`、`KODACHROME 64`、`PORTRA 400`。

实机操作：
1. 满电按住 **`MENU`** 开机确认升级，看到 `COMPLETE` 后关机拔卡并删除 `FWDC218B.BIN`。
2. 正常开机，在原厂「自定义影像」中切换至 **「淡雅（Muted）」** 拍摄 JPEG / DNG 或开启 Live View，对比「自然 / 鲜明」验证直出色彩。

### Stage S2 — 完整 12 槽交互式「虚拟胶片仓」

Stage S1 实机验证成功后，运行以下命令自动通过模拟器全原生调用链门禁、白名单字节差分、校验和及 SD 卡写后回读校验后写入 SD 卡：

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s2-full --sd-root "/Volumes/K-5 II s"
```

实机按键操作（8-hook 架构，严格限定在「自定义影像」设置界面 `Screen 0x0113`）：
- **INFO 主页 / 回放 / LiveView / 其他菜单**：**100% 零影响**——不绘制任何角标、退出时绝不清屏抹黑、回放单按 `ERASE` 删片与 `GREEN` 绿键均 100% 原厂可用。
- **进入自定义影像设置界面（`FILM` 槽位，`Screen 0x0113`）**：按右键 `►` 或 INFO → 自定义影像。
  - 状态角标（如 `[HARUBENI]`、`[KATEN]`、`[C-CHROME]`、`[VELVIA50]`、`[KODACH64]`、`[PORTRA]`）**仅**在「检查」正上方按实机行宽像素级动态居中显示（`x_center = live_w/2 + 4`，`y = 352`；实机 `640×480` LCD 上 10 字符角标位于 `x = 204..444, y = 352..399`），**仅**在已选模拟胶片（`active_id != 0`）且停留在 `FILM` 槽位（`MUTED` 模式）或非单色槽位（`GLOBAL` 模式）时显示；在 **OVF、LiveView 与视频模式（`-MV`）** 下反复进出均稳定可用，拨动 OVF「检查」数码预览或半按快门退出时随原厂 `onHide`（`0x1070FE74`）立即清除状态。
  - **`GREEN`（绿键）**：菜单关闭时 100% 保留原厂滑块归零功能。
  - **单按 `🗑️`（`ERASE` 删除键）**：一键呼出/关闭全屏 `720×480` 胶片仓菜单（`Screen 0x0113` 原厂为空操作 NO-OP）。
- **菜单内操作**：
  - `▲` / `▼`（`4WU` / `4WD`）：选择预设（4 个按键钩子全隔离，底层界面不会联动）。
  - `◄` / `►`（`4WL` / `4WR`）：切换分页（`1/3 4-SEASONS` / `2/3 PENTAX EXT` / `3/3 FILM SIM`）。
  - `INFO`：切换挂载模式（`MUTED` 宿主槽 / `GLOBAL` 全局覆盖）。
  - `GREEN`：一键原厂 / 当前胶片 A/B 对比切换。
  - `OK` / `MENU` / `ERASE`：关闭菜单并调用原厂全屏重绘（`widget_invalidate_all` + `ui_screen_request_redraw`），立即恢复滑块与六边形画面（`swallow_grace` 双相位锁存彻底拦截松手同帧下降沿泄漏）。
  - **半按快门（`SWS`）/ `LV` / 回放 `DISP` / 检查 `PRV`**：瞬时关闭菜单并安全放行，不擦除下一界面画面。
- **紧急回退**：关机 → 用原厂 `FWDC218B.BIN`（`s0-stock`）按住 **`MENU`** 开机刷回即可。

### Stage S3 — 12 槽虚拟胶片仓 + 10 项 FR80 原厂 Bug 修复合一版（`s3-filmsim-bugfix`）

在 `s2-full` 基础上叠加 **10 项已逐指令核验的 FR80 原地字节修复**（仅增加 18 个变更字节：`S1-B1/B2/B3/B4/B5/B7`、`S2-B3`、`S3-B1`、`Row3-V`、`W3A-B1`，详见 [../notes/firmware-bugs-and-audit.zh-CN.md](../notes/firmware-bugs-and-audit.zh-CN.md)），依然严守 `0x000000..0x0FFFFF` 与 `0xA00000..0xAC0000`（机身 CPU / FM3 副核）**0 字节改动**。写卡前自动在 FrEmulator 中直接加载**修补后的完整二进制镜像**，同时执行全部 10 项 Bug 动态回归测试（`K5Imx071Harness --verify-patched`）与 `T0–T6` 胶片仓全调用链验证（`K5FilmSimHarness --prepatched`）：

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s3-filmsim-bugfix --sd-root "/Volumes/K-5 II s"
```

### Stage S4 — 胶片仓 + 10 项 FR80 修复 + 5 项 FM3 追星 (AstroTracer) 修复 + True-RAW 食星者旁路（`s4-filmsim-astro`）

在 `s3-filmsim-bugfix` 基础上，进一步修复 FM3 Cortex-M3 防抖/追星副核（Section S，`0xA80000..0xABFFFF`）的全部 **5 项原厂追星与 O-GPS1 Bug**（`S4-B1` O-GPS1 `seq>12` 越界写防护、`S4-B2` 太阳日 → 恒星日角速度 $2\pi/86164.0905$、`S4-B3` `858.99 s` 无符号 `udiv` 防翻负、`S4-B4` `0x016200` 毫秒级 Q8 线性插值彻底消除曝光前 2 秒静止死区与 1 Hz 阶梯跳变、`S4-B5` 自检轨迹表 `301 -> 300` 越界修复），并推荐搭配 **`--true-raw`** 关闭 `ISO > 1600` 原厂 RAW “食星者（Star Eater）”暗星预滤波。写卡前自动串联 **FrEmulator + Unicorn Cortex-M3 双模拟器硬件门禁**：

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s4-filmsim-astro --true-raw --sd-root "/Volumes/K-5 II s"
```

> **注意**：`s4-filmsim-astro` 会同步升级机身内 FM3 防抖副处理器（Section S，主控 `FUN_104B506E` 全量 256 KiB 100% 逐字回读校验，失败自动重刷）。刷机前请确保电池电量 **> 80%**，升级进度条期间切勿断电；刷完后随时可用 `s0-stock` 或 `s3-filmsim-bugfix` 100% 刷回原厂 FM3 固件。

### Stage S5 — 最终收官全合集版（`s5-filmsim-final`，推荐）

在 `s4-filmsim-astro` 基础上进一步合入最后 **5 项 FR80 原厂 Bug 修复**（位于全 `0xFF` 空闲区 `0x107D2000..0x107D230C`，`780 B`，[../tools/fremu/ml_final_bugfix.s](../tools/fremu/ml_final_bugfix.s)）：**`W3C-B1`**（V-Shading 高光矫正 `-8` 偏移并幂等刷新 `hl_corr_eval`）、**`W3B-B1`**（`24p` 视频 `LV 0x01` 完整对齐 16:9 构图与上下黑边，同时保留 `CIS 0x09` 真 `24.00 fps` 传感器时序）、**`W3B-B2`**（剩余录制时间精确映射 `24p=2400`）、**`W3A-B5`**（Slice Bulb 放开冷却衰减、遵循 `ENABLE_DARK_FRAME_TV_RATIO`、修复 `K<1.0f` 漏写及四通道独立系数）与 **`W3A-B6`**（`+0x800` 四舍五入并保留 `>=0` 下限防无符号 `BLS` 打包器翻转白点）。合计 **20 项原厂 Bug 修复** + 20 语言虚拟胶片仓 + `--true-raw`；其余已知条目已在 [../notes/firmware-bugs-and-audit.zh-CN.md](../notes/firmware-bugs-and-audit.zh-CN.md) 全部标注 `无意修复 (WONTFIX)` / `误报勘误` / `架构说明` 收官。

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s5-filmsim-final --true-raw --sd-root "/Volumes/K-5 II s"
```
