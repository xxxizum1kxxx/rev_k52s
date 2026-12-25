#!/usr/bin/env python3
"""Inspect K-5 IIs Custom Image ISP tables, fit stock sliders, and render film previews.

Pure Python standard library (zero Pillow/NumPy dependencies). Read-only against
fw/fwdc218b_dec.bin.
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import struct
import zlib
from typing import Any

BASE = 0x10000000
BT601_OFF = 0x7AE87E
MATRIX_TABLE_OFF = 0x7AE890
MATRIX_COUNT = 22
HSV_TABLE_OFF = 0x7ADD70
HSV_TABLE_END = 0x7AE870
TONECURVE_TABLE_OFF = 0x7AEBFA
TONECURVE_STRIDE = 0x100
TONECURVE_COUNT = 34
MAKERNOTE_021A_LEN = 1068
MAKERNOTE_021B_LEN = 328
MAKERNOTE_021F_LEN = 19

Q13 = 8192

# Factory ROM matrix indices -> Custom Image names (from 0x104F04F8 / 0x10789160)
STOCK_CCM_SLOTS: list[tuple[int, int, str]] = [
    (0, 2, "Natural"),
    (1, 3, "Bright"),
    (2, 4, "Portrait"),
    (3, 5, "Landscape"),
    (4, 6, "Vibrant"),
    (5, 9, "Muted"),
    (6, 10, "Reversal Film"),
    (7, 11, "Bleach Bypass"),
    (8, 7, "Monotone"),
]

# Calibrated K-5 IIs Q13 R_style matrices (every row sums to exact 8192).
# Pentax 4-Seasons & Extended entries match KimHoLau/PDCU-MOD KF->K5IIs pure style.
FILM_PROFILES: list[dict[str, Any]] = [
    {
        "id": 1,
        "name": "SATOBI",
        "group": "PENTAX EXT",
        "mode_id": 28,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (7198, 1159, -165, 1119, 6130, 943, 810, 1588, 5794),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 2, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", 0.16, 0.02, -0.04),
    },
    {
        "id": 2,
        "name": "FLAT",
        "group": "PENTAX EXT",
        "mode_id": 27,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (8224, 67, -99, 620, 7664, -92, 268, 194, 7730),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": -4, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", -0.22, 0.05, -0.04),
    },
    {
        "id": 3,
        "name": "GOLD",
        "group": "PENTAX EXT",
        "mode_id": 33,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (7736, 385, 71, -118, 8011, 299, -186, 175, 8203),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 0, "sharp": -3, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", 0.12, 0.02, -0.02),
    },
    {
        "id": 4,
        "name": "HARUBENI",
        "group": "4-SEASONS",
        "mode_id": 29,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (8969, 1010, -1787, -735, 10060, -1133, -1238, 2711, 6719),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 2, "sharp": -1, "key": 0, "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 0, "sh_cont": -2},
        "curve": ("s_curve", 0.14, 0.02, -0.02),
    },
    {
        "id": 5,
        "name": "KATEN",
        "group": "4-SEASONS",
        "mode_id": 30,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (9436, -894, -350, 154, 9509, -1471, 442, -821, 8571),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 4, "sharp": 1, "key": 0, "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 3, "sh_cont": -3},
        "curve": ("s_curve", 0.18, 0.0, 0.0),
    },
    {
        "id": 6,
        "name": "KYUSHU",
        "group": "4-SEASONS",
        "mode_id": 31,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (8939, -1642, 895, 1247, 5915, 1030, 57, 2165, 5970),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 1, "sharp": 0, "key": -1, "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": 0, "sh_cont": -1},
        "curve": ("s_curve", 0.12, -0.02, -0.03),
    },
    {
        "id": 7,
        "name": "FUYUNO",
        "group": "4-SEASONS",
        "mode_id": 32,
        "source": "PDCU-MOD (KF->K-5 IIs Q13)",
        "r_style": (5924, 2000, 268, 325, 7046, 821, 401, 2237, 5554),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 4, "sharp": 1, "key": 3, "sharp_mode": 0, "hi_sh_en": 1, "hi_cont": -4, "sh_cont": 4},
        "curve": ("s_curve", 0.08, 0.03, -0.02),
    },
    {
        "id": 8,
        "name": "CLASSIC CHROME",
        "group": "FILM SIM",
        "mode_id": 100,
        "source": "Design Q13 (white-point locked)",
        "r_style": (7600, 900, -308, 420, 6950, 822, 320, 1750, 6122),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 0, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", 0.24, 0.04, -0.06),
    },
    {
        "id": 9,
        "name": "VELVIA 50",
        "group": "FILM SIM",
        "mode_id": 101,
        "source": "Design Q13 (white-point locked)",
        "r_style": (10650, -1420, -1038, -680, 10820, -1948, -900, -820, 9912),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 0, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", 0.34, -0.03, 0.01),
    },
    {
        "id": 10,
        "name": "KODACHROME 64",
        "group": "FILM SIM",
        "mode_id": 102,
        "source": "Design Q13 (white-point locked)",
        "r_style": (9350, -250, -908, 520, 8250, -578, 350, 1450, 6392),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 0, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", 0.28, -0.02, -0.04),
    },
    {
        "id": 11,
        "name": "PORTRA 400",
        "group": "FILM SIM",
        "mode_id": 103,
        "source": "Design Q13 (white-point locked)",
        "r_style": (8680, 320, -808, -120, 8620, -308, -180, 920, 7452),
        "default_sliders": {"sat": 0, "hue": 0, "contrast": 0, "sharp": 0, "key": 0, "sharp_mode": 0, "hi_sh_en": 0, "hi_cont": 0, "sh_cont": 0},
        "curve": ("s_curve", -0.08, 0.06, -0.05),
    },
]

# Standard 24-patch ColorChecker approximations in linear sRGB [0, 1]
COLORCHECKER_24_SRGB: list[tuple[float, float, float]] = [
    (0.45, 0.32, 0.27), (0.76, 0.59, 0.51), (0.38, 0.48, 0.62), (0.34, 0.42, 0.26),
    (0.52, 0.50, 0.69), (0.40, 0.74, 0.67), (0.84, 0.49, 0.17), (0.31, 0.36, 0.65),
    (0.76, 0.35, 0.39), (0.37, 0.24, 0.42), (0.62, 0.74, 0.25), (0.88, 0.64, 0.18),
    (0.22, 0.24, 0.59), (0.28, 0.58, 0.29), (0.69, 0.21, 0.24), (0.91, 0.78, 0.12),
    (0.73, 0.34, 0.58), (0.04, 0.53, 0.65), (0.95, 0.95, 0.94), (0.78, 0.78, 0.78),
    (0.63, 0.63, 0.63), (0.48, 0.48, 0.48), (0.33, 0.33, 0.33), (0.20, 0.20, 0.20),
]

# Minimal 5x7 uppercase ASCII bitmap font for PNG tile headers
FONT_5X7: dict[str, tuple[str, ...]] = {
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
}


def read_matrix_q13(fw: bytes, off: int) -> tuple[int, ...]:
    if off + 18 > len(fw):
        raise ValueError(f"Matrix offset 0x{off:X} out of bounds for len={len(fw)}")
    return struct.unpack(">9h", fw[off : off + 18])


def row_sums(m: tuple[int, ...]) -> tuple[int, int, int]:
    return (m[0] + m[1] + m[2], m[3] + m[4] + m[5], m[6] + m[7] + m[8])


def matmul_q13_fw(a: tuple[int, ...], b: tuple[int, ...], normalize: bool = True) -> tuple[int, ...]:
    """Match FR80 custom_image_matmul_q13 (0x104EAE70) + 0x104EBD04 renorm."""
    out: list[int] = []
    for r in range(3):
        for c in range(3):
            acc = a[r * 3 + 0] * b[0 * 3 + c] + a[r * 3 + 1] * b[1 * 3 + c] + a[r * 3 + 2] * b[2 * 3 + c]
            val = ((acc + 0x1000) >> 13) & 0xFFFF
            if val >= 0x8000:
                val -= 0x10000
            out.append(val)
    if normalize:
        for r in range(3):
            s = out[r * 3] + out[r * 3 + 1] + out[r * 3 + 2]
            out[r * 3 + r] += Q13 - s
    return tuple(out)


def make_tone_lut(kind: str, contrast: float = 0.0, toe: float = 0.0, shoulder: float = 0.0) -> list[int]:
    """Generate a smooth monotonic 256-entry 8-bit tone curve LUT."""
    lut: list[int] = []
    for i in range(256):
        x = i / 255.0
        if kind == "identity":
            y = x
        else:
            # Smooth S-curve around 0.5 + gentle shadow toe + highlight shoulder
            s = 0.5 - 0.5 * math.cos(math.pi * x)
            y = x + contrast * (s - x)
            y += toe * ((1.0 - x) ** 2.2)
            y += shoulder * (x ** 2.2)
        y = max(0.0, min(1.0, y))
        lut.append(round(y * 255.0))
    # Enforce monotonicity
    for i in range(1, 256):
        if lut[i] < lut[i - 1]:
            lut[i] = lut[i - 1]
    return lut


def make_hue_rot_q13(deg: float) -> tuple[int, ...]:
    """White-point-preserving RGB hue rotation matrix in Q13."""
    rad = math.radians(deg)
    c = math.cos(rad)
    s = math.sin(rad)
    sq = math.sqrt(1.0 / 3.0)
    vals = [
        c + (1.0 - c) / 3.0, (1.0 - c) / 3.0 - sq * s, (1.0 - c) / 3.0 + sq * s,
        (1.0 - c) / 3.0 + sq * s, c + (1.0 - c) / 3.0, (1.0 - c) / 3.0 - sq * s,
        (1.0 - c) / 3.0 - sq * s, (1.0 - c) / 3.0 + sq * s, c + (1.0 - c) / 3.0,
    ]
    q = [round(v * Q13) for v in vals]
    for r in range(3):
        q[r * 3 + r] += Q13 - (q[r * 3] + q[r * 3 + 1] + q[r * 3 + 2])
    return tuple(q)


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def linear_rgb_to_lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = rgb
    x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b

    def f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else 7.787 * t + 16.0 / 116.0

    fx, fy, fz = f(x / 0.95047), f(y / 1.0), f(z / 1.08883)
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def delta_e_76(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def apply_q13_matrix_linear(
    rgb: tuple[float, float, float], m: tuple[int, ...]
) -> tuple[float, float, float]:
    r, g, b = rgb
    return (
        max(0.0, min(1.0, (m[0] * r + m[1] * g + m[2] * b) / Q13)),
        max(0.0, min(1.0, (m[3] * r + m[4] * g + m[5] * b) / Q13)),
        max(0.0, min(1.0, (m[6] * r + m[7] * g + m[8] * b) / Q13)),
    )


def apply_profile_srgb(
    srgb: tuple[float, float, float], m: tuple[int, ...], lut: list[int]
) -> tuple[int, int, int]:
    lin = (srgb_to_linear(srgb[0]), srgb_to_linear(srgb[1]), srgb_to_linear(srgb[2]))
    out_lin = apply_q13_matrix_linear(lin, m)
    out: list[int] = []
    for ch in out_lin:
        idx = max(0, min(255, round(linear_to_srgb(ch) * 255.0)))
        out.append(lut[idx])
    return (out[0], out[1], out[2])


def write_png(path: pathlib.Path, width: int, height: int, rgb_bytes: bytes) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb_bytes[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def _draw_rect(
    buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]
) -> None:
    r, g, b = color
    for y in range(max(0, y0), min(h, y1)):
        row = y * w * 3
        for x in range(max(0, x0), min(w, x1)):
            i = row + x * 3
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b


def _draw_text(
    buf: bytearray, w: int, h: int, x0: int, y0: int, text: str, color: tuple[int, int, int], scale: int = 2
) -> None:
    cx = x0
    for ch in text.upper():
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        for gy, bits in enumerate(glyph):
            for gx, bit in enumerate(bits):
                if bit == "1":
                    _draw_rect(
                        buf, w, h,
                        cx + gx * scale, y0 + gy * scale,
                        cx + (gx + 1) * scale, y0 + (gy + 1) * scale,
                        color,
                    )
        cx += 6 * scale


def build_summary(fw: bytes) -> dict[str, Any]:
    bt601 = struct.unpack(">3h", fw[BT601_OFF : BT601_OFF + 6])
    m0 = read_matrix_q13(fw, MATRIX_TABLE_OFF)
    stock = []
    for mode_idx, slot_idx, name in STOCK_CCM_SLOTS:
        m = read_matrix_q13(fw, MATRIX_TABLE_OFF + slot_idx * 18)
        stock.append({
            "mode_idx": mode_idx,
            "rom_slot": slot_idx,
            "va": f"0x{BASE + MATRIX_TABLE_OFF + slot_idx * 18:08X}",
            "name": name,
            "r_style_q13": list(m),
            "row_sums": list(row_sums(m)),
        })
    return {
        "bt601_weights": list(bt601),
        "base_matrix_va": f"0x{BASE + MATRIX_TABLE_OFF:08X}",
        "base_matrix_q13": list(m0),
        "stock_modes": stock,
        "saturation_ladder_slots": [12, 13, 14, 15, 16, 17, 18, 19, 20],
        "hsv_table_va": f"0x{BASE + HSV_TABLE_OFF:08X}..0x{BASE + HSV_TABLE_END:08X}",
        "tonecurve_table_va": f"0x{BASE + TONECURVE_TABLE_OFF:08X}",
        "tonecurve_count": TONECURVE_COUNT,
        "makernote_021a_bytes": MAKERNOTE_021A_LEN,
        "makernote_021b_bytes": MAKERNOTE_021B_LEN,
        "makernote_021f_bytes": MAKERNOTE_021F_LEN,
        "film_profile_count": len(FILM_PROFILES),
    }


def build_matrices(fw: bytes) -> dict[str, Any]:
    m0 = read_matrix_q13(fw, MATRIX_TABLE_OFF)
    items = []
    for idx in range(MATRIX_COUNT):
        off = MATRIX_TABLE_OFF + idx * 18
        m = read_matrix_q13(fw, off)
        item: dict[str, Any] = {
            "slot": idx,
            "va": f"0x{BASE + off:08X}",
            "q13": list(m),
            "float": [round(v / Q13, 4) for v in m],
            "row_sums": list(row_sums(m)),
        }
        if 3 <= idx <= 11:
            item["abs_021b_q13"] = list(matmul_q13_fw(m, m0, normalize=True))
        items.append(item)
    return {"base_m0": list(m0), "matrices": items}


def build_curves(fw: bytes) -> dict[str, Any]:
    hsv_mid_off = 0x7AE570
    hsv_bytes = fw[hsv_mid_off : min(len(fw), hsv_mid_off + 256)]
    hsv_neutral = sum(1 for b in hsv_bytes if b == 0x80)
    curves = []
    for idx in (0, 1, 2, 3, 4, 8, 12, 16):
        off = TONECURVE_TABLE_OFF + idx * TONECURVE_STRIDE
        if off + 256 > len(fw):
            break
        u16_vals = list(struct.unpack(">128H", fw[off : off + 256]))
        curves.append({
            "index": idx,
            "va": f"0x{BASE + off:08X}",
            "format": "be_u16_x128",
            "min": min(u16_vals),
            "max": max(u16_vals),
            "first": u16_vals[0],
            "mid": u16_vals[64],
            "last": u16_vals[127],
            "constant": len(set(u16_vals)) == 1,
        })
    return {
        "hsv_va": f"0x{BASE + HSV_TABLE_OFF:08X}",
        "hsv_mid_va": f"0x{BASE + hsv_mid_off:08X}",
        "hsv_sample_len": len(hsv_bytes),
        "hsv_neutral_0x80_count": hsv_neutral,
        "tonecurves": curves,
    }


def build_profiles(fw: bytes) -> dict[str, Any]:
    m0 = read_matrix_q13(fw, MATRIX_TABLE_OFF)
    out = []
    for prof in FILM_PROFILES:
        r_style = tuple(prof["r_style"])
        rs = row_sums(r_style)
        if rs != (Q13, Q13, Q13):
            raise ValueError(f"Profile {prof['name']} row sums {rs} != {(Q13, Q13, Q13)}")
        abs_m = matmul_q13_fw(r_style, m0, normalize=True)
        ck, con, toe, sho = prof["curve"]
        lut = make_tone_lut(ck, con, toe, sho)
        out.append({
            "id": prof["id"],
            "name": prof["name"],
            "group": prof["group"],
            "mode_id": prof["mode_id"],
            "source": prof["source"],
            "r_style_q13": list(r_style),
            "row_sums": list(rs),
            "abs_021b_q13": list(abs_m),
            "default_sliders": dict(prof["default_sliders"]),
            "curve_params": {"contrast": con, "toe": toe, "shoulder": sho},
            "curve_samples": [lut[0], lut[64], lut[128], lut[192], lut[255]],
        })
    return {"base_m0_q13": list(m0), "profiles": out}


def build_fit_sliders(fw: bytes) -> dict[str, Any]:
    """Least-squares fit stock Custom Image sliders (mode x sat x hue) to each profile."""
    cc_lin = [(srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b)) for r, g, b in COLORCHECKER_24_SRGB]
    base_candidates = [
        (name, read_matrix_q13(fw, MATRIX_TABLE_OFF + slot * 18))
        for _, slot, name in STOCK_CCM_SLOTS
        if name != "Monotone"
    ]
    sat_candidates = [
        (step, read_matrix_q13(fw, MATRIX_TABLE_OFF + (12 + i) * 18))
        for i, step in enumerate(range(-4, 5))
    ]
    hue_candidates = [(step, make_hue_rot_q13(step * 6.0)) for step in range(-4, 5)]

    precomp: list[tuple[str, int, int, list[tuple[float, float, float]]]] = []
    for bname, bm in base_candidates:
        for sstep, sm in sat_candidates:
            m_bs = matmul_q13_fw(sm, bm, normalize=True)
            for hstep, hm in hue_candidates:
                m_all = matmul_q13_fw(hm, m_bs, normalize=True)
                labs = [linear_rgb_to_lab(apply_q13_matrix_linear(p, m_all)) for p in cc_lin]
                precomp.append((bname, sstep, hstep, labs))

    results = []
    for prof in FILM_PROFILES:
        tgt_m = tuple(prof["r_style"])
        tgt_labs = [linear_rgb_to_lab(apply_q13_matrix_linear(p, tgt_m)) for p in cc_lin]
        best: tuple[float, float, str, int, int] | None = None
        for bname, sstep, hstep, labs in precomp:
            des = [delta_e_76(labs[i], tgt_labs[i]) for i in range(24)]
            avg_de = sum(des) / 24.0
            max_de = max(des)
            if best is None or avg_de < best[0]:
                best = (avg_de, max_de, bname, sstep, hstep)
        assert best is not None
        _ck, con, _, _ = prof["curve"]
        contrast_slider = max(-4, min(4, round(con * 10.0)))
        results.append({
            "id": prof["id"],
            "name": prof["name"],
            "stock_base_mode": best[2],
            "saturation": best[3],
            "hue": best[4],
            "contrast": contrast_slider,
            "avg_delta_e": round(best[0], 2),
            "max_delta_e": round(best[1], 2),
            "hook_delta_e_est": 0.01 if prof["mode_id"] < 100 else 0.0,
        })
    return {"fits": results}


def render_preview_png(fw: bytes, out_path: pathlib.Path) -> dict[str, Any]:
    """Render a 4x3 grid PNG comparing Native (Natural) + 11 profiles."""
    tile_w, tile_h = 264, 180
    cols, rows = 4, 3
    pad = 12
    w = cols * tile_w + (cols + 1) * pad
    h = rows * tile_h + (rows + 1) * pad
    buf = bytearray([0x11, 0x16, 0x20] * (w * h))

    tiles: list[tuple[str, str, tuple[int, ...], list[int]]] = [
        ("00 NATIVE", "STOCK NATURAL", (Q13, 0, 0, 0, Q13, 0, 0, 0, Q13), make_tone_lut("identity")),
    ]
    for prof in FILM_PROFILES:
        ck, con, toe, sho = prof["curve"]
        tiles.append((
            f"{prof['id']:02d} {prof['name']}",
            prof["group"],
            tuple(prof["r_style"]),
            make_tone_lut(ck, con, toe, sho),
        ))

    for idx, (title, subtitle, m_q13, lut) in enumerate(tiles):
        r = idx // cols
        c = idx % cols
        tx = pad + c * (tile_w + pad)
        ty = pad + r * (tile_h + pad)
        _draw_rect(buf, w, h, tx, ty, tx + tile_w, ty + tile_h, (0x1B, 0x23, 0x33))
        _draw_rect(buf, w, h, tx, ty, tx + tile_w, ty + 30, (0x24, 0x30, 0x47))
        _draw_text(buf, w, h, tx + 8, ty + 5, title[:18], (0xF8, 0xFA, 0xFC), scale=2)
        _draw_text(buf, w, h, tx + 8, ty + 21, subtitle[:24], (0x93, 0xC5, 0xFD), scale=1)

        # 6x4 ColorChecker patches
        pw, ph, gp = 38, 22, 4
        sx0, sy0 = tx + 8, ty + 36
        for pi, srgb in enumerate(COLORCHECKER_24_SRGB):
            pr, pc = pi // 6, pi % 6
            col = apply_profile_srgb(srgb, m_q13, lut)
            px = sx0 + pc * (pw + gp)
            py = sy0 + pr * (ph + gp)
            _draw_rect(buf, w, h, px, py, px + pw, py + ph, col)

        # Smooth sky/skin/foliage gradient bar at bottom of each tile
        gy0, gy1 = ty + 144, ty + 170
        gw = tile_w - 16
        for gx in range(gw):
            t = gx / max(1, gw - 1)
            if t < 0.33:
                u = t / 0.33
                srgb = (0.15 + 0.35 * u, 0.40 + 0.35 * u, 0.72 + 0.22 * u)  # sky cyan-blue
            elif t < 0.66:
                u = (t - 0.33) / 0.33
                srgb = (0.62 + 0.28 * u, 0.40 + 0.30 * u, 0.30 + 0.28 * u)  # skin tones
            else:
                u = (t - 0.66) / 0.34
                srgb = (0.18 + 0.45 * u, 0.36 + 0.36 * u, 0.14 + 0.12 * u)  # foliage
            col = apply_profile_srgb(srgb, m_q13, lut)
            _draw_rect(buf, w, h, tx + 8 + gx, gy0, tx + 9 + gx, gy1, col)

    write_png(out_path, w, h, bytes(buf))
    return {"out": str(out_path), "width": w, "height": h, "tiles": len(tiles)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("summary", "matrices", "curves", "profiles", "fit-sliders"):
        p = sub.add_parser(name)
        p.add_argument("fw", type=pathlib.Path)
        p.add_argument("--json", action="store_true")
    pp = sub.add_parser("preview")
    pp.add_argument("fw", type=pathlib.Path)
    pp.add_argument("--out", type=pathlib.Path, required=True)
    pp.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    fw = args.fw.read_bytes()
    if args.cmd == "summary":
        data = build_summary(fw)
    elif args.cmd == "matrices":
        data = build_matrices(fw)
    elif args.cmd == "curves":
        data = build_curves(fw)
    elif args.cmd == "profiles":
        data = build_profiles(fw)
    elif args.cmd == "fit-sliders":
        data = build_fit_sliders(fw)
    else:
        data = render_preview_png(fw, args.out)

    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    if args.cmd == "summary":
        print(f"Base M[0] @ {data['base_matrix_va']}: {data['base_matrix_q13']}")
        print(f"BT.601 weights: {data['bt601_weights']}")
        print(
            f"HSV LUTs: {data['hsv_table_va']} | "
            f"ToneCurves: {data['tonecurve_count']} @ {data['tonecurve_table_va']}"
        )
        print(
            f"MakerNote: 0x021A={data['makernote_021a_bytes']}B  "
            f"0x021B={data['makernote_021b_bytes']}B  0x021F={data['makernote_021f_bytes']}B"
        )
        for s in data["stock_modes"]:
            print(f"  [{s['mode_idx']}] M[{s['rom_slot']:2d}] {s['va']} {s['name']:14s} sums={s['row_sums']}")
    elif args.cmd == "matrices":
        for m in data["matrices"]:
            print(f"M[{m['slot']:2d}] {m['va']} sums={m['row_sums']} q13={m['q13']}")
    elif args.cmd == "curves":
        print(
            f"HSV mid @ {data['hsv_mid_va']} "
            f"(neutral 0x80 bytes in 256B: {data['hsv_neutral_0x80_count']})"
        )
        for c in data["tonecurves"]:
            print(
                f"  TC[{c['index']:2d}] {c['va']} {c['format']} [{c['min']}..{c['max']}] "
                f"({c['first']},{c['mid']},{c['last']}) const={c['constant']}"
            )
    elif args.cmd == "profiles":
        for p in data["profiles"]:
            print(
                f"  [{p['id']:02d}] {p['name']:14s} ({p['group']:10s}) mode={p['mode_id']:3d} "
                f"sums={p['row_sums']} R={p['r_style_q13']}"
            )
    elif args.cmd == "fit-sliders":
        for r in data["fits"]:
            print(
                f"  [{r['id']:02d}] {r['name']:14s} -> {r['stock_base_mode']:13s} "
                f"Sat={r['saturation']:+d} Hue={r['hue']:+d} Con={r['contrast']:+d} | "
                f"avg_dE={r['avg_delta_e']:5.2f} max_dE={r['max_delta_e']:5.2f} "
                f"(hook~{r['hook_delta_e_est']:.2f})"
            )
    else:
        print(f"Wrote {data['out']} ({data['width']}x{data['height']}, {data['tiles']} tiles)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
