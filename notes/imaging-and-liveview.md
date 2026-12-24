English | [简体中文](imaging-and-liveview.zh-CN.md)

# Imaging, Live View, movie anchors, and `0x10100000` UI sprite pack

> Provenance: static analysis of `fw/fwdc218b_dec.bin` (`tools/inspect_blob_101.py`, disassembly, string/xref scans). No claims are made from real-camera execution.

## 1. Mystery of `0x10100000–0x101F3FFF` solved (UI sprite pack)

Earlier Ghidra analysis logged 2,363/2,381 decode errors in `0x101xxxxx`. Static inspection (`tools/inspect_blob_101.py fw/fwdc218b_dec.bin`) confirms it is **not** ISP microcode or corrupted FR80 instructions — it is a **compressed 8-bpp UI sprite and icon pack** indexed by `0x104054A2` / `0x104054D2` via descriptor table `0x101B4F4C`:

- Header (`0x10100000`): `uint16_t table0_count = 799 (0x031F)`, `table1_start = 1000 (0x03E8)`, `table1_end = 1158 (0x0486)`.
- Descriptor table (`0x10100008`, stride `20` bytes × `799` entries):
  ```c
  struct ui_sprite_desc {
      uint32_t data_offset;   /* relative to pixel blob @ 0x10103E78 */
      uint32_t data_size;     /* compressed / encoded byte size */
      uint32_t decoded_size;  /* width * height (8-bpp) */
      uint32_t dst_offset;    /* cumulative decoded buffer offset */
      uint16_t width;
      uint16_t height;
  };
  ```
- Secondary table pointer (`0x101B4F50`): **`0x1092AA38`** (serves IDs `1000..1157`, base pointer cached at `0xC0004660`; primary base cached at `0xC000465C`).
- `inspect_blob_101.py` summary on `fw/fwdc218b_dec.bin`:
  - `table0_count = 799`, `nonzero = 798`, **`exact w*h == decoded_size = 794`**, `out_of_bounds = 0`
  - `blob`: `0x10103E78..0x101B61EA`, `sample_entropy = 6.28 b/B`
  - `decoded_size` total = `3,606,528` B (3.44 MiB), `compression_ratio ≈ 0.243`
  - Sample entries: `[1] 176×48`, `[2] 208×48`, `[3] 480×64`, `[4] 480×64`, `[5–7] 160×64`, `[8–12] 32×32`.

## 2. Live View, Movie, RAW, and high-value `SYSPARAM` hooks

| Feature / key | Address / index | Callers / details |
| --- | --- | --- |
| `LIVEVIEW TEST -EN-/-DIS-` | `0x1061319A` | Strings `0x107A0C48` / `0x107A0C60`, calls `factory_osd_draw` (`0x1060C722`) |
| `LIVEVIEW_TEMPERATURE_FREE` | `idx 0x54` (`+0x179`) | `0x1053B12C` overrides `obj+0x478/47A/47C` to `200, 210, 220` |
| `LV_DEBUG_SW` | `idx 0x43` (`+0x120`) | `0x105330EC`, `0x10545E7C`, `0x10546E74` (calls `0x1053E762` → `0x10546E4E`) |
| `ENABLE_PHASE_CTL_GUI` | `idx 0x2B` (`+0x115`) | `0x102A89A2`, `0x102A8E76`, `0x102A9312`, `0x102A9BC2`, `0x1052B844`, `0x10556CE0` |
| `SYSPARAM` `idx 0x55` | `idx 0x55` (`+0x17A`) | `0x106AF054` (companion to `ENABLE_SR_TRIGGER_26KHZ` `idx 0x56` @ `0x106AF084`) |
| `ENABLE_SR_EVALUATION` | `idx 0x57` (`+0x24`) | `0x104FF788` (`"(CaptureProcess)"`, dumps `0x4000` B) |
| `ENABLE_RELEASE_LAP_TIME_DISPLAY` | `idx 0x58` (`+0x125`) | `0x1052AE46` / `0x10533E60` → `0x102AA564` (gated on `obj+0x350 == 1`) |
| `DAC_DUMP` / `DAC_STORE_IMG` | `0x1053BEEE` / `0x1053BFA2` | Writes `C:\%08d.bin` (`0x9600` B) / `C:\%08d.jpg` |
| Container format strings | `0x10794D78/7C/8C` | `"PEF"`, `"DNG"`, `"AVI"` (OpenDML header templates `"AVI hdrlINFOISFThydthymnJUNKmovi"` @ `0x107A232C`, FourCC block `"strlstrhstrfindxodmldmlhix00ix01moviidx1IDITINFOISFTvidsmjpgMJPGaudshydthymnJUNK"` @ `0x107A25E8`) |
| `(Movie)` & `(AudioService)` | `0x1062B36A` / `0x1063E850` | OpenDML **M-JPEG (`MJPG`)** AVI muxer (`720`/`480` immediate dims in `0x106246E8..0x10624EE6`) with `auds` PCM track |
| `C:\MOV%04d.RAW` | `0x10552C2A` | Raw movie frame dump hook (`lv_raw_dump_movie`, `0x10552BDE`) inside `(LiveViewService)` — see [video-sensor-and-raw.md](video-sensor-and-raw.md) |
| `C:\SR%04d.bin` | `0x104FF866` | `0x4000`-byte SR evaluation telemetry dump ([telemetry-and-services.md](telemetry-and-services.md)) |
| `SysParam_instance` / `SysParam_get` | `0x104A5A40` / `0x104A5ACE` | Central lookup via 89-entry jump table `0x10780E6C` |
| `ISO_NR` / `ISO_ADJ_GAIN` | `0x10780B12` / `0x10780D98` | `SYSPARAM` keys controlling ISO noise reduction and gain calibration |

Note: actual exposure/aperture/shutter actuation commands are forwarded to the Section C FR Body Control CPU (`0x1049C11A..0x1049CBAE`, [bodycpu-fr.md](bodycpu-fr.md)), while SR/DR/Astrotracer actuator loops run on the FM3 Cortex-M3 Sub-CPU ([subcpu-arm.md](subcpu-arm.md)).

For Phase 3 deep video-recording analysis (M-JPEG Q-tables & limits, sensor/exposure/`MOV.RAW`, audio/HDMI/ISP, and the FrEmulator Video Assist HUD PoC), see:
- [video-mjpeg-and-limits.md](video-mjpeg-and-limits.md) (V1–V2)
- [video-sensor-and-raw.md](video-sensor-and-raw.md) (V3)
- [video-audio-hdmi-isp.md](video-audio-hdmi-isp.md) (V4–V7)
