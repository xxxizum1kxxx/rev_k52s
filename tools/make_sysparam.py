#!/usr/bin/env python3
"""Build and validate SYSPARAM.TXT for the K-5 IIs (firmware 1.07) debug mode.

  make_sysparam.py presets
  make_sysparam.py keys [--category CAT] [--risk RISK]
  make_sysparam.py write <sd-root-or-file> --preset laptime
  make_sysparam.py write <sd-root-or-file> --set ENABLE_RELEASE_LAP_TIME_DISPLAY=1 [--allow-dangerous]
  make_sysparam.py check <SYSPARAM.TXT> [--emulate]

Format enforced by SysParam_load (0x104A5ED2):
  - Entries are [KEY]v1,v2,...@; '@' commits the entry.
  - Spaces, CR, and LF are ignored OUTSIDE [KEY], but preserved INSIDE [KEY].
  - '#' or 0x1A ends parsing.
  - The firmware clamps the file read to 0x400 (1024) bytes.
  - Values are parsed with atoi() (0x106EDBEA), allowing a leading '-' sign.
"""
import argparse
import pathlib
import re
import subprocess
import sys
from dataclasses import dataclass

if __package__:
    from .verified_io import write_verified
else:
    from verified_io import write_verified

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEC_FW = ROOT / "fw" / "fwdc218b_dec.bin"
FREMU_BUILD = ROOT / "tools" / "fremu" / "build.sh"
FREMU_DIR = ROOT / "tools" / "nikon-firmware-tools" / "Java" / "Emulator"

MAX_FILE_BYTES = 0x400
MAX_TOKEN_BYTES = 0x80


@dataclass(frozen=True)
class KeySpec:
    argc: int
    category: str
    risk: str  # display-safe | dump | pipeline-alter | calib-dangerous
    offsets: str
    note: str = ""


# Exact 93 keys verified via FrEmulator against SysParam_load (0x104A5ED2)
# and recorded in notes/fremulator_sysparam_all.txt.
SPECS: dict[str, KeySpec] = {
    # Data dumps (always set master store flag +0x002 when noted)
    "STOREPREBAYER": KeySpec(1, "dump", "dump", "+0x008:1B(bool)"),
    "STOREBAYER": KeySpec(1, "dump", "dump", "+0x009:1B(bool)"),
    "STOREPREDARK": KeySpec(1, "dump", "dump", "+0x00A:1B(bool)"),
    "STOREGEN": KeySpec(0, "dump", "dump", "+0x002:1B(1) +0x006:1B(1)", "unconditional"),
    "STORE_CIS_INFO": KeySpec(0, "dump", "dump", "+0x002:1B(1) +0x007:1B(1)", "unconditional"),
    "STORECPU": KeySpec(1, "dump", "dump", "+0x002:1B(1) +0x003:1B(bool)", "always sets +0x002=1"),
    "STOREAE": KeySpec(1, "dump", "dump", "+0x002:1B(1) +0x004:1B(bool)", "always sets +0x002=1"),
    "STOREAF": KeySpec(1, "dump", "dump", "+0x002:1B(1) +0x005:1B(bool)", "always sets +0x002=1"),
    "STOREIQWD": KeySpec(
        1, "dump", "dump", "+0x002:1B(1) +0x006:1B(1) +0x01B:1B(bool)", "sets +0x002/+0x006=1"
    ),
    "STOREDP": KeySpec(
        1, "dump", "dump", "+0x002:1B(1) +0x006:1B(1) +0x00B:1B(bool)", "sets +0x002/+0x006=1"
    ),
    "STOREDEFECTPIXELDATA": KeySpec(
        1, "dump", "dump", "+0x002:1B(1) +0x00C:1B(bool)", "always sets +0x002=1"
    ),
    "STOREVFPNDATA": KeySpec(1, "dump", "dump", "+0x022:1B(bool)"),
    "STORE_CAF": KeySpec(1, "dump", "dump", "+0x002:1B(bool) +0x116:1B(bool)"),
    "STORE_LVAE": KeySpec(1, "dump", "dump", "+0x002:1B(bool) +0x117:1B(bool)"),
    "ENABLE_STORE_DFS_FRAME": KeySpec(1, "dump", "dump", "+0x130:1B(bool)"),
    # Noise reduction and defect pixel correction
    "FORCENR": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x01C:1B(bool)"),
    "DISABLENR": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x090:1B(bool)"),
    "DISABLE_HW_DPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x00E:1B(bool)"),
    "DISABLE_EX_DPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x00F:1B(bool)"),
    "DISABLE_BLACK_DPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x010:1B(bool)"),
    "FORCE_LEXP_DPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x011:1B(bool)", "shares +0x011"),
    "FORCE_EX_DPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x011:1B(bool)", "shares +0x011"),
    "FORCE_HW_DPC": KeySpec(2, "nr-dpc", "pipeline-alter", "+0x012:1B(bool) +0x014:2B"),
    "DISABLE_ALL_NR": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x016:1B(bool)"),
    "DISABLEDPC": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x00D:1B(bool)"),
    "DISABLEVFPNCOR": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x091:1B(bool)"),
    "ENABLE_SUPER_HIGH_ISO_NR": KeySpec(1, "nr-dpc", "pipeline-alter", "+0x129:1B(bool)"),
    # Bayer filters and sharpening
    "DISABLEBAYFLT": KeySpec(1, "bayer", "pipeline-alter", "+0x017:1B(bool)"),
    "FORCEBAYFLT": KeySpec(1, "bayer", "pipeline-alter", "+0x018:1B(bool)"),
    "DISABLEBAYPREFLT": KeySpec(1, "bayer", "pipeline-alter", "+0x019:1B(bool)"),
    "FORCEBAYPREFLT": KeySpec(1, "bayer", "pipeline-alter", "+0x01A:1B(bool)"),
    "DISABLE_BAYER_ALL_FILTER": KeySpec(1, "bayer", "pipeline-alter", "+0x13A:1B(bool)"),
    "FORCE_FINE_SHARPNESS": KeySpec(1, "bayer", "pipeline-alter", "+0x01E:1B(bool)"),
    # Sensor (CIS)
    "CIS_SVR_SHR_SETTING": KeySpec(3, "cis", "pipeline-alter", "+0x01F:1B(bool) +0x094:4B"),
    "CIS_DIRECT_GAIN": KeySpec(2, "cis", "pipeline-alter", "+0x058:1B(bool) +0x060:16B", "shares +0x058"),
    "CIS_SELECT_OFF": KeySpec(1, "cis", "pipeline-alter", "+0x161:1B(bool)"),
    "CIS_CLAMP_OFF": KeySpec(1, "cis", "pipeline-alter", "+0x162:1B(bool)"),
    "CIS_STILL_BLACK_DUMMY": KeySpec(2, "cis", "pipeline-alter", "+0x163:3B"),
    "SET_STILL_CLAMP_LEVEL": KeySpec(2, "cis", "pipeline-alter", "+0x166:1B(bool) +0x168:2B"),
    "SET_STILL_CLAMP_AREA": KeySpec(3, "cis", "pipeline-alter", "+0x16A:1B(bool) +0x16C:4B"),
    "CAPTURE_ALL_PIXEL": KeySpec(1, "cis", "pipeline-alter", "+0x170:1B(bool)"),
    "CAPTURE_ALL_PIXEL_V": KeySpec(1, "cis", "pipeline-alter", "+0x171:1B(bool)"),
    "CIS_READOUT_UPSIDEDOWN": KeySpec(1, "cis", "pipeline-alter", "+0x172:1B(bool)"),
    "CHANGE_CIS_AD_TIMING": KeySpec(2, "cis", "pipeline-alter", "+0x174:2B"),
    "SET_CIS_STILL_HD_CYCLE": KeySpec(2, "cis", "pipeline-alter", "+0x17A:1B(bool) +0x17C:2B"),
    # Dark frame and OB correction
    "DISABLE_SUBSTRACT_OB": KeySpec(1, "ob-dfs", "pipeline-alter", "+0x12A:1B(bool)"),
    "ENABLE_DARK_FRAME_TV_RATIO": KeySpec(2, "ob-dfs", "pipeline-alter", "+0x12C:1B(bool) +0x12E:2B"),
    "ENABLE_SET_ADDTIONAL_OB": KeySpec(2, "ob-dfs", "pipeline-alter", "+0x131:3B"),
    "ENABLE_SET_FLAVOR_OFFSET": KeySpec(2, "ob-dfs", "pipeline-alter", "+0x134:1B(bool) +0x136:2B"),
    "ENABLE_FORCE_ACT_OB_CORRECT": KeySpec(1, "ob-dfs", "pipeline-alter", "+0x138:1B(bool)"),
    "DISABLE_ACT_OB_CORRECT": KeySpec(1, "ob-dfs", "pipeline-alter", "+0x139:1B(bool)"),
    "ENABLE_SET_ADD_DFS_OFFSET": KeySpec(2, "ob-dfs", "pipeline-alter", "+0x140:1B(bool) +0x146:2B"),
    # Shading correction
    "DISABLE_V_SHADING_CORR": KeySpec(1, "shading", "pipeline-alter", "+0x127:1B(bool)"),
    "DISABLE_H_SHADING_CORR": KeySpec(1, "shading", "pipeline-alter", "+0x128:1B(bool)"),
    "ENABLE_V_SHADING_COEF_FIXED": KeySpec(2, "shading", "pipeline-alter", "+0x148:1B(bool) +0x14C:4B"),
    # Gain
    "DIRECT_GAIN": KeySpec(
        9, "gain", "pipeline-alter", "+0x058:1B(1) +0x05C:4B +0x070:32B", "shares +0x058"
    ),
    "DISABLE_CIS_GAIN_DOWN": KeySpec(1, "gain", "pipeline-alter", "+0x13B:1B(bool)"),
    "ENABLE_SET_CIS_GAIN_DOWN": KeySpec(2, "gain", "pipeline-alter", "+0x13C:1B(bool) +0x13E:2B"),
    "DIS_ISO_ADJ_GAIN": KeySpec(1, "gain", "pipeline-alter", "+0x176:1B(bool)"),
    "DIS_RGB_ADJ_GAIN": KeySpec(1, "gain", "pipeline-alter", "+0x177:1B(bool)"),
    # Shutter, bulb, and display
    "BULB_DEBUG": KeySpec(1, "shutter", "pipeline-alter", "+0x002:1B(bool) +0x098:1B(bool)"),
    "DISABLE_BULB_ALG": KeySpec(1, "shutter", "pipeline-alter", "+0x118:1B(bool)"),
    "ENABLE_ROLLING_CAPTURE": KeySpec(2, "shutter", "pipeline-alter", "+0x121:3B"),
    "ENABLE_ROLLING_STILL": KeySpec(4, "shutter", "pipeline-alter", "+0x124:1B(bool) +0x150:4B"),
    "ENABLE_RELEASE_LAP_TIME_DISPLAY": KeySpec(
        1, "display", "display-safe", "+0x125:1B(bool)", "SysParam_get idx 0x58"
    ),
    "ENABLE_SVD_1EV_UP": KeySpec(1, "shutter", "pipeline-alter", "+0x126:1B(bool)"),
    "ENABLE_DUMMY_RELEASE": KeySpec(1, "shutter", "pipeline-alter", "+0x12B:1B(bool)"),
    "ENABLE_STILL_WINDOW_MODE": KeySpec(3, "shutter", "pipeline-alter", "+0x141:5B"),
    "WAIT_CLOSING_CURTAIN": KeySpec(1, "shutter", "pipeline-alter", "+0x173:1B(bool)"),
    # Live view
    "ENABLE_PHASE_CTL_GUI": KeySpec(1, "liveview", "pipeline-alter", "+0x115:1B(bool)"),
    "LV_MODE": KeySpec(2, "liveview", "pipeline-alter", "+0x119:1B(bool) +0x11C:4B"),
    "LV_DEBUG_SW": KeySpec(1, "liveview", "pipeline-alter", "+0x120:1B(bool)"),
    "KILL_LV_AE": KeySpec(3, "liveview", "pipeline-alter", "+0x154:1B(bool) +0x158:8B"),
    "LV_INVALID_OFFSET_V": KeySpec(1, "liveview", "pipeline-alter", "+0x160:1B(bool)"),
    "LIVEVIEW_TEMPERATURE_FREE": KeySpec(1, "liveview", "pipeline-alter", "+0x179:1B(bool)"),
    "LV_SVR_SHR_SETTING": KeySpec(3, "liveview", "pipeline-alter", "+0x021:1B(bool) +0x09A:4B"),
    "LV_INTEG_TIME": KeySpec(2, "liveview", "pipeline-alter", "+0x020:1B(bool) +0x0A0:4B"),
    "LV_FIXED_GAIN": KeySpec(2, "liveview", "pipeline-alter", "+0x02C:1B(bool) +0x0A4:4B"),
    # Shake reduction (SR)
    "ENABLE_SR_TRIGGER_26KHZ": KeySpec(1, "sr", "pipeline-alter", "+0x17E:1B(bool)"),
    "ENABLE_SR_EVALUATION": KeySpec(1, "sr", "pipeline-alter", "+0x024:1B(bool)"),
    # Generic test slots (sic: TESE*)
    "TESE0": KeySpec(2, "test", "pipeline-alter", "+0x17F:5B", "spelled TESE0 in firmware"),
    "TESE1": KeySpec(2, "test", "pipeline-alter", "+0x184:1B(bool) +0x188:4B", "spelled TESE1 in firmware"),
    "TESE2": KeySpec(2, "test", "pipeline-alter", "+0x18C:1B(bool) +0x190:4B", "spelled TESE2 in firmware"),
    # Calibration / DA / DAC (high risk)
    "PM_PARAM": KeySpec(19, "calib", "calib-dangerous", "+0x0A8:1B(bool) +0x0AC:72B"),
    "DO_DA_CALIB": KeySpec(
        2, "calib", "calib-dangerous", "+0x0F4:1B(bool) +0x0F8:4B", "SysParam_get idx 0x22"
    ),
    "DAC_SIZE_LIMIT": KeySpec(2, "calib", "calib-dangerous", "+0x0FD:3B"),
    "DA_PARAM": KeySpec(3, "calib", "calib-dangerous", "+0x101:5B"),
    "DAC_PARAM": KeySpec(3, "calib", "calib-dangerous", "+0x106:1B(bool) +0x108:4B"),
    "DAC_DUMP": KeySpec(1, "calib", "calib-dangerous", "+0x110:1B(bool)"),
    "DA_TONE_FLAT": KeySpec(1, "calib", "calib-dangerous", "+0x111:1B(bool)"),
    "DA_DIS_DAC_CORRECT": KeySpec(1, "calib", "calib-dangerous", "+0x112:1B(bool)"),
    "DAC_STORE_IMG": KeySpec(1, "calib", "calib-dangerous", "+0x113:1B(bool)"),
    "DAC_DEBUG_MODE_BREAK": KeySpec(
        1, "calib", "calib-dangerous", "+0x114:1B(bool)", "clears DEBUG_MODE in DA loop (idx 0x2A)"
    ),
}

PRESETS: dict[str, list[tuple[str, list[int]]]] = {
    "laptime": [("ENABLE_RELEASE_LAP_TIME_DISPLAY", [1])],
    "true-raw-astro": [
        ("DISABLE_BAYER_ALL_FILTER", [1]),
        ("DISABLE_CIS_GAIN_DOWN", [1]),
        ("DISABLE_BULB_ALG", [1]),
    ],
    "pure-diag-raw": [
        ("DISABLE_BAYER_ALL_FILTER", [1]),
        ("DISABLE_V_SHADING_CORR", [1]),
        ("DISABLE_CIS_GAIN_DOWN", [1]),
        ("ENABLE_SET_FLAVOR_OFFSET", [1, 0]),
        ("ENABLE_SET_ADDTIONAL_OB", [1, 0]),
        ("SET_STILL_CLAMP_LEVEL", [1, 64]),
    ],
    "overscan-full": [
        ("CAPTURE_ALL_PIXEL", [1]),
    ],
    "dfs-fast-50": [
        ("ENABLE_DARK_FRAME_TV_RATIO", [1, 50]),
    ],
    "fine-sharpness": [
        ("FORCE_FINE_SHARPNESS", [1]),
    ],
    "analog-pure-iso": [
        ("DIS_ISO_ADJ_GAIN", [1]),
        ("DIS_RGB_ADJ_GAIN", [1]),
        ("DISABLE_BAYER_ALL_FILTER", [1]),
    ],
    "lv-hful-1to1": [
        ("LV_MODE", [1, 2]),
    ],
    "lv-hbin-2to1": [
        ("LV_MODE", [1, 3]),
    ],
    "lv-9mix-night": [
        ("LV_MODE", [1, 0]),
    ],
    "lv-manual-phase": [
        ("ENABLE_PHASE_CTL_GUI", [1]),
        ("KILL_LV_AE", [1, 10000, 8192]),
        ("LV_INTEG_TIME", [1, 40000]),
    ],
}

_ATOI_RE = re.compile(r"^-?\d+$")
_SHARED_OFFSET_GROUPS = (
    ("FORCE_LEXP_DPC", "FORCE_EX_DPC"),
    ("DIRECT_GAIN", "CIS_DIRECT_GAIN"),
)


def parse_sysparam(data: bytes) -> tuple[list[tuple[str, list[str]]], list[str], list[str]]:
    """Mirror SysParam_load (0x104A6076..0x104A61B0) tokenization.

    Returns (entries, errors, warnings).
    """
    errors: list[str] = []
    warnings: list[str] = []
    if not data:
        return [], ["SYSPARAM file is empty"], []
    if b"\0" in data:
        errors.append("SYSPARAM contains NUL byte(s)")
    if any(b >= 0x80 for b in data):
        errors.append("SYSPARAM contains non-ASCII byte(s)")
    if len(data) > MAX_FILE_BYTES:
        errors.append(f"file is {len(data)} bytes; firmware clamps read to {MAX_FILE_BYTES} (0x400) bytes")

    limit = min(len(data), MAX_FILE_BYTES)
    has_eof = False
    in_key = False
    in_val = False
    key_buf = bytearray()
    vals: list[bytearray] = []
    entries: list[tuple[str, list[str]]] = []

    for i in range(limit):
        b = data[i]
        if b in (0x23, 0x1A) and not in_key:
            has_eof = True
            break
        if b == 0x5B:  # '['
            if in_key:
                errors.append(f"nested '[' at byte {i}")
            if in_val:
                errors.append(f"entry [{key_buf.decode('ascii', 'replace')}] missing '@' before byte {i}")
            in_key = True
            in_val = False
            key_buf = bytearray()
            continue
        if b == 0x5D:  # ']'
            if not in_key:
                errors.append(f"unexpected ']' at byte {i}")
                continue
            in_key = False
            in_val = True
            vals = [bytearray()]
            continue
        if in_key:
            key_buf.append(b)
            if len(key_buf) >= MAX_TOKEN_BYTES:
                errors.append(f"key token too long at byte {i} (buffer is {MAX_TOKEN_BYTES} bytes)")
            continue
        if b in (0x0D, 0x0A, 0x20):  # CR, LF, space ignored outside [KEY]
            continue
        if in_val:
            if b == 0x2C:  # ','
                vals.append(bytearray())
                continue
            if b == 0x40:  # '@'
                key = key_buf.decode("ascii", "replace")
                raw_vals = [v.decode("ascii", "replace") for v in vals]
                if raw_vals == [""]:
                    raw_vals = []
                entries.append((key, raw_vals))
                in_val = False
                continue
            vals[-1].append(b)
            if len(vals[-1]) >= MAX_TOKEN_BYTES:
                errors.append(f"value token too long at byte {i} (buffer is {MAX_TOKEN_BYTES} bytes)")

    if in_key:
        errors.append("unclosed '[' key token")
    if in_val:
        errors.append(f"entry [{key_buf.decode('ascii', 'replace')}] missing '@' terminator")
    if not has_eof:
        warnings.append("no '#' (or 0x1A) end marker found before EOF")
    if not entries and not errors:
        errors.append("no [KEY]...@ entries parsed")

    # Semantic validation against exact ROM specs.
    seen: dict[str, int] = {}
    for key, raw_vals in entries:
        if key not in SPECS:
            errors.append(f"unknown key [{key}] (ignored by firmware)")
            continue
        spec = SPECS[key]
        if key in seen:
            warnings.append(f"duplicate key [{key}]; later entry overwrites earlier values")
        seen[key] = seen.get(key, 0) + 1
        if len(raw_vals) != spec.argc:
            msg = f"[{key}] expects {spec.argc} arg(s), got {len(raw_vals)}"
            if spec.argc == 0 and len(raw_vals) > 0:
                warnings.append(f"{msg} (firmware ignores arguments for {key})")
            elif len(raw_vals) < spec.argc:
                errors.append(msg)
            else:
                warnings.append(f"{msg} (extra arguments ignored)")
        for idx, rv in enumerate(raw_vals[: spec.argc] if spec.argc else []):
            if not _ATOI_RE.match(rv):
                errors.append(f"[{key}] arg{idx} ({rv!r}) is not a decimal integer")
            else:
                val = int(rv)
                if not -(1 << 31) <= val < (1 << 31):
                    errors.append(f"[{key}] arg{idx} ({rv}) overflows 32-bit signed int")
        if spec.note.startswith("always sets +0x002") and raw_vals == ["0"]:
            warnings.append(f"[{key}]0@ still sets master dump flag +0x002=1 in firmware")
        if spec.risk == "calib-dangerous":
            warnings.append(f"[{key}] is high-risk ({spec.category}: {spec.note or spec.offsets})")
        elif spec.risk == "dump":
            warnings.append(f"[{key}] writes large debug dump files to the SD card")

    for group in _SHARED_OFFSET_GROUPS:
        present = [k for k in group if k in seen]
        if len(present) > 1:
            warnings.append(f"keys {present} share an object flag/offset in SysParam")

    return entries, errors, warnings


def build_sysparam(entries: list[tuple[str, list[int]]], allow_dangerous: bool = False) -> bytes:
    lines: list[str] = []
    for key, vals in entries:
        if key not in SPECS:
            raise SystemExit(f"unknown key {key!r}")
        spec = SPECS[key]
        if spec.risk == "calib-dangerous" and not allow_dangerous:
            raise SystemExit(
                f"{key!r} is calibration/high-risk; pass --allow-dangerous to emit it"
            )
        if spec.argc == 0 and vals:
            raise SystemExit(f"{key!r} takes 0 arguments")
        if len(vals) != spec.argc:
            raise SystemExit(f"{key!r} requires {spec.argc} arg(s), got {len(vals)}")
        if any(type(v) is not int or not -(1 << 31) <= v < (1 << 31) for v in vals):
            raise SystemExit(f"{key!r} requires signed 32-bit integers")
        joined = ",".join(str(v) for v in vals)
        lines.append(f"[{key}]{joined}@")
    lines.append("#")
    data = ("\r\n".join(lines) + "\r\n").encode("ascii")
    _entries, errors, _warnings = parse_sysparam(data)
    if errors:
        raise SystemExit("self-check failed: " + "; ".join(errors))
    return data


def _parse_set_arg(text: str) -> tuple[str, list[int]]:
    if "=" not in text:
        return text.strip(), []
    k, v = text.split("=", 1)
    k = k.strip()
    v = v.strip()
    if not v:
        return k, []
    parts = [p.strip() for p in v.split(",")]
    out = []
    for p in parts:
        if not _ATOI_RE.match(p):
            raise SystemExit(f"invalid integer {p!r} in --set {text!r}")
        try:
            out.append(int(p))
        except ValueError as exc:
            raise SystemExit("invalid or excessively long integer in --set") from exc
    return k, out


def emulate_sysparam(path: pathlib.Path) -> tuple[int, str]:
    if not DEC_FW.exists():
        raise SystemExit(
            f"FrEmulator requires {DEC_FW.relative_to(ROOT)}; run firmware_setup.py import first"
        )
    if not FREMU_DIR.is_dir():
        raise SystemExit(f"FrEmulator sources not found at {FREMU_DIR.relative_to(ROOT)}")
    proc = subprocess.run(
        [str(FREMU_BUILD), "--sysparam", "--run", str(path.resolve())],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, (proc.stdout or proc.stderr).strip()


def cmd_write(a):
    entries = list(PRESETS[a.preset]) if a.preset else [_parse_set_arg(s) for s in a.set]
    if not entries:
        raise SystemExit("need --preset or --set")
    data = build_sysparam(entries, a.allow_dangerous)
    target = pathlib.Path(a.target)
    if target.is_dir() or target.suffix.upper() != ".TXT":
        target.mkdir(parents=True, exist_ok=True)
        out = target / "SYSPARAM.TXT"
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        out = target
    write_verified(out, data)
    print(f"wrote {out} ({len(data)} bytes)")
    for k, vs in entries:
        print(f"  [{k}]{','.join(str(v) for v in vs)}@  ({SPECS[k].risk})")


def cmd_check(a):
    path = pathlib.Path(a.file)
    raw = path.read_bytes()
    entries, errors, warnings = parse_sysparam(raw)
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    for key, vals in entries:
        spec = SPECS.get(key)
        if spec:
            print(
                f"  [{key}]{','.join(vals)}@  {spec.risk} ({spec.category}, "
                f"argc={spec.argc}, {spec.offsets})"
            )
        else:
            print(f"  [{key}]{','.join(vals)}@  UNKNOWN")
    emu_failed = False
    if a.emulate and not errors:
        rc, out = emulate_sysparam(path)
        for line in out.splitlines():
            print(f"  emu[fremu] {line}")
        if rc != 0 or not out.startswith("OK"):
            emu_failed = True
    if errors or emu_failed:
        raise SystemExit(1)


def cmd_keys(a):
    for name, spec in SPECS.items():
        if a.category and spec.category != a.category:
            continue
        if a.risk and spec.risk != a.risk:
            continue
        note = f"  # {spec.note}" if spec.note else ""
        print(f"{name:32} argc={spec.argc:<2} {spec.risk:16} {spec.category:8} {spec.offsets}{note}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="op", required=True)
    w = sub.add_parser("write")
    w.add_argument("target", help="SD card root directory or output .TXT path")
    w.add_argument("--preset", choices=PRESETS)
    w.add_argument("--set", action="append", default=[], metavar="KEY=V1[,V2...]")
    w.add_argument("--allow-dangerous", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("file")
    c.add_argument("--emulate", action="store_true")
    k = sub.add_parser("keys")
    k.add_argument("--category")
    k.add_argument("--risk", choices=("display-safe", "dump", "pipeline-alter", "calib-dangerous"))
    sub.add_parser("presets")
    a = p.parse_args(argv)
    if a.op == "write":
        cmd_write(a)
    elif a.op == "check":
        cmd_check(a)
    elif a.op == "keys":
        cmd_keys(a)
    else:
        for name, items in PRESETS.items():
            text = " ".join(f"[{key}]{','.join(str(v) for v in vs)}@" for key, vs in items)
            print(f"{name:12} {text}")


if __name__ == "__main__":
    main()
