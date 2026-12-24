English | [简体中文](camera-logs-and-adj.zh-CN.md)

# Camera logs and calibration (`ADJ`) dump formats (K-5 IIs 1.07)

> [!IMPORTANT]
> Only generic structural layouts, firmware partition IDs, sizes, and handler addresses are documented here. Real camera dumps (`backups/`), serial numbers, shutter counts, timestamps, and calibration values are never committed.

## 1. Backup files overview

All four backup scripts in `sdcard/backup-*/` are read-only camera→SD dumps produced by factory script commands:

| File | Size | Script command | Handler | Backing store |
| --- | --- | --- | --- | --- |
| `KB541CAM.LOG` | `0x2000` (8 KiB) | `CAM_LOG_DAT_READ` | `0x10610BA4` → `0x10616D94` | DSP Flash partition `0x01` (`0x1000` halfwords via `0x10482DE4`) |
| `KB541.ADJ` | `0xC0000` (768 KiB) | `DSP_ADJ_DAT_READ` | `0x10610688` → `0x10618D80` | 12 × 64 KiB DSP Flash partitions (section 3) |
| `KB541CPU.ADJ` | `0x4000` (16 KiB) | `CPU_ADJ_DAT_READ` | `0x105D3014` | Body Control CPU Flash `0x78000–0x7BFFF` |
| `KB541CPU.BIN` | `0x80000` (512 KiB) | `CPU_ROM_STORE` | `0x1061049C` | Full Body Control CPU Flash (Section C; `0x10000–0x6FFFF` matches official firmware 100.00%) |
| `KB541DSP.BIN` | `0xA00000` (10 MiB) | `DSP_ROM_STORE` | `0x1061057C` | Full FR80 main DSP Flash (Section D) |

All DSP Flash reads go through `0x10482DE4(flash_mgr, part_id, dst_buf, halfword_count)`, which transfers data in 16-bit big-endian halfwords (`LDUH`/`STH`).

## 2. `KB541CAM.LOG` (8 KiB, partition `0x01`)

`0x10616D94` allocates `0x2000` bytes, calls `0x10482DE4(mgr+0x40, 0x01, buf, 0x1000)`, and writes the raw buffer to `C:\KB541CAM.LOG`.

Structural layout (two 4 KiB pages, confirmed locally via `tools/parse_cam_log.py` — no private bytes published):

| Offset | Size | Structural state |
| --- | --- | --- |
| `0x0000–0x01FF` | 512 B | Active header / counter block (remainder of page 0 `0x0200–0x0FFF` is erased `0xFF`) |
| `0x1000–0x11FF` | 512 B | Active event/error log records |
| `0x1200–0x15FF` | 1 KiB | Zero-filled reserved log area |
| `0x1600–0x17FF` | 512 B | Trailer / metadata |
| `0x1800–0x1FFF` | 2 KiB | Erased `0xFF` padding |

No simple whole-file BE16/BE32 zero word-sum holds over the full 8 KiB dump. On-screen display (`CAMERA LOG DISP`, `0x10618A78..0x10618B90`) reads three live counters via `0x1062DAA0` / `0x1062DB82(obj, 0..2)`.

## 3. `KB541.ADJ` (768 KiB, 12 × 64 KiB partitions)

`0x10618D80..0x10618FA0` allocates `0xC0000` bytes and reads twelve `0x8000`-halfword (64 KiB) partitions sequentially:

| Offset in `KB541.ADJ` | Size | Flash partition ID | Notes |
| --- | --- | --- | --- |
| `0x00000–0x0FFFF` | 64 KiB | `0x0E` | Partially populated (~34 KiB `0xFF`) |
| `0x10000–0x1FFFF` | 64 KiB | `0x0F` | Active calibration table |
| `0x20000–0x2FFFF` | 64 KiB | `0x10` | Active calibration table |
| `0x30000–0x3FFFF` | 64 KiB | `0x11` | Mostly zero-filled |
| `0x40000–0x4FFFF` | 64 KiB | `0x12` | Densest calibration block (e.g., defect/shading maps) |
| `0x50000–0x5FFFF` | 64 KiB | `0x13` | Active calibration table |
| `0x60000–0x6FFFF` | 64 KiB | `0x14` | Reserved / mostly zero |
| `0x70000–0x7FFFF` | 64 KiB | `0x15` | Reserved / mostly zero |
| `0x80000–0x8FFFF` | 64 KiB | `0x0C` | Reserved / mostly zero |
| `0x90000–0x9FFFF` | 64 KiB | `0x0D` | Reserved / mostly zero |
| `0xA0000–0xAFFFF` | 64 KiB | `0x0A` | Small active header + zero fill |
| `0xB0000–0xBFFFF` | 64 KiB | `0x0B` | Small active table + zero fill |

Partition `0x02` (read at `0x1061927A`) sits outside `KB541.ADJ` and likely backs `KB541.USR` or user settings.

## 4. `KB541CPU.ADJ` (16 KiB)

`KB541CPU.ADJ` is byte-for-byte identical to `KB541CPU.BIN[0x78000..0x7BFFF]` (the live calibration/settings sector of the 512 KiB Body Control CPU Flash). Blocks `0x0000–0x27FF` are densely populated, `0x2800–0x37FF` are sparse, and `0x3800–0x3FFF` are erased `0xFF`. For the built-in `KB541ADJ.CSV` / `KB541TST.CSV` text import/export format (`":%04X", "%02X",...` with `"**"` wildcards), see [lens-and-body-ipc.md](lens-and-body-ipc.md).

## 5. Offline read-only tool

```bash
.venv/bin/python tools/parse_cam_log.py inspect-log backups/k5iis-107/KB541CAM.LOG
.venv/bin/python tools/parse_cam_log.py inspect-adj backups/k5iis-107/KB541.ADJ
.venv/bin/python tools/parse_cam_log.py inspect-cpu-adj backups/k5iis-107/KB541CPU.ADJ --cpu-bin backups/k5iis-107/KB541CPU.BIN
```

Unit tests (`tests/test_parse_cam_log.py`) use synthetic fixtures only.
