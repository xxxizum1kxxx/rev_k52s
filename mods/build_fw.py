"""Unified modular firmware packager and safe SD-card writer for PENTAX K-5 IIs (1.07).

Architecture:
  - Module `bugfix` is ALWAYS enabled on every custom build (all 20 verified stock bugfixes:
    15 FR80 + 5 FM3 Sub-CPU AstroTracer/O-GPS1 fixes). It cannot be disabled.
  - Optional feature modules (`filmsim`, `video`) are enabled explicitly via `--enable <module>`.
  - Five experimental non-bugfix surgical tweaks remain opt-in CLI flags (default all OFF); when
    `--enable video` is active, `--clean-hdmi` and `--no-25min` are automatically subsumed and
    deduplicated (`--unlock-1080p30` and `--enable-422` remain opt-in experimental flags).
  - Unmodified stock 1.07 rollback images are exported via the dedicated `stock` subcommand.

Safety invariants:
  - Strictly read-only against fw/fwdc218b.bin and fw/fwdc218b_dec.bin (SHA-256 checked before/after).
  - Refuses to write inside fw/ or overwrite any git-tracked file.
  - Enforces 0 byte diffs in BootROM/recovery, Body-CPU Section C, FM3 vectors, and FM3 self-flasher.
  - Verifies pairwise disjointness of all enabled modules/tweaks, plus 0 diffs in disabled optional
    module regions (`filmsim`, `video`) whenever not enabled.
  - By default, runs live FrEmulator and Unicorn Cortex-M3 checks before output.

Usage:
  python3 mods/build_fw.py modules
  python3 mods/build_fw.py build --out PATH [--enable filmsim] [--enable video] [tweak flags...]
  python3 mods/build_fw.py write-sd --sd-root DIR [--enable filmsim] [--enable video] [tweak flags...]
  python3 mods/build_fw.py stock (--out PATH | --sd-root DIR)
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import tempfile
from collections.abc import Sequence
from typing import Any

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pentax_fw as pfw
from verified_io import write_verified

from mods.bugfix import apply_bugfix_module, verify_bugfix_emulators
from mods.common import (
    COMP_WORD_LEN,
    COMP_WORD_OFF,
    POOL8_LAYOUT,
    SD_FW_NAME,
    SUB_BASE_OFF,
    SUB_COMP_WORD_LEN,
    SUB_COMP_WORD_OFF,
    SUB_END_OFF,
    PatchArtifact,
    check_safe_output_path,
    fix_section_sum_in_memory,
    read_verified_stock,
    sha256_hex,
    verify_container_checksum,
    verify_disjoint_artifacts,
    verify_stock_files,
    verify_whitelist_and_protected,
)
from mods.filmsim import (
    FILMSIM_PROTECTED_WHEN_DISABLED,
    apply_filmsim_module,
    list_film_profiles,
    verify_filmsim_emulator,
)
from mods.tweaks import TWEAK_INFO, VIDEO_SUBSUMED_TWEAKS, apply_tweaks
from mods.video import (
    VIDEO_PROTECTED_WHEN_DISABLED,
    apply_video_module,
    list_video_modes,
    verify_video_emulator,
)

MANDATORY_MODULES: tuple[str, ...] = ("bugfix",)
OPTIONAL_MODULES: tuple[str, ...] = ("filmsim", "video")
KNOWN_MODULES: tuple[str, ...] = (*MANDATORY_MODULES, *OPTIONAL_MODULES)


def normalize_enabled_modules(enable_modules: Sequence[str] = ()) -> tuple[str, ...]:
    """Validate requested module names and always include mandatory `bugfix` first."""
    ordered: list[str] = ["bugfix"]
    for raw in enable_modules:
        for item in raw.split(","):
            mod = item.strip().lower()
            if not mod:
                continue
            if mod not in KNOWN_MODULES:
                raise SystemExit(
                    f"Unknown module {mod!r}; known modules: {', '.join(KNOWN_MODULES)}"
                )
            if mod not in ordered:
                ordered.append(mod)
    return tuple(ordered)


def build_stock_firmware() -> dict[str, Any]:
    """Return verified, unmodified stock 1.07 container bytes (0 byte diffs) for rollback."""
    stock_enc, stock_dec = verify_stock_files()
    if pfw.transform(stock_dec) != stock_enc:
        raise SystemExit("SAFETY GATE FAILED (stock): container round-trip mismatch")
    read_verified_stock()
    return {
        "mode": "stock",
        "modules": (),
        "tweaks": (),
        "applied_patches": [],
        "diff_bytes": 0,
        "sha256": sha256_hex(stock_enc),
        "checksum_ok": True,
        "bytes": stock_enc,
    }


def build_firmware(
    *,
    enable_modules: Sequence[str] = (),
    true_raw: bool = False,
    clean_hdmi: bool = False,
    no_25min: bool = False,
    unlock_1080p30: bool = False,
    enable_422: bool = False,
    video_420: bool = False,
    video_stock_buf: bool = False,
    video_diag: bool = False,
    skip_emu: bool = False,
) -> dict[str, Any]:
    """Build modular K-5 IIs 1.07 firmware (`bugfix` always active + optional modules/tweaks)."""
    modules = normalize_enabled_modules(enable_modules)
    if (video_420 or video_stock_buf or video_diag) and "video" not in modules:
        raise SystemExit("--video-420 / --video-stock-buf / --video-diag require --enable video")
    stock_dec = verify_stock_files()[1]
    dec = bytearray(stock_dec)

    artifacts: list[PatchArtifact] = [apply_bugfix_module(dec, stock_dec)]
    extra_protected: list[tuple[int, int, str]] = []
    if "filmsim" not in modules and "video" not in modules:
        extra_protected.append(POOL8_LAYOUT)

    if "filmsim" in modules:
        artifacts.append(apply_filmsim_module(dec, stock_dec))
    else:
        extra_protected.extend(FILMSIM_PROTECTED_WHEN_DISABLED)

    subsumed_tweaks: list[str] = []
    if "video" in modules:
        artifacts.append(
            apply_video_module(
                dec,
                stock_dec,
                # --video-420 is a legacy alias for the default. An explicit
                # --enable-422 still wins, including in the build report.
                force_420=video_420 and not enable_422,
                stock_staging_buf=video_stock_buf,
                enable_diag_osd=video_diag,
            )
        )
        raw_tweak_flags = {
            "clean_hdmi": clean_hdmi,
            "no_25min": no_25min,
        }
        for key in VIDEO_SUBSUMED_TWEAKS:
            if raw_tweak_flags.get(key):
                subsumed_tweaks.append(key)
        clean_hdmi = False
        no_25min = False
    else:
        extra_protected.extend(VIDEO_PROTECTED_WHEN_DISABLED)

    tweak_artifacts = apply_tweaks(
        dec,
        true_raw=true_raw,
        clean_hdmi=clean_hdmi,
        no_25min=no_25min,
        unlock_1080p30=unlock_1080p30,
        enable_422=enable_422,
    )
    artifacts.extend(tweak_artifacts)

    # Prove zero overlapping byte offsets across all active modules and tweaks
    verify_disjoint_artifacts(artifacts)

    whitelist: list[tuple[int, int]] = [(COMP_WORD_OFF, COMP_WORD_OFF + COMP_WORD_LEN)]
    applied_patches: list[str] = []
    touches_sub = False
    module_meta: dict[str, Any] = {}

    for art in artifacts:
        whitelist.extend(art.ranges)
        applied_patches.extend(art.notes)
        touches_sub = touches_sub or art.touches_sub
        if art.meta:
            module_meta[art.name] = art.meta
    for key in subsumed_tweaks:
        applied_patches.append(
            f"Note: {TWEAK_INFO[key][0]} deduplicated (already built into `video` module)"
        )

    if touches_sub:
        whitelist.append((SUB_COMP_WORD_OFF, SUB_COMP_WORD_OFF + SUB_COMP_WORD_LEN))
        fix_section_sum_in_memory(dec, "sub")
    fix_section_sum_in_memory(dec, "main")

    label = "+".join(modules)
    diffs = verify_whitelist_and_protected(
        label=label,
        stock_dec=stock_dec,
        patched_dec=dec,
        whitelist=whitelist,
        extra_protected=extra_protected,
    )
    if not skip_emu:
        with tempfile.TemporaryDirectory(prefix="k5iis_mod_verify_") as td:
            td_path = pathlib.Path(td)
            patched_fr80 = td_path / "patched_fr80_dec.bin"
            patched_sub = td_path / "patched_subcpu.bin"
            patched_fr80.write_bytes(bytes(dec[:0xA00000]))
            patched_sub.write_bytes(bytes(dec[SUB_BASE_OFF:SUB_END_OFF]))
            verify_bugfix_emulators(patched_fr80, patched_sub, true_raw=true_raw)
            if "filmsim" in modules:
                verify_filmsim_emulator(patched_fr80)
            if "video" in modules:
                verify_video_emulator(patched_fr80)

    out_enc = pfw.transform(dec)
    rt_dec = pfw.transform(out_enc)
    if rt_dec != dec:
        raise SystemExit("SAFETY GATE FAILED: container round-trip differs from verified image")
    verify_container_checksum(rt_dec)
    read_verified_stock()

    active_tweaks = tuple(art.name.removeprefix("tweak:") for art in tweak_artifacts)
    return {
        "mode": "modular",
        "modules": modules,
        "tweaks": active_tweaks,
        "subsumed_tweaks": tuple(subsumed_tweaks),
        "module_meta": module_meta,
        "applied_patches": applied_patches,
        "diff_bytes": len(diffs),
        "sha256": sha256_hex(out_enc),
        "checksum_ok": True,
        "bytes": out_enc,
    }


def write_to_sd_root(sd_root: pathlib.Path, res: dict[str, Any]) -> pathlib.Path:
    """Safely write FWDC218B.BIN to SD root, remove macOS sidecar, and verify full read-back."""
    if not sd_root.is_dir():
        raise SystemExit(f"SD card root not found: {sd_root}")
    target = check_safe_output_path(sd_root / SD_FW_NAME)
    sidecar = sd_root / f"._{SD_FW_NAME}"
    check_safe_output_path(sidecar)
    if sha256_hex(res["bytes"]) != res["sha256"]:
        raise SystemExit("SD image SHA-256 mismatch before write")
    write_verified(target, res["bytes"])
    if sidecar.exists() or sidecar.is_symlink():
        sidecar.unlink()
    readback = target.read_bytes()
    rb_sha = sha256_hex(readback)
    if rb_sha != res["sha256"]:
        raise SystemExit(
            f"SD READ-BACK SHA-256 MISMATCH: wrote {res['sha256']}, read {rb_sha}"
        )
    verify_container_checksum(readback)
    return target


def _cmd_modules(_args: argparse.Namespace) -> None:
    print("Firmware Modules:")
    print("  bugfix   [ALWAYS ON]  20 verified stock fixes (15 FR80 + 5 FM3 AstroTracer/O-GPS1)")
    print("  filmsim  [OPTIONAL]   12-slot, 20-language Virtual Film Magazine (--enable filmsim)")
    print(
        "  video    [OPTIONAL]   3-axis exposure lock, 3 custom 24p modes, YUV 4:2:0 & 2 MiB SD buffer "
        "(--enable video)"
    )
    print("\nVirtual Film Magazine Profiles (when `filmsim` is enabled):")
    print("  00  NATIVE            STOCK        (stock Pentax carrier slot untouched)")
    for p in list_film_profiles():
        print(f"  {p['id']:02d}  {p['name']:<16}  {p['group']:<11}  r_style={p['r_style']}")
    print("\nHigh-IQ Video Modes (when `video` is enabled; Movie 2/2 Page inside Screen 0x0117):")
    for m in list_video_modes():
        print(
            f"  {m['id']:02d}  {m['name']:<28}  {m['output']:<42}  "
            f"~{m['target_mbps']:.1f} Mbps"
        )
    print(
        "\nExperimental Opt-In CLI Tweaks "
        "(default all OFF; --clean-hdmi & --no-25min auto-subsumed by `--enable video`):"
    )
    for flag, desc in TWEAK_INFO.values():
        print(f"  {flag:<18}  {desc}")


def _add_build_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-e",
        "--enable",
        action="append",
        default=[],
        metavar="MODULE",
        help="Enable optional module(s), e.g. --enable filmsim (`bugfix` is always enabled)",
    )
    p.add_argument("--skip-emu", action="store_true", help="Skip live FrEmulator/Unicorn gates")
    for attr_key, (flag, desc) in TWEAK_INFO.items():
        p.add_argument(flag, dest=attr_key, action="store_true", help=f"Experimental: {desc}")
    p.add_argument(
        "--video-420",
        action="store_true",
        help="Diagnostic (requires --enable video): legacy no-op alias "
        "(YUV 4:2:0 is default; pass --enable-422 for 4:2:2)",
    )
    p.add_argument(
        "--video-stock-buf",
        action="store_true",
        help="Diagnostic (requires --enable video): keep stock 879 KiB SD write staging buffer",
    )
    p.add_argument(
        "--video-diag",
        action="store_true",
        help="Diagnostic (requires --enable video): enable -MV DIAG V:xxx E:xxx OSD counters",
    )


def _opts_from_args(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "enable_modules": args.enable,
        "skip_emu": args.skip_emu,
        "true_raw": args.true_raw,
        "clean_hdmi": args.clean_hdmi,
        "no_25min": args.no_25min,
        "unlock_1080p30": args.unlock_1080p30,
        "enable_422": args.enable_422,
        "video_420": args.video_420,
        "video_stock_buf": args.video_stock_buf,
        "video_diag": args.video_diag,
    }


def _format_label(res: dict[str, Any]) -> str:
    if res["mode"] == "stock":
        return "stock"
    label = "+".join(res["modules"])
    tags = list(res["tweaks"])
    vmeta = res.get("module_meta", {}).get("video", {})
    if vmeta.get("force_420"):
        tags.append("video-420")
    if vmeta.get("stock_staging_buf"):
        tags.append("video-stock-buf")
    if vmeta.get("enable_diag_osd"):
        tags.append("video-diag")
    if tags:
        label += " [" + ",".join(tags) + "]"
    return label


def _cmd_build(args: argparse.Namespace) -> None:
    out_path = check_safe_output_path(pathlib.Path(args.out))
    res = build_firmware(**_opts_from_args(args))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_verified(out_path, res["bytes"])
    print(
        f"BUILT {_format_label(res)} -> {out_path} ({len(res['bytes'])} B, "
        f"diff={res['diff_bytes']} B, sha256={res['sha256']})"
    )


def _cmd_write_sd(args: argparse.Namespace) -> None:
    res = build_firmware(**_opts_from_args(args))
    target = write_to_sd_root(pathlib.Path(args.sd_root), res)
    print(
        f"WROTE SD {_format_label(res)} -> {target} ({len(res['bytes'])} B, "
        f"diff={res['diff_bytes']} B, sha256={res['sha256']}, readback=OK)"
    )


def _cmd_stock(args: argparse.Namespace) -> None:
    res = build_stock_firmware()
    if args.out is not None:
        out_path = check_safe_output_path(pathlib.Path(args.out))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_verified(out_path, res["bytes"])
        print(
            f"STAGED stock 1.07 -> {out_path} ({len(res['bytes'])} B, "
            f"diff=0 B, sha256={res['sha256']})"
        )
    else:
        target = write_to_sd_root(pathlib.Path(args.sd_root), res)
        print(
            f"WROTE SD stock 1.07 -> {target} ({len(res['bytes'])} B, "
            f"diff=0 B, sha256={res['sha256']}, readback=OK)"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_mod = sub.add_parser("modules", help="List available modules, film profiles, and tweaks")
    p_mod.set_defaults(func=_cmd_modules)

    p_build = sub.add_parser("build", help="Build modular custom firmware container")
    _add_build_flags(p_build)
    p_build.add_argument("--out", required=True, help="Output firmware path (outside fw/)")
    p_build.set_defaults(func=_cmd_build)

    p_sd = sub.add_parser("write-sd", help="Build and write verified FWDC218B.BIN to SD card")
    _add_build_flags(p_sd)
    p_sd.add_argument("--sd-root", required=True, help="Mounted SD card root directory")
    p_sd.set_defaults(func=_cmd_write_sd)

    p_stock = sub.add_parser("stock", help="Export unmodified stock 1.07 FWDC218B.BIN for rollback")
    grp = p_stock.add_mutually_exclusive_group(required=True)
    grp.add_argument("--out", help="Output path for unmodified stock 1.07 container")
    grp.add_argument("--sd-root", help="Mounted SD card root directory")
    p_stock.set_defaults(func=_cmd_stock)

    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
