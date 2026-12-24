English | [简体中文](video-mjpeg-and-limits.zh-CN.md)

# Video M-JPEG Codec, Bitrate Q-Tables & Recording Limits (V1 & V2)

> Provenance: static disassembly and table extraction on `fw/fwdc218b_dec.bin` (`tools/inspect_video_tables.py`, `K5SysParamHarness --disasm`). No firmware files are modified and no claims are made from physical-camera flashing.

## 1. Hardware Boundary

The PENTAX K-5 IIs records **OpenDML M-JPEG (`MJPG`) AVI** video with uncompressed PCM audio (`auds` / `01wb`). There is **no hardware H.264/AVC encoder** inside the FR80/PRIME II SoC. Consequently, video quality/bitrate tuning operates on standard JPEG quantization tables, chroma subsampling, frame-size budgets, and SDHC ring buffering rather than inter-frame motion estimation.

## 2. JPEG Quantization Tables & IJG Scaling Engine (V1)

| Anchor | VA | Details |
| --- | --- | --- |
| `jpeg_build_qtable_and_dht` | `0x10521328` | Builds DQT Luma/Chroma & DHT tables into hardware buffers via `jpeg_table_buf_select` (`0x10691124`, 10 call sites) |
| `jpeg_std_luma_qtable` | `0x1078E2B8` | 64-byte standard IJG Luma Q-table (`[16, 11, 10, 16, 24, 40, 51, 61, ...]`) |
| `jpeg_std_chroma_qtable` | `0x1078E2F8` | 64-byte standard IJG Chroma Q-table (`[17, 18, 24, 47, 99, ...]`) |
| `jpeg_std_dht_ac` | `0x1078E436` | 162-byte (`0xA2`) standard JPEG AC Huffman table (`00 01 02 03 11 04 05 21 31 ... fa`) |
| `video_res_table` | `0x107813EC` | 12 `uint16_t` BE `(w, h)` pairs: `640×480`, `720×480`, `1280×720`, `1920×1080`, `960×720`, `1440×1080`, `720×576`, `832×480`, `1856×1080`, `1248×720`, `736×480`, `704×480` |
| `video_encoder_dims` | `0x1078F844` | Encoder MCU-aligned frame sizes: `1920×1080`, `1920×1088` (8-px macroblock pad), `640×480` |

### Verified IJG Quality Scaling Formula (`0x105215B8..0x1052168E`)

Parameter `q` is scaled by `100` (`1..10000`, where `5000` = `Q50`):

```c
uint32_t scale = (q > 5000) ? (10000 - q) / 50 : 500000 / q;
uint8_t out_q  = clamp((base_q[i] * scale + 50) / 100, 1, 255);
```

- At `Q50` (`q = 5000`): `scale = 100`, leaving Luma DC `16`.
- At `Q90` (`q = 9000`): `scale = 20`, yielding `[3, 2, 2, 3, 5, 8, 10, 12, ...]`.
- At `Q95` (`q = 9500`): `scale = 10`, yielding `[2, 1, 1, 2, 2, 4, 5, 6, ...]`.

### Low-Level PRIME II Hardware Codec MMIO Map

The mid-level JPEG service (`0x10520000..0x10528000`) delegates register writes to `0x10690000..0x10691500`:
- **`0x40030000..0x40031120`** (54 registers): main PRIME II ISP/JPEG hardware block.
- **`0x40150000..0x40151100`** (16 registers): secondary resize/codec engine.
- **`0x40090000..0x400921FB`** (14 registers): auxiliary hardware codec ASIC (also handles UI sprite Stage-2 decompression; see [ui-assets-and-strings.md](ui-assets-and-strings.md)).
- **`0x40000000..0x4000E300`**: clock/bus control.
- **`0x40040004/06` & `0x40040804/06`**: LCD/Video DMA enables.

*(Also corrected during Phase 3: `0x1062B1E2` is a 10-byte `align16(R5) = (R5 + 15) & ~15` helper rather than an AVI calculator.)*

## 3. Recording Buffers, 25-Minute Cap & 4 GiB Limit (V2)

| Anchor | VA | Verified Behavior |
| --- | --- | --- |
| `movie_alloc_staging_buf` | `0x1062C108` | Allocates **`0xDBC00` bytes (`900,096 B` ≈ `879 KiB`)** via `mem_alloc_named` `"(Movie)"`, retrying with 64 ms sleeps (`0x101F5780`) on OOM |
| Frame buffer alloc | `0x1062B354..0x1062B378` | Allocates per-frame budget `obj+0xCC` via `mem_alloc_named` `"(Movie)"` (`0x107A29D4`) |
| `movie_limit_frames` (two sites) | `0x1062BF96..0x1062C09E` & `0x1062C298..0x1062C39E` | Calls `fs_get_free_bytes` (`0x105001FA`), computes `(free - 1) / *(obj+0xCC)`, then clamps `max_frames` (`obj+0x9C8`) so **`max_frames * frame_ms <= 0x0016E360` (`1,500,000 ms` = 25 min 00 s)** |
| `movie_check_under_4gb` | `0x10629B06..0x10629B42` | Referenced at `0x10627FE8` / `0x10628004`. Checks `obj+0x67C` (OpenDML vs legacy): computes `total_bytes = obj+0x1C + hdr + (index_entries << 3)` and returns **`1` while `total_bytes < 0xFCE00000` (`4,242,538,496 B` = 4 GiB − 50 MiB)**, `0` once reached |
| `movie_lv_event_log` | `0x10420764` | Logs state transitions via `0x101F5AC6`: `LV START`, `LV STOP`, `MOVIE START` (`0x10420838`), `MOVIE STOP` (`0x10420840`), `FORCE MOVIE END` (`0x1042089C`), `MOVIE RECOMMEND AV` (`0x104208A4`) |
| `movie_avi_hdr_template` | `0x107A232C` | `"AVI hdrlINFOISFThydthymnJUNKmovi"` |
| `movie_avi_fourcc_table` | `0x107A25C8` | 28 FourCC tags including `00dc`, `01wb`, `RIFF`, `AVI `, `AVIX`, `odml`, `dmlh`, `indx`, `ix00`, `ix01`, `MJPG`, `auds` |
| `lv_temp_threshold_apply` | `0x1053B12C` | When `SYSPARAM` `LIVEVIEW_TEMPERATURE_FREE` (`idx 0x54`, `+0x179`) is non-zero, raises the 3 thermal cutoffs at `obj+0x478/47A/47C` to `200, 210, 220` (**defeats thermal protection — use caution**) |

### Disproved False Positives

Earlier naive constant scans flagged `0x10796BB0` (`1500`) and `0x1077695C` (`45000`). Direct inspection confirmed both sit inside monotonic lookup curves (`2000, 1875, 1750, 1625, 1500, ...` and `29000, 30000, ..., 47000`). The true 25-minute cap is `0x0016E360` ms (`1,500,000 ms`) at `0x1062C028` and `0x1062C328`.

### Estimated Bitrate & Limiting-Factor Budget (`tools/inspect_video_tables.py bitrate-budget`)

Assuming 32 kHz 16-bit stereo PCM audio (`128 KB/s`):

| Mode | Est. Video Mbps | Total MB/s | 25 min Frames | Est. Time to 4 GiB − 50 MiB | Limiting Factor |
| --- | ---: | ---: | ---: | ---: | --- |
| `1080p25` | 33.7 Mbps | 4.14 MB/s | 37,500 f | ~16.3 min | **4 GiB** |
| `1080p24_est` | 32.4 Mbps | 3.98 MB/s | 36,585 f | ~17.0 min | **4 GiB** |
| `720p30` | 19.4 Mbps | 2.43 MB/s | 45,454 f | ~27.8 min | **25 min** |
| `720p25` | 16.1 Mbps | 2.04 MB/s | 37,500 f | ~33.0 min | **25 min** |
| `vga30` | 7.8 Mbps | 1.06 MB/s | 45,454 f | ~63.9 min | **25 min** |

> Practical implication: on FAT32, raising `1080p25` M-JPEG bitrate further shrinks single-file duration below ~16 min unless paired with an in-memory seamless auto-restart hook triggered when `movie_check_under_4gb` returns `0`.
