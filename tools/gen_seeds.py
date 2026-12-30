#!/usr/bin/env python3
"""Emit function entry seeds for a decrypted FR80 firmware image.

Seeds are targets of `LDI:32 #imm, Ri` immediately followed by
`CALL @Ri` / `CALL:D @Ri`, filtered to addresses that start with a typical
FR prologue (ST RP,@-R15, optionally after a saved register, or ENTER / STM1).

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


def is_prologue(b: bytes) -> bool:
    """Recognize ordinary FR entries and the extra push in e.g. 0x1049C14C."""
    return len(b) >= 2 and (
        b[:2] == b"\x17\x81"
        or b[0] in (0x0F, 0x8F)
        or (b[0] == 0x17 and 4 <= b[1] <= 8 and b[2:4] == b"\x17\x81")
    )


def extract_seeds(d: bytes) -> list[int]:
    seeds = set()
    # A second LDI:32 also begins with 9F. Do not consume its first byte
    # when checking whether the first load was followed by CALL:D.
    for m in re.finditer(rb"\x9f[\x80-\x8f]", d):
        o = m.start()
        if o % 2 or o + 8 > len(d):
            continue
        reg = d[o + 1] & 0xF
        if d[o + 6] not in (0x97, 0x9F) or d[o + 7] != (0x10 | reg):
            continue
        t = struct.unpack_from(">I", d, o + 2)[0] - BASE
        if not (0 <= t <= len(d) - 2) or t % 2:
            continue
        if is_prologue(d[t:t + 4]):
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
