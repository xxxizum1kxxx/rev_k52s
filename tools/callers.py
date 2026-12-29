#!/usr/bin/env python3
"""Find callers of target addresses via 32-bit immediates and FR80 relative CALLs.

Usage: callers.py <hex-addr> [...]
"""
import pathlib
import re
import struct
import sys

BASE = 0x10000000
IMG = pathlib.Path(__file__).resolve().parent.parent / "fw" / "fwdc218b_dec.bin"


def find_callers(d: bytes, target: int) -> tuple[list[str], list[str]]:
    imm = [hex(BASE + m.start()) for m in re.finditer(re.escape(struct.pack(">I", target)), d)]
    rel = []
    lo = max(0, target - BASE - 0x1000) & ~1
    hi = min(len(d) & ~1, target - BASE + 0x1000)
    for o in range(lo, hi, 2):
        w = struct.unpack(">H", d[o:o + 2])[0]
        if (w >> 12) == 0xD:
            r = w & 0x7FF
            if r & 0x400:
                r -= 0x800
            if BASE + o + 2 + r * 2 == target:
                rel.append(hex(BASE + o))
    return imm, rel


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if not IMG.exists():
        raise SystemExit(f"missing {IMG}; run firmware_setup.py import first")
    d = IMG.read_bytes()
    for x in args:
        t = int(x, 16)
        imm, rel = find_callers(d, t)
        print(hex(t), "imm", imm, "relcall", rel)


if __name__ == "__main__":
    main()
