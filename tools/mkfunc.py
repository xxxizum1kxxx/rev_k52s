#!/usr/bin/env python3
"""Find the FR function containing an address and create it in Ghidra via GhidraMCP.

Walks back from each address to the first prologue following a RET (97 20)
or RET:D (9F 20 + delay slot), allowing a halfword of alignment padding.
Usage: mkfunc.py <addr> [...]
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gh
from gen_seeds import is_prologue

BASE = 0x10000000
IMG = HERE.parent / "fw" / "fwdc218b_dec.bin"


def find_start(d, addr):
    if not BASE <= addr < BASE + len(d):
        return None
    o = (addr - BASE) & ~1
    while o > 0:
        if is_prologue(d[o:o + 4]):
            if d[o - 2:o] == b"\x97\x20" or (o >= 4 and d[o - 4:o - 2] == b"\x9f\x20"):
                return o + BASE
            if o % 4 == 0 and d[o - 2:o] == b"\0\0" and (
                d[o - 4:o - 2] == b"\x97\x20" or (o >= 6 and d[o - 6:o - 4] == b"\x9f\x20")
            ):
                return o + BASE
        o -= 2
    return None


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if not IMG.exists():
        raise SystemExit(f"missing {IMG}; run firmware_setup.py import first")
    d = IMG.read_bytes()
    for a in args:
        s = find_start(d, int(a, 16))
        print(a, "->", hex(s) if s else None)
        if s:
            print(gh.post("create_function", address=hex(s), disassemble_first=True))


if __name__ == "__main__":
    main()
