#!/usr/bin/env python3
"""Decode / encode the K-5 IIs firmware container (fwdc218b.bin, 0xAC0000 bytes).

Same XOR scheme as pfwtool (big-endian variant, "Copyright" at 0x24), extended
with the third section that pfwtool leaves encrypted:

  section  range                 IV at       contents
  main     [0x000100, 0xA00000)  0x000000    FR80 main firmware (maps to 0x10000000)
  sec2     [0xA00100, 0xA80000)  0xA00000    secondary image
  sub      [0xA80000, 0xABFF80)  0xABFF80    ARM Cortex-M sub-CPU firmware (little-endian)

The XOR is symmetric and every IV lies outside the range it protects, so
encode == decode.

  pentax_fw.py decode IN OUT
  pentax_fw.py encode IN OUT
  pentax_fw.py selftest IN        # decode->encode must reproduce IN byte for byte
  pentax_fw.py extract-body IN OUT # write the decoded Body-CPU FR image (Section C)
  pentax_fw.py extract-sub IN OUT  # write the decoded sub-CPU image (Section S)
  pentax_fw.py checksum IN        # model markers + word sums (IN may be encoded or decoded)
  pentax_fw.py fix IN OUT [--section main|sub] [--at OFFSET]
                                  # rewrite one word so the section sums to 0 again;
                                  # OUT keeps the encoding of IN

Integrity (notes/firmware-checksum.md): the decoded main section [0, 0xA00000) and
the decoded sub section [0xA80000, 0xAC0000) each sum to 0 as big-endian 32-bit
words; sec2 has no simple sum. The updater checks the model markers
(model * 0x10001, 0xA55A5AA5) listed in MARKERS.
"""
import hashlib
import pathlib
import struct
import sys

if __package__:
    from .verified_io import write_verified
else:
    from verified_io import write_verified

M = 0xFFFFFFFF
SIZE = 0xAC0000
SECTIONS = [
    # (iv_offset, start, end)
    (0x000000, 0x000100, 0xA00000),
    (0xA00000, 0xA00100, 0xA80000),
    (0xABFF80, 0xA80000, 0xABFF80),
]
# 0xA80000-byte containers (K-5 fwdc209b, and the short FWDC218B the updater accepts)
# carry no sub-CPU section.
LAYOUTS = {SIZE: SECTIONS, 0xA80000: SECTIONS[:2]}

# Updater tables 0x107817E0 / 0x107817F8 (offsets stored as halfword indices):
# section -> (model-code word, marker offsets checked by FUN_104B4EAE).
MARKERS = {
    "main": (0x000010, [0x1F8, 0xFFFF0, 0x7FFFF8, 0x800008, 0x9FFFF8]),
    "sec2": (0xA00060, [0xA00070, 0xA77FF8, 0xA7FBF0]),
    "sub": (0xA80110, [0xA80100, 0xABFFF0]),
}
MARKER_TAG = 0xA55A5AA5
# section -> (start, end, default compensation word). The sub image ships its
# compensation in the last word; for main the word just before the 0x9FFFF0
# trailer sits in a 0x1A0B0-byte 0xFF padding run.
SUMS = {
    "main": (0x000000, 0xA00000, 0x9FFFEC),
    "sub": (0x000000 + 0xA80000, 0xAC0000, 0xABFFFC),
}


def _key(iv):
    t0 = (iv[0] + (~iv[2] & M)) & M
    t1 = (iv[1] + (~iv[3] & M)) & M
    tmp = [t0, t1, ~t0 & M, ~t1 & M]
    k = [0] * 32
    for i in range(4):
        for j in range(4):
            k[i + 8 * j] = (tmp[i] + iv[j] - 1) & M
            k[i + 8 * j + 4] = (tmp[i] - iv[j] - 1) & M
    return k


def _section_base(iv_off, start):
    # pfwtool computes block offsets relative to the section base (the 1 MiB-aligned
    # region holding the IV) for the first two sections, and relative to the range
    # start for the trailing sub-CPU section.
    return min(iv_off, start)


def transform(data):
    if len(data) not in LAYOUTS or data[0x24:0x2D] != b"Copyright":
        raise SystemExit(f"unexpected container (size {len(data):#x})")
    out = bytearray(data)
    for iv_off, start, end in LAYOUTS[len(data)]:
        k = _key(struct.unpack(">4I", data[iv_off:iv_off + 16]))
        base = _section_base(iv_off, start)
        rel0 = start - base
        for blk in range((end - start) // 0x80):
            rel = rel0 + blk * 0x80
            for i in range(32):
                o = base + rel + 4 * i
                v = struct.unpack_from(">I", out, o)[0] ^ ((k[i] - rel) & M)
                struct.pack_into(">I", out, o, v)
    return bytes(out)


def is_decoded(data):
    if len(data) not in LAYOUTS or data[0x24:0x2D] != b"Copyright":
        raise SystemExit(f"unexpected container (size {len(data):#x})")
    model_off, offs = MARKERS["main"]
    model = struct.unpack_from(">I", data, model_off)[0]
    return struct.unpack_from(">2I", data, offs[0]) == ((model * 0x10001) & M, MARKER_TAG)


def word_sum(data, start, end):
    if not 0 <= start <= end <= len(data) or (end - start) % 4:
        raise ValueError(f"Invalid word range [{start:#x}, {end:#x})")
    # Bound the number of live Python integers even for the 10 MiB main section.
    total = 0
    for off in range(start, end, 16384):
        count = min(16384, end - off) // 4
        total += sum(struct.unpack_from(f">{count}I", data, off))
    return total & M


def check_markers(data, name):
    model_off, offs = MARKERS[name]
    model = struct.unpack_from(">I", data, model_off)[0]
    want = ((model * 0x10001) & M, MARKER_TAG)
    return model, [(o, struct.unpack_from(">2I", data, o) == want) for o in offs]


def sections_present(data):
    return [n for n in ("main", "sec2", "sub") if n != "sub" or len(data) == SIZE]


def cmd_checksum(data):
    dec = data if is_decoded(data) else transform(data)
    kind = "decoded" if dec is data else "encoded"
    print(f"input: {kind} size {len(data):#x}")
    ok = True
    for name in sections_present(dec):
        model, res = check_markers(dec, name)
        bad = [hex(o) for o, good in res if not good]
        ok &= not bad
        state = "ok" if not bad else "BAD at " + ", ".join(bad)
        print(f"  markers {name:<4} model {model}: {state}")
    for name, (start, end, _) in SUMS.items():
        if end > len(dec):
            continue
        s = word_sum(dec, start, end)
        ok &= s == 0
        state = "ok" if s == 0 else "BAD"
        print(f"  sum     {name:<4} [{start:#08x}, {end:#08x}): {s:#010x} {state}")
    return ok


def cmd_fix(data, out, section, at):
    if section not in SUMS:
        raise SystemExit(f"unknown section {section!r}; expected one of {tuple(SUMS)}")
    encoded = not is_decoded(data)
    dec = bytearray(transform(data) if encoded else data)
    start, end, default = SUMS[section]
    if end > len(dec):
        raise SystemExit(f"section {section!r} is not present in container of size {len(dec):#x}")
    at = default if at is None else at
    if at % 4 or not start <= at < end:
        raise SystemExit(f"offset {at:#x} is not a 4-byte-aligned word inside {section}")
    for name in sections_present(dec):
        if at == MARKERS[name][0]:
            raise SystemExit(f"offset {at:#x} overlaps a model code")
        for o in MARKERS[name][1]:
            if o <= at < o + 8:
                raise SystemExit(f"offset {at:#x} overlaps a model marker")
    old = struct.unpack_from(">I", dec, at)[0]
    struct.pack_into(">I", dec, at, (old - word_sum(dec, start, end)) & M)
    new = struct.unpack_from(">I", dec, at)[0]
    if word_sum(dec, start, end) != 0:
        raise SystemExit(f"failed to balance {section} word sum")
    out_bytes = transform(bytes(dec)) if encoded else bytes(dec)
    write_verified(pathlib.Path(out), out_bytes)
    mode = "encoded" if encoded else "decoded"
    print(f"{section}: word {at:#x} {old:#010x} -> {new:#010x}, wrote {mode} output")


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if len(args) < 2:
        raise SystemExit(__doc__)
    cmd, src, *rest = args
    data = pathlib.Path(src).read_bytes()
    if cmd == "fix":
        if not rest:
            raise SystemExit("usage: pentax_fw.py fix IN OUT [--section main|sub] [--at OFFSET]")
        out, opts = rest[0], rest[1:]
        import argparse

        options = argparse.ArgumentParser(prog="pentax_fw.py fix IN OUT", allow_abbrev=False)
        options.add_argument("--section", default="main", choices=SUMS)
        options.add_argument("--at", type=lambda value: int(value, 0))
        parsed = options.parse_args(opts)
        cmd_fix(data, out, parsed.section, parsed.at)
        return
    if cmd == "checksum":
        sys.exit(0 if cmd_checksum(data) else 1)
    if cmd in ("decode", "encode"):
        if not rest:
            raise SystemExit(f"usage: pentax_fw.py {cmd} IN OUT")
        write_verified(pathlib.Path(rest[0]), transform(data))
    elif cmd == "selftest":
        dec = transform(data)
        enc = transform(dec)
        print("decoded sha256:", hashlib.sha256(dec).hexdigest())
        print("roundtrip identical:", enc == data)
        sys.exit(0 if enc == data else 1)
    elif cmd == "extract-body":
        if not rest:
            raise SystemExit("usage: pentax_fw.py extract-body IN OUT")
        write_verified(pathlib.Path(rest[0]), transform(data)[0xA00000:0xA80000])
    elif cmd == "extract-sub":
        if not rest:
            raise SystemExit("usage: pentax_fw.py extract-sub IN OUT")
        if len(data) != SIZE:
            raise SystemExit(f"container has no sub-CPU section (size {len(data):#x})")
        write_verified(pathlib.Path(rest[0]), transform(data)[0xA80000:0xAC0000])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
