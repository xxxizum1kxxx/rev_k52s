#!/usr/bin/env python3
"""Offline statistical analyzer for PENTAX K-5 IIs (Sony IMX071) RAW/DNG/VFPND files.

Pure Python standard library (zero external dependencies). Detects:
  - Overscan geometry (5056x3346 full readout with Virtual Dummy / OB rows vs active crop)
  - Black clipping (%) and white saturation (%)
  - Read-noise / dark-current sigma per Bayer channel (R, Gr, Gb, B)
  - Digital gain histogram combing (empty-bin gap ratio between P10 and P90)
  - Baked high-ISO Bayer spatial NR ("Star Eater") via same-color lag-2 autocorrelation
  - Horizontal / vertical fixed-pattern noise (banding / VFPN) ratios
  - Vertical FPN CSV logs (C:\\VFPND.csv)

Subcommands:
    analyze <path> [--width W --height H --endian big|little --bits N --cfa RGGB --json]
    compare <baseline> <tuned> [--width W --height H --endian big|little --bits N --json]
    vfpn    <VFPND.csv> [--json]
"""
from __future__ import annotations

import argparse
import array
import csv
import json
import math
import pathlib
import struct
import sys
from typing import Any

# Known K-5 IIs / IMX071 raw frame geometries (width, height, label)
KNOWN_RAW_GEOMS: list[tuple[int, int, str]] = [
    (5120, 3346, "overscan_padded_5120x3346"),
    (5056, 3346, "overscan_full_5056x3346"),
    (5056, 3358, "overscan_sensor_5056x3358"),
    # The two still slots initialized at 0x1052D4C2 both have 9984-byte rows.
    (4992, 3284, "active_padded_4992x3284"),
    (4992, 3344, "active_padded_4992x3344"),
    (4952, 3288, "active_4952x3288"),
    (4944, 3284, "active_4944x3284"),
    (4928, 3264, "output_4928x3264"),
    (1920, 1088, "lv_fhd_mcu_1920x1088"),
    (1920, 1080, "lv_fhd_1920x1080"),
    (1280, 720, "lv_hd_1280x720"),
    (960, 540, "lv_qhd_960x540"),
    (640, 480, "lv_vga_640x480"),
    (720, 480, "lv_480p_720x480"),
]

# TIFF tag constants
TAG_IMAGE_WIDTH = 256
TAG_IMAGE_LENGTH = 257
TAG_BITS_PER_SAMPLE = 258
TAG_COMPRESSION = 259
TAG_STRIP_OFFSETS = 273
TAG_SAMPLES_PER_PIXEL = 277
TAG_ROWS_PER_STRIP = 278
TAG_STRIP_BYTE_COUNTS = 279
TAG_TILE_WIDTH = 322
TAG_TILE_LENGTH = 323
TAG_TILE_OFFSETS = 324
TAG_TILE_BYTE_COUNTS = 325
TAG_SUB_IFDS = 330
TAG_EXIF_IFD = 34665
TAG_CFA_PATTERN = 33422
TAG_BLACK_LEVEL = 50714
TAG_WHITE_LEVEL = 50717
TAG_ACTIVE_AREA = 50829
TAG_EXPOSURE_TIME = 33434
TAG_ISO_SPEED = 34855

# Skip unrelated payloads such as embedded previews and vendor byte arrays.
_ANALYSIS_TAGS = {
    TAG_IMAGE_WIDTH, TAG_IMAGE_LENGTH, TAG_BITS_PER_SAMPLE, TAG_COMPRESSION, TAG_SAMPLES_PER_PIXEL,
    TAG_STRIP_OFFSETS, TAG_STRIP_BYTE_COUNTS, TAG_ROWS_PER_STRIP, TAG_TILE_WIDTH, TAG_TILE_LENGTH,
    TAG_TILE_OFFSETS, TAG_TILE_BYTE_COUNTS, TAG_SUB_IFDS, TAG_EXIF_IFD, TAG_CFA_PATTERN,
    TAG_BLACK_LEVEL, TAG_WHITE_LEVEL, TAG_ACTIVE_AREA, TAG_EXPOSURE_TIME, TAG_ISO_SPEED,
}

TIFF_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}

CFA_MAPS: dict[str, tuple[str, str, str, str]] = {
    "RGGB": ("R", "Gr", "Gb", "B"),
    "BGGR": ("B", "Gb", "Gr", "R"),
    "GRBG": ("Gr", "R", "B", "Gb"),
    "GBRG": ("Gb", "B", "R", "Gr"),
}


def _decode_tiff_values(buf: bytes, endian: str, typ: int, count: int, val_off_bytes: bytes) -> list[Any]:
    sz = TIFF_TYPE_SIZES.get(typ)
    if not sz or count <= 0:
        return []
    total = sz * count
    if total <= 4:
        raw = val_off_bytes[:total]
    else:
        data_off = struct.unpack(endian + "I", val_off_bytes)[0]
        raw = buf[data_off : data_off + total]
    if len(raw) < total:
        return []
    if typ in (1, 7):
        return list(raw)
    if typ == 2:
        return [raw.rstrip(b"\x00").decode("ascii", errors="replace")]
    if typ == 3:
        return list(struct.unpack(f"{endian}{count}H", raw))
    if typ == 4:
        return list(struct.unpack(f"{endian}{count}I", raw))
    if typ == 5:
        out = []
        for i in range(count):
            n, d = struct.unpack_from(endian + "II", raw, i * 8)
            out.append(n / d if d else 0.0)
        return out
    if typ == 8:
        return list(struct.unpack(f"{endian}{count}h", raw))
    if typ == 9:
        return list(struct.unpack(f"{endian}{count}i", raw))
    if typ == 10:
        out = []
        for i in range(count):
            n, d = struct.unpack_from(endian + "ii", raw, i * 8)
            out.append(n / d if d else 0.0)
        return out
    return []


def _parse_ifd(buf: bytes, endian: str, offset: int) -> dict[int, list[Any]]:
    if offset <= 0 or offset + 2 > len(buf):
        return {}
    n = struct.unpack_from(endian + "H", buf, offset)[0]
    tags: dict[int, list[Any]] = {}
    pos = offset + 2
    for _ in range(n):
        if pos + 12 > len(buf):
            raise ValueError("Truncated TIFF directory")
        tag, typ, count = struct.unpack_from(endian + "HHI", buf, pos)
        val_bytes = buf[pos + 8 : pos + 12]
        if tag in _ANALYSIS_TAGS:
            values = _decode_tiff_values(buf, endian, typ, count, val_bytes)
            if not values:
                raise ValueError(f"Invalid or truncated TIFF field {tag}")
            tags[tag] = values
        pos += 12
    return tags


def load_dng(path: pathlib.Path) -> tuple[array.array, int, int, int, dict[str, Any]]:
    """Load an uncompressed 16-bit/14-bit CFA DNG/TIFF file using stdlib only."""
    buf = path.read_bytes()
    if len(buf) < 8:
        raise ValueError(f"{path}: file too small for TIFF/DNG header")
    magic = buf[:2]
    if magic == b"II":
        endian = "<"
    elif magic == b"MM":
        endian = ">"
    else:
        raise ValueError(f"{path}: invalid TIFF byte order marker {magic!r}")
    version, ifd0_off = struct.unpack_from(endian + "HI", buf, 2)
    if version != 42:
        raise ValueError(f"{path}: unsupported TIFF version {version}")

    ifd0 = _parse_ifd(buf, endian, ifd0_off)
    exif_ifd: dict[int, list[Any]] = {}
    if ifd0.get(TAG_EXIF_IFD):
        exif_ifd = _parse_ifd(buf, endian, int(ifd0[TAG_EXIF_IFD][0]))

    # A primary preview can be as large as the RAW SubIFD. Prefer explicitly
    # tagged single-channel CFA data, then use size to rank equivalent images.
    candidates = [ifd0]
    for sub_off in ifd0.get(TAG_SUB_IFDS, []):
        candidates.append(_parse_ifd(buf, endian, int(sub_off)))

    raw_ifd = max(
        (c for c in candidates if TAG_IMAGE_WIDTH in c and TAG_IMAGE_LENGTH in c),
        key=lambda c: (
            TAG_CFA_PATTERN in c and int(c.get(TAG_SAMPLES_PER_PIXEL, [1])[0]) == 1,
            int(c[TAG_IMAGE_WIDTH][0]) * int(c[TAG_IMAGE_LENGTH][0]),
        ),
        default=None,
    )
    if raw_ifd is None:
        raise ValueError(f"{path}: no TIFF image directory with dimensions")
    width = int(raw_ifd[TAG_IMAGE_WIDTH][0])
    height = int(raw_ifd[TAG_IMAGE_LENGTH][0])
    bits = int(raw_ifd.get(TAG_BITS_PER_SAMPLE, [14])[0])
    comp = int(raw_ifd.get(TAG_COMPRESSION, [1])[0])
    spp = int(raw_ifd.get(TAG_SAMPLES_PER_PIXEL, [1])[0])
    if spp != 1:
        raise ValueError(f"{path}: expected single-channel CFA (spp=1), got {spp}")
    if comp != 1:
        raise ValueError(
            f"{path}: DNG compression={comp} is not uncompressed (1); convert to uncompressed DNG first"
        )
    if bits > 16 or bits < 8:
        raise ValueError(f"{path}: unsupported BitsPerSample={bits}")

    # Determine CFA string
    cfa_str = "RGGB"
    cfa_raw = raw_ifd.get(TAG_CFA_PATTERN)
    if cfa_raw and len(cfa_raw) >= 4:
        lut = {0: "R", 1: "G", 2: "B"}
        cand = "".join(lut.get(int(v), "G") for v in cfa_raw[:4])
        if cand in ("RGGB", "BGGR", "GRBG", "GBRG"):
            cfa_str = cand

    if width <= 0 or height <= 0 or width * height * 2 > len(buf):
        raise ValueError(f"{path}: invalid dimensions or incomplete uint16 image ({width}x{height})")

    def read_samples(off: int, count: int, n_px: int) -> array.array:
        if off < 0 or count < n_px * 2 or off + count > len(buf):
            raise ValueError(f"{path}: invalid or truncated uint16 block at {off} ({count} bytes)")
        chunk = array.array("H")
        chunk.frombytes(memoryview(buf)[off : off + n_px * 2])
        if (endian == ">") != (sys.byteorder == "big"):
            chunk.byteswap()
        return chunk

    pixels = array.array("H", [0]) * (width * height)
    if TAG_STRIP_OFFSETS in raw_ifd and TAG_STRIP_BYTE_COUNTS in raw_ifd:
        offs = [int(x) for x in raw_ifd[TAG_STRIP_OFFSETS]]
        cnts = [int(x) for x in raw_ifd[TAG_STRIP_BYTE_COUNTS]]
        rps = int(raw_ifd.get(TAG_ROWS_PER_STRIP, [height])[0])
        if rps <= 0 or len(offs) != len(cnts) or len(offs) != (height + rps - 1) // rps:
            raise ValueError(f"{path}: incomplete or inconsistent strip table")
        for i, (off, cnt) in enumerate(zip(offs, cnts, strict=True)):
            start = i * rps * width
            n_px = min(rps, height - i * rps) * width
            pixels[start : start + n_px] = read_samples(off, cnt, n_px)
    elif TAG_TILE_OFFSETS in raw_ifd and TAG_TILE_BYTE_COUNTS in raw_ifd:
        tw = int(raw_ifd.get(TAG_TILE_WIDTH, [0])[0])
        th = int(raw_ifd.get(TAG_TILE_LENGTH, [0])[0])
        if tw <= 0 or th <= 0:
            raise ValueError(f"{path}: invalid or missing tile dimensions")
        tiles_across = (width + tw - 1) // tw
        offs = [int(x) for x in raw_ifd[TAG_TILE_OFFSETS]]
        cnts = [int(x) for x in raw_ifd[TAG_TILE_BYTE_COUNTS]]
        if len(offs) != len(cnts) or len(offs) != tiles_across * ((height + th - 1) // th):
            raise ValueError(f"{path}: incomplete or inconsistent tile table")
        for idx, (off, cnt) in enumerate(zip(offs, cnts, strict=True)):
            tx = (idx % tiles_across) * tw
            ty = (idx // tiles_across) * th
            copy_w = min(tw, width - tx)
            copy_h = min(th, height - ty)
            chunk = read_samples(off, cnt, (copy_h - 1) * tw + copy_w)
            for ry in range(copy_h):
                dst = (ty + ry) * width + tx
                src = ry * tw
                pixels[dst : dst + copy_w] = chunk[src : src + copy_w]
    else:
        raise ValueError(f"{path}: neither strips nor tiles found in DNG")

    meta: dict[str, Any] = {
        "format": "DNG",
        "width": width,
        "height": height,
        "bits": bits,
        "endian": "big" if endian == ">" else "little",
        "cfa": cfa_str,
        "black_level": raw_ifd.get(TAG_BLACK_LEVEL),
        "white_level": raw_ifd.get(TAG_WHITE_LEVEL),
        "active_area": raw_ifd.get(TAG_ACTIVE_AREA),
        "iso": exif_ifd.get(TAG_ISO_SPEED, ifd0.get(TAG_ISO_SPEED)),
        "exposure_time": exif_ifd.get(TAG_EXPOSURE_TIME, ifd0.get(TAG_EXPOSURE_TIME)),
    }
    return pixels, width, height, bits, meta


def infer_raw_geometry(n_bytes: int) -> tuple[int, int, str] | None:
    if n_bytes % 2 != 0:
        return None
    n_px = n_bytes // 2
    for w, h, label in KNOWN_RAW_GEOMS:
        if w * h == n_px:
            return w, h, label
    return None


def load_raw(
    path: pathlib.Path,
    width: int | None = None,
    height: int | None = None,
    endian: str = "big",
    bits: int = 14,
    cfa: str = "RGGB",
) -> tuple[array.array, int, int, int, dict[str, Any]]:
    if (width is None) != (height is None):
        raise ValueError("Supply both --width and --height or omit both")
    if not 1 <= bits <= 16 or endian not in ("big", "little") or cfa not in CFA_MAPS:
        raise ValueError("Invalid RAW16 bit depth, byte order or Bayer pattern")
    size = path.stat().st_size
    label = "explicit"
    if width is None or height is None:
        inferred = infer_raw_geometry(size)
        if inferred is None:
            raise ValueError(
                f"{path}: cannot infer dimensions for {size} bytes; pass --width and --height"
            )
        width, height, label = inferred
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid RAW dimensions: {width}x{height}")
    expected = width * height * 2
    if size < expected:
        raise ValueError(
            f"{path}: file has {size} bytes, expected >= {expected} for {width}x{height}x16b"
        )
    pixels = array.array("H")
    with path.open("rb") as stream:
        pixels.fromfile(stream, width * height)
    if (endian == "big" and sys.byteorder == "little") or (endian == "little" and sys.byteorder == "big"):
        pixels.byteswap()
    meta: dict[str, Any] = {
        "format": "RAW16",
        "geometry_label": label,
        "width": width,
        "height": height,
        "bits": bits,
        "endian": endian,
        "cfa": cfa,
    }
    return pixels, width, height, bits, meta


def load_image(
    path: pathlib.Path,
    width: int | None = None,
    height: int | None = None,
    endian: str = "big",
    bits: int = 14,
    cfa: str = "RGGB",
) -> tuple[array.array, int, int, int, dict[str, Any]]:
    ext = path.suffix.lower()
    if ext in (".dng", ".tif", ".tiff"):
        return load_dng(path)
    return load_raw(path, width=width, height=height, endian=endian, bits=bits, cfa=cfa)


def _channel_stats(
    pixels: array.array,
    width: int,
    y0: int,
    y1: int,
    x0: int,
    x1: int,
    dy: int,
    dx: int,
    sat_val: int,
    black_thresh: int = 0,
    max_samples: int = 250_000,
) -> dict[str, Any]:
    """Compute exact statistics, combing gap ratio, and lag-2 autocorrelation for one Bayer plane."""
    # Even-aligned start coordinates
    ys = range(y0 + (y0 & 1) + dy, y1, 2)
    xs = range(x0 + (x0 & 1) + dx, x1, 2)
    total_rows = len(ys)
    total_cols = len(xs)
    total_px = total_rows * total_cols
    if total_px == 0:
        return {"count": 0}

    # Stride sampling only if plane exceeds max_samples
    if max_samples <= 0:
        raise ValueError("max_samples must be positive")
    step = math.ceil(math.sqrt(total_px / max_samples))
    while math.ceil(total_rows / step) * math.ceil(total_cols / step) > max_samples:
        step += 1
    row_step = step * 2
    col_step = step * 2

    hist: dict[int, int] = {}
    s = 0.0
    s2 = 0.0
    n = 0
    clip_zero = 0
    clip_black = 0
    sat_cnt = 0
    vmin = 0xFFFF
    vmax = 0
    row_means: list[float] = []
    col_sums = [0.0] * math.ceil(total_cols / step)
    col_cnts = [0] * len(col_sums)

    # Spatial lag-2 (same Bayer color neighbor) sums for NR detection
    xy_h = 0.0
    xx_h = 0.0
    yy_h = 0.0
    nh = 0
    xy_v = 0.0
    xx_v = 0.0
    yy_v = 0.0
    nv = 0
    sx_h = sy_h = sx_v = sy_v = 0.0

    y_start = y0 + (y0 & 1) + dy
    x_start = x0 + (x0 & 1) + dx

    prev_row_vals: list[int] | None = None
    for y in range(y_start, y1, row_step):
        row_off = y * width
        rs = 0.0
        rc = 0
        cur_row_vals: list[int] = []
        prev_v: int | None = None
        for ci, x in enumerate(range(x_start, x1, col_step)):
            v = pixels[row_off + x]
            cur_row_vals.append(v)
            hist[v] = hist.get(v, 0) + 1
            s += v
            s2 += v * v
            n += 1
            rs += v
            rc += 1
            col_sums[ci] += v
            col_cnts[ci] += 1
            if v == 0:
                clip_zero += 1
            if v <= black_thresh:
                clip_black += 1
            if v >= sat_val:
                sat_cnt += 1
            if v < vmin:
                vmin = v
            if v > vmax:
                vmax = v
            if step == 1 and prev_v is not None:
                sx_h += prev_v
                sy_h += v
                xx_h += prev_v * prev_v
                yy_h += v * v
                xy_h += prev_v * v
                nh += 1
            prev_v = v
        if rc:
            row_means.append(rs / rc)
        if step == 1 and prev_row_vals is not None:
            for a, b in zip(prev_row_vals, cur_row_vals, strict=False):
                sx_v += a
                sy_v += b
                xx_v += a * a
                yy_v += b * b
                xy_v += a * b
                nv += 1
        prev_row_vals = cur_row_vals

    # For large images where step > 1, compute lag-2 correlation directly on a central contiguous crop
    if step > 1:
        cy = (y0 + y1) // 2
        cx = (x0 + x1) // 2
        crop_y0 = max(y_start, ((cy - 128) & ~1) + dy)
        crop_y1 = min(y1, crop_y0 + 256)
        crop_x0 = max(x_start, ((cx - 128) & ~1) + dx)
        crop_x1 = min(x1, crop_x0 + 256)
        prev_r: list[int] | None = None
        for y in range(crop_y0, crop_y1, 2):
            row_off = y * width
            cur_r: list[int] = []
            pv: int | None = None
            for x in range(crop_x0, crop_x1, 2):
                v = pixels[row_off + x]
                cur_r.append(v)
                if pv is not None:
                    sx_h += pv
                    sy_h += v
                    xx_h += pv * pv
                    yy_h += v * v
                    xy_h += pv * v
                    nh += 1
                pv = v
            if prev_r is not None:
                for a, b in zip(prev_r, cur_r, strict=False):
                    sx_v += a
                    sy_v += b
                    xx_v += a * a
                    yy_v += b * b
                    xy_v += a * b
                    nv += 1
            prev_r = cur_r

    mean = s / n
    var = max(0.0, s2 / n - mean * mean)
    sigma = math.sqrt(var)

    # Percentiles from sorted histogram keys
    def _pct(p: float) -> int:
        target = p * n
        acc = 0
        for k in sorted(hist):
            acc += hist[k]
            if acc >= target:
                return k
        return vmax

    p10 = _pct(0.10)
    p50 = _pct(0.50)
    p90 = _pct(0.90)

    # Histogram combing gap ratio between P10 and P90
    span = p90 - p10 + 1
    if span >= 8:
        empty_bins = sum(1 for val in range(p10, p90 + 1) if val not in hist)
        gap_ratio = empty_bins / span
    else:
        gap_ratio = 0.0

    def _corr(sx: float, sy: float, xx: float, yy: float, xy: float, cnt: int) -> float:
        if cnt < 4:
            return 0.0
        num = cnt * xy - sx * sy
        den_x = cnt * xx - sx * sx
        den_y = cnt * yy - sy * sy
        den = math.sqrt(max(0.0, den_x) * max(0.0, den_y))
        return round(num / den, 4) if den > 1e-9 else 0.0

    corr_h = _corr(sx_h, sy_h, xx_h, yy_h, xy_h, nh)
    corr_v = _corr(sx_v, sy_v, xx_v, yy_v, xy_v, nv)

    def _std(vals: list[float]) -> float:
        if len(vals) < 2:
            return 0.0
        m = sum(vals) / len(vals)
        return math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals))

    col_means = [cs / cc for cs, cc in zip(col_sums, col_cnts, strict=True) if cc > 0]
    row_fpn = _std(row_means)
    col_fpn = _std(col_means)

    return {
        "count": n,
        "stride": step,
        "mean": round(mean, 3),
        "median": p50,
        "sigma": round(sigma, 3),
        "min": vmin,
        "max": vmax,
        "p10": p10,
        "p90": p90,
        "black_clip_zero_pct": round(100.0 * clip_zero / n, 4),
        "black_clip_thresh_pct": round(100.0 * clip_black / n, 4),
        "white_sat_pct": round(100.0 * sat_cnt / n, 4),
        "hist_gap_ratio": round(gap_ratio, 4),
        "lag2_corr_h": corr_h,
        "lag2_corr_v": corr_v,
        "row_fpn_std": round(row_fpn, 3),
        "col_fpn_std": round(col_fpn, 3),
        "row_fpn_ratio": round(row_fpn / sigma, 4) if sigma > 1e-9 else 0.0,
        "col_fpn_ratio": round(col_fpn / sigma, 4) if sigma > 1e-9 else 0.0,
    }


def _zone_stats(
    pixels: array.array,
    width: int,
    y0: int,
    y1: int,
    x0: int,
    x1: int,
    sat_val: int,
    cfa: str,
    black_thresh: int = 0,
) -> dict[str, Any]:
    names = CFA_MAPS.get(cfa, CFA_MAPS["RGGB"])
    offsets = ((0, 0), (0, 1), (1, 0), (1, 1))
    channels: dict[str, Any] = {}
    for name, (dy, dx) in zip(names, offsets, strict=True):
        channels[name] = _channel_stats(pixels, width, y0, y1, x0, x1, dy, dx, sat_val, black_thresh)
    valid = [c for c in channels.values() if c.get("count", 0) > 0]
    avg_corr = sum((c["lag2_corr_h"] + c["lag2_corr_v"]) * 0.5 for c in valid) / len(valid) if valid else 0.0
    max_gap = max((c["hist_gap_ratio"] for c in valid), default=0.0)
    max_zero = max((c["black_clip_zero_pct"] for c in valid), default=0.0)
    avg_sigma = sum(c["sigma"] for c in valid) / len(valid) if valid else 0.0
    return {
        "rect": {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0},
        "channels": channels,
        "summary": {
            "avg_sigma": round(avg_sigma, 3),
            "max_zero_clip_pct": round(max_zero, 4),
            "max_hist_gap_ratio": round(max_gap, 4),
            "avg_lag2_corr": round(avg_corr, 4),
            "bayer_nr_suspected": avg_corr >= 0.15,
            "combing_suspected": max_gap >= 0.08,
            "black_clipping_suspected": max_zero >= 1.0,
        },
    }


def analyze_frame(
    path: pathlib.Path,
    width: int | None = None,
    height: int | None = None,
    endian: str = "big",
    bits: int = 14,
    cfa: str = "RGGB",
    black_thresh: int = 0,
) -> dict[str, Any]:
    pixels, w, h, b, meta = load_image(path, width=width, height=height, endian=endian, bits=bits, cfa=cfa)
    sat_val = (1 << b) - 1
    # The stock DNG fallback writes BitsPerSample=16 even for 14-bit capture.
    # Only a single valid level applies to this one-sample-per-pixel reader.
    white = meta.get("white_level")
    if white and len(white) == 1 and isinstance(white[0], int) and 0 < white[0] <= sat_val:
        sat_val = white[0]
    cfa_used = str(meta.get("cfa", cfa))

    is_overscan = w >= 5056 and h >= 3340
    zones: dict[str, Any] = {}
    if is_overscan:
        # IMX071 overscan layout verified against firmware CAPTURE_ALL_PIXEL (5056x3346)
        x_hi = min(w - 64, 4992)
        zones["virtual_dummy_top"] = _zone_stats(
            pixels, w, 0, 12, 64, x_hi, sat_val, cfa_used, black_thresh
        )
        zones["optical_black_top"] = _zone_stats(
            pixels, w, 12, 56, 64, x_hi, sat_val, cfa_used, black_thresh
        )
        zones["active_area"] = _zone_stats(
            pixels, w, 62, min(h, 3346), 64, min(w, 5008), sat_val, cfa_used, black_thresh
        )
    else:
        zones["active_area"] = _zone_stats(pixels, w, 0, h, 0, w, sat_val, cfa_used, black_thresh)

    return {
        "file": str(path),
        "meta": meta,
        "is_overscan": is_overscan,
        "zones": zones,
    }


def compare_frames(base_report: dict[str, Any], tuned_report: dict[str, Any]) -> dict[str, Any]:
    ba = base_report["zones"]["active_area"]["summary"]
    ta = tuned_report["zones"]["active_area"]["summary"]
    return {
        "baseline": base_report["file"],
        "tuned": tuned_report["file"],
        "baseline_summary": ba,
        "tuned_summary": ta,
        "deltas": {
            "sigma_delta": round(ta["avg_sigma"] - ba["avg_sigma"], 3),
            "zero_clip_pct_delta": round(ta["max_zero_clip_pct"] - ba["max_zero_clip_pct"], 4),
            "hist_gap_ratio_delta": round(ta["max_hist_gap_ratio"] - ba["max_hist_gap_ratio"], 4),
            "lag2_corr_delta": round(ta["avg_lag2_corr"] - ba["avg_lag2_corr"], 4),
        },
        "verdicts": {
            "overscan_unlocked": (not base_report["is_overscan"]) and tuned_report["is_overscan"],
            "bayer_nr_removed": ba["bayer_nr_suspected"] and (not ta["bayer_nr_suspected"]),
            "black_clip_eliminated": ba["black_clipping_suspected"] and (not ta["black_clipping_suspected"]),
            "combing_eliminated": ba["combing_suspected"] and (not ta["combing_suspected"]),
        },
    }


def analyze_vfpn_csv(path: pathlib.Path) -> dict[str, Any]:
    """Parse C:\\VFPND.csv vertical fixed-pattern noise table."""
    values: list[float] = []
    with path.open(newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        for row in reader:
            for cell in row:
                tok = cell.strip()
                if not tok:
                    continue
                try:
                    value = float(tok)
                    if math.isfinite(value):
                        values.append(value)
                except ValueError:
                    continue
    if not values:
        raise ValueError(f"{path}: no numeric VFPN entries found")
    n = len(values)
    mean = sum(values) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / n)
    return {
        "file": str(path),
        "count": n,
        "mean": round(mean, 4),
        "std": round(std, 4),
        "min": min(values),
        "max": max(values),
        "peak_to_peak": round(max(values) - min(values), 4),
    }


def _print_report(rep: dict[str, Any]) -> None:
    m = rep["meta"]
    print(
        f"File: {rep['file']} ({m['format']} {m['width']}x{m['height']} "
        f"{m['bits']}-bit {m['cfa']} overscan={rep['is_overscan']})"
    )
    for zname, z in rep["zones"].items():
        s = z["summary"]
        print(
            f"  [{zname}] sigma={s['avg_sigma']:.3f} zero_clip={s['max_zero_clip_pct']:.3f}% "
            f"gap={s['max_hist_gap_ratio']:.3f} lag2_corr={s['avg_lag2_corr']:.4f} "
            f"flags(NR={s['bayer_nr_suspected']}, comb={s['combing_suspected']}, "
            f"clip={s['black_clipping_suspected']})"
        )
        for ch, c in z["channels"].items():
            if c.get("count", 0) == 0:
                continue
            print(
                f"    {ch:2s}: mean={c['mean']:8.2f} med={c['median']:5d} sigma={c['sigma']:7.3f} "
                f"p10..p90={c['p10']}..{c['p90']} clip0={c['black_clip_zero_pct']:.3f}% "
                f"gap={c['hist_gap_ratio']:.3f} corr(H/V)={c['lag2_corr_h']:.3f}/{c['lag2_corr_v']:.3f} "
                f"fpn(R/C)={c['row_fpn_ratio']:.3f}/{c['col_fpn_ratio']:.3f}"
            )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_a = sub.add_parser("analyze", help="Analyze a single DNG or RAW16 frame")
    p_a.add_argument("path", type=pathlib.Path)
    p_a.add_argument("--width", type=int)
    p_a.add_argument("--height", type=int)
    p_a.add_argument("--endian", choices=("big", "little"), default="big")
    p_a.add_argument("--bits", type=int, default=14)
    p_a.add_argument("--cfa", choices=tuple(CFA_MAPS), default="RGGB")
    p_a.add_argument("--black-thresh", type=int, default=0)
    p_a.add_argument("--json", action="store_true")

    p_c = sub.add_parser("compare", help="Compare baseline vs tuned RAW/DNG frame")
    p_c.add_argument("baseline", type=pathlib.Path)
    p_c.add_argument("tuned", type=pathlib.Path)
    p_c.add_argument("--width", type=int)
    p_c.add_argument("--height", type=int)
    p_c.add_argument("--endian", choices=("big", "little"), default="big")
    p_c.add_argument("--bits", type=int, default=14)
    p_c.add_argument("--cfa", choices=tuple(CFA_MAPS), default="RGGB")
    p_c.add_argument("--black-thresh", type=int, default=0)
    p_c.add_argument("--json", action="store_true")

    p_v = sub.add_parser("vfpn", help="Analyze C:\\VFPND.csv vertical FPN dump")
    p_v.add_argument("path", type=pathlib.Path)
    p_v.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "analyze":
        rep = analyze_frame(
            args.path, args.width, args.height, args.endian, args.bits, args.cfa, args.black_thresh
        )
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            _print_report(rep)
    elif args.cmd == "compare":
        b = analyze_frame(
            args.baseline, args.width, args.height, args.endian, args.bits, args.cfa, args.black_thresh
        )
        t = analyze_frame(
            args.tuned, args.width, args.height, args.endian, args.bits, args.cfa, args.black_thresh
        )
        cmp_rep = compare_frames(b, t)
        if args.json:
            print(json.dumps(cmp_rep, indent=2))
        else:
            _print_report(b)
            _print_report(t)
            print("Deltas:", cmp_rep["deltas"])
            print("Verdicts:", cmp_rep["verdicts"])
    elif args.cmd == "vfpn":
        rep = analyze_vfpn_csv(args.path)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            print(
                f"VFPN {rep['file']}: count={rep['count']} mean={rep['mean']} "
                f"std={rep['std']} p2p={rep['peak_to_peak']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
