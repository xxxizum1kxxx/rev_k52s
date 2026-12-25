[English](video.md) | 简体中文

# 模块 3：视频增强套件（`mods/video` — 按需启用）

在默认强制启用的 `bugfix` 底座之上，向 [`mods/build_fw.py`](../../mods/build_fw.py) 传入 `--enable video` 即可启用视频增强模块，可与 `filmsim`、`--true-raw` 任意叠加：

```bash
python3 mods/build_fw.py build --enable video --out /tmp/k5iis_bugfix_video.bin
python3 mods/build_fw.py build --enable filmsim --enable video --true-raw --out /tmp/k5iis_all.bin
python3 mods/build_fw.py write-sd --enable video --sd-root "/Volumes/K-5 II s"
```

> M-JPEG 管线、码率表、`4:2:2` 缓冲池与 `TimingMgr` 时序行的逆向背景见 [../../notes/video-mjpeg-and-limits.zh-CN.md](../../notes/video-mjpeg-and-limits.zh-CN.md) 与 [../../notes/imx071-sensor-modes.zh-CN.md](../../notes/imx071-sensor-modes.zh-CN.md)。

> [!WARNING]
> 以下全部功能均已在 Nikon FrEmulator 中实跑打补丁后的 FR80 指令验证（`tools/fremu/K5VideoModHarness.java`），但**尚未在实机上验证**。新的传感器时序（`TimingMgr` Row 11 `24.0002 fps`、`48.00 fps` 路由）、SD 卡持续写入能力与发热表现需上机确认。请随时备好 `stock` 回退包（`MENU + 开机`）。

## 1. 架构与隔离

- **ROM 与 SRAM**：将 [`mods/video/video.s`](../../mods/video/video.s) 汇编至 `0x107CF000..0x107D1FFF`，Flat-Log 4 KiB 伽马 LUT 位于 `0x107D2800..0x107D37FF`，运行时状态位于 `0x6A017900..0x6A0179FF`。与 `bugfix`（`0x107D2000..0x107D27FF`）及 `filmsim`（`0x107CD800..0x107CEFFF`、`0x6A017800`）零字节重叠。
- **钩子**：28 处指令对齐的 Cave 钩子、18 处原地常量/表补丁，以及「视频设置」`Screen 0x0117` 虚表的 `onShow` / `onHide` 两个槽位。4 个按键钩子位于 `key_is_*` 函数体 `+0x08` 偏移，与 `filmsim` 的序言钩子无缝串联。
- **静态拍照零影响**：静态 LiveView（`R6 = 0`）、静态照片分辨率与「自定义影像」`Screen 0x0113`（`CISC` 哨兵）全部直通。驱动层钩子只读取状态块、绝不初始化，因此在打开视频菜单之前，冷启动行为与原厂完全一致。
- **不启用即原厂**：未传 `--enable video` 时，构建器强制校验全部视频 Cave、数据表与钩子点为 0 字节差异（`VIDEO_PROTECTED_WHEN_DISABLED`）。

## 2. 内置底层升级（启用 `video` 即生效）

| 升级项 | 说明 |
| --- | --- |
| `YUV 4:2:2` M-JPEG | 复用原厂已预分配的 `0x3FC000` 缓冲池，零额外内存 |
| `2.0 MiB` SD 写入暂存 | 4 处立即数 `0xDBC00 (879 KiB) -> 0x200000`（`LDI:8 #2; LSL2 #4`） |
| 24 小时单段计时 | 25 分钟上限提升到 24 小时（FAT32 4 GiB 限制由下文无缝续录处理） |
| 解锁原生 `1080p30` | 视频菜单 `1080p25` 档位替换为原生 `TimingMgr` Row 4 `30.00 fps` |

启用 `--enable video` 时，`--clean-hdmi`、`--no-25min`、`--unlock-1080p30`、`--enable-422` 四个 CLI 微调会被自动去重（构建日志中会注明）；`--true-raw` 保持独立。

## 3. 四种新视频模式

| # | 名称 | 传感器读出 | 输出 | 目标码率（★★★） |
| --- | --- | --- | --- | --- |
| 0 | 原厂菜单 | 原厂选择 | `1080p24/25/30`、`720p`、`VGA`（现为 4:2:2） | 原厂 |
| 1 | `16:9 24p HQ` | Slot 6 `2432×912`（4928 全宽、2:1 模拟合并）@ Row 11 `24.0002 fps` | `1920×1080 @ 24.00 fps` | `415,744 B/帧` ≈ `80.9 Mbps` |
| 2 | `16:9 48p HQ` | Slot 1 `1620×912` @ `CIS 0x10` Row 3 `48.00 fps` | `1280×720 @ 48.00 fps`，PCM 音频同步 | `245,760 B/帧` ≈ `95.4 Mbps` |
| 3 | `3x3 全开门` | Slot 0 `1620×1072` 全幅 3:2 APS-C 3×3 读出 | `1616×1072 @ 24.00 fps` | `421,888 B/帧` ≈ `82.1 Mbps` |
| 4 | `2.39:1 宽屏` | Slot 6 `2432×912`（垂直 1:1） | `2176×912 @ 24.00 fps`（2.2K 宽银幕） | `430,080 B/帧` ≈ `83.6 Mbps` |

- 码率已含约 1 Mbps PCM 音频。`★★` 取目标的 75 %，`★` 取 53 %。
- 所有缓冲均装得进原厂 `0x3FC000` 池（最大 `2176×912×2 = 3,969,024 B`）。`movie_setup_enc_planes` 中多余的 `res_idx == 1 -> 1088` 强制已移除，自定义高度得以生效。
- OpenDML AVI 文件头（`avih`、`strh`、`strf`）在有声/无声两种模式下都写入精确的宽高与 `dwMicroSecPerFrame`（24p 为 `41666`，48p 为 `20833`，复用原厂闲置的 60p 槽位）。
- **SD 卡**：模式 2 在 `★★★` 下需约 `11.9 MB/s` 持续写入，请使用高速 UHS-I 卡，掉帧时改用 `★★`。模式 1/3/4 约需 `10.1–10.5 MB/s`。

## 4. 三轴曝光锁定

| 曝光模式 | 光圈 | 快门 | ISO |
| --- | --- | --- | --- |
| `自动 (P)` | 原厂 | 自动 | 自动 |
| `固定 Av` | 锁定（`cam_param 0x010F = 固定`） | 自动 | 自动 |
| `电影 TAv` | 锁定 | `180°`（= 帧周期 / 2：24p 为 `1/48`、48p 为 `1/96`）或手动 | 自动，按锁定快门补偿 |
| `全手动 (M)` | 锁定 | 手动 `1/24 .. 1/4000 s` | 手动 `ISO 100 .. 12800` |

- K 卡口光圈由机械拨杆收缩：请在录制前设好，录制中无法无声调整。
- `电影 TAv` 自动 ISO：`增益 = AE 增益 × AE 曝光时间 / 锁定快门`（钳位 `ISO 100..12800`），例如 AE 需要 `~1/25 s @ ISO 200`、快门锁定 `1/100 s` 时得到 `~ISO 800`。
- 快门钳位在 `帧周期 − 64 µs` 以内，绝不会超过帧时间。

## 5. 「视频 2/2」页面（位于视频设置 `Screen 0x0117` 内）

打开原厂视频设置菜单后，按 **`ERASE`**、在最后一行继续 **`▼`**，或在第一行继续 **`▲`**，即可翻到 `视频 2/2`：

| 行 | 选项 |
| --- | --- |
| `Mode` | `Stock (422)` / `16:9 24p HQ` / `16:9 48p HQ` / `3x3 Open-Gate` / `2.39:1 Wide` |
| `Exposure` | `Auto (P)` / `Fixed Av` / `Cinema TAv` / `Manual (M)` |
| `Shutter` | `AUTO` / `180°` / `1/24 .. 1/4000` |
| `ISO` | `AUTO` / `100 .. 12800` |
| `Gamma` | `Standard` / `Shadow-Lift`（原厂 `0x107B4EF2`）/ `Flat-Log`（自定义 `0x107D2800`） |
| `MicGain` | `Auto AGC` / 手动 `-6 / 0 / +6 / +12 / +20 dB`（关闭 WM8978 ALC） |
| `4GB/HDMI` | 4 GiB 自动续录 `ON/OFF` × HDMI `OSD/纯净输出` |

`▲/▼` 选择行，`◀/▶` 或任一电子拨轮修改数值，`GREEN` 恢复该行默认值，`OK` / `MENU` / `ERASE` 返回 `视频 1/2`。

## 6. `-MV` 实时快捷键（待机与录制中均可用）

| 按键 | 作用 |
| --- | --- |
| `ISO` | 进入 ISO 调节；转动任一拨轮在 `AUTO / 100 .. 12800` 间步进；`OK` 退出 |
| `ERASE` | 进入快门调节（`AUTO / 180° / 1/24 .. 1/4000`）；`P`/`Av` 自动升级为 `电影 TAv` |
| `AE-L` | 一键冻结 / 解冻当前快门与 ISO（零跳变） |
| `GREEN` | 重置当前调节的轴 |

LiveView 顶部会显示一行紧凑状态角标（模式、曝光模式、快门、ISO；调节或锁定时为黄色）。`2.39:1 宽屏`模式下会在 `y = 106` 与 `y = 374` 绘制 1 像素构图参考线。

## 7. 配套功能

- **4 GiB 无缝续录**：接近 FAT32 上限（`0xFCE00000`）时自动关闭当前文件，并通过一次性 `SWR` 脉冲自动重新开始录制（分段处有短暂间隙）。
- **WM8978 手动麦克风增益**：关闭 ALC（`R0x20 = 0x038`）并固定输入 PGA（每级 `0.75 dB`，`+20 dB` 使用 ADC 升压级）。
- **纯净 HDMI 开关**：仅写入 `0x400408C0 = 0x8000`（低有效 HDMI OSD 叠加），机身背屏 OSD（`0x400400C0`）保持开启。

## 8. 验证

每次带 `--enable video` 的构建都会对最终输出镜像运行 [`K5VideoModHarness`](../../tools/fremu/K5VideoModHarness.java)：

- **V0** 冷启动隔离、静态拍照直通、与 `filmsim` `Screen 0x0113` 共存。
- **V1** 4 种模式端到端：LV 槽位 / CIS 路由、输出尺寸、缩放高度、JPEG 裁切、`4:2:2` 平面布局、单帧预算、`fps_int`，以及真实 OpenDML AVI 文件头（有声与无声）；LV `0x10` 16:9 取景与 `bugfix` `W3B-B1` 共存。
- **V2** `P` / `Av` / `TAv` / `M`、24p 与 48p 下的 `180°` 快门、TAv 自动 ISO 补偿与 AE-L 冻结。
- **V3** `视频 1/2 ↔ 2/2` 翻页与全屏渲染、`-MV` ISO/快门快捷键、`2.39:1` 参考线、伽马 LUT、WM8978 SPI 控制字、纯净 HDMI 与 4 GiB 续录脉冲。

也可单独运行：`tools/fremu/build.sh --verify-video <patched_fr80_dec.bin>`。
