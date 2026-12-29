"""Unit tests for tools/verify_video_clips.py (offline, no SD card required)."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import verify_video_clips as vvc  # noqa: E402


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


def test_mixed_case_paths_skip_sidecars_and_directories(tmp_path):
    for name in ("a.Avi", "c.avi", "b.AVI", "._a.Avi", "d.jpg"):
        (tmp_path / name).touch()
    (tmp_path / "dir.AVI").mkdir()
    assert [p.name for p in vvc.collect_avi_paths([str(tmp_path), str(tmp_path / "b.AVI")])] == [
        "a.Avi", "b.AVI", "c.avi"
    ]


def test_strict_uses_unrounded_counts_and_combined_json_is_one_document(tmp_path, monkeypatch, capsys):
    import json

    path = tmp_path / "clip.avi"
    path.touch()
    streams = [{"codec_type": "video", "width": 16, "height": 16, "r_frame_rate": "0/0",
                "avg_frame_rate": "24/1"}]
    monkeypatch.setattr(vvc, "probe_media_info", lambda path: {"streams": streams})
    packets = [(i + 1, i) for i in range(202)]
    packets[1] = packets[0]
    packets[3] = packets[2]
    monkeypatch.setattr(vvc, "probe_packets", lambda *args: packets)
    monkeypatch.setattr(vvc, "calibrate_geometry", lambda *args, **kwargs: {"still": "test"})
    flags = ["--strict", "--json", "--no-verify-pixels", str(path)]
    assert vvc.main([*flags, "--calib-still", "s.jpg", "--calib-video", "v.avi"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["calibration"]["still"] == "test"
    assert report["clips"][0]["fps"] == 24
    assert report["clips"][0]["dup_count"] == 2
    packets.pop()
    assert vvc.main(flags) == 1
    assert json.loads(capsys.readouterr().out)[0]["frames"] == 201


def test_motion_band_bounds_and_streaming(tmp_path, monkeypatch):
    import pytest

    src = tmp_path / "test.avi"
    for band in ("-1:4", "1:100", "4:4"):
        with pytest.raises(ValueError):
            vvc.analyze_motion_band(src, 256, 32, 24, band)
    frame = bytes(range(64)) * 8
    monkeypatch.setattr(vvc, "_gray_frames", lambda cmd, size: iter([frame] * 4))
    motion = vvc.analyze_motion_band(src, 256, 32, 24, "0:32")
    assert motion["frames"] == 4
    assert motion["shift_histogram"] == {0: 3}
    assert vvc._profile_shift([0, 0, 1, 0], [0, 0, 0, 1], 1) == 1
    assert vvc._profile_shift([0, 0, 0, 1], [0, 0, 1, 0], 1) == -1


def test_calibration_never_overwrites_source(tmp_path, monkeypatch):
    import pytest

    still = tmp_path / "test_mid.png"
    still.write_bytes(b"original")
    streams = [{"codec_type": "video", "width": 16, "height": 16}]
    monkeypatch.setattr(vvc, "probe_media_info", lambda path: {"streams": streams})
    with pytest.raises(ValueError, match="overwrite"):
        vvc.calibrate_geometry(still, tmp_path / "test.avi", out_dir=tmp_path)
    assert still.read_bytes() == b"original"


def test_empty_ffmpeg_result_cannot_reuse_an_old_calibration(tmp_path, monkeypatch):
    import subprocess

    import pytest

    still = tmp_path / "reference.jpg"
    video = tmp_path / "test.avi"
    previous = tmp_path / "test_mid.png"
    for path in (still, video, previous):
        path.write_bytes(b"prior")
    streams = [{"codec_type": "video", "width": 16, "height": 16}]
    monkeypatch.setattr(vvc, "probe_media_info", lambda path: {"streams": streams})
    for data in (b"", b"\x89PNG\r\n\x1a\ntruncated"):
        result = subprocess.CompletedProcess([], 0, stdout=data)
        monkeypatch.setattr(vvc.subprocess, "run", lambda *args, result=result, **kw: result)
        with pytest.raises(ValueError, match="complete calibration frame"):
            vvc.calibrate_geometry(still, video, out_dir=tmp_path)
        assert previous.read_bytes() == b"prior"
