#!/usr/bin/env python3
"""Generate and validate AUTORUN.541 test scripts for PENTAX K-5 IIs (1.07).

  make_autorun.py presets
  make_autorun.py commands [--risk read-only]
  make_autorun.py write <outdir> --preset hello
  make_autorun.py write <outdir> --lines 'ALLCLR' 'PRINT "OK"' 'END'
  make_autorun.py check sdcard/autorun-hello/AUTORUN.541 [--emulate]

K-5 IIs 1.07 AUTORUN.541 is a 25-keyword BASIC-like interpreter (table at
0x1079F068, jump table at 0x1079EFD4). It requires CRLF line endings, caps
lines at 160 bytes and files at 20,000 bytes, and has no external camera
command table (unknown lines return id=0x1A and are skipped).
"""
import argparse
import pathlib
import re
import subprocess
import sys

if __package__:
    from .verified_io import write_verified
else:
    from verified_io import write_verified

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEC_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"
FREMU_BUILD = ROOT / "tools" / "fremu" / "build.sh"

AUTORUN_FILE = "AUTORUN.541"
MAX_FILE_BYTES = 0x4E20  # 20,000 bytes (0x1060943A)
MAX_LINE_BYTES = 0xA0  # 160 bytes (0x1060B166)

# (index, keyword, handler_va, risk, note)
KEYWORDS: list[tuple[int, str, int, str, str]] = [
    (0x00, "END", 0x1060950A, "read-only", "terminate script"),
    (0x01, "EXIT", 0x10609510, "read-only", "terminate script immediately"),
    (0x02, "PAUSE", 0x10609516, "read-only", "wait for key press"),
    (0x03, "WAIT", 0x1060951C, "read-only", "sleep for duration (ms)"),
    (0x04, "GOTO", 0x10609524, "control-flow", "jump to label:"),
    (0x05, "IFGOTO", 0x1060952C, "control-flow", "conditional jump to label:"),
    (0x06, "ALLCLR", 0x10609534, "read-only", "clear screen and reset row cursor to 0"),
    (0x07, "CLS", 0x1060953A, "read-only", "clear row range (requires 3 integer args)"),
    (0x08, "PRINT", 0x10609542, "read-only", "display text line on LCD (rows 0..9)"),
    (0x09, "LANGUAGE", 0x1060954A, "read-only", "select display language"),
    (0x0A, "COLOR", 0x10609552, "read-only", "set text color attribute"),
    (0x0B, "$", 0x1060955A, "control-flow", "string variable / operation"),
    (0x0C, "%", 0x10609562, "control-flow", "integer variable / assignment"),
    (0x0D, "GOSUB", 0x1060956A, "control-flow", "call subroutine label:"),
    (0x0E, "IFGOSUB", 0x10609572, "control-flow", "conditional subroutine call"),
    (0x0F, "RETURN", 0x1060957A, "control-flow", "return from subroutine"),
    (0x10, "IF", 0x10609580, "control-flow", "conditional block"),
    (0x11, "ELSE", 0x10609588, "control-flow", "else branch"),
    (0x12, "WHILE", 0x10609590, "control-flow", "loop construct"),
    (0x13, "INTERVAL", 0x10609598, "control-flow", "interval timing control"),
    (0x14, "CYCLE", 0x106095A0, "control-flow", "cycle count control"),
    (0x15, "FILEOUT", 0x106095A8, "sd-append", "append line + CRLF to C:\\CHKDAT.541"),
    (0x16, "FSEARCH", 0x106095B0, "read-only", "search SD file"),
    (0x17, "TIMERON", 0x106095B8, "read-only", "start script timer"),
    (0x18, "TIMEROFF", 0x106095C0, "read-only", "stop script timer"),
]

KW_MAP = {kw: (idx, va, risk, note) for idx, kw, va, risk, note in KEYWORDS}

PRESETS: dict[str, list[str]] = {
    "hello": [
        "// K-5 IIs 1.07 read-only AUTORUN verification (zero shutter actuation)",
        "ALLCLR",
        'PRINT "K-5 IIs AUTORUN OK"',
        'PRINT "LOG -> CHKDAT.541"',
        'FILEOUT "K-5 IIs AUTORUN OK"',
        "WAIT 3000",
        "END",
    ],
}

LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:$")
ASSIGN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\s*(\+=|-=|\+\+|--|=)")


def build_autorun(lines: list[str]) -> bytes:
    cleaned = [line.rstrip("\r\n") for line in lines]
    return ("\r\n".join(cleaned) + "\r\n").encode("ascii")


def parse_autorun(data: bytes) -> tuple[list[dict], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    parsed: list[dict] = []

    if len(data) == 0:
        errors.append("script is empty")
        return parsed, errors, warnings
    if len(data) > MAX_FILE_BYTES:
        errors.append(f"file size {len(data)} exceeds firmware limit {MAX_FILE_BYTES} bytes")
    if b"\x00" in data:
        errors.append("script contains NUL byte(s)")
    if not data.endswith(b"\r\n"):
        errors.append("final line does not end with CRLF")
    if b"\n" in data.replace(b"\r\n", b""):
        errors.append("contains bare LF; K-5 IIs AUTORUN parser (0x1060B138) requires CRLF")
    if b"\r" in data.replace(b"\r\n", b""):
        errors.append("contains bare CR; K-5 IIs AUTORUN parser requires CRLF")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError as exc:
        errors.append(f"non-ASCII byte in script: {exc}")
        return parsed, errors, warnings

    raw_lines = text.split("\r\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    for lineno, raw in enumerate(raw_lines, start=1):
        if len(raw.encode("ascii")) >= MAX_LINE_BYTES:
            errors.append(f"line {lineno}: length {len(raw)} >= firmware limit {MAX_LINE_BYTES}")
        stripped = raw.lstrip(" ,\t")
        if not stripped or stripped.startswith("//"):
            continue
        if LABEL_RE.match(stripped):
            parsed.append({"line": lineno, "kind": "label", "token": stripped, "risk": "control-flow"})
            continue
        if stripped.startswith(("$", "%")):
            kw = stripped[0]
            parsed.append({"line": lineno, "kind": "keyword", "token": kw, "risk": KW_MAP[kw][2]})
            continue
        if ASSIGN_RE.match(stripped):
            parsed.append({"line": lineno, "kind": "assign", "token": stripped, "risk": "control-flow"})
            continue
        head = re.split(r"[\s,]+", stripped, maxsplit=1)[0].upper()
        if head in KW_MAP:
            idx, _va, risk, _note = KW_MAP[head]
            if head == "CLS" and len(stripped.split()) < 2:
                warnings.append(
                    f"line {lineno}: CLS requires 3 integer arguments; use ALLCLR to clear screen"
                )
            parsed.append({"line": lineno, "kind": "keyword", "token": head, "id": idx, "risk": risk})
        else:
            warnings.append(
                f"line {lineno}: unknown keyword {head!r} (firmware returns id=0x1A and skips it)"
            )
            parsed.append({"line": lineno, "kind": "unknown", "token": head, "risk": "unknown"})

    return parsed, errors, warnings


def emulate_autorun(path: pathlib.Path) -> tuple[int, str]:
    if not DEC_FW.exists():
        raise SystemExit(f"missing {DEC_FW}; run firmware_setup.py import first")
    proc = subprocess.run(
        ["bash", str(FREMU_BUILD), "--autorun", "--run", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    out = (proc.stdout + proc.stderr).strip()
    return proc.returncode, out


def cmd_presets(_a):
    for name, lines in PRESETS.items():
        print(f"{name:12} ({len(lines)} lines, {len(build_autorun(lines))} bytes)")
        for ln in lines:
            print(f"  {ln}")


def cmd_commands(a):
    for idx, kw, va, risk, note in KEYWORDS:
        if a.risk and risk != a.risk:
            continue
        print(f"{idx:2d} (0x{idx:02X})  {kw:10s}  0x{va:08X}  {risk:13s}  {note}")


def cmd_write(a):
    if a.preset:
        lines = PRESETS[a.preset]
    elif a.lines:
        lines = a.lines
    else:
        raise SystemExit("pass --preset or --lines")
    data = build_autorun(lines)
    _parsed, errs, warns = parse_autorun(data)
    if errs:
        raise SystemExit("refusing to write invalid script: " + "; ".join(errs))
    for w in warns:
        print(f"warning: {w}", file=sys.stderr)
    out_dir = pathlib.Path(a.outdir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / AUTORUN_FILE
    write_verified(dst, data)
    print(f"wrote {dst} ({len(data)} bytes)")


def cmd_check(a):
    p = pathlib.Path(a.path)
    data = p.read_bytes()
    parsed, errs, warns = parse_autorun(data)
    for w in warns:
        print(f"warning: {w}", file=sys.stderr)
    if errs:
        for e in errs:
            print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)
    print(f"syntax OK: {p} ({len(data)} bytes, {len(parsed)} statements)")
    if a.emulate:
        rc, out = emulate_autorun(p)
        print(out)
        if rc != 0:
            raise SystemExit(rc)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="op", required=True)
    sub.add_parser("presets")
    cc = sub.add_parser("commands")
    cc.add_argument("--risk", choices=sorted({r for *_x, r, _n in KEYWORDS}))
    cw = sub.add_parser("write")
    cw.add_argument("outdir")
    cw.add_argument("--preset", choices=sorted(PRESETS))
    cw.add_argument("--lines", nargs="+")
    ck = sub.add_parser("check")
    ck.add_argument("path")
    ck.add_argument("--emulate", action="store_true")
    a = p.parse_args(argv)
    if a.op == "presets":
        cmd_presets(a)
    elif a.op == "commands":
        cmd_commands(a)
    elif a.op == "write":
        cmd_write(a)
    else:
        cmd_check(a)


if __name__ == "__main__":
    main()
