[English](video-mjpeg-and-limits.md) | 简体中文

# 视频 M-JPEG 编解码、码率量化表与录制上限（V1 & V2）

> 来源说明：基于 `fw/fwdc218b_dec.bin` 的只读静态反汇编与表提取（`tools/inspect_video_tables.py`、`K5SysParamHarness --disasm`）。不修改任何固件文件，也不作实机刷机结论。

## 1. 客观硬件边界

PENTAX K-5 IIs 视频录制采用 **OpenDML M-JPEG（`MJPG`）AVI** 容器 + 无压缩 PCM 音频（`auds` / `01wb`）。FR80/PRIME II SoC **没有硬件 H.264/AVC 编码器**，因此画质与码率调优只能作用于标准 JPEG 量化表、色度子采样、单帧字节预算与 SDHC 环形缓冲，而非帧间运动补偿压缩。

## 2. JPEG 量化表与 IJG 缩放引擎（V1）

| 符号 / 锚点 | 虚拟地址 | 说明 |
| --- | --- | --- |
| `jpeg_build_qtable_and_dht` | `0x10521328` | 构建 DQT 亮度/色度量化表与 DHT 表，经 `jpeg_table_buf_select`（`0x10691124`，10 处调用）写入硬件缓冲 |
| `jpeg_std_luma_qtable` | `0x1078E2B8` | 64 字节标准 IJG 亮度量化表（`[16, 11, 10, 16, 24, 40, 51, 61, ...]`） |
| `jpeg_std_chroma_qtable` | `0x1078E2F8` | 64 字节标准 IJG 色度量化表（`[17, 18, 24, 47, 99, ...]`） |
| `jpeg_std_dht_ac` | `0x1078E436` | 162 字节（`0xA2`）标准 JPEG AC 霍夫曼表（`00 01 02 03 11 04 05 21 31 ... fa`） |
| `video_res_table` | `0x107813EC` | 12 组大端 `uint16_t` `(w, h)`：`640×480`、`720×480`、`1280×720`、`1920×1080`、`960×720`、`1440×1080`、`720×576`、`832×480`、`1856×1080`、`1248×720`、`736×480`、`704×480` |
| `video_encoder_dims` | `0x1078F844` | 编码器 MCU 对齐尺寸：`1920×1080`、`1920×1088`（8 px 宏块对齐）、`640×480` |

### 已验证 IJG 质量缩放公式（`0x105215B8..0x1052168E`）

输入质量因子 `q` 放大 100 倍（`1..10000`，`5000` 对应 `Q50`）：

```c
uint32_t scale = (q > 5000) ? (10000 - q) / 50 : 500000 / q;
uint8_t out_q  = clamp((base_q[i] * scale + 50) / 100, 1, 255);
```

- `Q50`（`q = 5000`）：`scale = 100`，亮度 DC 保持 `16`。
- `Q90`（`q = 9000`）：`scale = 20`，前 8 项为 `[3, 2, 2, 3, 5, 8, 10, 12]`。
- `Q95`（`q = 9500`）：`scale = 10`，前 8 项为 `[2, 1, 1, 2, 2, 4, 5, 6]`。

### 底层 PRIME II 编解码硬件 MMIO 分布

中层 JPEG 服务（`0x10520000..0x10528000`）本身不直接写 MMIO，而是调用底层驱动 `0x10690000..0x10691500`：
- **`0x40030000..0x40031120`**（54 个寄存器）：PRIME II 主 ISP/JPEG 硬件模块。
- **`0x40150000..0x40151100`**（16 个寄存器）：次级缩放/编解码引擎。
- **`0x40090000..0x400921FB`**（14 个寄存器）：辅助硬件编解码 ASIC（同时承担 UI 精灵 Stage-2 解压，见 [ui-assets-and-strings.zh-CN.md](ui-assets-and-strings.zh-CN.md)）。
- **`0x40000000..0x4000E300`**：时钟与总线控制。
- **`0x40040004/06` 与 `0x40040804/06`**：LCD/Video DMA 使能。

*（顺带勘误：`0x1062B1E2` 实为 10 字节 `align16(R5) = (R5 + 15) & ~15` 辅助函数，而非 AVI 计算器。）*

## 3. 录制缓冲、25 分钟限时与 4 GiB 上限（V2）

| 符号 / 锚点 | 虚拟地址 | 已验证行为 |
| --- | --- | --- |
| `movie_alloc_staging_buf` | `0x1062C108` | 通过 `mem_alloc_named` `"(Movie)"` 申请 **`0xDBC00` B（`900,096 B` ≈ `879 KiB`）**；内存不足时休眠 64 ms（`0x101F5780`）循环重试 |
| 帧预算缓冲申请 | `0x1062B354..0x1062B378` | 按 `obj+0xCC`（单帧预算字节数）申请 `"(Movie)"`（`0x107A29D4`）命名池缓冲 |
| 最大帧数限时（两处） | `0x1062BF96..0x1062C09E`、`0x1062C298..0x1062C39E` | 调用 `fs_get_free_bytes`（`0x105001FA`），计算 `(free - 1) / *(obj+0xCC)`，随后将 `max_frames`（`obj+0x9C8`）钳制在 **`max_frames * frame_ms <= 0x0016E360`（`1,500,000 ms` = 25 min 00 s）** |
| `movie_check_under_4gb` | `0x10629B06..0x10629B42` | 由 `0x10627FE8` / `0x10628004` 引用。读取 `obj+0x67C`（OpenDML vs 旧模式），计算 `total_bytes = obj+0x1C + hdr + (index_entries << 3)`，当 **`total_bytes < 0xFCE00000`（`4,242,538,496 B` = 4 GiB − 50 MiB）时返回 `1`**，达到阈值返回 `0` |
| `movie_lv_event_log` | `0x10420764` | 经 `0x101F5AC6` 输出状态日志：`LV START`、`LV STOP`、`MOVIE START`（`0x10420838`）、`MOVIE STOP`（`0x10420840`）、`FORCE MOVIE END`（`0x1042089C`）、`MOVIE RECOMMEND AV`（`0x104208A4`） |
| `movie_avi_hdr_template` | `0x107A232C` | `"AVI hdrlINFOISFThydthymnJUNKmovi"` |
| `movie_avi_fourcc_table` | `0x107A25C8` | 共 28 个 FourCC 标签（含 `00dc`、`01wb`、`RIFF`、`AVI `、`AVIX`、`odml`、`dmlh`、`indx`、`ix00`、`ix01`、`MJPG`、`auds`） |
| `lv_temp_threshold_apply` | `0x1053B12C` | 当 `SYSPARAM` `LIVEVIEW_TEMPERATURE_FREE`（`idx 0x54`, `+0x179`）非零时，将 `obj+0x478/47A/47C` 三个热保护阈值抬高至 `200, 210, 220`（**关闭温控保护，慎用**） |

### 已排除误报

早期常量扫描曾将 `0x10796BB0`（`1500`）与 `0x1077695C`（`45000`）误疑为 25 分钟上限；直接核查证实它们位于单调阶梯查找表（`2000, 1875, 1750, 1625, 1500, ...` 与 `29000, 30000, ..., 47000`）内。真正的 25 分钟限时硬编码位于 `0x1062C028` 与 `0x1062C328` 的 `0x0016E360` ms。

### 码率与双上限瓶颈估算（`tools/inspect_video_tables.py bitrate-budget`）

按 32 kHz / 16-bit / 双声道 PCM 音频（`128 KB/s`）估算：

| 模式 | 估算视频码率 | 总写入速率 | 25 分钟帧数 | 触及 4 GiB − 50 MiB 时间 | 主瓶颈 |
| --- | ---: | ---: | ---: | ---: | --- |
| `1080p25` | 33.7 Mbps | 4.14 MB/s | 37,500 f | ~16.3 min | **4 GiB** |
| `1080p24_est` | 32.4 Mbps | 3.98 MB/s | 36,585 f | ~17.0 min | **4 GiB** |
| `720p30` | 19.4 Mbps | 2.43 MB/s | 45,454 f | ~27.8 min | **25 min** |
| `720p25` | 16.1 Mbps | 2.04 MB/s | 37,500 f | ~33.0 min | **25 min** |
| `vga30` | 7.8 Mbps | 1.06 MB/s | 45,454 f | ~63.9 min | **25 min** |

> 结论：在 FAT32 下提升 `1080p25` M-JPEG 码率会进一步缩短单文件时长（低于 ~16 分钟）；必须配合在 `movie_check_under_4gb` 返回 `0` 时触发的内存态自动续录机制。
