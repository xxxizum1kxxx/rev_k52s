English | [简体中文](video-mjpeg-and-limits.zh-CN.md)

# Video M-JPEG Codec, Bitrate Q-Tables & Recording Limits (V1 & V2)

> Provenance: Sections 1–4 are read-only static disassembly and table extraction on `fw/fwdc218b_dec.bin` (`tools/inspect_video_tables.py`, `K5SysParamHarness --disasm`); Section 5 includes real K-5 IIs (1.07) hardware bench verification via `tools/verify_video_clips.py` (`MAD=0.0` consecutive-frame pixel checks). Stock firmware files remain strictly read-only.

## 1. Hardware Boundary

The PENTAX K-5 IIs records **OpenDML M-JPEG (`MJPG`) AVI** video with uncompressed PCM audio (`auds` / `01wb`). There is **no hardware H.264/AVC encoder** inside the FR80/PRIME II SoC. Consequently, video quality/bitrate tuning operates on standard JPEG quantization tables, chroma subsampling, frame-size budgets, and SDHC ring buffering rather than inter-frame motion estimation.

## 2. JPEG Quantization Tables & IJG Scaling Engine (V1)

| Anchor | VA | Details |
| --- | --- | --- |
| `jpeg_build_qtable_and_dht` | `0x10521328` | Builds DQT Luma/Chroma & DHT tables into hardware buffers via `jpeg_table_buf_select` (`0x10691124`, 10 call sites) |
| `jpeg_std_luma_qtable` | `0x1078E2B8` | 64-byte standard IJG Luma Q-table (`[16, 11, 10, 16, 24, 40, 51, 61, ...]`) |
| `jpeg_std_chroma_qtable` | `0x1078E2F8` | 64-byte standard IJG Chroma Q-table (`[17, 18, 24, 47, 99, ...]`) |
| `jpeg_std_dht_ac` | `0x1078E436` | 162-byte (`0xA2`) chroma AC Huffman symbol list (`00 01 02 03 11 04 05 21 31 ... fa`) |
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

## 4. Exact Movie Bitrate Tables, Chroma Subsampling & Real 1D Gamma/Tone Curves (Wave 2.5)

- **Exact target/max frame-byte tables (`0x1078BBCC..0x1078BBFB`, consumers `0x104FFDEC` / `0x104FFED4`)**:
  - Formula: `target = (((w * h * 3) / 2) * 100 / table[idx] + 15) & ~15`, `max = (target * 120 / 100 + 15) & ~15` (`★★★→idx 1`, `★★→idx 2`, `★→idx 3`).
  - `1920×1088` (`0x1078BBCC`: `[1, 760, 1000, 1400]`) @ 25 fps: `★★★` **`412,304 B/f (82.46 Mbps, max 98.95 Mbps)`**, `★★` `313,344 B/f (62.67 Mbps)`, `★` `223,824 B/f (44.76 Mbps)`.
  - `1280×720` (`0x1078BBDC`: `[1, 650, 1000, 1400]`): `212,688 / 138,240 / 98,752 B/f` (`51.05 / 33.18 / 23.70 Mbps` at 30 fps).
  - `640×480` (`0x1078BBEC`: `[1, 650, 1000, 1400]`): `70,896 / 46,080 / 32,928 B/f`.
- `0x1054F8E2` selects `2` (4:2:0) with each chroma plane one quarter the luma size. The loop at `0x10553134..0x10553198` allocates four pairs of `0x3FC000`-byte buffers and stores pointers at `+138C` and `+13A4`. The 4:2:2 mode changes the plane offsets and fits those existing allocations. See section 5.
- **Hidden frame-rate table (`0x107A25B4`)**: `dwMicroSecPerFrame = [41666 (24p), 40000 (25p), 33333 (30p), 16666 (60p), 10000 (100p)]`. No `1080p` block against `30 fps` was found in `0x1052B942` / `0x1053DDB0`.
- [JPEG feedback checks for S3-B2](jpeg-feedback.md) show that `0x104CB5BA` preserves quality at 95–105%. Below 90%, qualities 100–199 wrap to 10000. The scheduled reproduction uses synthetic lengths on still task 21. Occurrence during movie recording remains unverified.
- **Real 4×4096 B ISP Gamma & 22×256 14-bit Tone-Curve banks**: `0x107B3EF2`, `0x107B8BB6`, `0x107B4EF2`, `0x107B9BB6` (`12b→8b`), 14-bit curve bank `0x107B5FB4` (peak `16294`), and movie-only 3×256 B filter bank `0x107C821C` (dump via `tools/inspect_video_tables.py movie-rates` / `gamma-luts`).

## 5. Wave 3 Breakthroughs: `1080p30` Unlock (4 B) & Zero-Alloc `4:2:2` Movie Capture (8 B)

- **`1080p30` is gated ONLY in the Movie Menu UI (`0x1040AC1A..0x1040AD5A`, widget `0x01170014`)**: Every downstream stage (`0x1052B942`, `0x10552664 → 0x05`, `CCisDriver::set_lv_mode` → `0x18` → `TimingMgr` Row 4 `30.00 fps`, `0x10534DAC`, and all 4 callers of `0x107A25B4[2] = 33,333 µs`) already supports `1080p30` natively.
  - Surgical 4-byte patch (implemented offline as `--unlock-1080p30` in `mods/build_fw.py`):
    - `0x1040AC34` (`0x40AC34`): `a8 1c → a8 2c` (`CMP #1,R12 → CMP #2,R12`)
    - `0x1040AD0E` (`0x40AD0E`): `c0 10 → c0 20` (`LDI:8 #1,R0 → LDI:8 #2,R0`)
  - Throughput (incl. `128 kB/s` audio): `★★★` = **12.50 MB/s target / 14.97 MB/s peak** (tight on SDHC), `★★` = **9.53 / 11.41 MB/s**, `★` = **6.84 / 8.19 MB/s**.
- **`1080p24` & `720p60` status**: `1080p24` (`a8 0c` / `c0 00`) hits **`W3B-B1`** (`0x105526B4` selects 3:2 `0x01` instead of 16:9) and **`W3B-B2`** (UI timer uses 25 fps). `720p60` exists in `0x107A25B4[3]` and `TimingMgr` Row 5 (`60.00 fps`) but is omitted from `0x1052B94E`, `0x10552664`, and `0x107C3318` (**`W3B-B3`**).
- **`4:2:2` M-JPEG movie capture — ZERO extra RAM needed (8 B patch)**: Both 4-slot movie YUV pools (`this+0x138C/13A4`, `0x1055314A/72`) are **already allocated at full `4:2:2` size (`0x3FC000` B = `1920×1088×2` each, 31.875 MiB total)** (**`W3B-B4`**), resize input is already `4:2:2`, and HW resize (`0x10525324`) + HW JPEG (`0x10520854`) already support `fmt = 1`.
  - Surgical 8-byte patch (implemented offline as `--enable-422` in `mods/build_fw.py`): `0x1054AE58` (`c0 2c→c0 1c`), `0x1054DFA4` (`b0 2c→b0 1c`), `0x1054F8E2` (`c0 21→c0 11`), `0x1054F9C6` (`b0 2c→b0 1c`).
- **Hardware Bench Verification & Real-Time Limits (K-5 IIs 1.07, pixel-verified via `tools/verify_video_clips.py`)**: While `SOF0` confirms hardware `YUV 4:2:2` output is functionally valid (`[(1, 0x21, 0), (2, 0x11, 1), (3, 0x11, 1)]`), strict consecutive-frame pixel-diff audits (`MAD=0.0`) falsified earlier header-only "0 dropped frames" claims and revealed two hard body limits:
  1. **PRIME II M-JPEG ceiling (`~1.22–1.25 Mblk/s`)**: `YUV 4:2:2` (+33.3% 8×8 blocks) pushes every high-res mode over the wall (`3x3OG`: `20–36%` 1 Hz burst dup; `24p HQ` / `2.39W` / `1080p25`: `50%` `.D.D.D`). Even in `YUV 4:2:0`, `1080p30` (`1.47 Mblk/s`) drops `24.5–26.5%` (`22.1–22.7 fps` effective). Consequently, `mods/video` defaults to `YUV 4:2:0` (`Mode 0 1080p25`: `0.0%` dup, `720p30`: `0.3%` dup, `3x3 Open-Gate 1616×1072`: `0.0%` dup, `2.39:1 Wide 2176×912`: `0.7%` dup `CLEAN`), while `--enable-422` and `--unlock-1080p30` remain opt-in experimental tweaks.
  2. **No stutter-free `48p` mode**: `Slot 1` (`932` rows) rejects `HD=400` (black LV) and slips to `24.00 Hz` at `HD=517`. `Slot 4` (`644` rows) runs true `48.00 Hz`, but PRIME II's empirical frame floor (`~12.8 ms + 0.40 µs/block`) caps `720p48` at `~24.4–25.2 fps` (`47.5–49.2%` dup), and even `1024×576 @ 48p` at `4.2 MB/s` still hits `23.5–29.9%` 1 Hz burst drops (`33.7–36.7 fps` eff.) during the `0.44–0.54 s/s` SDHC write flush stall. `48p` was therefore removed from `mods/video`.
  3. **Slot 6 PAR & SD staging**: `FUN_1054de56` (`0x1054DF3C`) omitted `LV 0x10`'s `3:2` vertical pixel pitch (`0x0180`), causing `1.489×` horizontal stretch until patched. Direct A/B tests on `24p HQ` confirmed `2.0 MiB` SD write staging (`5.4%` dup) strictly outperforms stock `879 KiB` (`8.9%` dup).
- *Clarification:* All 12 callers of `0x107813EC` belong to the **TV/HDMI/OSD display output table**, not movie recording.
