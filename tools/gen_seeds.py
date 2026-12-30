#!/usr/bin/env python3
"""Emit function entry seeds for a decrypted FR80 firmware image.

Seeds are targets of `LDI:32 #imm, Ri` immediately followed by
`CALL @Ri` / `CALL:D @Ri`, filtered to addresses that start with a typical
FR prologue (ST RP,@-R15 / ENTER / STM1).

Usage: gen_seeds.py <decoded.bin> <out_seeds.txt>
"""
import pathlib
import re
import struct
import sys

if __package__:
    from .verified_io import write_derived_text
else:
    from verified_io import write_derived_text

BASE = 0x10000000


def extract_seeds(d: bytes) -> list[int]:
    seeds = set()
    for m in re.finditer(rb"\x9f([\x80-\x8f])(....)([\x97\x9f])", d, re.DOTALL):
        o = m.start()
        if o % 2 or o + 8 > len(d):
            continue
        reg = m.group(1)[0] & 0xF
        if d[o + 7] != (0x10 | reg):
            continue
        t = struct.unpack(">I", m.group(2))[0] - BASE
        if not (0 <= t <= len(d) - 2) or t % 2:
            continue
        b = d[t:t + 2]
        if b == b"\x17\x81" or b[0] in (0x0F, 0x8F):
            seeds.add(t + BASE)
    return sorted(seeds)


def main(path, out):
    d = pathlib.Path(path).read_bytes()
    ordered = extract_seeds(d)
    write_derived_text(pathlib.Path(out), "".join(f"{s:08x}\n" for s in ordered), pathlib.Path(path))
    print(f"{len(ordered)} seeds -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] in ("-h", "--help"):
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
