"""Tests for tools/analyze_imx071_raw.py (pure-stdlib RAW/DNG/VFPN analyzer)."""
from __future__ import annotations

import pathlib
import random
import struct

import analyze_imx071_raw as air


def _write_uncompressed_dng(path: pathlib.Path, w: int, h: int, pixels: list[int], endian: str = "<") -> None:
    magic = b"II" if endian == "<" else b"MM"
    # Minimal single-strip uncompressed 16-bit CFA TIFF/DNG
    entries = [
        (256, 4, 1, w),
        (257, 4, 1, h),
        (258, 3, 1, 16),
        (259, 3, 1, 1),
        (273, 4, 1, 8 + 2 + 8 * 12 + 4),
        (277, 3, 1, 1),
        (278, 4, 1, h),
        (279, 4, 1, w * h * 2),
    ]
    buf = bytearray(magic + struct.pack(endian + "HI", 42, 8))
    buf += struct.pack(endian + "H", len(entries))
    for tag, typ, cnt, val in entries:
        vbytes = struct.pack(endian + "HH", val, 0) if typ == 3 else struct.pack(endian + "I", val)
        buf += struct.pack(endian + "HHI", tag, typ, cnt) + vbytes
    buf += struct.pack(endian + "I", 0)
    buf += struct.pack(f"{endian}{len(pixels)}H", *pixels)
    path.write_bytes(buf)


def _synth_bayer_noise(
    w: int,
    h: int,
    mean: float,
    sigma: float,
    seed: int,
    smooth: bool = False,
    clip_zero: bool = False,
    gain_scale: float = 1.0,
) -> list[int]:
    rng = random.Random(seed)
    grid = [rng.gauss(mean, sigma) for _ in range(w * h)]
    if smooth:
        out = [0.0] * (w * h)
        for y in range(h):
            for x in range(w):
                acc = 0.0
                cnt = 0
                for dy in (-2, 0, 2):
                    for dx in (-2, 0, 2):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w:
                            acc += grid[ny * w + nx]
                            cnt += 1
                out[y * w + x] = acc / cnt
        grid = out
    px = []
    for v in grid:
        iv = round(v)
        if gain_scale != 1.0:
            iv = round(iv * gain_scale)
        iv = max(0, iv) if clip_zero else max(0, min(16383, iv))
        px.append(iv)
    return px


def test_detect_bayer_nr_and_black_clip_and_compare(tmp_path: pathlib.Path) -> None:
    w, h = 64, 64
    base_px = _synth_bayer_noise(w, h, mean=2.0, sigma=6.0, seed=1, smooth=True, clip_zero=True)
    tuned_px = _synth_bayer_noise(w, h, mean=256.0, sigma=6.0, seed=2, smooth=False, clip_zero=False)
    base_p = tmp_path / "base.dng"
    tuned_p = tmp_path / "tuned.dng"
    _write_uncompressed_dng(base_p, w, h, base_px, endian="<")
    _write_uncompressed_dng(tuned_p, w, h, tuned_px, endian=">")

    b_rep = air.analyze_frame(base_p)
    t_rep = air.analyze_frame(tuned_p)
    cmp_rep = air.compare_frames(b_rep, t_rep)

    assert b_rep["zones"]["active_area"]["summary"]["bayer_nr_suspected"] is True
    assert b_rep["zones"]["active_area"]["summary"]["black_clipping_suspected"] is True
    assert t_rep["zones"]["active_area"]["summary"]["bayer_nr_suspected"] is False
    assert t_rep["zones"]["active_area"]["summary"]["black_clipping_suspected"] is False
    assert cmp_rep["verdicts"]["bayer_nr_removed"] is True
    assert cmp_rep["verdicts"]["black_clip_eliminated"] is True


def test_detect_digital_gain_combing(tmp_path: pathlib.Path) -> None:
    w, h = 64, 64
    # Multiply by 1.37 leaves periodic empty histogram bins
    combed = _synth_bayer_noise(w, h, mean=200.0, sigma=18.0, seed=3, gain_scale=1.37)
    p = tmp_path / "combed.raw"
    p.write_bytes(struct.pack(f">{len(combed)}H", *combed))
    rep = air.analyze_frame(p, width=w, height=h, endian="big", bits=14)
    assert rep["zones"]["active_area"]["summary"]["combing_suspected"] is True
    assert rep["zones"]["active_area"]["summary"]["max_hist_gap_ratio"] > 0.15


def test_vfpn_csv_parser(tmp_path: pathlib.Path) -> None:
    p = tmp_path / "VFPND.csv"
    p.write_text("col,val\n0,-1.5\n1,0.5\n2,2.5\n3,-1.5\n", encoding="utf-8")
    rep = air.analyze_vfpn_csv(p)
    assert rep["count"] == 8
    assert rep["min"] == -1.5
    assert rep["max"] == 3.0
    assert rep["peak_to_peak"] == 4.5


def test_dng_rejects_truncated_strip_missing_rows_and_bad_dimensions(tmp_path):
    import pytest

    path = tmp_path / "short.dng"
    _write_uncompressed_dng(path, 4, 4, list(range(16)))
    original = path.read_bytes()
    path.write_bytes(original[:-2])
    with pytest.raises(ValueError, match="truncated"):
        air.load_dng(path)
    for entry, value, error in ((0, 0xFFFFFFFF, "dimensions"), (6, 2, "strip table"), (6, 0, "strip")):
        data = bytearray(original)
        struct.pack_into("<I", data, 10 + 12 * entry + 8, value)
        path.write_bytes(data)
        with pytest.raises(ValueError, match=error):
            air.load_dng(path)


def test_tile_padding_and_truncated_final_tile(tmp_path):
    import pytest

    path = tmp_path / "tiles.dng"
    # Two 2x2 tiles, with the last column outside the 3x2 image.
    start = 8 + 2 + 7 * 12 + 4
    entries = [
        (256, 1, 3), (257, 1, 2), (258, 1, 16), (322, 1, 2), (323, 1, 2),
        (324, 2, start), (325, 2, start + 8),
    ]
    data = b"II" + struct.pack("<HIH", 42, 8, len(entries))
    data += b"".join(struct.pack("<HHII", tag, 4, count, value) for tag, count, value in entries)
    data += struct.pack("<5I", 0, start + 16, start + 24, 8, 8)
    data += struct.pack("<8H", 1, 2, 4, 5, 3, 99, 6, 99)
    path.write_bytes(data)
    assert air.load_dng(path)[0].tolist() == [1, 2, 3, 4, 5, 6]
    path.write_bytes(data[:-4])
    with pytest.raises(ValueError, match="truncated"):
        air.load_dng(path)


def test_raw_geometry_and_sample_limit(tmp_path):
    import array

    import pytest

    path = tmp_path / "test.raw"
    path.write_bytes(bytes(128))
    for kwargs in ({"width": 8}, {"width": -8, "height": -8}, {"width": 8, "height": 8, "bits": 17}):
        with pytest.raises(ValueError):
            air.load_raw(path, **kwargs)
    pixels = array.array("H", [0] * 24 * 24)
    for row in range(1, 24, 2):
        for col in range(1, 24, 2):
            pixels[row * 24 + col] = row + col
    stats = air._channel_stats(pixels, 24, 0, 24, 0, 24, 1, 1, 16383, max_samples=24)
    assert 0 < stats["count"] <= 24
    assert stats["lag2_corr_h"] == stats["lag2_corr_v"] == 1.0


def test_vfpn_non_finite_values_do_not_poison_summary(tmp_path):
    path = tmp_path / "v.csv"
    path.write_text("nan,5,inf,-3,-inf")
    result = air.analyze_vfpn_csv(path)
    assert result["count"] == 2
    assert result["mean"] == 1
