import pathlib

import make_autorun as mar
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent

AUTORUN_HELLO = ROOT / "sdcard" / "autorun-hello" / "AUTORUN.541"
PROBE_TXT = ROOT / "notes" / "fremulator_autorun_probe.txt"


def test_keywords_match_probe_output():
    probe_kws = []
    for line in PROBE_TXT.read_text(encoding="ascii").splitlines():
        if line.startswith("KW "):
            parts = line.split()
            probe_kws.append((int(parts[1]), parts[3], int(parts[5], 16)))
    assert len(probe_kws) == 25
    assert [(idx, kw, va) for idx, kw, va, _risk, _note in mar.KEYWORDS] == probe_kws


def test_build_and_parse_hello_preset():
    data = mar.build_autorun(mar.PRESETS["hello"])
    assert data.endswith(b"\r\n")
    assert b"\n" not in data.replace(b"\r\n", b"")
    parsed, errors, warnings = mar.parse_autorun(data)
    assert errors == []
    assert warnings == []
    tokens = [p["token"] for p in parsed]
    assert tokens == ["ALLCLR", "PRINT", "PRINT", "FILEOUT", "WAIT", "END"]


def test_parse_rejects_lf_and_oversized_file():
    _p, errs, _w = mar.parse_autorun(b"ALLCLR\nEND\n")
    assert any("CRLF" in e for e in errs)

    big = b"ALLCLR\r\n" * 3000
    _p, errs, _w = mar.parse_autorun(big)
    assert any("exceeds firmware limit" in e for e in errs)

    long_line = (b'PRINT "' + b"A" * 170 + b'"\r\n')
    _p, errs, _w = mar.parse_autorun(long_line)
    assert any("length" in e for e in errs)


def test_parse_warns_on_bare_cls_and_unknown_keyword():
    _p, errs, warns = mar.parse_autorun(b"CLS\r\nNO_SUCH_CMD\r\nEND\r\n")
    assert errs == []
    assert any("CLS" in w for w in warns)
    assert any("NO_SUCH_CMD" in w for w in warns)


def test_committed_hello_script_valid():
    data = AUTORUN_HELLO.read_bytes()
    _p, errs, warns = mar.parse_autorun(data)
    assert errs == []
    assert warns == []
    if mar.DEC_FW.exists() and mar.FREMU_DIR.is_dir():
        rc, out = mar.emulate_autorun(AUTORUN_HELLO)
        assert rc == 0, out
        assert out.startswith("OK "), out
        assert "K-5 IIs AUTORUN OK" in out
    else:
        pytest.skip("firmware not imported locally")


def test_fremu_handshake_and_hook_poc():
    import subprocess

    if not (mar.DEC_FW.exists() and mar.FREMU_DIR.is_dir()):
        pytest.skip("firmware not imported locally")
    build_sh = str(ROOT / "tools" / "fremu" / "build.sh")

    r1 = subprocess.run(
        [build_sh, "--autorun", "--probe-handshake"], capture_output=True, text=True, check=False
    )
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert "mode2=2 mode0=0 -> rc=0x82" in r1.stdout
    assert "mode2=2 mode0=1 -> rc=0x00" in r1.stdout
    assert "PASS: handshake gate matrix verified" in r1.stdout

    r2 = subprocess.run([build_sh, "--hook-demo"], capture_output=True, text=True, check=False)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert 'ret=541 (0x21D) buf="ML-POC:541"' in r2.stdout
    assert "PASS: in-memory FR80 trampoline hook" in r2.stdout


def test_fremu_osd_bodycpu_and_boot_probe(tmp_path):
    import subprocess

    body_fw = ROOT / "fw" / "bodycpu_fr.bin"
    if not (mar.DEC_FW.exists() and body_fw.exists() and mar.FREMU_DIR.is_dir()):
        pytest.skip("firmware not imported locally")
    build_sh = str(ROOT / "tools" / "fremu" / "build.sh")

    out_png = tmp_path / "osd_poc.png"
    r1 = subprocess.run(
        [build_sh, "--osd-demo", "--out", str(out_png)], capture_output=True, text=True, check=False
    )
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert out_png.exists() and out_png.stat().st_size > 1000
    assert "PASS: real firmware osd_draw_string rendered HUD PNG" in r1.stdout

    r2 = subprocess.run([build_sh, "--body-cpu"], capture_output=True, text=True, check=False)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert 'magic="OIOSMUO"' in r2.stdout
    assert "bss_word=0x00000000" in r2.stdout
    assert "PASS: Body-CPU FR image verified" in r2.stdout

    r3 = subprocess.run([build_sh, "--boot-probe"], capture_output=True, text=True, check=False)
    assert r3.returncode == 0, r3.stdout + r3.stderr
    assert "tbr=0x10001C00" in r3.stdout
    assert "CS0@0x00000600=0x10000165" in r3.stdout
    assert "PASS: FR80 reset 0x100F04AE executed" in r3.stdout

    menu_dir = tmp_path / "ml_menu"
    r4 = subprocess.run(
        [build_sh, "--menu-demo", "--out-dir", str(menu_dir)], capture_output=True, text=True, check=False
    )
    assert r4.returncode == 0, r4.stdout + r4.stderr
    assert (menu_dir / "ml_menu_page0.png").exists()
    assert (menu_dir / "ml_menu_page1.png").exists()
    assert "PASS: symbolic FR80 ML OSD menu responded" in r4.stdout


def test_reject_nul_and_missing_final_crlf():
    for raw in (b"END", b"END\x00\r\n"):
        assert mar.parse_autorun(raw)[1]
