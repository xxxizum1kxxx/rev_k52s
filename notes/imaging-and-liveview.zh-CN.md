[English](imaging-and-liveview.md) | 简体中文

# 成像、Live View、视频锚点与 `0x10100000` UI 精灵资源包

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态分析（`tools/inspect_blob_101.py`、反汇编与字符串/引用扫描）。本文未在实机上验证。

## 1. `0x10100000–0x101F3FFF` 区域定性（UI 精灵/图标包）

早期 Ghidra 在 `0x101xxxxx` 集中报告 2,363/2,381 处解码错误。静态验证（`tools/inspect_blob_101.py fw/fwdc218b_dec.bin`）确认该区**不是** ISP 微码或损坏指令，而是由 `0x104054A2` / `0x104054D2` 经描述符表 `0x101B4F4C` 索引的 **8-bpp 压缩 UI 精灵/图标包**：

- 头部（`0x10100000`）：`uint16_t table0_count = 799 (0x031F)`、`table1_start = 1000 (0x03E8)`、`table1_end = 1158 (0x0486)`。
- 描述符表（`0x10100008`，步长 `20` 字节 × `799` 项）：
  ```c
  struct ui_sprite_desc {
      uint32_t data_offset;   /* 相对像素块起点 0x10103E78 */
      uint32_t data_size;     /* 压缩/编码字节大小 */
      uint32_t decoded_size;  /* width * height（8-bpp） */
      uint32_t dst_offset;    /* 累加解压偏移 */
      uint16_t width;
      uint16_t height;
  };
  ```
- 第二段资源表指针（`0x101B4F50`）：**`0x1092AA38`**（对应 ID `1000..1157`，基址缓存于 `0xC0004660`；第一段基址缓存于 `0xC000465C`）。
- `inspect_blob_101.py` 实测汇总：
  - `table0_count = 799`、`nonzero = 798`、**`exact w*h == decoded_size = 794`**、`out_of_bounds = 0`
  - 像素块：`0x10103E78..0x101B61EA`，采样熵 `6.28 b/B`
  - 解码总大小：`3,606,528` B（3.44 MiB），压缩比 `≈ 0.243`
  - 代表条目：`[1] 176×48`、`[2] 208×48`、`[3] 480×64`、`[4] 480×64`、`[5–7] 160×64`、`[8–12] 32×32`。

## 2. Live View、视频、RAW 与高价值 `SYSPARAM` 挂钩点

| 功能 / 键名 | 地址 / 索引 | 调用点与说明 |
| --- | --- | --- |
| `LIVEVIEW TEST -EN-/-DIS-` | `0x1061319A` | 字符串 `0x107A0C48` / `0x107A0C60`，调用 `factory_osd_draw`（`0x1060C722`） |
| `LIVEVIEW_TEMPERATURE_FREE` | `idx 0x54`（`+0x179`） | `0x1053B12C` 将 `obj+0x478/47A/47C` 覆写为 `200, 210, 220` |
| `LV_DEBUG_SW` | `idx 0x43`（`+0x120`） | `0x105330EC`、`0x10545E7C`、`0x10546E74`（转调 `0x1053E762` → `0x10546E4E`） |
| `ENABLE_PHASE_CTL_GUI` | `idx 0x2B`（`+0x115`） | `0x102A89A2`、`0x102A8E76`、`0x102A9312`、`0x102A9BC2`、`0x1052B844`、`0x10556CE0` |
| `SYSPARAM` `idx 0x55` | `idx 0x55`（`+0x17A`） | `0x106AF054`（与 `ENABLE_SR_TRIGGER_26KHZ` `idx 0x56` @ `0x106AF084` 相邻） |
| `ENABLE_SR_EVALUATION` | `idx 0x57`（`+0x24`） | `0x104FF788`（`"(CaptureProcess)"`，转储 `0x4000` B） |
| `ENABLE_RELEASE_LAP_TIME_DISPLAY` | `idx 0x58`（`+0x125`） | `0x1052AE46` / `0x10533E60` → `0x102AA564`（受 `obj+0x350 == 1` 门控） |
| `DAC_DUMP` / `DAC_STORE_IMG` | `0x1053BEEE` / `0x1053BFA2` | 写出 `C:\%08d.bin`（`0x9600` B）/ `C:\%08d.jpg` |
| 容器格式字符串 | `0x10794D78/7C/8C` | `"PEF"`、`"DNG"`、`"AVI"`（OpenDML 头模板 `"AVI hdrlINFOISFThydthymnJUNKmovi"` @ `0x107A232C`，FourCC 表 `"strlstrhstrfindxodmldmlhix00ix01moviidx1IDITINFOISFTvidsmjpgMJPGaudshydthymnJUNK"` @ `0x107A25E8`） |
| `(Movie)` 与 `(AudioService)` | `0x1062B36A` / `0x1063E850` | OpenDML **M-JPEG（`MJPG`）** AVI 复用器（`0x106246E8..0x10624EE6` 见 `720`/`480` 立即数维度）与 `auds` 音轨 |
| `C:\MOV%04d.RAW` | `0x10552C2A` | `(LiveViewService)` 内的 RAW 视频帧转储函数（`lv_raw_dump_movie`，`0x10552BDE`）— 见 [video-sensor-and-raw.zh-CN.md](video-sensor-and-raw.zh-CN.md) |
| `C:\SR%04d.bin` | `0x104FF866` | `0x4000` 字节 SR 评估遥测转储（见 [telemetry-and-services.zh-CN.md](telemetry-and-services.zh-CN.md)） |
| `SysParam_instance` / `SysParam_get` | `0x104A5A40` / `0x104A5ACE` | 通过 89 项跳转表 `0x10780E6C` 统一分发 |
| `ISO_NR` / `ISO_ADJ_GAIN` | `0x10780B12` / `0x10780D98` | 控制 ISO 降噪与增益校准的 `SYSPARAM` 键 |

说明：实际快门/光圈/曝光执行指令经由 C 段 FR 机身控制 CPU（`0x1049C11A..0x1049CBAE`，[bodycpu-fr.zh-CN.md](bodycpu-fr.zh-CN.md)）完成；SR/DR/天体追踪执行器环路运行在 FM3 Cortex-M3 副处理器上（[subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)）。

Phase 3 视频录制增强深度分析（M-JPEG 量化表与限制、传感器/曝光/`MOV.RAW`、音频/HDMI/ISP 及 FrEmulator 视频辅助 HUD PoC）详见：
- [video-mjpeg-and-limits.zh-CN.md](video-mjpeg-and-limits.zh-CN.md)（V1–V2）
- [video-sensor-and-raw.zh-CN.md](video-sensor-and-raw.zh-CN.md)（V3）
- [video-audio-hdmi-isp.zh-CN.md](video-audio-hdmi-isp.zh-CN.md)（V4–V7）
