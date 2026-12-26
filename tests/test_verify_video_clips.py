"""Unit tests for tools/verify_video_clips.py (offline, no SD card required)."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import verify_video_clips as vvc


def test_parse_frame_rate() -> None:
    assert abs(vvc.parse_frame_rate("500000/20833") - 24.000384) < 1e-4
    assert abs(vvc.parse_frame_rate("1000000/20833") - 48.000768) < 1e-4
    assert vvc.parse_frame_rate("25/1") == 25.0
    assert vvc.parse_frame_rate("0/0") == 0.0


def test_classify_clean_clip() -> None:
    sizes = [350_000 + (i * 137) % 9000 for i in range(240)]
    res = vvc.classify_dup_pattern(sizes, 24.0)
    assert res["pattern"] == "CLEAN"
    assert res["dup_count"] == 0
    assert res["unique_frames"] == 240
    assert res["dup_ratio"] == 0.0


def test_classify_strict_half_clip() -> None:
    # Exact .D.D.D pattern like IMGP9825
    sizes = []
    for i in range(120):
        v = 380_000 + i * 101
        sizes.extend([v, v])
    res = vvc.classify_dup_pattern(sizes, 24.0)
    assert res["pattern"] == "STRICT_HALF"
    assert res["dup_count"] == 120
    assert res["unique_frames"] == 120
    assert res["dup_ratio"] >= 0.49


def test_classify_1hz_burst_and_slot_histogram() -> None:
    # 10 seconds at 24 fps: duplicate odd slots 1,3,5,7,9,11,13 in every 1-second chunk
    sizes = []
    for sec in range(10):
        prev = 390_000 + sec * 1000
        for slot in range(24):
            if slot in (1, 3, 5, 7, 9, 11, 13):
                sizes.append(prev)
            else:
                prev = 310_000 + sec * 1000 + slot * 37
                sizes.append(prev)
    res = vvc.classify_dup_pattern(sizes, 24.0)
    assert res["pattern"] == "1HZ_BURST"
    assert res["dup_count"] == 70
    assert res["slot_hist"][1] == 10
    assert res["slot_hist"][23] == 0
    assert len(res["slot_hist"]) == 24


def test_classify_irregular_drop() -> None:
    # Uniformly spaced sporadic drops (every 10th frame -> ~10% dup, no 1Hz clustering)
    sizes = []
    prev = 300_000
    for i in range(240):
        if i > 0 and i % 10 == 0:
            sizes.append(prev)
        else:
            prev = 300_000 + i * 53
            sizes.append(prev)
    res = vvc.classify_dup_pattern(sizes, 24.0)
    assert res["pattern"] == "IRREGULAR_DROP"
    assert res["dup_count"] == 23


def test_audio_duration_and_strict_threshold() -> None:
    # 32 kHz mono 16-bit PCM = 64,000 B/s
    assert vvc.compute_audio_duration(576_000, 32000, 1, 16) == 9.0
    assert vvc.compute_audio_duration(832_000, 32000, 1, 16) == 13.0
    assert vvc.compute_audio_duration(128_000, 32000, 2, 16) == 1.0
    assert vvc.compute_audio_duration(0, 32000, 1, 16) == 0.0

    # Strict threshold: 2 dupes in 240 frames = 0.84% (< 1.0% CLEAN), 3 dupes = 1.26% (>= 1.0%)
    base = [300_000 + i * 19 for i in range(240)]
    two = list(base)
    two[10] = two[9]
    two[110] = two[109]
    assert vvc.classify_dup_pattern(two, 24.0)["pattern"] == "CLEAN"
    three = list(two)
    three[200] = three[199]
    assert vvc.classify_dup_pattern(three, 24.0)["dup_ratio"] >= 0.01
    assert vvc.classify_dup_pattern(three, 24.0)["pattern"] != "CLEAN"
