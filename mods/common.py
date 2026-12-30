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
from firmware_setup import TARGETS

STOCK_ENC = ROOT / "fw" / "fwdc218b.bin"
STOCK_DEC = ROOT / "fw" / "fwdc218b_dec.bin"
_REFERENCE = TARGETS["k5iis"]["outputs"]
STOCK_ENC_SHA256 = _REFERENCE[STOCK_ENC.name]
STOCK_DEC_SHA256 = _REFERENCE[STOCK_DEC.name]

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

# The stock allocator owns the entire range up to 0x6A030000. Keep the top
# and the metadata address fixed by moving only the low boundary of pool 8.
MODULE_SRAM_BASE = 0x6A017000
MODULE_SRAM_SIZE = 0x200
POOL8_TABLE = 0x6F1E00
POOL8_LAYOUT = (0x6F1D50, POOL8_TABLE + 16, "SRAM pool descriptors and mirrors")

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


def read_verified_stock() -> bytes:
    """Check both on-disk inputs against the import manifest, including Section C."""
    if not STOCK_ENC.is_file() or not STOCK_DEC.is_file():
        raise SystemExit(f"Missing stock firmware files under {ROOT / 'fw'}")
    enc = STOCK_ENC.read_bytes()
    for path, data, expected in (
        (STOCK_ENC, enc, STOCK_ENC_SHA256),
        (STOCK_DEC, STOCK_DEC.read_bytes(), STOCK_DEC_SHA256),
    ):
        got = sha256_hex(data)
        if got != expected:
            raise SystemExit(f"Stock {path} SHA-256 mismatch: got {got}, expected {expected}")
    return enc


def verify_stock_files() -> tuple[bytes, bytes]:
    """Read and verify unmodified stock firmware images under fw/."""
    enc = read_verified_stock()
    # Decode all 3 sections (main, sec2, sub) directly from fw/fwdc218b.bin;
    # fw/fwdc218b_dec.bin (pfwtool legacy) leaves Section S [0xA80000, 0xABFF80) obfuscated.
    full_dec = pfw.transform(enc)
    if sha256_hex(full_dec) != _REFERENCE["fwdc218b_full_dec.bin"]:
        raise SystemExit("Decoded stock firmware SHA-256 mismatch")
    if not pfw.cmd_checksum(full_dec):
        raise SystemExit("Stock fw/fwdc218b.bin failed pentax_fw.py checksum")
    return enc, full_dec


def check_safe_output_path(out_path: pathlib.Path) -> pathlib.Path:
    """Refuse to write inside fw/ or overwrite any git-tracked file."""
    if out_path.is_symlink():
        raise SystemExit(f"Refusing to write through a symbolic link: {out_path}")
    resolved = out_path.resolve()
    fw_dir = (ROOT / "fw").resolve()
    for parent in (resolved, *resolved.parents):
        if parent == fw_dir or (fw_dir.exists() and parent.exists() and parent.samefile(fw_dir)):
            raise SystemExit(f"Refusing to write inside protected fw/ directory: {resolved}")
    if (ROOT / ".git").exists():
        # macOS can resolve aliases such as README.md and readme.md to the same file.
        for parent in (resolved, *resolved.parents):
            if not parent.exists() or not parent.samefile(ROOT):
                continue
            rel = resolved.relative_to(parent)
            if not rel.parts or rel.parts[0].casefold() == ".git":
                raise SystemExit(f"Refusing to write into Git metadata: {rel}")
            r = subprocess.run(
                ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "--", f":(icase,literal){rel}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if r.returncode == 0:
                raise SystemExit(f"Refusing to overwrite git-tracked file: {rel}")
            if r.returncode != 1:
                raise SystemExit(f"Cannot verify Git tracking status for {rel}")
            break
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
    if off < 0 or not expected or off + len(expected) > len(buf):
        raise SystemExit(f"Invalid patch range for {desc} @ {off:#x}")
    cur = bytes(buf[off : off + len(expected)])
    if cur != expected:
        raise SystemExit(
            f"Patch stock-byte mismatch for {desc} @ {off:#x}: "
            f"got {cur.hex()}, expected {expected.hex()}"
        )
    buf[off : off + len(replacement)] = replacement
    return (off, off + len(replacement))


def reserve_module_sram(dec: bytearray, stock_dec: bytes, notes: list[str]) -> list[tuple[int, int]]:
    """Reserve two pages once, even if Video and FilmSim are applied in either order."""
    # 0x101F53B0 copies eight 16-byte descriptors. Two parallel arrays
    # immediately before them contain the same sizes and bases.
    start, end, label = POOL8_LAYOUT
    original = stock_dec[start:end]
    if len(original) != end - start:
        raise SystemExit(f"Truncated {label}")
    sizes, bases = original[:32], original[32:64]
    for index in range(8):
        pos = index * 4
        record = 64 + index * 16
        if original[record + 4:record + 12] != sizes[pos:pos + 4] + bases[pos:pos + 4]:
            raise SystemExit(f"Inconsistent {label} at pool {index + 1}")
    if original[-32:] != struct.pack(
        ">8I", 0, 0x1800, 0x6A015800, 0x100, 0, 0x19000, MODULE_SRAM_BASE, 0x100
    ):
        raise SystemExit("Unexpected SRAM pool 7/8 boundaries or unit size")

    reserved = bytearray(original)
    size = 0x19000 - MODULE_SRAM_SIZE
    base = MODULE_SRAM_BASE + MODULE_SRAM_SIZE
    struct.pack_into(">I", reserved, 7 * 4, size)
    struct.pack_into(">I", reserved, 32 + 7 * 4, base)
    struct.pack_into(">II", reserved, POOL8_TABLE - start + 4, size, base)
    current = dec[start:end]
    if current == reserved:
        return []
    if current != original:
        raise SystemExit(f"Partial or conflicting patch to {label}")

    # Whitelist only the four changed bytes. The reset SP literal stays untouched.
    ranges = []
    for i, value in enumerate(reserved):
        if value != original[i]:
            dec[start + i] = value
            ranges.append((start + i, start + i + 1))
    notes.append("Reserve SRAM 0x6A017000..0x6A0171FF once for FilmSim and Video (pool 8: 393 to 391 units)")
    return ranges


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
        for lo, hi in art_a.ranges:
            if not 0 <= lo < hi <= pfw.SIZE:
                raise SystemExit(f"Invalid patch range for {art_a.name}: [{lo:#x}, {hi:#x})")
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
    # Most of a build is unchanged. Compare whole pages before inspecting individual bytes.
    diffs = []
    for start in range(0, len(stock_dec), 4096):
        a = stock_dec[start : start + 4096]
        b = patched_dec[start : start + 4096]
        if a != b:
            diffs.extend(start + i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y)
    return diffs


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
    if cave_off != cave_start or not 0 <= cave_off < cave_end <= min(cave_end_limit, len(stock_dec)):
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
