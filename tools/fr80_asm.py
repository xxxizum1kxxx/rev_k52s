#!/usr/bin/env python3
"""Minimal symbolic Fujitsu FR80/FR81 (big-endian) micro-assembler.

Reads symbolic firmware addresses from Magic Lantern-style C stub headers
(NSTUB / NSTUB_DATA) or the address and name columns of TSV files, and
assembles FR80 patch/menu sources into a JSON bundle for FrEmulator loading.

Every instruction encoding in this module is verified directly against
Nikon FrEmulator's FR80 disassembler (``K5SysParamHarness --disasm``).
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .verified_io import write_derived_text
else:
    from verified_io import write_derived_text

NSTUB_RE = re.compile(r"\bNSTUB(?:_DATA)?\s*\(\s*(0x[0-9a-fA-F]+)\s*,\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)")
REG_RE = re.compile(r"^R(1[0-5]|[0-9])$", re.IGNORECASE)

BRANCH_OPCODES: dict[str, int] = {
    "BRA": 0xE000,
    "BNO": 0xE100,
    "BEQ": 0xE200,
    "BNE": 0xE300,
    "BC": 0xE400,
    "BNC": 0xE500,
    "BN": 0xE600,
    "BP": 0xE700,
    "BV": 0xE800,
    "BNV": 0xE900,
    "BLT": 0xEA00,
    "BGE": 0xEB00,
    "BLE": 0xEC00,
    "BGT": 0xED00,
    "BLS": 0xEE00,
    "BHI": 0xEF00,
    "BRA:D": 0xF000,
    "BNO:D": 0xF100,
    "BEQ:D": 0xF200,
    "BNE:D": 0xF300,
    "BC:D": 0xF400,
    "BNC:D": 0xF500,
    "BN:D": 0xF600,
    "BP:D": 0xF700,
    "BV:D": 0xF800,
    "BNV:D": 0xF900,
    "BLT:D": 0xFA00,
    "BGE:D": 0xFB00,
    "BLE:D": 0xFC00,
    "BGT:D": 0xFD00,
    "BLS:D": 0xFE00,
    "BHI:D": 0xFF00,
}


class AsmError(ValueError):
    """Raised on syntax, range, or symbol resolution errors."""


def load_symbols_from_stubs(path: Path) -> dict[str, int]:
    syms: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = NSTUB_RE.search(line)
        if m:
            syms[m.group(2)] = int(m.group(1), 16)
    return syms


def load_symbols_from_tsv(path: Path) -> dict[str, int]:
    syms: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0] != "-":
            syms[parts[1].strip()] = int(parts[0].strip(), 16)
    return syms


def _strip_comment(line: str) -> str:
    in_str = False
    esc = False
    for idx, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str and (
            ch == ";" or (ch == "/" and idx + 1 < len(line) and line[idx + 1] == "/")
        ):
            return line[:idx]
    return line


def _parse_reg(token: str) -> int:
    m = REG_RE.match(token.strip())
    if not m:
        raise AsmError(f"Invalid register: {token!r}")
    return int(m.group(1))


def _split_args(arg_str: str) -> list[str]:
    args: list[str] = []
    cur: list[str] = []
    depth = 0
    in_str = False
    esc = False
    for ch in arg_str:
        if esc:
            cur.append(ch)
            esc = False
            continue
        if ch == "\\" and in_str:
            cur.append(ch)
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            cur.append(ch)
            continue
        if not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise AsmError("Unexpected closing parenthesis")
            elif ch == "," and depth == 0:
                args.append("".join(cur).strip())
                cur = []
                continue
        cur.append(ch)
    if depth or in_str:
        raise AsmError("Unclosed parenthesis or string")
    tail = "".join(cur).strip()
    if args and (not tail or not all(args)):
        raise AsmError("Missing operand")
    if tail:
        args.append(tail)
    return args


def _eval_expr(token: str, syms: dict[str, int]) -> int:
    tok = token.strip()
    if tok.startswith("#"):
        tok = tok[1:].strip()
    if tok in syms:
        return syms[tok]
    if "+" in tok and not tok.startswith(("+", "0x", "0X")):
        a, b = tok.split("+", 1)
        return _eval_expr(a, syms) + _eval_expr(b, syms)
    if "-" in tok and not tok.startswith(("-", "0x", "0X")):
        a, b = tok.split("-", 1)
        return _eval_expr(a, syms) - _eval_expr(b, syms)
    try:
        return int(tok, 0)
    except ValueError as exc:
        raise AsmError(f"Unknown symbol or immediate: {token!r}") from exc


def _parse_reglist(token: str, high: bool) -> int:
    t = token.strip()
    if t.startswith("(") and t.endswith(")"):
        t = t[1:-1]
    mask = 0
    for part in t.split(","):
        r = _parse_reg(part)
        if high:
            if not (8 <= r <= 15):
                raise AsmError(f"STM1/LDM1 expects R8..R15, got R{r}")
            mask |= 1 << (15 - r)
        else:
            if not (0 <= r <= 7):
                raise AsmError(f"STM0/LDM0 expects R0..R7, got R{r}")
            mask |= 1 << (7 - r)
    return mask


def _parse_reglist_ldm1(token: str) -> int:
    t = token.strip()
    if t.startswith("(") and t.endswith(")"):
        t = t[1:-1]
    mask = 0
    for part in t.split(","):
        r = _parse_reg(part)
        if not (8 <= r <= 15):
            raise AsmError(f"LDM1 expects R8..R15, got R{r}")
        mask |= 1 << (r - 8)
    return mask


def _decode_c_string(quoted: str) -> bytes:
    s = quoted.strip()
    if not (len(s) >= 2 and s[0] == '"' and s[-1] == '"'):
        raise AsmError(f"Expected quoted string, got {quoted!r}")
    inner = s[1:-1]
    out = bytes(inner, "utf-8").decode("unicode_escape").encode("latin1")
    return out


def _encode_insn(
    mnemonic: str, args: list[str], pc: int, syms: dict[str, int], pass2: bool
) -> bytes:
    op = mnemonic.upper()
    if pc & 1:
        raise AsmError(f"Instruction at unaligned address {pc:#x}")
    if op in ("NOP", "RET", "RET:D", "LEAVE"):
        arity = 0
    elif op in BRANCH_OPCODES or op in (
        "ENTER", "ADDSP", "EXTSB", "EXTUB", "EXTSH", "EXTUH", "STM1", "LDM1",
        "CALL", "CALL:D", "JMP", "JMP:D",
    ):
        arity = 1
    else:
        arity = 2
    if len(args) != arity:
        raise AsmError(f"{op} expects {arity} operands, got {len(args)}")

    def hw(*words: int) -> bytes:
        return b"".join(struct.pack(">H", w & 0xFFFF) for w in words)

    def resolve(tok: str) -> int:
        if not pass2:
            try:
                return _eval_expr(tok, syms)
            except AsmError:
                return pc
        return _eval_expr(tok, syms)

    if op == "NOP":
        return hw(0x9FA0)
    if op == "RET":
        return hw(0x9720)
    if op == "RET:D":
        return hw(0x9F20)
    if op == "LEAVE":
        return hw(0x9F90)
    if op == "ENTER":
        imm = resolve(args[0])
        if imm < 0 or imm > 0x3FC or (imm & 3) != 0:
            raise AsmError(f"ENTER imm out of range (0..0x3FC, mult 4): {imm}")
        return hw(0x0F00 | (imm >> 2))
    if op == "ADDSP":
        imm = resolve(args[0])
        if imm < -0x200 or imm > 0x1FC or (imm & 3) != 0:
            raise AsmError(f"ADDSP imm out of range (-0x200..0x1FC, mult 4): {imm}")
        return hw(0xA300 | ((imm >> 2) & 0xFF))
    if op == "LDI:8":
        imm = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= imm <= 0xFF):
            raise AsmError(f"LDI:8 imm out of range (0..0xFF): {imm}")
        return hw(0xC000 | (imm << 4) | rd)
    if op == "LDI:20":
        imm = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= imm <= 0xFFFFF):
            raise AsmError(f"LDI:20 imm out of range (0..0xFFFFF): {imm}")
        return hw(0x9B00 | (((imm >> 16) & 0xF) << 4) | rd, imm & 0xFFFF)
    if op == "LDI:32":
        imm = resolve(args[0]) & 0xFFFFFFFF
        rd = _parse_reg(args[1])
        return hw(0x9F80 | rd, (imm >> 16) & 0xFFFF, imm & 0xFFFF)
    if op == "MOV":
        if args[0].strip().upper() == "MDL":
            return hw(0xB750 | _parse_reg(args[1]))
        return hw(0x8B00 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "ADDN":
        rd = _parse_reg(args[1])
        if args[0].startswith("#"):
            imm = resolve(args[0])
            if not (0 <= imm <= 0xF):
                raise AsmError(f"ADDN #u4 out of range: {imm}")
            return hw(0xA000 | (imm << 4) | rd)
        return hw(0xA200 | (_parse_reg(args[0]) << 4) | rd)
    if op == "ADDN2":
        imm = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (-16 <= imm <= -1):
            raise AsmError(f"ADDN2 #n4 out of range (-16..-1): {imm}")
        return hw(0xA100 | ((imm & 0xF) << 4) | rd)
    if op == "ADD":
        return hw(0xA600 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "SUB":
        return hw(0xAC00 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "SUBN":
        return hw(0xAE00 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "MUL":
        return hw(0xAF00 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "AND":
        return hw(0x8200 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "OR":
        return hw(0x9200 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "EOR":
        return hw(0x9A00 | (_parse_reg(args[0]) << 4) | _parse_reg(args[1]))
    if op == "LSL":
        sh = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= sh <= 15):
            raise AsmError(f"LSL shift out of range (0..15): {sh}")
        return hw(0xB400 | (sh << 4) | rd)
    if op == "LSR":
        sh = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= sh <= 15):
            raise AsmError(f"LSR shift out of range (0..15): {sh}")
        return hw(0xB000 | (sh << 4) | rd)
    if op == "LSL2":
        sh = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= sh <= 15):
            raise AsmError(f"LSL2 shift out of range (0..15): {sh}")
        return hw(0xB500 | (sh << 4) | rd)
    if op == "ASR":
        sh = resolve(args[0])
        rd = _parse_reg(args[1])
        if not (0 <= sh <= 15):
            raise AsmError(f"ASR shift out of range (0..15): {sh}")
        return hw(0xB800 | (sh << 4) | rd)
    if op == "CMP":
        rd = _parse_reg(args[1])
        if args[0].startswith("#"):
            imm = resolve(args[0])
            if not (0 <= imm <= 0xF):
                raise AsmError(f"CMP #u4 out of range: {imm}")
            return hw(0xA800 | (imm << 4) | rd)
        return hw(0xAA00 | (_parse_reg(args[0]) << 4) | rd)
    if op == "EXTSB":
        return hw(0x9780 | _parse_reg(args[0]))
    if op == "EXTUB":
        return hw(0x9790 | _parse_reg(args[0]))
    if op == "EXTSH":
        return hw(0x97A0 | _parse_reg(args[0]))
    if op == "EXTUH":
        return hw(0x97B0 | _parse_reg(args[0]))
    if op == "STM1":
        return hw(0x8F00 | _parse_reglist(args[0], high=True))
    if op == "LDM1":
        return hw(0x8D00 | _parse_reglist_ldm1(args[0]))
    if op in ("CALL", "CALL:D"):
        a0 = args[0].strip()
        if a0.startswith("@"):
            return hw((0x9710 if op == "CALL" else 0x9F10) | _parse_reg(a0[1:]))
        tgt = resolve(a0)
        if tgt & 1:
            raise AsmError(f"Unaligned {op} target: {tgt:#x}")
        disp = (tgt - (pc + 2)) >> 1
        if pass2 and not (-0x400 <= disp <= 0x3FF):
            raise AsmError(f"{op} disp12 out of range: {disp} ({a0})")
        return hw((0xD000 if op == "CALL" else 0xD800) | (disp & 0x7FF))
    if op == "JMP":
        return hw(0x9700 | _parse_reg(args[0].strip().lstrip("@")))
    if op == "JMP:D":
        return hw(0x9F00 | _parse_reg(args[0].strip().lstrip("@")))
    if op in BRANCH_OPCODES:
        tgt = resolve(args[0])
        if tgt & 1:
            raise AsmError(f"Unaligned {op} target: {tgt:#x}")
        disp = (tgt - (pc + 2)) >> 1
        if pass2 and not (-128 <= disp <= 127):
            raise AsmError(f"{op} disp9 out of range: {disp} ({args[0]})")
        return hw(BRANCH_OPCODES[op] | (disp & 0xFF))
    if op in ("LD", "LDUH", "LDUB"):
        src = args[0].strip()
        rd = args[1].strip()
        if op == "LD" and src == "@R15+" and rd.upper() == "RP":
            return hw(0x0781)
        if op == "LD" and src == "@R15+":
            return hw(0x0700 | _parse_reg(rd))
        if src.startswith("@(R13,") and src.endswith(")"):
            rj = _parse_reg(src[6:-1])
            base_op = {"LD": 0x0000, "LDUH": 0x0100, "LDUB": 0x0200}[op]
            return hw(base_op | (rj << 4) | _parse_reg(rd))
        if src.startswith("@(R15,") and src.endswith(")"):
            disp = resolve(src[6:-1])
            if op != "LD" or (disp & 3) != 0 or not (0 <= disp <= 0x3C):
                raise AsmError(f"Unsupported @(R15, disp) load: {op} {src}")
            return hw(0x0300 | (((disp >> 2) & 0xF) << 4) | _parse_reg(rd))
        if src.startswith("@(R14,") and src.endswith(")"):
            disp = resolve(src[6:-1])
            if op == "LD" and (disp & 3) == 0 and -0x200 <= disp <= 0x1FC:
                return hw(0x2000 | (((disp >> 2) & 0xFF) << 4) | _parse_reg(rd))
            if op == "LDUB" and 0 <= disp <= 0xFF:
                return hw(0x6000 | ((disp & 0xFF) << 4) | _parse_reg(rd))
            raise AsmError(f"Unsupported @(R14, disp) load: {op} {src}")
        if src.startswith("@"):
            rj = _parse_reg(src[1:])
            base_op = {"LD": 0x0400, "LDUH": 0x0500, "LDUB": 0x0600}[op]
            return hw(base_op | (rj << 4) | _parse_reg(rd))
        raise AsmError(f"Unsupported addressing mode for {op}: {src}")
    if op in ("ST", "STH", "STB"):
        rs = args[0].strip()
        dst = args[1].strip()
        if op == "ST" and rs.upper() == "RP" and dst == "@-R15":
            return hw(0x1781)
        if op == "ST" and dst == "@-R15":
            return hw(0x1700 | _parse_reg(rs))
        if dst.startswith("@(R13,") and dst.endswith(")"):
            rj = _parse_reg(dst[6:-1])
            base_op = {"ST": 0x1000, "STH": 0x1100, "STB": 0x1200}[op]
            return hw(base_op | (rj << 4) | _parse_reg(rs))
        if dst.startswith("@(R15,") and dst.endswith(")"):
            disp = resolve(dst[6:-1])
            if op == "ST" and (disp & 3) == 0 and 0 <= disp <= 0x3C:
                return hw(0x1300 | (((disp >> 2) & 0xF) << 4) | _parse_reg(rs))
            raise AsmError(f"Unsupported @(R15, disp) store: {op} {dst}")
        if dst.startswith("@(R14,") and dst.endswith(")"):
            disp = resolve(dst[6:-1])
            if op == "ST" and (disp & 3) == 0 and -0x200 <= disp <= -4:
                return hw(0x3000 | (((disp >> 2) & 0xFF) << 4) | _parse_reg(rs))
            raise AsmError(f"Unsupported @(R14, disp) store: {op} {dst}")
        if dst.startswith("@"):
            rj = _parse_reg(dst[1:])
            base_op = {"ST": 0x1400, "STH": 0x1500, "STB": 0x1600}[op]
            return hw(base_op | (rj << 4) | _parse_reg(rs))
        raise AsmError(f"Unsupported addressing mode for {op}: {dst}")
    raise AsmError(f"Unsupported mnemonic: {mnemonic!r}")


def assemble(source: str, symbols: dict[str, int] | None = None) -> dict[str, Any]:
    syms = dict(symbols or {})
    labels: dict[str, int] = {}
    parsed: list[tuple[int, str, str]] = []
    for lineno, raw in enumerate(source.splitlines(), start=1):
        line = _strip_comment(raw).strip()
        if not line:
            continue
        while True:
            m_lbl = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):(?:\s+(.*)|$)", line)
            if not m_lbl:
                break
            parsed.append((lineno, "LABEL", m_lbl.group(1)))
            line = (m_lbl.group(2) or "").strip()
            if not line:
                break
        if line:
            parts = line.split(None, 1)
            parsed.append((lineno, parts[0], parts[1].strip() if len(parts) > 1 else ""))

    org = 0
    out = bytearray()
    for pass2 in (False, True):
        out = bytearray()
        pc = org
        all_syms = dict(syms)
        all_syms.update(labels)
        for lineno, op, arg in parsed:
            try:
                if op == "LABEL":
                    if not pass2:
                        if arg in labels:
                            raise AsmError(f"Duplicate label: {arg}")
                        labels[arg] = pc
                        all_syms[arg] = pc
                    continue
                low = op.lower()
                if low == ".org":
                    addr = _eval_expr(arg, all_syms)
                    if not 0 <= addr <= 0xFFFFFFFF:
                        raise AsmError(f"Invalid origin: {addr}")
                    if not out:
                        org = addr
                    elif addr < pc:
                        raise AsmError(f".org 0x{addr:08X} moves backwards from 0x{pc:08X}")
                    else:
                        out.extend(b"\x00" * (addr - pc))
                    pc = addr
                elif low == ".align":
                    n = _eval_expr(arg, all_syms)
                    if n <= 0:
                        raise AsmError("Alignment must be positive")
                    rem = pc % n
                    if rem:
                        pad = n - rem
                        out.extend(b"\x00" * pad)
                        pc += pad
                elif low == ".byte":
                    vals = [_eval_expr(a, all_syms) & 0xFF for a in _split_args(arg)]
                    out.extend(bytes(vals))
                    pc += len(vals)
                elif low == ".half":
                    vals = [_eval_expr(a, all_syms) & 0xFFFF for a in _split_args(arg)]
                    for v in vals:
                        out.extend(struct.pack(">H", v))
                    pc += len(vals) * 2
                elif low == ".word":
                    vals = [_eval_expr(a, all_syms) & 0xFFFFFFFF for a in _split_args(arg)]
                    for v in vals:
                        out.extend(struct.pack(">I", v))
                    pc += len(vals) * 4
                elif low == ".asciz":
                    raw_s = _decode_c_string(arg) + b"\x00"
                    out.extend(raw_s)
                    pc += len(raw_s)
                else:
                    enc = _encode_insn(op, _split_args(arg), pc, all_syms, pass2=pass2)
                    out.extend(enc)
                    pc += len(enc)
            except AsmError as exc:
                raise AsmError(f"Line {lineno}: {exc}") from exc

    return {
        "org": f"0x{org:08X}",
        "size": len(out),
        "bytes_hex": out.hex(),
        "labels": {k: f"0x{v:08X}" for k, v in labels.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FR80 symbolic micro-assembler")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_asm = sub.add_parser("assemble", help="Assemble FR80 source into JSON patch bundle")
    p_asm.add_argument("src", type=Path, help="Input .s source file")
    p_asm.add_argument("--stubs", type=Path, default=None, help="C NSTUB header path")
    p_asm.add_argument("--tsv", type=Path, default=None, help="TSV symbols path")
    p_asm.add_argument("--out", type=Path, required=True, help="Output JSON bundle path")
    args = parser.parse_args(argv)

    syms: dict[str, int] = {}
    if args.stubs is not None:
        syms.update(load_symbols_from_stubs(args.stubs))
    if args.tsv is not None:
        syms.update(load_symbols_from_tsv(args.tsv))
    bundle = assemble(args.src.read_text(encoding="utf-8"), symbols=syms)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_derived_text(args.out, json.dumps(bundle, indent=2) + "\n", args.src, args.stubs, args.tsv)
    print(f"Assembled {args.src} -> {args.out} (org={bundle['org']}, size={bundle['size']} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
