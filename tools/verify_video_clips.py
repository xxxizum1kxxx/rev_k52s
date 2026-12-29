#!/usr/bin/env python3
"""Read-only verification & diagnostic analyzer for PENTAX K-5 IIs M-JPEG AVI clips.

Uses only Python stdlib plus `ffprobe` / `ffmpeg`. Never modifies SD card or media files.

Examples:
  python3 tools/verify_video_clips.py "/Volumes/K-5 II s/DCIM/128_2612"
  python3 tools/verify_video_clips.py --strict --slot-hist clip.AVI
  python3 tools/verify_video_clips.py --motion-band 420:600 IMGP9826.AVI
  python3 tools/verify_video_clips.py --calib-still IMGP9900.JPG --calib-video IMGP9901.AVI
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterator
from fractions import Fraction
from typing import Any

if __package__:
    from .verified_io import write_verified
else:
    from verified_io import write_verified


def parse_frame_rate(rate_str: str) -> float:
    """Parse ffprobe rational frame rate string (e.g. '500000/20833', '25/1')."""
    try:
        rate = float(Fraction(rate_str))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return 0.0
    return rate if math.isfinite(rate) and rate > 0 else 0.0


def find_duplicate_indices(sizes: list[int]) -> list[int]:
    """Return 0-based frame indices i >= 1 whose packet byte size equals sizes[i - 1]."""
    return [i for i in range(1, len(sizes)) if sizes[i] == sizes[i - 1]]


def build_slot_histogram(dup_indices: list[int], fps_int: int) -> list[int]:
    """Count duplicate frames grouped by in-second slot (i % fps_int)."""
    if fps_int <= 0:
        return []
    hist = [0] * fps_int
    for idx in dup_indices:
        hist[idx % fps_int] += 1
    return hist


def classify_dup_pattern(sizes: list[int], fps: float) -> dict[str, Any]:
    """Classify consecutive same-size video packet duplicates and compute statistics."""
    n = len(sizes)
    if n == 0:
        return {
            "frames": 0,
            "dup_count": 0,
            "unique_frames": 0,
            "dup_ratio": 0.0,
            "pattern": "EMPTY",
            "dup_indices": [],
            "slot_hist": [],
            "alt_ratio": 0.0,
            "front_vs_back_ratio": 0.0,
        }
    dup_indices = find_duplicate_indices(sizes)
    dup_count = len(dup_indices)
    unique_frames = n - dup_count
    dup_ratio = dup_count / max(1, n - 1) if n > 1 else 0.0

    # Fraction of frames matching alternating .D.D pattern (exact adjacent toggle)
    flags = [0] * n
    for i in dup_indices:
        flags[i] = 1
    transitions = sum(1 for i in range(1, n) if flags[i] != flags[i - 1])
    alt_ratio = transitions / max(1, n - 1) if n > 1 else 0.0

    fps_int = max(1, round(fps)) if fps > 0 else 24
    slot_hist = build_slot_histogram(dup_indices, fps_int)

    # Compare duplicate density in first 2/3 vs last 1/3 of each 1-second AVI chunk
    split = max(1, (fps_int * 2) // 3)
    front_slots = slot_hist[:split]
    back_slots = slot_hist[split:]
    front_mean = (sum(front_slots) / len(front_slots)) if front_slots else 0.0
    back_mean = (sum(back_slots) / len(back_slots)) if back_slots else 0.0
    no_back_ratio = float("inf") if front_mean > 0 else 0.0
    front_vs_back = front_mean / back_mean if back_mean else no_back_ratio

    if dup_ratio < 0.01:
        pattern = "CLEAN"
    elif dup_ratio >= 0.45 and alt_ratio >= 0.75:
        pattern = "STRICT_HALF"
    elif (
        n >= fps_int * 2
        and dup_count >= max(6, round(n / fps_int))
        and (front_vs_back >= 2.0 or (back_mean == 0 and front_mean >= 1.0))
    ):
        pattern = "1HZ_BURST"
    elif dup_ratio >= 0.45 and alt_ratio >= 0.45:
        # e.g. .D.DDD at 1080p30 4:2:2 (half-rate plus occasional double drops)
        pattern = "STRICT_HALF"
    else:
        pattern = "IRREGULAR_DROP"

    return {
        "frames": n,
        "dup_count": dup_count,
        "unique_frames": unique_frames,
        "dup_ratio": dup_ratio,
        "pattern": pattern,
        "dup_indices": dup_indices,
        "slot_hist": slot_hist,
        "alt_ratio": round(alt_ratio, 3),
        "front_vs_back_ratio": (
            round(front_vs_back, 2) if math.isfinite(front_vs_back) else "inf"
        ),
    }


def compute_audio_duration(
    audio_bytes: int, sample_rate: int, channels: int, bits_per_sample: int = 16
) -> float:
    """Compute exact uncompressed PCM audio duration in seconds."""
    bps = sample_rate * channels * (bits_per_sample // 8)
    if bps <= 0 or audio_bytes <= 0:
        return 0.0
    return audio_bytes / float(bps)


def _run_json(cmd: list[str]) -> dict[str, Any]:
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def probe_media_info(path: pathlib.Path) -> dict[str, Any]:
    """Read stream metadata for an AVI or image file via ffprobe."""
    return _run_json(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(path),
        ]
    )


def probe_packets(path: pathlib.Path, stream_spec: str) -> list[tuple[int, int]]:
    """Return [(size, pos), ...] for packets in stream_spec ('v' or 'a')."""
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            f"{stream_spec}:0" if stream_spec in ("v", "a") else stream_spec,
            "-show_entries",
            "packet=size,pos",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out: list[tuple[int, int]] = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(",")
        size = int(parts[0])
        pos = int(parts[1]) if len(parts) > 1 and parts[1] not in ("", "N/A") else -1
        out.append((size, pos))
    return out


def verify_duplicate_pair_pixels(
    path: pathlib.Path, width: int, height: int, pair_indices: list[int]
) -> list[dict[str, Any]]:
    """Decode consecutive frame pairs (idx-1, idx) and compute grayscale MAD."""
    if not pair_indices or width <= 0 or height <= 0:
        return []
    # Downscale modestly so verification stays fast while remaining pixel-exact for identical frames
    dw = max(16, (width // 2) & ~1)
    dh = max(16, (height // 2) & ~1)
    frame_bytes = dw * dh
    results: list[dict[str, Any]] = []
    for idx in pair_indices:
        if idx <= 0:
            continue
        start = idx - 1
        r = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-threads", "1", "-filter_threads", "1",
                "-i", str(path),
                "-map", "0:v:0",
                "-frames:v", "2",
                "-vf",
                f"select='between(n,{start},{idx})',scale={dw}:{dh},format=gray",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
            check=True,
        )
        raw = r.stdout
        if len(raw) < frame_bytes * 2:
            results.append({"pair": [start, idx], "mad": None, "identical": False})
            continue
        a = raw[:frame_bytes]
        b = raw[frame_bytes : frame_bytes * 2]
        mad = sum(abs(x - y) for x, y in zip(a, b)) / float(frame_bytes)
        results.append({"pair": [start, idx], "mad": round(mad, 4), "identical": mad == 0.0})
    return results


def _gray_frames(cmd: list[str], frame_bytes: int) -> Iterator[bytes]:
    """Stream frames, keeping memory independent of the raw video's duration."""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        if proc.stdout is None:
            raise RuntimeError("ffmpeg output pipe unavailable")
        while frame := proc.stdout.read(frame_bytes):
            if len(frame) != frame_bytes:
                raise ValueError("Incomplete grayscale frame from ffmpeg")
            yield frame
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)


def _profile_shift(a: list[float], b: list[float], max_shift: int) -> int:
    width = len(a)
    if sum(abs(x - y) for x, y in zip(a, b, strict=True)) / width < 0.05:
        return 0
    best_c = -math.inf
    best_s = 0
    for shift in range(-max_shift, max_shift + 1):
        start = max(0, -shift)
        stop = min(width, width - shift)
        corr = sum(a[x] * b[x + shift] for x in range(start, stop)) / (stop - start)
        if corr > best_c or (corr == best_c and abs(shift) < abs(best_s)):
            best_c, best_s = corr, shift
    return best_s


def analyze_motion_band(
    path: pathlib.Path,
    width: int,
    height: int,
    fps: float,
    band: str,
    max_shift: int = 40,
) -> dict[str, Any]:
    """Pure-Python 1-D horizontal profile cross-correlation for TestUFO uniformity."""
    y0_s, y1_s = band.split(":", 1)
    y0_full, y1_full = int(y0_s), int(y1_s)
    if not 0 <= y0_full < y1_full <= height or width <= 0:
        raise ValueError(f"Invalid motion band {band!r} for {width}x{height}")

    # Downscale to 1/4 width and crop band for fast pure-Python correlation
    dw = max(64, (width // 4) & ~1)
    dh = max(8, ((y1_full - y0_full) // 4) & ~1)
    ch = y1_full - y0_full
    if not 0 <= max_shift < dw:
        raise ValueError(f"Invalid max_shift={max_shift} for downscaled width {dw}")
    cmd = [
        "ffmpeg", "-v", "error", "-threads", "1", "-filter_threads", "1",
        "-i", str(path), "-map", "0:v:0",
        "-vf", f"crop={width}:{ch}:0:{y0_full}:exact=1,scale={dw}:{dh},format=gray",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-",
    ]
    shifts: list[int] = []
    previous = None
    n_frames = 0
    for frame in _gray_frames(cmd, dw * dh):
        n_frames += 1
        col_sums = [sum(frame[col::dw]) for col in range(dw)]
        mean = sum(col_sums) / (dw * dh)
        profile = [v / dh - mean for v in col_sums]
        if previous is not None:
            shifts.append(_profile_shift(previous, profile, max_shift))
        previous = profile
    if n_frames < 2:
        return {"frames": n_frames, "error": "too few frames"}

    nonzero = [s for s in shifts if s != 0]
    if not nonzero or fps <= 0:
        return {
            "frames": n_frames,
            "band": band,
            "downscaled_width": dw,
            "zero_shift_count": shifts.count(0),
            "shift_histogram": dict(sorted(Counter(shifts).items())),
            "drift_p2p_ms": 0.0,
            "drift_std_ms": 0.0,
        }

    # Estimate uniform speed from total displacement over total clip duration
    total_shift = sum(shifts)
    total_time_ms = len(shifts) * (1000.0 / fps)
    speed_px_per_ms = total_shift / total_time_ms if total_time_ms > 0 else 0.0
    drifts_ms: list[float] = []
    if abs(speed_px_per_ms) > 1e-6:
        cum = 0.0
        for i, s in enumerate(shifts, start=1):
            cum += s
            scene_ms = cum / speed_px_per_ms
            file_ms = i * (1000.0 / fps)
            drifts_ms.append(scene_ms - file_ms)

    return {
        "frames": n_frames,
        "band": band,
        "downscaled_width": dw,
        "zero_shift_count": shifts.count(0),
        "total_shift_px_at_dw": total_shift,
        "shift_histogram": dict(sorted(Counter(shifts).items())),
        "drift_p2p_ms": round(max(drifts_ms) - min(drifts_ms), 2) if drifts_ms else 0.0,
        "drift_std_ms": round(statistics.pstdev(drifts_ms), 2) if len(drifts_ms) > 1 else 0.0,
    }


def inspect_clip(
    path: pathlib.Path,
    *,
    verify_pixels: bool = True,
    pixel_samples: int = 3,
    motion_band: str | None = None,
) -> dict[str, Any]:
    """Analyze a single AVI clip and return a structured report dict."""
    info = probe_media_info(path)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v_stream is None:
        raise ValueError(f"No video stream found in {path}")

    width = int(v_stream.get("width", 0))
    height = int(v_stream.get("height", 0))
    pix_fmt = str(v_stream.get("pix_fmt", "unknown"))
    r_fps_str = str(v_stream.get("r_frame_rate", "0/1"))
    fps = parse_frame_rate(r_fps_str) or parse_frame_rate(str(v_stream.get("avg_frame_rate", "")))
    if fps <= 0 or width <= 0 or height <= 0:
        raise ValueError(f"Invalid video frame rate or dimensions in {path}")

    v_packets = probe_packets(path, "v")
    sizes = [s for s, _p in v_packets]
    stats = classify_dup_pattern(sizes, fps)
    avg_kb = (sum(sizes) / len(sizes) / 1000.0) if sizes else 0.0
    video_dur = (len(sizes) / fps) if fps > 0 else 0.0

    audio_bytes = 0
    audio_dur = 0.0
    audio_desc = "none"
    if a_stream is not None:
        sr = int(a_stream.get("sample_rate", 0) or 0)
        ch = int(a_stream.get("channels", 0) or 0)
        bits = int(a_stream.get("bits_per_sample", 16) or 16)
        a_packets = probe_packets(path, "a")
        audio_bytes = sum(s for s, _p in a_packets)
        audio_dur = compute_audio_duration(audio_bytes, sr, ch, bits)
        audio_desc = f"{sr}Hz/{ch}ch/{bits}b"

    sync_delta_ms = ((video_dur - audio_dur) * 1000.0) if audio_dur > 0 else None
    ref_dur = audio_dur if audio_dur > 0 else video_dur
    eff_fps = (stats["unique_frames"] / ref_dur) if ref_dur > 0 else 0.0

    pixel_checks: list[dict[str, Any]] = []
    if verify_pixels and pixel_samples > 0 and stats["dup_indices"]:
        step = max(1, len(stats["dup_indices"]) // pixel_samples)
        picked = stats["dup_indices"][::step][:pixel_samples]
        pixel_checks = verify_duplicate_pair_pixels(path, width, height, picked)

    motion: dict[str, Any] | None = None
    if motion_band:
        motion = analyze_motion_band(path, width, height, fps, motion_band)

    return {
        "file": str(path),
        "name": path.name,
        "width": width,
        "height": height,
        "pix_fmt": pix_fmt,
        "r_frame_rate": r_fps_str,
        "fps": round(fps, 4),
        "frames": stats["frames"],
        "dup_count": stats["dup_count"],
        "unique_frames": stats["unique_frames"],
        "dup_ratio": round(stats["dup_ratio"], 4),
        "dup_pct": round(stats["dup_ratio"] * 100.0, 2),
        "effective_fps": round(eff_fps, 2),
        "avg_kb": round(avg_kb, 1),
        "pattern": stats["pattern"],
        "alt_ratio": stats["alt_ratio"],
        "front_vs_back_ratio": stats["front_vs_back_ratio"],
        "slot_hist": stats["slot_hist"],
        "video_dur_s": round(video_dur, 4),
        "audio_bytes": audio_bytes,
        "audio_dur_s": round(audio_dur, 4),
        "audio_desc": audio_desc,
        "sync_delta_ms": round(sync_delta_ms, 2) if sync_delta_ms is not None else None,
        "pixel_checks": pixel_checks,
        "motion": motion,
    }


def _find_bright_bbox(
    path: pathlib.Path, width: int, height: int, threshold: int
) -> dict[str, Any] | None:
    """Compute bright-region bounding box and aspect ratio on a grayscale image."""
    if width <= 0 or height <= 0 or not 0 <= threshold <= 255:
        raise ValueError("Invalid dimensions or threshold for bright-region analysis")
    dw = min(width, 640)
    dh = max(16, round(height * dw / width))
    r = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads", "1", "-filter_threads", "1",
            "-i", str(path),
            "-map", "0:v:0",
            "-vf",
            f"scale={dw}:{dh},format=gray",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    raw = r.stdout
    if len(raw) < dw * dh:
        return None
    min_x, max_x = dw, -1
    min_y, max_y = dh, -1
    for y in range(dh):
        off = y * dw
        for x in range(dw):
            if raw[off + x] >= threshold:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < min_x or max_y < min_y:
        return None
    bw = (max_x - min_x + 1) * (width / dw)
    bh = (max_y - min_y + 1) * (height / dh)
    return {
        "bbox_xywh": [
            round(min_x * width / dw, 1),
            round(min_y * height / dh, 1),
            round(bw, 1),
            round(bh, 1),
        ],
        "w_norm": round(bw / width, 4),
        "h_norm": round(bh / height, 4),
        "aspect_wh": round(bw / bh, 4) if bh > 0 else 0.0,
    }


def calibrate_geometry(
    still_path: pathlib.Path,
    video_path: pathlib.Path,
    *,
    out_dir: pathlib.Path | None = None,
    threshold: int | None = None,
) -> dict[str, Any]:
    """Compare a fixed-camera reference JPG against the mid-frame of an AVI clip."""
    s_info = probe_media_info(still_path)
    sv = next((s for s in s_info.get("streams", []) if s.get("codec_type") == "video"), None)
    v_info = probe_media_info(video_path)
    vv = next((s for s in v_info.get("streams", []) if s.get("codec_type") == "video"), None)
    if sv is None or vv is None:
        raise ValueError("Missing image/video stream in calibration inputs")

    sw, sh = int(sv["width"]), int(sv["height"])
    vw, vh = int(vv["width"]), int(vv["height"])
    if min(sw, sh, vw, vh) <= 0:
        raise ValueError("Invalid image/video dimensions in calibration inputs")
    dur = float(v_info.get("format", {}).get("duration", 0.0) or 0.0)
    if not math.isfinite(dur) or dur < 0:
        raise ValueError("Invalid video duration in calibration input")
    mid_t = max(0.0, dur / 2.0)

    target_dir = out_dir or pathlib.Path(tempfile.mkdtemp(prefix="k5iis_calib_"))
    target_dir.mkdir(parents=True, exist_ok=True)
    mid_png = target_dir / f"{video_path.stem}_mid.png"
    if mid_png.is_symlink() or mid_png.resolve() in (still_path.resolve(), video_path.resolve()):
        raise ValueError("Calibration output would overwrite an input or symbolic link")
    if mid_png.exists() and any(mid_png.samefile(p) for p in (still_path, video_path)):
        raise ValueError("Calibration output would overwrite an input")
    # Seeking past the last decodable frame can return success with no output.
    # Read this invocation's bytes before touching any earlier calibration.
    frame = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads", "1", "-filter_threads", "1",
            "-ss",
            f"{mid_t:.3f}",
            "-i",
            str(video_path),
            "-map", "0:v:0",
            "-frames:v",
            "1",
            "-threads:v", "1",
            "-c:v", "png",
            "-f", "image2pipe", "-",
        ],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    if not frame.startswith(b"\x89PNG\r\n\x1a\n") or not frame.endswith(b"IEND\xae\x42\x60\x82"):
        raise ValueError(f"Could not extract a complete calibration frame from {video_path}")
    write_verified(mid_png, frame)

    result: dict[str, Any] = {
        "still": str(still_path),
        "still_size": [sw, sh],
        "still_aspect": round(sw / sh, 4),
        "video": str(video_path),
        "video_size": [vw, vh],
        "video_aspect": round(vw / vh, 4),
        "mid_frame_png": str(mid_png),
    }

    if threshold is not None:
        sb = _find_bright_bbox(still_path, sw, sh, threshold)
        vb = _find_bright_bbox(mid_png, vw, vh, threshold)
        result["threshold"] = threshold
        result["still_bbox"] = sb
        result["video_bbox"] = vb
        if sb and vb and sb["w_norm"] > 0 and sb["h_norm"] > 0 and sb["aspect_wh"] > 0:
            # For the same target, the FOV ratio is still_norm / video_norm.
            result["est_fov_h_ratio"] = round(sb["w_norm"] / vb["w_norm"], 4)
            result["est_fov_v_ratio"] = round(sb["h_norm"] / vb["h_norm"], 4)
            result["est_par_stretch"] = round(vb["aspect_wh"] / sb["aspect_wh"], 4)

    return result


def collect_avi_paths(paths: list[str]) -> list[pathlib.Path]:
    """Expand files and directories into sorted unique AVI paths (ignoring ._* sidecars)."""
    found: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    for raw in paths:
        p = pathlib.Path(raw)
        if p.is_dir():
            candidates = sorted(c for c in p.rglob("*") if c.suffix.lower() == ".avi" and c.is_file())
        elif p.is_file():
            candidates = [p]
        else:
            raise SystemExit(f"Path not found: {p}")
        for c in candidates:
            if c.name.startswith("._"):
                continue
            rp = c.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(c)
    return found


def format_report_table(reports: list[dict[str, Any]], *, show_slot_hist: bool = False) -> str:
    """Format clip reports as a concise human-readable table."""
    lines = [
        f"{'File':<16} {'Res':<10} {'Fmt':<9} {'NomFPS':>6} {'N':>5} {'Dup':>5} "
        f"{'Dup%':>6} {'EffFPS':>6} {'AvgKB':>6} {'SyncMs':>7}  Pattern",
        "-" * 106,
    ]
    for r in reports:
        res = f"{r['width']}x{r['height']}"
        sync = f"{r['sync_delta_ms']:+.1f}" if r["sync_delta_ms"] is not None else "n/a"
        lines.append(
            f"{r['name']:<16} {res:<10} {r['pix_fmt']:<9} {r['fps']:>6.2f} "
            f"{r['frames']:>5d} {r['dup_count']:>5d} {r['dup_pct']:>5.1f}% "
            f"{r['effective_fps']:>6.2f} {r['avg_kb']:>6.1f} {sync:>7}  {r['pattern']}"
        )
        if r["pixel_checks"]:
            pc = ", ".join(
                f"{p['pair'][0]}-{p['pair'][1]}:MAD={p['mad']}" for p in r["pixel_checks"]
            )
            lines.append(f"  pixel-check: {pc}")
        if r["motion"]:
            m = r["motion"]
            lines.append(
                f"  motion({m.get('band')}): drift_p2p={m.get('drift_p2p_ms')} ms, "
                f"std={m.get('drift_std_ms')} ms, hist={m.get('shift_histogram')}"
            )
        if show_slot_hist and r["slot_hist"]:
            hist_s = " ".join(f"{i}:{c}" for i, c in enumerate(r["slot_hist"]))
            lines.append(f"  slot-hist (front/back={r['front_vs_back_ratio']}): {hist_s}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="*", help="AVI clip(s) or directory(ies) to inspect")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any clip has dup >= 1.0%")
    parser.add_argument("--slot-hist", action="store_true", help="Show per-second-slot dup histogram")
    parser.add_argument(
        "--no-verify-pixels",
        action="store_true",
        help="Skip ffmpeg pixel MAD verification of sampled duplicate pairs",
    )
    parser.add_argument(
        "--pixel-samples",
        type=int,
        default=3,
        help="Number of duplicate pairs per clip to decode for MAD check (default 3)",
    )
    parser.add_argument(
        "--motion-band",
        metavar="Y0:Y1",
        help="Horizontal TestUFO band (full-res row range) for motion uniformity analysis",
    )
    parser.add_argument("--calib-still", help="Reference still JPG for geometry calibration")
    parser.add_argument("--calib-video", help="AVI clip for geometry calibration")
    parser.add_argument("--calib-out", help="Directory to save extracted mid-frame PNG")
    parser.add_argument(
        "--calib-threshold",
        type=int,
        help="Optional grayscale threshold (0..255) for bright-target bbox FOV/PAR estimate",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)

    if args.calib_threshold is not None and not 0 <= args.calib_threshold <= 255:
        parser.error("--calib-threshold must be in 0..255")
    if args.pixel_samples < 0:
        parser.error("--pixel-samples must be non-negative")
    calib = None
    if args.calib_still or args.calib_video:
        if not (args.calib_still and args.calib_video):
            parser.error("--calib-still and --calib-video must be passed together")
        calib = calibrate_geometry(
            pathlib.Path(args.calib_still),
            pathlib.Path(args.calib_video),
            out_dir=pathlib.Path(args.calib_out) if args.calib_out else None,
            threshold=args.calib_threshold,
        )
        if args.json:
            if not args.paths:
                print(json.dumps(calib, indent=2))
        else:
            print(
                f"CALIB still={calib['still_size'][0]}x{calib['still_size'][1]} "
                f"(AR={calib['still_aspect']}) vs video={calib['video_size'][0]}x{calib['video_size'][1]} "
                f"(AR={calib['video_aspect']})"
            )
            print(f"  mid frame extracted: {calib['mid_frame_png']}")
            if "est_par_stretch" in calib:
                print(
                    f"  est FOV ratio H={calib['est_fov_h_ratio']} V={calib['est_fov_v_ratio']} "
                    f"PAR stretch={calib['est_par_stretch']}"
                )
        if not args.paths:
            return 0

    if not args.paths:
        parser.error("Provide at least one AVI file or directory (or --calib-still/--calib-video)")

    avi_paths = collect_avi_paths(args.paths)
    if not avi_paths:
        raise SystemExit("No .AVI clips found")

    reports = [
        inspect_clip(
            p,
            verify_pixels=not args.no_verify_pixels,
            pixel_samples=args.pixel_samples,
            motion_band=args.motion_band,
        )
        for p in avi_paths
    ]

    if args.json:
        print(json.dumps(reports if calib is None else {"calibration": calib, "clips": reports}, indent=2))
    else:
        print(format_report_table(reports, show_slot_hist=args.slot_hist))

    # Compare exact counts. A 2/201 ratio rounds to 0.0100 but remains below the threshold.
    if args.strict and any(r["dup_count"] * 100 >= max(1, r["frames"] - 1) for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
