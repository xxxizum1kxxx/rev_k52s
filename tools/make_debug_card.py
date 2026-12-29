#!/usr/bin/env python3
"""Build and check the SD-card files that drive the K-5 IIs factory script mode.

  make_debug_card.py write <sd-root> --preset enable
  make_debug_card.py write <sd-root> --cmd "CAM_LOG_DISP"
  make_debug_card.py check <sd-root>/00077681.541 [--emulate [auto|fremu|ghidra]]
  make_debug_card.py presets

The script file name comes from the firmware header (0x14 = script id,
0x10 = model code).  On the K-5 IIs DEVELOP.MOD is only fs_stat'ed
(ScriptMode_files_present, 0x1060F57A); we still write the 10 bytes that the
GR IV / GR IIIx factory entry requires, so the card also works if some build
checks the content.  Lines MUST end in CRLF:
the firmware's script_readline (0x10616BDA) splits on '\\r' and skips one byte.
Only one "exclusive" action (dumps, clears, firmware ops) runs per power-on.
"""
import argparse
import pathlib
import re
import struct
import subprocess
import sys
import urllib.error

if __package__:
    from .verified_io import write_verified_files
else:
    from verified_io import write_verified_files

ROOT = pathlib.Path(__file__).resolve().parent.parent
FW = ROOT / "fw" / "fwdc218b.bin"
DEC_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_BUILD = ROOT / "tools" / "fremu" / "build.sh"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"

# Safety / risk classification (controls --allow-dangerous and check labels).
FLAG_CMDS = {
    "DEBUG_MODE EN", "DEBUG_MODE DIS", "CFDOOR_OPEN EN", "CFDOOR_OPEN DIS",
    "SCRIPT_EN_MODE EN", "SCRIPT_EN_MODE DIS", "SW_DEBUG_MENU EN", "SW_DEBUG_MENU DIS",
    "LIVE_VIEW_TEST_MODE EN", "LIVE_VIEW_TEST_MODE DIS",
}
READONLY_CMDS = {
    "SWITCH_TEST", "DISPLAY_TEST", "MEMORY_TEST", "LENS_COMUNICATION_CHECK",
    "CPU_ADJ_CSV_READ", "CPU_TST_CSV_READ", "CPU_ROM_STORE", "DSP_ROM_STORE", "AF_PINT_DISP",
    "SI_ALL_ON", "CPU_ADJ_DAT_READ", "DSP_ADJ_DAT_READ", "ALL_ADJ_DAT_READ", "DSP_USR_DAT_READ",
    "LENSROM_STORE", "OPEN_DEBUG_MENU", "DISP_REGION_CODE", "CAM_LOG_DAT_READ", "CAM_LOG_DISP",
}
DANGEROUS_CMDS = {
    "WRITE_CF_VNDR EN", "WRITE_CF_VNDR DIS", "USR_DAT_CLEAR", "RELEASE_AGING",
    "CPU_ADJ_FLG_CLEAR", "CPU_ADJ_CSV_WRITE", "CPU_TST_CSV_WRITE", "ICCD_PINT_OFF_CLEAR",
    "COLOR_PINT_COR_CLEAR", "CPU_ADJ_DAT_WRITE", "DSP_ADJ_DAT_WRITE", "DSP_USR_DAT_WRITE",
    "SR_BULB", "DIS_AF_F28", "ONLY_AF_F28", "VLENS_CTRL", "LENS_CPU_FIRMUP", "LENSROM_LOAD",
    "USR_CLEAR_CAM_DISP", "CRE_RECOVERY_FW", "G200_TEST",
    *(f"REGION_CODE {i}" for i in range(6)),
}
KNOWN = FLAG_CMDS | READONLY_CMDS | DANGEROUS_CMDS

# Execution tiers in ScriptMode_execute (0x1061000E):
# 1. Exclusive actions: at most one runs (by priority), preempting flags and UI screens.
# 2. Flag updates: run and commit together when no exclusive action is present.
# 3. UI screens: at most one opens (by priority) after flags commit.
EXCLUSIVE_ACTIONS = {
    "USR_DAT_CLEAR", "USR_CLEAR_CAM_DISP",
    "CPU_ADJ_FLG_CLEAR", "CPU_ADJ_CSV_WRITE", "CPU_TST_CSV_WRITE",
    "CPU_ADJ_CSV_READ", "CPU_TST_CSV_READ", "CPU_ROM_STORE", "DSP_ROM_STORE",
    "CPU_ADJ_DAT_READ", "CPU_ADJ_DAT_WRITE", "DSP_ADJ_DAT_READ", "DSP_ADJ_DAT_WRITE",
    "ALL_ADJ_DAT_READ", "DSP_USR_DAT_READ", "DSP_USR_DAT_WRITE", "CAM_LOG_DAT_READ",
    "LENS_CPU_FIRMUP", "CRE_RECOVERY_FW", "LENSROM_LOAD", "LENSROM_STORE", "G200_TEST",
}
FLAG_ACTIONS = (
    FLAG_CMDS
    | {"WRITE_CF_VNDR EN", "WRITE_CF_VNDR DIS", "ICCD_PINT_OFF_CLEAR", "COLOR_PINT_COR_CLEAR"}
    | {f"REGION_CODE {i}" for i in range(6)}
)
UI_ACTIONS = {
    "OPEN_DEBUG_MENU", "SWITCH_TEST", "DISPLAY_TEST", "MEMORY_TEST", "RELEASE_AGING",
    "LENS_COMUNICATION_CHECK", "AF_PINT_DISP", "CAM_LOG_DISP", "SI_ALL_ON",
    "SR_BULB", "DIS_AF_F28", "ONLY_AF_F28", "VLENS_CTRL", "DISP_REGION_CODE",
}

# cmd[] slot index written by ScriptMode_parse_command (0x1060F950).
CMD_SLOTS = {
    "DEBUG_MODE EN": 0x00, "DEBUG_MODE DIS": 0x00,
    "CFDOOR_OPEN EN": 0x01, "CFDOOR_OPEN DIS": 0x01,
    "WRITE_CF_VNDR EN": 0x02, "WRITE_CF_VNDR DIS": 0x02,
    "SCRIPT_EN_MODE EN": 0x03, "SCRIPT_EN_MODE DIS": 0x03,
    "USR_DAT_CLEAR": 0x04,
    "SWITCH_TEST": 0x05,
    "DISPLAY_TEST": 0x06,
    "MEMORY_TEST": 0x07,
    "RELEASE_AGING": 0x08,
    "LENS_COMUNICATION_CHECK": 0x09,
    "CPU_ADJ_FLG_CLEAR": 0x0A,
    "CPU_ADJ_CSV_WRITE": 0x0B,
    "CPU_TST_CSV_WRITE": 0x0C,
    "CPU_ADJ_CSV_READ": 0x0D,
    "CPU_TST_CSV_READ": 0x0E,
    "CPU_ROM_STORE": 0x0F,
    "DSP_ROM_STORE": 0x10,
    "AF_PINT_DISP": 0x11,
    "ICCD_PINT_OFF_CLEAR": 0x12,
    "COLOR_PINT_COR_CLEAR": 0x13,
    "SI_ALL_ON": 0x14,
    "CPU_ADJ_DAT_READ": 0x15,
    "CPU_ADJ_DAT_WRITE": 0x16,
    "DSP_ADJ_DAT_READ": 0x17,
    "DSP_ADJ_DAT_WRITE": 0x18,
    "ALL_ADJ_DAT_READ": 0x19,
    "DSP_USR_DAT_READ": 0x1A,
    "DSP_USR_DAT_WRITE": 0x1B,
    "SR_BULB": 0x1C,
    "DIS_AF_F28": 0x1D,
    "ONLY_AF_F28": 0x1E,
    "VLENS_CTRL": 0x1F,
    "LENS_CPU_FIRMUP": 0x20,
    "LENSROM_LOAD": 0x21,
    "LENSROM_STORE": 0x22,
    "OPEN_DEBUG_MENU": 0x23,
    "SW_DEBUG_MENU EN": 0x24, "SW_DEBUG_MENU DIS": 0x24,
    **{f"REGION_CODE {i}": 0x25 for i in range(6)},
    "DISP_REGION_CODE": 0x26,
    "CAM_LOG_DAT_READ": 0x27,
    "CAM_LOG_DISP": 0x28,
    "USR_CLEAR_CAM_DISP": 0x29,
    "CRE_RECOVERY_FW": 0x2A,
    "G200_TEST": 0x2B,
    "LIVE_VIEW_TEST_MODE EN": 0x2C, "LIVE_VIEW_TEST_MODE DIS": 0x2C,
}

DEVELOP_MOD = bytes.fromhex("07012c1f10031e16052d")

PRESETS = {
    "enable": ["DEBUG_MODE EN", "SW_DEBUG_MENU EN"],
    "enable-autorun": ["DEBUG_MODE EN", "SW_DEBUG_MENU EN", "SCRIPT_EN_MODE EN"],
    "disable": ["DEBUG_MODE DIS", "SW_DEBUG_MENU DIS", "SCRIPT_EN_MODE DIS"],
    "devmenu": ["OPEN_DEBUG_MENU"],
    "camlog": ["CAM_LOG_DISP"],
    "backup-cpu-rom": ["CPU_ROM_STORE"],
    "backup-dsp-rom": ["DSP_ROM_STORE"],
    "backup-adj": ["ALL_ADJ_DAT_READ"],
    "backup-camlog": ["CAM_LOG_DAT_READ"],
}

K5IIS_107_SCRIPT = "00077681.541"
_FREMU_LINE_RE = re.compile(r"^(OK |ERR) ret=(-?\d+)\s+'(.*)'\s+->\s+(.*?)\s+steps=\d+\s*(.*)$")


def script_name(fw=FW):
    if not fw.exists():
        return K5IIS_107_SCRIPT
    with fw.open("rb") as stream:
        hdr = stream.read(0x20)
    if len(hdr) < 0x18:
        raise SystemExit(f"Truncated firmware header: {fw}")
    model, script_id = struct.unpack(">II", hdr[0x10:0x18])
    return f"{script_id:08d}.{model:03d}"


def validate_script_bytes(data: bytes) -> list[str]:
    """Return format/encoding errors that would break or alter script_readline on hardware."""
    errors = []
    if not data:
        return ["script file is empty"]
    if b"\0" in data:
        errors.append("script contains NUL byte(s); firmware stops reading at the first NUL")
    if any(b >= 0x80 for b in data):
        errors.append("script contains non-ASCII byte(s)")
    has_bare_lf = any(b == 0x0A and (idx == 0 or data[idx - 1] != 0x0D) for idx, b in enumerate(data))
    has_bare_cr = any(
        b == 0x0D and (idx + 1 >= len(data) or data[idx + 1] != 0x0A) for idx, b in enumerate(data)
    )
    if has_bare_lf:
        errors.append("LF line ending without CR detected; firmware script_readline requires CRLF (\\r\\n)")
    if has_bare_cr:
        errors.append(
            "CR without following LF detected; firmware script_readline skips one byte after CR "
            "and would eat the next character"
        )
    if not has_bare_lf and not has_bare_cr and not data.endswith(b"\r\n"):
        errors.append("final line does not end with CRLF (\\r\\n)")
    return errors


def firmware_tokens(data: bytes):
    """Port of ScriptMode_load_script + script_readline tokenisation."""
    text = data.split(b"\0", 1)[0]
    pos, toks = 0, []
    while True:
        line = bytearray()
        i = 0
        while pos + i < len(text):
            c = text[pos + i]
            if c == 0x0D:
                i += 2
                break
            line.append(c)
            i += 1
        if not line and i == 0:
            break
        if len(line) >= 0x400:
            raise ValueError(f"line at byte {pos} is {len(line)} bytes; firmware buffer is 0x400")
        pos += i
        j = 0
        while j < len(line):
            c = line[j]
            if c == ord("["):
                end = line.find(b"]", j + 1)
                if end < 0:
                    break
                tok = bytes(line[j + 1:end])
                if len(tok) >= 0x80:
                    raise ValueError(f"token too long: {tok[:40]!r}")
                toks.append(tok.decode("ascii", "replace"))
                j = end + 1
                continue
            if c in (ord("!"), ord(";")):
                break
            j += 1
        if not line:
            continue
    return toks


def check_conflicts(cmds: list[str]) -> list[str]:
    """Return execution-order / slot-overwrite warnings based on ScriptMode_execute."""
    warnings = []
    known = [c for c in cmds if c in KNOWN]
    seen_slots: dict[int, str] = {}
    for c in known:
        slot = CMD_SLOTS[c]
        if slot in seen_slots:
            prev = seen_slots[slot]
            if prev == c:
                warnings.append(f"duplicate command [{c}] (cmd[0x{slot:02X}])")
            else:
                warnings.append(f"[{c}] overwrites earlier [{prev}] in cmd[0x{slot:02X}]")
        seen_slots[slot] = c

    unique = list(dict.fromkeys(known))
    excl = [c for c in unique if c in EXCLUSIVE_ACTIONS]
    flags = [c for c in unique if c in FLAG_ACTIONS]
    uis = [c for c in unique if c in UI_ACTIONS]
    if len(excl) > 1:
        warnings.append(f"multiple exclusive actions {excl}; only one runs per power-on")
    if excl and (flags or uis):
        skipped = flags + uis
        warnings.append(f"exclusive action {excl[0]!r} preempts flag/UI commands; {skipped} will not run")
    elif len(uis) > 1:
        warnings.append(f"multiple UI commands {uis}; only one runs per power-on")
    return warnings


def build(cmds, allow_dangerous=False):
    cmds = list(cmds)
    lines = ["; K-5 IIs factory script, generated by tools/make_debug_card.py"]
    for c in cmds:
        if c not in KNOWN:
            raise SystemExit(f"unknown command {c!r} (firmware would silently ignore it)")
        if c in DANGEROUS_CMDS and not allow_dangerous:
            raise SystemExit(f"{c!r} is destructive/irreversible; pass --allow-dangerous to emit it")
        lines.append(f"[{c}]")
    data = ("\r\n".join(lines) + "\r\n").encode("ascii")
    if validate_script_bytes(data) or firmware_tokens(data) != cmds:
        raise SystemExit("self-check: invalid script or tokeniser mismatch")
    return data


def _emulate_fremu(tokens: list[str]) -> list[dict]:
    if not DEC_FW.exists():
        raise SystemExit(
            f"FrEmulator requires {DEC_FW.relative_to(ROOT)}; run firmware_setup.py import first"
        )
    if not FREMU_DIR.is_dir():
        raise SystemExit(
            f"FrEmulator sources not found at {FREMU_DIR.relative_to(ROOT)}; "
            "clone simeonpilgrim/nikon-firmware-tools into tools/nikon-firmware-tools"
        )
    proc = subprocess.run([str(FREMU_BUILD), *tokens], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise SystemExit(f"FrEmulator failed (exit {proc.returncode}): {detail}")
    rows = []
    for line in proc.stdout.splitlines():
        m = _FREMU_LINE_RE.match(line.strip())
        if m:
            status, ret, tok, slots, err = m.groups()
            rows.append({
                "ok": status == "OK ",
                "token": tok,
                "ret": int(ret),
                "slots": "" if slots == "-" else slots,
                "err": err.strip(),
            })
    if [r["token"] for r in rows] != tokens:
        raise SystemExit(f"unexpected FrEmulator output:\n{proc.stdout}")
    return rows


def _emulate_ghidra(tokens: list[str]) -> list[dict]:
    sys.path.insert(0, str(ROOT / "tools"))
    import emulate_parse

    try:
        raw = emulate_parse.emulate(tokens)
        if [r["token"] for r in raw] != tokens:
            raise RuntimeError("GhidraMCP returned incomplete or reordered tokens")
    except (urllib.error.URLError, OSError, RuntimeError) as exc:
        raise SystemExit(
            f"GhidraMCP emulation failed ({exc}); start tools/ghidra-mcp-headless.sh "
            "with GHIDRA_MCP_ALLOW_SCRIPTS=1 or use --emulate fremu"
        ) from exc
    return [
        {
            "ok": r["pc"] == "10ABFFF0" and not r["err"],
            "token": r["token"],
            "ret": r["ret"],
            "slots": r["slots"],
            "err": r["err"],
        }
        for r in raw
    ]


def run_emulation(tokens: list[str], backend: str) -> tuple[str, list[dict]]:
    if backend == "fremu":
        return "fremu", _emulate_fremu(tokens)
    if backend == "ghidra":
        return "ghidra", _emulate_ghidra(tokens)
    if DEC_FW.exists() and FREMU_DIR.is_dir():
        return "fremu", _emulate_fremu(tokens)
    return "ghidra", _emulate_ghidra(tokens)


def cmd_write(a):
    cmds = PRESETS[a.preset] if a.preset else a.cmd
    if not cmds:
        raise SystemExit("need --preset or --cmd")
    for w in check_conflicts(cmds):
        print(f"warning: {w}", file=sys.stderr)
    data = build(cmds, a.allow_dangerous)
    root = pathlib.Path(a.sd_root)
    root.mkdir(parents=True, exist_ok=True)
    script = root / script_name()
    write_verified_files({script: data, root / "DEVELOP.MOD": DEVELOP_MOD})
    print(f"wrote {script} ({len(data)} bytes) and {root / 'DEVELOP.MOD'}")
    for c in cmds:
        print(f"  [{c}]")


def cmd_check(a):
    raw = pathlib.Path(a.file).read_bytes()
    errors = validate_script_bytes(raw)
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    try:
        toks = firmware_tokens(raw)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    if not toks:
        print("error: no [COMMAND] tokens parsed from script", file=sys.stderr)
        errors.append("no tokens parsed")

    has_unknown = False
    for t in toks:
        if t in FLAG_CMDS:
            kind = "flag"
        elif t in READONLY_CMDS:
            kind = "read-only"
        elif t in DANGEROUS_CMDS:
            kind = "DANGEROUS"
        else:
            kind = "IGNORED (unknown)"
            has_unknown = True
        tier = (
            "exclusive" if t in EXCLUSIVE_ACTIONS
            else "flag-tier" if t in FLAG_ACTIONS
            else "ui" if t in UI_ACTIONS
            else "-"
        )
        print(f"  [{t}]  {kind} ({tier})")

    for w in check_conflicts(toks):
        print(f"warning: {w}", file=sys.stderr)

    emu_failed = False
    # build.sh reserves leading --options for selecting a different harness.
    if a.emulate and toks and not toks[0].startswith("--"):
        used, rows = run_emulation(toks, a.emulate)
        for r in rows:
            state = "OK" if r["ok"] and r["ret"] == 1 else "FAIL"
            if state != "OK":
                emu_failed = True
            extra = f" ({r['err']})" if r["err"] else ""
            print(f"  emu[{used}] {state} {r['token']!r}: ret={r['ret']} slots={r['slots'] or '-'}{extra}")

    if errors or has_unknown or emu_failed:
        raise SystemExit(1)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="op", required=True)
    w = sub.add_parser("write")
    w.add_argument("sd_root")
    w.add_argument("--preset", choices=PRESETS)
    w.add_argument("--cmd", action="append", default=[])
    w.add_argument("--allow-dangerous", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("file")
    c.add_argument("--emulate", nargs="?", const="auto", choices=("auto", "fremu", "ghidra"))
    sub.add_parser("presets")
    a = p.parse_args(argv)
    if a.op == "write":
        cmd_write(a)
    elif a.op == "check":
        cmd_check(a)
    else:
        for k, v in PRESETS.items():
            print(f"{k:16} {' '.join(f'[{x}]' for x in v)}")


if __name__ == "__main__":
    main()
