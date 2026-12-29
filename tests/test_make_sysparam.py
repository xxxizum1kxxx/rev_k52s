"""Firmware-free unit tests for tools/make_sysparam.py."""
import pathlib
import re

import make_sysparam as msp
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_specs_match_fremulator_sysparam_probe():
    log = (ROOT / "notes" / "fremulator_sysparam_all.txt").read_text(encoding="utf-8")
    probed: dict[str, int] = {}
    rx = re.compile(r"^OK\s+\d+\s+(\S+)\s+argc=(\d+)\s+")
    for line in log.splitlines():
        m = rx.match(line)
        if m:
            probed[m.group(1)] = int(m.group(2))
    assert len(probed) == 93
    assert set(msp.SPECS) == set(probed)
    for key, argc in probed.items():
        assert msp.SPECS[key].argc == argc, f"argc mismatch for {key}: {msp.SPECS[key].argc} vs {argc}"


def test_parse_sysparam_rules_and_errors():
    # Spaces/CR/LF ignored outside [KEY], negative ints allowed, '#' stops parsing.
    raw = b"  [ENABLE_RELEASE_LAP_TIME_DISPLAY] 1 @\r\n  [LV_MODE] 1 , -2 @\n # [UNKNOWN]1@"
    entries, errors, warnings = msp.parse_sysparam(raw)
    assert errors == []
    assert entries == [("ENABLE_RELEASE_LAP_TIME_DISPLAY", ["1"]), ("LV_MODE", ["1", "-2"])]
    assert warnings == []

    # Spaces inside [KEY] are preserved by SysParam_load and therefore rejected as unknown.
    _e, errs_sp, _w = msp.parse_sysparam(b"[ ENABLE_RELEASE_LAP_TIME_DISPLAY ]1@#")
    assert any("unknown key" in e for e in errs_sp)

    # Zero-arg key emits cleanly with no values.
    entries0, errs0, warns0 = msp.parse_sysparam(b"[STOREGEN]@#")
    assert errs0 == []
    assert entries0 == [("STOREGEN", [])]
    assert any("dump" in w for w in warns0)

    # Over-length file (> 0x400), missing '@', bad integer, wrong arity, NUL byte.
    _, errs_len, _ = msp.parse_sysparam(b" " * 0x401 + b"[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@#")
    assert any("0x400" in e for e in errs_len)

    _, errs_at, _ = msp.parse_sysparam(b"[ENABLE_RELEASE_LAP_TIME_DISPLAY]1")
    assert any("missing '@'" in e for e in errs_at)

    _, errs_int, _ = msp.parse_sysparam(b"[ENABLE_RELEASE_LAP_TIME_DISPLAY]abc@#")
    assert any("not a decimal integer" in e for e in errs_int)

    _, errs_arity, _ = msp.parse_sysparam(b"[FORCE_HW_DPC]1@#")
    assert any("expects 2 arg(s), got 1" in e for e in errs_arity)

    _, errs_nul, _ = msp.parse_sysparam(b"[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@#\x00")
    assert any("NUL" in e for e in errs_nul)

    # Missing '#' only warns; STORECPU 0 warns about master dump flag +0x002.
    _, errs_w, warns_w = msp.parse_sysparam(b"[STORECPU]0@")
    assert errs_w == []
    assert any("no '#'" in w for w in warns_w)
    assert any("+0x002=1" in w for w in warns_w)

    # Shared-offset and duplicate-key warnings.
    _, errs_dup, warns_dup = msp.parse_sysparam(
        b"[FORCE_LEXP_DPC]1@[FORCE_EX_DPC]1@[FORCENR]1@[FORCENR]0@#"
    )
    assert errs_dup == []
    assert any("share an object flag" in w for w in warns_dup)
    assert any("duplicate key [FORCENR]" in w for w in warns_dup)


def test_build_guards_and_repo_laptime_preset(tmp_path):
    with pytest.raises(SystemExit, match="--allow-dangerous"):
        msp.build_sysparam([("DAC_DEBUG_MODE_BREAK", [1])])
    raw = msp.build_sysparam([("DAC_DEBUG_MODE_BREAK", [1])], allow_dangerous=True)
    assert b"[DAC_DEBUG_MODE_BREAK]1@" in raw

    with pytest.raises(SystemExit, match="requires 19 arg"):
        msp.build_sysparam([("PM_PARAM", [1])], allow_dangerous=True)

    # Write + check roundtrip.
    msp.main(["write", str(tmp_path), "--preset", "laptime"])
    out_file = tmp_path / "SYSPARAM.TXT"
    assert out_file.exists()
    msp.main(["check", str(out_file)])

    # Repo preset passes validation.
    repo_preset = ROOT / "sdcard" / "sysparam-laptime" / "SYSPARAM.TXT"
    entries, errors, warnings = msp.parse_sysparam(repo_preset.read_bytes())
    assert errors == []
    assert warnings == []
    assert entries == [("ENABLE_RELEASE_LAP_TIME_DISPLAY", ["1"])]


def test_all_safe_presets_build_cleanly():
    assert len(msp.PRESETS) >= 11
    for name, items in msp.PRESETS.items():
        raw = msp.build_sysparam(items, allow_dangerous=False)
        _entries, errors, _warnings = msp.parse_sysparam(raw)
        assert errors == [], f"preset {name} failed validation: {errors}"


def test_unterminated_entry_before_next_key_is_not_silently_dropped():
    _, errors, _ = msp.parse_sysparam(b"[LV_MODE]1,2[STOREGEN]@#")
    assert any("missing '@'" in err for err in errors)
    with pytest.raises(SystemExit, match="signed 32-bit"):
        msp.build_sysparam([("LV_MODE", [1, 2**31])])
