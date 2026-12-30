#!/usr/bin/env python3
"""Port function names between two decrypted FR80 images (e.g. K-5 IIs 1.07 -> K-5 1.16).

  port_names.py SRC_IMG DST_IMG NAMES_TSV OUT_TSV

Pass 1 (bytes): rows marked "data" use literal bytes. The leading code of every
named SRC function (up to the first
RET, at most WINDOW bytes, grown to MAX_WINDOW while ambiguous) becomes a
pattern in which build-dependent fields are wildcards: the imm32 of
`LDI:32 #imm,Ri`, the imm20 of `LDI:20`, and the displacement of `CALL rel11`.
A unique hit in DST is accepted.

Pass 2 (delta): code moves by a nearly constant amount within a region, so each
unresolved name gets a predicted DST address from the nearest pass-1 matches
(by SRC address).  Among multiple byte hits the one within DELTA_TOL of the
prediction is taken if it beats the runner-up by NEAR_GAP (iterated, so new
matches become anchors); with no hits, the window around the prediction is scored
by the fraction of identical non-wildcard halfwords and the best spot is taken
if it scores at least MIN_SCORE.

Cross-check: every `LDI:32` in a matched SRC function that points at another
named function must hold the matched DST address of that name in DST.

Output columns: dst_addr, name, src_addr, method, window, ptr_check (ok/total).
Table rows retain a trailing "data" field for Ghidra and subsequent ports.
"""
import bisect
import pathlib
import re
import struct
import sys

if __package__:
    from .verified_io import write_derived_text
else:
    from verified_io import write_derived_text

BASE = 0x10000000
WINDOW = 48
MAX_WINDOW = 192
DELTA_TOL = 0x400
NEAR_GAP = 0x20
SCAN = 0x800
MIN_SCORE = 0.85


def _rel11(w):
    r = w & 0x7FF
    return r - 0x800 if r & 0x400 else r


def tokens(d, off, size):
    """Split SRC code into (bytes, is_wild, kind, value) tokens until RET."""
    if off < 0 or off % 2 or off + 2 > len(d):
        raise ValueError(f"Invalid source function address {BASE + off:#x}")
    out, i = [], 0
    while i < size and off + i + 2 <= len(d):
        w = struct.unpack_from(">H", d, off + i)[0]
        if (w & 0xFFF0) == 0x9F80:                      # LDI:32 #imm32,Ri
            if off + i + 6 > len(d):
                raise ValueError("Truncated LDI:32 instruction")
            out.append((d[off + i:off + i + 2], False, None, None))
            imm = struct.unpack_from(">I", d, off + i + 2)[0]
            out.append((d[off + i + 2:off + i + 6], True, "imm32", imm))
            i += 6
            continue
        if (w & 0xFF00) == 0x9B00:                      # LDI:20 #imm20,Ri
            if off + i + 4 > len(d):
                raise ValueError("Truncated LDI:20 instruction")
            out.append((d[off + i:off + i + 4], True, "imm20", None))
            i += 4
            continue
        if (w & 0xF000) == 0xD000:                      # CALL / CALL:D rel11
            out.append((d[off + i:off + i + 2], True, "call", off + i + 2 + 2 * _rel11(w)))
            i += 2
            continue
        out.append((d[off + i:off + i + 2], False, None, None))
        i += 2
        if w in (0x9720, 0x9F20):                       # RET / RET:D (+ delay slot)
            if w == 0x9F20 and off + i + 2 <= len(d):
                out.append((d[off + i:off + i + 2], False, None, None))
                i += 2
            break
    return out, i


def regex(toks):
    parts = []
    for b, wild, kind, _ in toks:
        if not wild:
            parts.append(re.escape(b))
        elif kind == "call":
            parts.append(b"[\xd8-\xdf]." if b[0] & 0x08 else b"[\xd0-\xd7].")
        elif kind == "imm20":
            parts.append(re.escape(b[:1]) + b"...")
        else:
            parts.append(b"....")
    return b"".join(parts)


def score(toks, d, at):
    same = total = 0
    o = at
    for b, wild, _, _ in toks:
        if not wild:
            for k in range(0, len(b), 2):
                total += 1
                same += d[o + k:o + min(k + 2, len(b))] == b[k:k + 2]
        o += len(b)
    return same / total if total else 0.0


def find_all(rx, d, *, data=False):
    # An unaligned or overlapping hit must not hide the next aligned candidate.
    pattern = re.compile(rx, re.DOTALL)
    hits = []
    start = 0
    while start < len(d) and (match := pattern.search(d, start)):
        if data or match.start() % 2 == 0:
            hits.append(match.start())
        start = match.start() + 1 if data else (match.start() + 2) & ~1
    return hits


def main(src_path, dst_path, names_path, out_path):
    src = pathlib.Path(src_path).read_bytes()
    dst = pathlib.Path(dst_path).read_bytes()
    names = []
    data = set()
    for line in pathlib.Path(names_path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            fields = line.split("\t")
            a, n = fields[:2]
            if a == "-":  # Preserve compatibility with previous port_names output.
                continue
            names.append((int(a, 16), n))
            if (len(fields) >= 3 and fields[2] == "data") or (len(fields) >= 7 and fields[6] == "data"):
                data.add(n)

    found, method, cand, toks_of = {}, {}, {}, {}
    for addr, name in names:
        off = addr - BASE
        size = WINDOW
        while True:
            if name in data:
                if not 0 <= off < len(src):
                    raise ValueError(f"Invalid source data address {addr:#x}")
                block = src[off:off + size]
                toks, used = [(block, False, None, None)], len(block)
            else:
                toks, used = tokens(src, off, size)
            hits = find_all(regex(toks), dst, data=name in data)
            if len(hits) <= 1 or used < size or size >= MAX_WINDOW:
                break
            size *= 2
        toks_of[name] = (toks, used)
        cand[name] = hits
        if len(hits) == 1:
            found[name] = hits[0] + BASE
            method[name] = "bytes"

    def predict(addr):
        anchors = sorted((a, found[n] - a) for a, n in names if n in found)
        keys = [a for a, _ in anchors]
        i = bisect.bisect_left(keys, addr)
        near = [anchors[j] for j in (i - 1, i) if 0 <= j < len(anchors)]
        _a, delta = min(near, key=lambda t: abs(t[0] - addr))
        return addr + delta

    changed = True
    while changed and found:
        changed = False
        for addr, name in names:
            if name in found or not cand[name]:
                continue
            p = predict(addr)
            hits = sorted((abs(h + BASE - p), h + BASE) for h in cand[name])
            hits = [h for h in hits if h[0] <= DELTA_TOL]
            if hits and (len(hits) == 1 or hits[0][0] == 0 or hits[1][0] - hits[0][0] > NEAR_GAP):
                found[name], method[name] = hits[0][1], "bytes+delta"
                changed = True

    for addr, name in names:
        if name in found:
            continue
        if cand[name]:
            method[name] = f"ambiguous({len(cand[name])})"
            continue
        if not found:
            method[name] = "none(no anchors)"
            continue
        p = predict(addr)
        toks, used = toks_of[name]
        step = 1 if name in data else 2
        lo = max(0, p - BASE - SCAN)
        lo += (-lo) % step
        hi = min(len(dst) - used, p - BASE + SCAN)
        if lo > hi:
            method[name] = "none(out of range)"
            continue
        best = max(range(lo, hi + 1, step), key=lambda o: score(toks, dst, o))
        s = score(toks, dst, best)
        if s >= MIN_SCORE:
            found[name], method[name] = best + BASE, f"delta+score{s:.2f}"
        else:
            method[name] = f"none(best {s:.2f})"

    by_src = {a: n for a, n in names}
    rows, tally = [], [0, 0]
    for addr, name in names:
        toks, used = toks_of[name]
        ok = tot = 0
        if name in found:
            o = found[name] - BASE
            for b, _wild, kind, val in toks:
                if kind == "imm32" and by_src.get(val) in found:
                    tot += 1
                    ok += struct.unpack_from(">I", dst, o)[0] == found[by_src[val]]
                o += len(b)
            tally[0] += ok
            tally[1] += tot
        dst_addr = f"{found[name]:08x}" if name in found else "-"
        kind = "\tdata" if name in data else ""
        rows.append(f"{dst_addr}\t{name}\t{addr:08x}\t{method.get(name, '-')}\t{used}\t{ok}/{tot}{kind}")

    header = "# dst_addr\tname\tsrc_addr\tmethod\twindow\tptr_check\n"
    if data:
        header = header.rstrip("\n") + "\toptional_kind\n"
    write_derived_text(
        pathlib.Path(out_path), header + "\n".join(rows) + "\n",
        pathlib.Path(src_path), pathlib.Path(dst_path), pathlib.Path(names_path),
    )
    counts = {}
    for n in found:
        counts[method[n].split("score")[0]] = counts.get(method[n].split("score")[0], 0) + 1
    print(f"matched {len(found)}/{len(names)} {counts}; pointer cross-check {tally[0]}/{tally[1]}")
    for r in rows:
        if r.startswith("-"):
            print("  unmatched:", r.split("\t")[1], r.split("\t")[3])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
