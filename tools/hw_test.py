#!/usr/bin/env python3
"""Stage, verify, and archive SD-card steps for K-5 IIs (1.07) hardware testing.

  hw_test.py steps
  hw_test.py stage "/Volumes/K-5 II s" 0
  hw_test.py inspect "/Volumes/K-5 II s" [--backup-dir backups/k5iis-107]

Only the root debug entry files (00077681.541, DEVELOP.MOD, SYSPARAM.TXT,
AUTORUN.541) and their macOS AppleDouble (._*) sidecars are ever written or
removed. DCIM/ and camera dump files are never modified or deleted.
"""
import argparse
import pathlib
import re
import shutil
import stat
import sys
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_autorun as mar
import make_debug_card as mdc
import make_sysparam as msp

SCRIPT_FILE = "00077681.541"
DEVMOD_FILE = "DEVELOP.MOD"
SYSPARAM_FILE = "SYSPARAM.TXT"
AUTORUN_FILE = "AUTORUN.541"
MANAGED_FILES = (SCRIPT_FILE, DEVMOD_FILE, SYSPARAM_FILE, AUTORUN_FILE)

DUMP_PATTERNS = (
    re.compile(r"^KB\d+.*\.BIN$", re.IGNORECASE),
    re.compile(r"^KB\d+.*\.ADJ$", re.IGNORECASE),
    re.compile(r"^KB\d+.*\.CSV$", re.IGNORECASE),
    re.compile(r"^KB\d+.*\.USR$", re.IGNORECASE),
    re.compile(r"^KB\d+.*CAM\.LOG$", re.IGNORECASE),
    re.compile(r"\.LNS$", re.IGNORECASE),
    re.compile(r"^CHKDAT\.\d{3}$", re.IGNORECASE),
)


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    script_preset: str | None = None
    sysparam_preset: str | None = None
    autorun_preset: str | None = None
    instruction: str = ""


STEPS: dict[str, Step] = {
    "0": Step(
        "0",
        "devmenu",
        script_preset="devmenu",
        instruction=(
            "Insert in slot 1, KEEP CARD DOOR OPEN, power on -> expect Development Menu1. Press MENU."
        ),
    ),
    "1": Step(
        "1",
        "enable",
        script_preset="enable",
        instruction="KEEP CARD DOOR OPEN, power on -> enables DEBUG_MODE & SW_DEBUG_MENU.",
    ),
    "2": Step(
        "2",
        "normal-boot",
        instruction=(
            "Script removed. Close card door, power on normally -> check MENU TEST MODE page "
            "(also test step 3 OK+DISP power-on and step 4 Menu2 -> SWITCH TEST)."
        ),
    ),
    "5": Step(
        "5",
        "camlog",
        script_preset="camlog",
        instruction="Power on -> record TOTAL COUNT (shutter count).",
    ),
    "6a": Step(
        "6a",
        "backup-cpu-rom",
        script_preset="backup-cpu-rom",
        instruction="Power on -> wait for COMPLETE, dumps KB541CPU.BIN.",
    ),
    "6b": Step(
        "6b",
        "backup-dsp-rom",
        script_preset="backup-dsp-rom",
        instruction="Power on -> wait for COMPLETE, dumps KB541DSP.BIN.",
    ),
    "6c": Step(
        "6c",
        "backup-adj",
        script_preset="backup-adj",
        instruction="Power on -> wait for COMPLETE, dumps KB541.ADJ / KB541CPU.ADJ.",
    ),
    "6d": Step(
        "6d",
        "backup-camlog",
        script_preset="backup-camlog",
        instruction="Power on -> wait for COMPLETE, dumps KB541CAM.LOG.",
    ),
    "7": Step(
        "7",
        "sysparam-laptime",
        sysparam_preset="laptime",
        instruction=(
            "Close card door, power on in DEBUG_MODE, take one shot -> verify release lap time display "
            "(also test step 8 STRINGS DISP TEST / Icon Test and step 9 DEBUG MODE DISABLE)."
        ),
    ),
    "7b": Step(
        "7b",
        "sysparam-laptime-burst",
        sysparam_preset="laptime",
        instruction=(
            "Close card door, power on in DEBUG_MODE, switch to Continuous Hi/Lo and hold shutter for "
            "at least 10 frames (0x1052AE12 averages frames 2..10). Also inspect TEST MODE 0x65/0x67 "
            "read-only and exit with MENU (do NOT press OK)."
        ),
    ),
    "10": Step(
        "10",
        "disable",
        script_preset="disable",
        instruction="KEEP CARD DOOR OPEN, power on -> disables DEBUG_MODE, SW_DEBUG_MENU, SCRIPT_EN_MODE.",
    ),
    "11a": Step(
        "11a",
        "enable-autorun",
        script_preset="enable-autorun",
        instruction="Power on -> enables DEBUG_MODE, SW_DEBUG_MENU, and SCRIPT_EN_MODE for AUTORUN.541.",
    ),
    "11b": Step(
        "11b",
        "autorun-hello",
        autorun_preset="hello",
        instruction=(
            "Close card door, power on -> runs read-only AUTORUN.541 (zero shutter), displays text on LCD, "
            "and appends to CHKDAT.541."
        ),
    ),
    "clean": Step(
        "clean",
        "clean",
        instruction="All debug entry files removed; card is ready for normal shooting.",
    ),
}


def _remove_file_and_sidecar(sd_root: pathlib.Path, name: str) -> list[str]:
    removed = []
    for candidate in (name, f"._{name}"):
        p = sd_root / candidate
        if p.exists() or p.is_symlink():
            p.unlink()
            removed.append(candidate)
    return removed


def _is_dump_file(name: str) -> bool:
    return any(rx.match(name) for rx in DUMP_PATTERNS)


def stage_step(
    sd_root: pathlib.Path,
    step_key: str,
    emulate: bool = True,
    clean_chkdat: bool = False,
) -> dict:
    if not sd_root.is_dir():
        raise SystemExit(f"SD card root not found: {sd_root}")
    step = STEPS[step_key]
    removed = []
    written = []

    for name in MANAGED_FILES:
        removed.extend(_remove_file_and_sidecar(sd_root, name))
    if clean_chkdat:
        removed.extend(_remove_file_and_sidecar(sd_root, "CHKDAT.541"))

    if step.script_preset:
        cmds = mdc.PRESETS[step.script_preset]
        data = mdc.build(cmds)
        script_path = sd_root / SCRIPT_FILE
        script_path.write_bytes(data)
        (sd_root / DEVMOD_FILE).write_bytes(mdc.DEVELOP_MOD)
        written.extend([SCRIPT_FILE, DEVMOD_FILE])
        # Verify written bytes directly on the SD card.
        errs = mdc.validate_script_bytes(script_path.read_bytes())
        if errs:
            raise SystemExit("SD script validation failed: " + "; ".join(errs))
        if emulate and mdc.DEC_FW.exists() and mdc.FREMU_DIR.is_dir():
            used, rows = mdc.run_emulation(mdc.firmware_tokens(script_path.read_bytes()), "fremu")
            bad = [r for r in rows if not r["ok"] or r["ret"] != 1]
            if bad:
                raise SystemExit(f"FrEmulator check failed on {script_path}: {bad}")
            emu_info = f"emulated ({used}: {len(rows)} ok)"
        else:
            emu_info = "emulation skipped"
    elif step.sysparam_preset:
        entries = msp.PRESETS[step.sysparam_preset]
        data = msp.build_sysparam(entries)
        sp_path = sd_root / SYSPARAM_FILE
        sp_path.write_bytes(data)
        written.append(SYSPARAM_FILE)
        _ent, errs, _warns = msp.parse_sysparam(sp_path.read_bytes())
        if errs:
            raise SystemExit("SD SYSPARAM validation failed: " + "; ".join(errs))
        if emulate and msp.DEC_FW.exists() and msp.FREMU_DIR.is_dir():
            rc, out = msp.emulate_sysparam(sp_path)
            if rc != 0 or not out.startswith("OK"):
                raise SystemExit(f"FrEmulator SYSPARAM check failed: {out}")
            emu_info = f"emulated (fremu: {out.splitlines()[0]})"
        else:
            emu_info = "emulation skipped"
    elif step.autorun_preset:
        lines = mar.PRESETS[step.autorun_preset]
        data = mar.build_autorun(lines)
        ar_path = sd_root / AUTORUN_FILE
        ar_path.write_bytes(data)
        written.append(AUTORUN_FILE)
        _parsed, errs, _warns = mar.parse_autorun(ar_path.read_bytes())
        if errs:
            raise SystemExit("SD AUTORUN validation failed: " + "; ".join(errs))
        if emulate and mar.DEC_FW.exists() and mar.FREMU_DIR.is_dir():
            rc, out = mar.emulate_autorun(ar_path)
            if rc != 0 or not out.startswith("OK"):
                raise SystemExit(f"FrEmulator AUTORUN check failed: {out}")
            emu_info = f"emulated (fremu: {out.splitlines()[0]})"
        else:
            emu_info = "emulation skipped"
    else:
        emu_info = "no files staged"

    # Remove any AppleDouble sidecars macOS might have created during write.
    for name in written:
        sidecar = sd_root / f"._{name}"
        if sidecar.exists():
            sidecar.unlink()
            removed.append(f"._{name}")

    return {"step": step, "written": written, "removed": removed, "emu": emu_info}


def inspect_sd(sd_root: pathlib.Path, backup_dir: pathlib.Path | None = None) -> dict:
    if not sd_root.is_dir():
        raise SystemExit(f"SD card root not found: {sd_root}")
    entry_present = sorted(p.name for p in sd_root.iterdir() if p.is_file() and p.name in MANAGED_FILES)
    sidecars = sorted(
        p.name for p in sd_root.iterdir() if p.is_file() and p.name in {f"._{n}" for n in MANAGED_FILES}
    )
    dumps = sorted(
        ((p.name, p.stat().st_size, p) for p in sd_root.iterdir() if p.is_file() and _is_dump_file(p.name)),
        key=lambda t: t[0],
    )
    archived = []
    if backup_dir is not None and dumps:
        backup_dir.mkdir(parents=True, exist_ok=True)
        for name, size, src in dumps:
            dst = backup_dir / name
            if dst.exists():
                if dst.stat().st_size == size and dst.read_bytes() == src.read_bytes():
                    archived.append((name, size, "already archived"))
                else:
                    raise SystemExit(f"refusing to overwrite different existing backup: {dst}")
                continue
            shutil.copy2(src, dst)
            dst.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # 0444 read-only
            archived.append((name, size, "copied (0444)"))
    chkdat_path = sd_root / "CHKDAT.541"
    chkdat_text = None
    if chkdat_path.is_file():
        chkdat_text = chkdat_path.read_bytes().decode("ascii", errors="replace")
    return {
        "entries": entry_present,
        "sidecars": sidecars,
        "dumps": [(name, size) for name, size, _ in dumps],
        "archived": archived,
        "chkdat_text": chkdat_text,
    }


def cmd_steps(_a):
    for key, s in STEPS.items():
        src = (
            f"script:{s.script_preset}"
            if s.script_preset
            else f"sysparam:{s.sysparam_preset}"
            if s.sysparam_preset
            else f"autorun:{s.autorun_preset}"
            if s.autorun_preset
            else "remove-only"
        )
        print(f"{key:6} {s.label:22} {src:24} {s.instruction}")


def cmd_stage(a):
    res = stage_step(
        pathlib.Path(a.sd_root),
        a.step,
        emulate=not a.no_emulate,
        clean_chkdat=a.clean_chkdat,
    )
    step = res["step"]
    print(f"staged step {step.key} ({step.label}) on {a.sd_root}")
    print(f"  written: {', '.join(res['written']) or '-'}")
    print(f"  removed: {', '.join(res['removed']) or '-'}")
    print(f"  check  : {res['emu']}")
    print(f"  next   : {step.instruction}")


def cmd_inspect(a):
    bdir = pathlib.Path(a.backup_dir) if a.backup_dir else None
    res = inspect_sd(pathlib.Path(a.sd_root), bdir)
    print(f"debug entries: {', '.join(res['entries']) or '-'}")
    if res["sidecars"]:
        print(f"macOS sidecars: {', '.join(res['sidecars'])}")
    if not res["dumps"]:
        print("camera dumps : (none found)")
    else:
        print("camera dumps (name, exact bytes):")
        for name, size in res["dumps"]:
            print(f"  {name:24} {size:>12,} bytes (0x{size:X})")
    if res["archived"]:
        print(f"archived to {bdir}:")
        for name, size, status in res["archived"]:
            print(f"  {name:24} {size:>12,} bytes  {status}")
    if res["chkdat_text"] is not None:
        print("CHKDAT.541 (text output):")
        for ln in res["chkdat_text"].splitlines():
            print(f"  | {ln}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="op", required=True)
    sub.add_parser("steps")
    st = sub.add_parser("stage")
    st.add_argument("sd_root")
    st.add_argument("step", choices=STEPS)
    st.add_argument("--no-emulate", action="store_true")
    st.add_argument("--clean-chkdat", action="store_true", help="also remove CHKDAT.541 text log")
    ins = sub.add_parser("inspect")
    ins.add_argument("sd_root")
    ins.add_argument("--backup-dir")
    a = p.parse_args(argv)
    if a.op == "steps":
        cmd_steps(a)
    elif a.op == "stage":
        cmd_stage(a)
    else:
        cmd_inspect(a)


if __name__ == "__main__":
    main()
