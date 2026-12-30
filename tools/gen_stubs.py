#!/usr/bin/env python3
"""Generate a Magic Lantern-style C stubs header from tools/names.tsv.

Usage:
    python3 tools/gen_stubs.py [--names tools/names.tsv] [--out notes/k5iis_107_stubs.h]
    python3 tools/gen_stubs.py --verify fw/fwdc218b_dec.bin
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

if __package__:
    from .verified_io import write_derived_text
else:
    from verified_io import write_derived_text

BASE = 0x10000000
FW_END = 0x10A00000
# Verified large 0xFF ROM caves (must never contain NSTUB entries)
ROM_CAVES = (
    (0x107CCF7E, 0x107FFFF7),
    (0x109E5F40, 0x109FFFEF),
)

LINE_RE = re.compile(r"^([0-9a-f]{8})\t([A-Za-z_][A-Za-z0-9_]*)(?:\t(data))?$")

CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("Boot & Init", ("reset_", "boot_", "Boot_", "init_hub", "fwup_", "fwhdr_")),
    ("Interrupts & IRQ Dispatch", ("isr_", "irq_")),
    ("RTOS (uITRON Kernel Entries)", ("uitron_kern_", "uitron_int40_")),
    (
        "RTOS Wrappers & Heap / C Library",
        ("uitron_", "mutex_", "sleep_ms", "op_new", "op_delete", "sprintf", "strcmp"),
    ),
    (
        "GUI, OSD, Sprites, Keys & Mode Dial",
        ("ui_", "factory_osd_", "osd_", "SwitchTest_", "key_", "keys_", "mode_dial_"),
    ),
    (
        "Settings, Flags & SysParam",
        ("settings_", "SysFlags_", "flags_", "SysParam_", "sysparam_", "test67_", "test65_"),
    ),
    (
        "Filesystem & Camera Logs / ADJ",
        ("FileSystem_", "FileInfo_", "fs_", "flash_", "cam_log_", "adj_", "dac_", "write_cf_vndr"),
    ),
    ("ScriptMode & AUTORUN.541", ("ScriptMode_", "script_", "Autorun", "AutoTest_")),
    (
        "Command Brokers (Internal & USB Vendor)",
        ("InternalCmdBroker_", "UsbVendorBroker_", "usb_vendor_", "BrokerSlot_"),
    ),
    ("Body-CPU IPC & Camera State", ("body_", "boot_sync_", "cpucom_", "iso_")),
    ("RTC, Calendar & Interval Shooting", ("rtc_", "calendar_", "interval_")),
    ("SD & Serial Peripheral Drivers", ("sd_", "serial_")),
    (
        "Capture, Live View & Shake Reduction",
        ("release_lap_", "lv_", "sr_", "debug_mapper_", "movie_", "audio_", "capture_", "multi_exposure_"),
    ),
    (
        "Video, JPEG Codec & Display DMA",
        ("jpeg_", "video_", "lcd_dma_", "hdmi_"),
    ),
    (
        "IMX071 CIS Driver, Timing & Still ISP",
        ("cis_", "isp_", "slice_bulb_", "still_", "image_build_", "image_run_"),
    ),
    ("Still Files & TIFF Image Tags", ("dng_", "pef_", "tiff_", "media_")),
    (
        "Custom Image ISP, MakerNote & Recovery",
        ("custom_image_", "makernote_", "mn_", "input_poll_", "boot_recovery_", "fwup_version_"),
    ),
    (
        "Board Test, Lens, CSV & Named Pool",
        ("board_test_", "sdram_", "lens_eep_", "csv_", "mem_pool_", "mem_alloc_", "mem_free_"),
    ),
    ("Lens Profiles, Correction Grid & Driver", ("lens_",)),
    ("UI Sprites & PRIME II HW Codec", ("sprite_", "prime2_codec_", "prime2_read_codec_", "raw_codec_")),
    ("USB & PTP Transport", ("usb_", "ptp_")),
]


class NameTable(list[tuple[int, str]]):
    """Keep existing (address, name) iteration and track explicitly marked ROM data."""

    def __init__(self) -> None:
        super().__init__()
        self.data: set[int] = set()


def load_names(path: pathlib.Path) -> NameTable:
    entries = NameTable()
    seen_addrs: set[int] = set()
    seen_names: set[str] = set()
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        m = LINE_RE.match(line)
        if not m:
            raise ValueError(
                f"{path}:{lineno}: expected lowercase 8-hex TAB name, optional TAB data: {raw!r}"
            )
        addr = int(m.group(1), 16)
        name = m.group(2)
        if m.group(3):
            entries.data.add(addr)
        if addr in seen_addrs:
            raise ValueError(f"{path}:{lineno}: duplicate address 0x{addr:08X} ({name})")
        if name in seen_names:
            raise ValueError(f"{path}:{lineno}: duplicate symbol name {name!r}")
        seen_addrs.add(addr)
        seen_names.add(name)
        entries.append((addr, name))
    return entries


def verify_entries(entries: list[tuple[int, str]], fw_bytes: bytes | None = None) -> list[str]:
    errors: list[str] = []
    data = entries.data if isinstance(entries, NameTable) else set()
    for addr, name in entries:
        # FR instructions are halfword aligned. Byte arrays (including both
        # still JPEG quantization tables) can start on an odd ROM address.
        if addr not in data and addr % 2 != 0:
            errors.append(f"0x{addr:08X} {name}: not halfword-aligned")
        if not (BASE <= addr < FW_END):
            errors.append(f"0x{addr:08X} {name}: outside FR80 ROM range 0x{BASE:08X}..0x{FW_END:08X}")
        for lo, hi in ROM_CAVES:
            if lo <= addr <= hi:
                errors.append(f"0x{addr:08X} {name}: falls inside 0xFF ROM cave 0x{lo:08X}..0x{hi:08X}")
        if fw_bytes is not None:
            off = addr - BASE
            if off < 0 or off + (1 if addr in data else 2) > len(fw_bytes):
                errors.append(f"0x{addr:08X} {name}: beyond firmware image length {len(fw_bytes)}")
            elif fw_bytes[off:off + 2] == b"\xff\xff":
                errors.append(f"0x{addr:08X} {name}: points at erased 0xFFFF bytes")
    return errors


def categorize(entries: list[tuple[int, str]]) -> list[tuple[str, list[tuple[int, str]]]]:
    buckets: dict[str, list[tuple[int, str]]] = {title: [] for title, _ in CATEGORIES}
    other: list[tuple[int, str]] = []
    for addr, name in sorted(entries, key=lambda x: x[0]):
        placed = False
        for title, prefixes in CATEGORIES:
            if any(name.startswith(p) for p in prefixes):
                buckets[title].append((addr, name))
                placed = True
                break
        if not placed:
            other.append((addr, name))
    result = [(title, buckets[title]) for title, _ in CATEGORIES if buckets[title]]
    if other:
        result.append(("Other Subsystems", other))
    return result


def render_header(entries: list[tuple[int, str]]) -> str:
    data = entries.data if isinstance(entries, NameTable) else set()
    lines = [
        "/*",
        " * PENTAX K-5 IIs 1.07 (FR80 main CPU, base 0x10000000) firmware stubs.",
        " * Auto-generated by tools/gen_stubs.py from tools/names.tsv.",
        " *",
        f" * Total symbols: {len(entries)}",
        " * Provenance: static analysis (disassembly / Ghidra / FrEmulator).",
        " * DO NOT flash modified firmware built from these offsets onto hardware.",
        " */",
        "",
        "#ifndef K5IIS_107_STUBS_H",
        "#define K5IIS_107_STUBS_H",
        "",
        "/* Keep custom address enumerators working for both code and data. */",
        "#ifndef NSTUB_DATA",
        "#ifdef NSTUB",
        "#define NSTUB_DATA(addr, name)  NSTUB(addr, name)",
        "#else",
        "#define NSTUB_DATA(addr, name)  extern const unsigned char name[];",
        "#endif",
        "#endif",
        "",
        "#ifndef NSTUB",
        "#define NSTUB(addr, name)  extern void name(void);  /* @ addr */",
        "#endif",
        "",
    ]
    for title, items in categorize(entries):
        lines.append(f"/* === {title} ({len(items)}) === */")
        for addr, name in items:
            macro = "NSTUB_DATA" if addr in data else "NSTUB"
            lines.append(f"{macro}(0x{addr:08X}, {name})")
        lines.append("")
    lines.append("#endif /* K5IIS_107_STUBS_H */")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--names", type=pathlib.Path, default=pathlib.Path("tools/names.tsv"))
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("notes/k5iis_107_stubs.h"))
    ap.add_argument(
        "--verify", type=pathlib.Path, default=None, help="Verify entries against decrypted FR80 image"
    )
    ap.add_argument("--stdout", action="store_true", help="Print header to stdout instead of writing --out")
    args = ap.parse_args(argv)

    entries = load_names(args.names)
    fw_bytes = args.verify.read_bytes() if args.verify else None
    errs = verify_entries(entries, fw_bytes)
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    header = render_header(entries)
    if args.stdout:
        sys.stdout.write(header)
    else:
        write_derived_text(args.out, header, args.names, args.verify)
        print(f"Generated {args.out} ({len(entries)} symbols)" + (" [verified]" if fw_bytes else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
