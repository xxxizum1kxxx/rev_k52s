"""Opt-in experimental CLI micro-tweaks (default all OFF; separate from bugfix & filmsim)."""
from __future__ import annotations

from mods.common import PatchArtifact, apply_checked_patch

EXPERIMENTAL_TWEAKS: dict[str, tuple[tuple[int, bytes, bytes, str], ...]] = {
    "true_raw": (
        (
            0x6A112E,
            b"\x0F\x01\xC2\x80",
            b"\x9F\x20\xC0\x04",
            "Tweak --true-raw: isp_bayer_prefilter_eval -> RET:D; LDI:8 #0, R4",
        ),
    ),
    "clean_hdmi": (
        (
            0x69F1D6,
            b"\xF3\x03",
            b"\x9F\xA0",
            "Tweak --clean-hdmi: nop BNE:D in hdmi_alpha_enable -> 0x400408C0=0x8000 (OFF)",
        ),
    ),
    "no_25min": (
        (
            0x62C028,
            b"\x9F\x80\x00\x16\xE3\x60",
            b"\x9F\x80\x05\x26\x5C\x00",
            "Movie timer: LDI:32 #25min -> #24h, R0 site A",
        ),
        (
            0x62C328,
            b"\x9F\x80\x00\x16\xE3\x60",
            b"\x9F\x80\x05\x26\x5C\x00",
            "Movie timer: LDI:32 #25min -> #24h, R0 site B",
        ),
    ),
    "unlock_1080p30": (
        (0x40AC34, b"\xA8\x1C", b"\xA8\x2C", "Tweak --unlock-1080p30: UI gate #1 CMP #1->#2,R12"),
        (0x40AD0E, b"\xC0\x10", b"\xC0\x20", "Tweak --unlock-1080p30: UI gate #2 LDI:8 #1->#2,R0"),
    ),
    "enable_422": (
        (0x54AE58, b"\xC0\x2C", b"\xC0\x1C", "Tweak --enable-422: resize out fmt LDI:8 #2->#1,R12"),
        (0x54DFA4, b"\xB0\x2C", b"\xB0\x1C", "Tweak --enable-422: resize out Cr LSR #2->#1,R12"),
        (0x54F8E2, b"\xC0\x21", b"\xC0\x11", "Tweak --enable-422: enc job/in fmt LDI:8 #2->#1,R1"),
        (0x54F9C6, b"\xB0\x2C", b"\xB0\x1C", "Tweak --enable-422: enc in Cr LSR #2->#1,R12"),
    ),
}

TWEAK_INFO: dict[str, tuple[str, str]] = {
    "true_raw": ("--true-raw", "Disable forced ISO > 1600 BayerPreFilter ('Star Eater') (4 B)"),
    "clean_hdmi": ("--clean-hdmi", "Force HDMI OSD alpha OFF (0x400408C0=0x8000, LCD untouched) (2 B)"),
    "no_25min": ("--no-25min", "Raise 25-minute movie clip timer cap to 24 hours (8 B)"),
    "unlock_1080p30": (
        "--unlock-1080p30",
        "Replace 1080p25 menu slot with native 30.00 fps Row 4 (4 B; exceeds PRIME II ceiling, ~25% drops)",
    ),
    "enable_422": (
        "--enable-422",
        "Switch movie resize + M-JPEG YUV 4:2:0 -> 4:2:2 (8 B; exceeds PRIME II ceiling on high-res)",
    ),
}

# Video micro-tweaks that are built into (or upgraded to runtime toggles by) `--enable video`.
VIDEO_SUBSUMED_TWEAKS: tuple[str, ...] = (
    "clean_hdmi",
    "no_25min",
)


def apply_tweaks(
    dec: bytearray,
    *,
    true_raw: bool = False,
    clean_hdmi: bool = False,
    no_25min: bool = False,
    unlock_1080p30: bool = False,
    enable_422: bool = False,
) -> list[PatchArtifact]:
    """Apply opted-in experimental surgical tweaks as disjoint PatchArtifacts."""
    flags = {
        "true_raw": true_raw,
        "clean_hdmi": clean_hdmi,
        "no_25min": no_25min,
        "unlock_1080p30": unlock_1080p30,
        "enable_422": enable_422,
    }
    out: list[PatchArtifact] = []
    for name, enabled in flags.items():
        if not enabled:
            continue
        ranges: list[tuple[int, int]] = []
        notes: list[str] = []
        for off, exp, rep, desc in EXPERIMENTAL_TWEAKS[name]:
            ranges.append(apply_checked_patch(dec, off, exp, rep, desc))
            notes.append(desc)
        out.append(PatchArtifact(name=f"tweak:{name}", ranges=ranges, notes=notes))
    return out
