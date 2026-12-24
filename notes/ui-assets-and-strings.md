English | [简体中文](ui-assets-and-strings.zh-CN.md)

# UI Sprite Pipeline (SW Zero-RLE + PRIME II HW Codec) & 903×21 String Table

> Provenance: static disassembly and `.data`-init verification on `fw/fwdc218b_dec.bin`, verified offline via `tools/dump_ui_assets.py`. Not tested on physical hardware.

## 1. Two-Stage UI Sprite Decompression Pipeline

Static tracing from `ui_sprite_get_desc` (`0x104054D2`) through the background worker revealed a **two-stage software + hardware ASIC** decompression architecture:

| Stage | Routine / Peripheral | Mechanism |
| --- | --- | --- |
| Table 0 | Desc `0x10100008` (799 entries, IDs `0..798`), blob `0x10103E78` | Initialized from `.data` @ `0x1000AC08` → `0xC000465C` |
| Table 1 | Desc `0x10929DC8` (158 entries, IDs `1000..1157`), blob `0x1092AA38` | Initialized from `.data` → `0xC0004660` |
| **Stage 1 (SW)** | `0x10405382` | **Zero-RLE**: `0x00 <count>` expands to `<count>` zero bytes; any non-zero byte emits literally until `out_len == desc.data_size`. |
| **Stage 2 (HW)** | `0x104053CC` → worker `0x104CD90E` (opcode `4`) → `0x104CDF1C` → `0x1052467A` → `0x1069537C..0x1069569A` | **PRIME II Hardware Codec ASIC @ `0x40090000`**: resets bit `0x8000` (`0x40090000`), sets mode bits `0x0C` (`0x08` = decompress, `0x40090002`), writes 16B-aligned DMA src (`0x40090010`, `& 0x3FFFFFF0`) and dst (`0x40090014`), waits for IRQ event `0x20001`. |

There is **no FR80 software Stage-2 fallback** in ROM; 653/798 Table-0 and 138/157 Table-1 Stage-1 streams begin with the hardware codec header `0xDF 0xE0`.

### Stage-1 Verification Summary (`tools/dump_ui_assets.py sprites`)

| Table | Descriptor Addr | Blob Addr | Entries | Non-zero | `w*h == decoded` | Stage-1 Exact | `0xDF E0` Header |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Table 0 | `0x10100008` | `0x10103E78` | 799 | 798 | 794 | **798 / 798** | 653 |
| Table 1 | `0x10929DC8` | `0x1092AA38` | 158 | 157 | **157 / 157** | **157 / 157** | 138 |

## 2. Localized UI String Table (`0x1001915C..0x1002B9A8`, 903×21)

- Layout: **`903` rows × `21` language columns** of big-endian `uint32_t` ROM pointers (`84` bytes/row).
- Encoding:
  - Single-byte Latin languages (`0` EN, `1` FR, `2` DE, `3` ES, `4` PT, `5` IT, `6` SV, `7` NL, `14` DA, `15` FI, `16` PL, `17` CS, `18` HU, `19` TR) are obfuscated by `-9` and decoded via **`(byte + 9) & 0xFF`** until `0x00`.
  - Columns `8` and `20` use custom single-byte encodings; columns `9..13` hold 16-bit glyph/CJK codes.
- Example verified IDs (English column `0`): Row `0` → `"Initial Setting"`, Row `1` → `"Exit"`, Row `896` (`0x1002B75C`) → `"TEST MODE"`, Row `902` → `"+"`.

## 3. Tool Usage

```bash
.venv/bin/python tools/dump_ui_assets.py strings fw/fwdc218b_dec.bin --lang 0 --limit 20
.venv/bin/python tools/dump_ui_assets.py strings fw/fwdc218b_dec.bin --lang 0 --search "TEST MODE"
.venv/bin/python tools/dump_ui_assets.py sprites fw/fwdc218b_dec.bin --table all
.venv/bin/python tools/dump_ui_assets.py sprites fw/fwdc218b_dec.bin --table 0 --ids 1,8,9 --dump-stage1 /tmp/s1
```
