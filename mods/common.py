"""Shared safety gates, binary patch primitives, and container helpers for K-5 IIs (1.07) mods."""
from __future__ import annotations

import hashlib
import pathlib
import struct
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import fr80_asm as fasm
import pentax_fw as pfw

STOCK_ENC = ROOT / "fw" / "fwdc218b.bin"
STOCK_DEC = ROOT / "fw" / "fwdc218b_dec.bin"
STOCK_DEC_SHA256 = "8379b15c058dfa6cb597ef159b3920c50722c033c7e83a0e8a55a46a91ffecd1"

STUBS_H = ROOT / "notes" / "k5iis_107_stubs.h"
BUILD_SH = ROOT / "tools" / "fremu" / "build.sh"
EMULATE_SUBCPU = ROOT / "tools" / "emulate_subcpu.py"

BASE = 0x10000000
COMP_WORD_OFF = 0x9FFFEC
COMP_WORD_LEN = 4

SUB_BASE_OFF = 0xA80000
SUB_END_OFF = 0xAC0000
SUB_COMP_WORD_OFF = 0xABFFFC
SUB_COMP_WORD_LEN = 4

SD_FW_NAME = "FWDC218B.BIN"

# Hardware-critical regions locked at 0 byte diffs across all custom firmware builds:
#   - FR80 BootROM/reset & ADJ/emergency recovery updater (0x000000..0x010000, 0x030000..0x100000)
#   - Body-CPU Section C & KB541CPU.ADJ (0xA00000..0xA80000)
#   - FM3 Sub-CPU vector table, 0x30000 self-programming flash stub, and Section S IV/markers
PROTECTED_RANGES: tuple[tuple[int, int, str], ...] = (
    (0x000000, 0x010000, "BootROM/reset/factory-ID"),
    (0x030000, 0x100000, "ADJ-calibration/Bootloader-recovery"),
    (0xA00000, 0xA80000, "Body-CPU Section C & KB541CPU.ADJ"),
    (0xA80000, 0xA80200, "FM3 vector table & Section S header/marker"),
    (0xAB0000, 0xAB050C, "FM3 self-programming flash stub 0x30000..0x3050B"),
    (0xABFF80, 0xABFFF8, "FM3 Section S XOR IV, copyright trailer & end marker"),
)


@dataclass
class PatchArtifact:
    """Record of byte ranges and audit notes applied by a single firmware module or tweak."""

    name: str
    ranges: list[tuple[int, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    touches_sub: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def resolve_python() -> str:
    venv_py = ROOT / ".venv" / "bin" / "python"
    if venv_py.is_file():
        return str(venv_py)
    return sys.executable


def verify_stock_files() -> tuple[bytes, bytes]:
    """Read and verify unmodified stock firmware images under fw/."""
    if not STOCK_ENC.is_file() or not STOCK_DEC.is_file():
        raise SystemExit(f"Missing stock firmware files under {ROOT / 'fw'}")
    enc = STOCK_ENC.read_bytes()
    repo_dec = STOCK_DEC.read_bytes()
    got = sha256_hex(repo_dec)
    if got != STOCK_DEC_SHA256:
        raise SystemExit(
            f"Stock fw/fwdc218b_dec.bin SHA-256 mismatch: got {got}, expected {STOCK_DEC_SHA256}"
        )
    if len(enc) != pfw.SIZE or len(repo_dec) != pfw.SIZE:
        raise SystemExit(
            f"Unexpected firmware container size: enc={len(enc):#x} dec={len(repo_dec):#x}"
        )
    # Decode all 3 sections (main, sec2, sub) directly from fw/fwdc218b.bin;
    # fw/fwdc218b_dec.bin (pfwtool legacy) leaves Section S [0xA80000, 0xABFF80) obfuscated.
    full_dec = pfw.transform(enc)
    if not pfw.cmd_checksum(enc):
        raise SystemExit("Stock fw/fwdc218b.bin failed pentax_fw.py checksum")
    return enc, full_dec


def check_safe_output_path(out_path: pathlib.Path) -> pathlib.Path:
    """Refuse to write inside fw/ or overwrite any git-tracked file."""
    resolved = out_path.resolve()
    fw_dir = (ROOT / "fw").resolve()
    if resolved == fw_dir or fw_dir in resolved.parents:
        raise SystemExit(f"Refusing to write inside protected fw/ directory: {resolved}")
    if (ROOT / ".git").exists():
        try:
            rel = resolved.relative_to(ROOT.resolve())
        except ValueError:
            rel = None
        if rel is not None:
            r = subprocess.run(
                ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", str(rel)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if r.returncode == 0:
                raise SystemExit(f"Refusing to overwrite git-tracked file: {rel}")
    return resolved


def jump_stub(target: int) -> bytes:
    """Encode 8-byte FR80 absolute jump stub: LDI:32 #target, R12; JMP @R12."""
    return b"\x9f\x8c" + struct.pack(">I", target) + b"\x97\x0c"


def apply_checked_patch(
    buf: bytearray, off: int, expected: bytes, replacement: bytes, desc: str
) -> tuple[int, int]:
    """Verify stock bytes at off match expected, then write same-length replacement."""
    if len(expected) != len(replacement):
        raise SystemExit(
            f"Patch length mismatch for {desc} @ {off:#x}: "
            f"expected={len(expected)} B vs replacement={len(replacement)} B"
        )
    cur = bytes(buf[off : off + len(expected)])
    if cur != expected:
        raise SystemExit(
            f"Patch stock-byte mismatch for {desc} @ {off:#x}: "
            f"got {cur.hex()}, expected {expected.hex()}"
        )
    buf[off : off + len(replacement)] = replacement
    return (off, off + len(replacement))


def fix_section_sum_in_memory(dec: bytearray, section: str) -> None:
    """Update the 32-bit zero word-sum compensation word of main or sub section."""
    start, end, at = pfw.SUMS[section]
    old = struct.unpack_from(">I", dec, at)[0]
    s = pfw.word_sum(dec, start, end)
    struct.pack_into(">I", dec, at, (old - s) & pfw.M)
    if pfw.word_sum(dec, start, end) != 0:
        raise SystemExit(f"Internal error: {section} section word sum did not converge to 0")


def verify_disjoint_artifacts(artifacts: Sequence[PatchArtifact]) -> None:
    """Ensure distinct modules/tweaks never modify overlapping byte ranges."""
    for idx_a, art_a in enumerate(artifacts):
        for art_b in artifacts[idx_a + 1 :]:
            for lo_a, hi_a in art_a.ranges:
                for lo_b, hi_b in art_b.ranges:
                    if max(lo_a, lo_b) < min(hi_a, hi_b):
                        raise SystemExit(
                            f"MODULE CONFLICT: {art_a.name} [{lo_a:#x}, {hi_a:#x}) overlaps "
                            f"{art_b.name} [{lo_b:#x}, {hi_b:#x})"
                        )


def diff_offsets(stock_dec: bytes, patched_dec: bytes) -> list[int]:
    if len(stock_dec) != len(patched_dec):
        raise SystemExit(
            f"Decoded length mismatch: stock={len(stock_dec):#x} patched={len(patched_dec):#x}"
        )
    return [i for i, (a, b) in enumerate(zip(stock_dec, patched_dec)) if a != b]


def verify_whitelist_and_protected(
    *,
    label: str,
    stock_dec: bytes,
    patched_dec: bytes,
    whitelist: Sequence[tuple[int, int]],
    extra_protected: Sequence[tuple[int, int, str]] = (),
) -> list[int]:
    """Assert 0 diffs in protected regions and 0 diffs outside whitelisted module ranges."""
    diffs = diff_offsets(stock_dec, patched_dec)
    for lo, hi, desc in (*PROTECTED_RANGES, *extra_protected):
        bad = [o for o in diffs if lo <= o < hi]
        if bad:
            raise SystemExit(
                f"SAFETY GATE FAILED ({label}): {len(bad)} bytes modified in protected {desc} "
                f"[{lo:#x}, {hi:#x}), first={bad[0]:#x}"
            )
    outside = [o for o in diffs if not any(lo <= o < hi for lo, hi in whitelist)]
    if outside:
        raise SystemExit(
            f"SAFETY GATE FAILED ({label}): {len(outside)} bytes modified outside whitelist, "
            f"first={outside[0]:#x}"
        )
    return diffs


def verify_container_checksum(enc: bytes) -> None:
    if not pfw.cmd_checksum(enc):
        raise SystemExit("pentax_fw.py checksum gate FAILED")


def assemble_fr80_cave(
    asm_path: pathlib.Path, stock_dec: bytes, cave_start: int, cave_end_limit: int,
    *, label: str, non_empty_msg: str | None = None,
) -> tuple[int, bytes, int, int, dict[str, str]]:
    """Assemble an FR80 ROM cave .s file, validate cave bounds, and verify stock 0xFF free space."""
    bundle = fasm.assemble(asm_path.read_text(encoding="utf-8"), fasm.load_symbols_from_stubs(STUBS_H))
    org, blob = int(bundle["org"], 16), bytes.fromhex(bundle["bytes_hex"])
    cave_off = org - BASE
    cave_end = cave_off + len(blob)
    if cave_off != cave_start or cave_end > cave_end_limit:
        raise SystemExit(
            f"{label} blob [{cave_off:#x}, {cave_end:#x}) outside cave "
            f"[{cave_start:#x}, {cave_end_limit:#x})"
        )
    if not all(b == 0xFF for b in stock_dec[cave_off:cave_end]):
        raise SystemExit(
            non_empty_msg or f"{label} cave [{cave_off:#x}, {cave_end:#x}) is not all 0xFF in stock image"
        )
    return org, blob, cave_off, cave_end, bundle["labels"]


def run_fremu_verify(
    flag: str, patched_fr80: pathlib.Path, failure_msg: str, *, extra_args: Sequence[str] = ()
) -> None:
    """Run tools/fremu/build.sh with a module verification flag and raise SystemExit on failure."""
    cmd = ["bash", str(BUILD_SH), flag, str(patched_fr80), *extra_args]
    if subprocess.run(cmd, cwd=str(ROOT), check=False).returncode != 0:
        raise SystemExit(failure_msg)
