"""Unit tests for FR80 analysis helpers (port_names, callers, gen_seeds, mkfunc) and doc links."""
import pathlib
import re
import struct
from urllib.parse import unquote

import callers
import gen_seeds
import mkfunc
import port_names

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _call_rel11(src_off: int, dst_off: int, delay: bool = False) -> bytes:
    disp = (dst_off - (src_off + 2)) // 2
    assert -0x400 <= disp < 0x400
    opcode = (0xD800 if delay else 0xD000) | (disp & 0x7FF)
    return struct.pack(">H", opcode)


def test_fr80_seed_caller_and_prologue_helpers():
    # Layout in synthetic 0x400-byte image mapped at 0x10000000:
    #   0x010: RET (97 20)
    #   0x012: fn_target prologue ST RP,@-R15 (17 81), body, RET:D (9F 20) + NOP (9F A0)
    #   0x040: caller using LDI:32 #0x10000012, R4 (9F 84 10 00 00 12) + CALL @R4 (97 14)
    #   0x060: caller using relative CALL to 0x10000012
    img = bytearray(b"\x9f\xa0" * 0x200)
    img[0x010:0x012] = b"\x97\x20"
    img[0x012:0x014] = b"\x17\x81"
    img[0x014:0x018] = b"\x8b\x04\x9f\x20"
    img[0x018:0x01A] = b"\x9f\xa0"  # delay slot of RET:D
    img[0x01A:0x01C] = b"\x8f\x10"  # second function prologue (ENTER) right after RET:D

    target = gen_seeds.BASE + 0x012
    img[0x040:0x048] = b"\x9f\x84" + struct.pack(">I", target) + b"\x97\x14"
    img[0x060:0x062] = _call_rel11(0x060, 0x012)

    data = bytes(img)
    assert gen_seeds.extract_seeds(data) == [target]

    imm, rel = callers.find_callers(data, target)
    assert imm == [hex(callers.BASE + 0x042)]
    assert rel == [hex(callers.BASE + 0x060)]

    assert mkfunc.find_start(data, mkfunc.BASE + 0x016) == target
    assert mkfunc.find_start(data, mkfunc.BASE + 0x020) == mkfunc.BASE + 0x01A


def test_adjacent_ldi_and_saved_register_prologues():
    # A second LDI:32 immediately follows a data pointer load. Its initial
    # 9F must still be visible when checking for a CALL using the same register.
    code = bytes.fromhex("9f84 12345678 9f8c 10000020 9f1c 9fa0")
    image = bytearray(code.ljust(64, b"\xff"))
    for end in ("9720", "9f20 9fa0", "9720 0000", "9f20 0708 0000"):
        for saved in range(4, 9):
            before = bytes.fromhex(end)
            image[0x20 - len(before):0x20] = before
            image[0x20:0x26] = bytes([0x17, saved]) + bytes.fromhex("1781 0f04")
            assert gen_seeds.extract_seeds(bytes(image)) == [0x10000020]
            assert mkfunc.find_start(image, 0x10000026) == 0x10000020
    image[0x22:0x24] = bytes.fromhex("9fa0")
    assert not gen_seeds.extract_seeds(bytes(image))
    image[0x22:0x24] = bytes.fromhex("1781")
    image[13] = 0x14  # Different register.
    assert not gen_seeds.extract_seeds(bytes(image))


def test_stock_body_ipc_callers_match_symbols_and_seeds():
    import fr80_asm
    import pytest

    if not callers.IMG.is_file():
        pytest.skip("fw/fwdc218b_dec.bin not present")
    image = callers.IMG.read_bytes()
    symbols = fr80_asm.load_symbols_from_tsv(ROOT / "tools/names.tsv")
    imm, rel = callers.find_callers(image, symbols["body_ipc_send"])
    assert (len(imm), len(rel)) == (61, 40)
    expected = {addr for name, addr in symbols.items() if name.startswith(("body_ipc_cmd_", "body_ipc_af_"))}
    assert len(expected) == 101
    assert {mkfunc.find_start(image, int(s, 16)) for s in imm + rel} == expected
    seeds = (ROOT / "notes/seed_functions.txt").read_text().splitlines()
    assert gen_seeds.extract_seeds(image) == [int(s, 16) for s in seeds]


def test_port_names_matches_shifted_functions_and_cross_checks_pointers(tmp_path):
    # Build two synthetic 4 KB FR80 images where functions shift by +0x120 in DST.
    src = bytearray(b"\xff" * 0x1000)
    dst = bytearray(b"\xff" * 0x1000)
    shift = 0x120

    def place_fn_a(buf: bytearray, off_a: int, off_b: int):
        # ST RP,@-R15 ; LDI:32 #fn_b,R4 ; CALL rel11(fn_b) ; LDI:20 #0x12345,R5 ; RET:D ; NOP
        code = bytearray()
        code += b"\x17\x81"
        code += b"\x9f\x84" + struct.pack(">I", port_names.BASE + off_b)
        code += _call_rel11(off_a + len(code), off_b)
        code += b"\x9b\x51\x23\x45"
        code += b"\x9f\x20\x9f\xa0"
        buf[off_a:off_a + len(code)] = code

    def place_fn_b(buf: bytearray, off_b: int):
        # ENTER #0x10 ; MOV R4,R5 ; ADD #1,R5 ; LEAVE ; RET
        code = b"\x0f\x04\x8b\x45\xa4\x15\x9f\x90\x97\x20"
        buf[off_b:off_b + len(code)] = code

    place_fn_a(src, 0x100, 0x200)
    place_fn_b(src, 0x200)

    place_fn_a(dst, 0x100 + shift, 0x200 + shift)
    place_fn_b(dst, 0x200 + shift)

    src_p = tmp_path / "src.bin"
    dst_p = tmp_path / "dst.bin"
    names_p = tmp_path / "names.tsv"
    out_p = tmp_path / "out.tsv"
    src_p.write_bytes(src)
    dst_p.write_bytes(dst)
    names_p.write_text("10000100\tfn_a\n10000200\tfn_b\n", encoding="utf-8")

    port_names.main(str(src_p), str(dst_p), str(names_p), str(out_p))
    rows = [
        line.split("\t")
        for line in out_p.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert rows[0][:3] == [f"{port_names.BASE + 0x100 + shift:08x}", "fn_a", "10000100"]
    assert rows[0][5] == "1/1"  # LDI:32 pointer to fn_b cross-checked!
    assert rows[1][:3] == [f"{port_names.BASE + 0x200 + shift:08x}", "fn_b", "10000200"]


def test_port_names_treats_table_bytes_as_literal_data(tmp_path):
    src, dst, names, out = (tmp_path / n for n in ("a.bin", "b.bin", "a.tsv", "b.tsv"))
    # If the first halfword were decoded as RET, both locations would match.
    src.write_bytes(bytes.fromhex("9720 9f8c 1000 0000"))
    dst.write_bytes(bytes.fromhex("9720 9f8c 1000 0004") + src.read_bytes())
    names.write_text("10000000\tcolors\tdata\n")
    port_names.main(src, dst, names, out)
    assert "10000008\tcolors\t10000000\tbytes\t8\t0/0" in out.read_text()


def test_port_byte_tables_across_alignment_and_keep_type(tmp_path):
    src, dst, names, out, reverse = (tmp_path / n for n in ("a.bin", "b.bin", "a.tsv", "b.tsv", "back.tsv"))
    block = bytes.fromhex("9720 9f8c 1000 0000") + bytes(range(40))
    src.write_bytes(b"\x00\x00" + block)
    dst.write_bytes(b"\x00" + block)
    names.write_text("10000002\tcolors\tdata\n")
    port_names.main(src, dst, names, out)
    assert "10000001\tcolors\t10000002\tbytes\t48\t0/0\tdata\n" in out.read_text()
    port_names.main(dst, src, out, reverse)
    assert "10000002\tcolors\t10000001\tbytes\t48\t0/0\tdata\n" in reverse.read_text()
    assert port_names.find_all(b"aa", b"baaaa", data=True) == [1, 2, 3]


def test_port_odd_table_with_one_changed_halfword(tmp_path):
    src, dst, names, out = (tmp_path / n for n in ("a.bin", "b.bin", "a.tsv", "b.tsv"))
    anchor = bytes.fromhex("1781 9720")
    table = bytes(range(15))
    src.write_bytes(anchor + table)
    dst.write_bytes(anchor + b"\x00" + table[:8] + b"\x88" + table[9:] + b"\xff")
    names.write_text("10000000\tanchor\n10000004\tcolors\tdata\n")
    port_names.main(src, dst, names, out)
    assert "10000005\tcolors\t10000004\tdelta+score0.88\t15\t0/0\tdata" in out.read_text()


def _markdown_anchors(text: str) -> set[str]:
    """GitHub-style fragments for the ATX headings used in these notes."""
    ids: set[str] = set()
    for title in re.findall(r"^#{1,6}[ \t]+(.+)$", text, flags=re.MULTILINE):
        label = re.sub(r"\[([^\]]*)\]\([^)]+\)", r"\1", title)
        base = re.sub(r"[^\w -]", "", label.strip().lower()).replace(" ", "-")
        name = base
        suffix = 0
        while name in ids:
            suffix += 1
            name = f"{base}-{suffix}"
        ids.add(name)
    ids.update(re.findall(r"""<a\s+(?:id|name)=["']([^"']+)["']""", text))
    return ids


def test_all_markdown_relative_links_and_bilingual_pairs_exist():
    md_files = [
        *ROOT.glob("README*.md"),
        *(ROOT / "docs").rglob("*.md"),
        *(ROOT / "notes").glob("*.md"),
    ]
    assert len(md_files) >= 30

    # Verify every English *.md has a paired *.zh-CN.md and vice versa
    for md in md_files:
        if md.name.endswith(".zh-CN.md"):
            en_pair = md.with_name(md.name.removesuffix(".zh-CN.md") + ".md")
            assert en_pair.is_file(), f"missing English counterpart for {md.relative_to(ROOT)}"
        else:
            zh_pair = md.with_name(md.stem + ".zh-CN.md")
            assert zh_pair.is_file(), f"missing zh-CN counterpart for {md.relative_to(ROOT)}"

    fence_re = re.compile(r"```.*?```", re.DOTALL)
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    anchors: dict[pathlib.Path, set[str]] = {}

    for md in md_files:
        stripped = fence_re.sub("", md.read_text(encoding="utf-8"))
        for raw_target in link_re.findall(stripped):
            target = raw_target.strip()
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            rel_path, _, fragment = target.partition("#")
            resolved = (md.parent / unquote(rel_path)).resolve() if rel_path else md.resolve()
            assert resolved.exists(), f"broken link {raw_target!r} in {md.relative_to(ROOT)}"
            if fragment and resolved.suffix == ".md":
                if resolved not in anchors:
                    page = fence_re.sub("", resolved.read_text(encoding="utf-8"))
                    anchors[resolved] = _markdown_anchors(page)
                assert unquote(fragment) in anchors[resolved], (
                    f"bad section {raw_target!r} in {md.relative_to(ROOT)}"
                )


def test_bilingual_indexes_follow_symbol_tables_and_notes():
    import fr80_asm

    counts = [
        len(set(fr80_asm.load_symbols_from_tsv(ROOT / path).values()))
        for path in ("tools/names.tsv", "notes/bodycpu-names.tsv", "notes/subcpu-names.tsv")
    ]
    notes = [p for p in (ROOT / "notes").glob("*.md")
             if not p.name.startswith("README") and not p.name.endswith(".zh-CN.md")]
    for suffix in (".md", ".zh-CN.md"):
        readme = (ROOT / f"README{suffix}").read_text(encoding="utf-8")
        roadmap = (ROOT / f"docs/re/roadmap{suffix}").read_text(encoding="utf-8")
        index = (ROOT / f"notes/README{suffix}").read_text(encoding="utf-8")
        for text in (readme, roadmap):
            assert all(f"`{count}`" in text for count in counts)
            assert re.search(rf"\b{sum(counts)}\b", text)
        assert f"**{counts[0]}**" in index and f"**{sum(counts)}**" in index
        label = "篇双语逆向笔记" if suffix == ".zh-CN.md" else "bilingual analysis notes"
        assert f"{len(notes)} {label}" in readme
        for note in notes:
            assert f"({note.stem}{suffix})" in index


def test_bilingual_firmware_audit_matches_catalog():
    from inspect_imx071_modes import CONFIRMED_BUGS

    issues = {issue["id"]: issue for issue in CONFIRMED_BUGS}
    addresses = re.compile(r"0x[0-9a-f]+", re.IGNORECASE)
    for suffix in (".md", ".zh-CN.md"):
        doc = ROOT / f"notes/firmware-bugs-and-audit{suffix}"
        seen = set()
        for line in doc.read_text(encoding="utf-8").splitlines():
            if not line.startswith("| **"):
                continue
            cells = [cell.strip().strip("*") for cell in line.split("|")]
            key = cells[1]
            if key not in issues:
                continue
            assert key not in seen
            seen.add(key)
            issue = issues[key]
            assert cells[2] == issue["cpu"].split("-")[0]
            if issue["severity"] != "FALSE_POSITIVE":
                assert cells[3] == issue["severity"]
            assert addresses.findall(cells[4]) == addresses.findall(issue["va"])
            assert issue["status"] in cells[5].replace("已修复", "FIXED")
        assert seen == set(issues)


def test_imports_outside_pytest():
    """Exercise package imports and file entry points without pytest's tools/ path."""
    import subprocess
    import sys

    check = """
from pathlib import Path
from tools import containing, dump_decomp, emulate_parse, firmware_setup, hw_test, make_debug_card, mkfunc
from mods import build_fw, common, filmsim
assert Path(hw_test.mdc.__file__).samefile(make_debug_card.__file__)
assert Path(common.pfw.__file__).samefile(firmware_setup.pentax_fw.__file__)
assert common.pfw is build_fw.pfw
assert common.TARGETS == firmware_setup.TARGETS
assert common.ROOT == Path.cwd()
"""
    for args in (
        ["-c", check],
        ["-m", "tools.hw_test", "steps"],
        ["tools/hw_test.py", "steps"],
        ["tools/firmware_setup.py", "info"],
        ["tools/containing.py", "--help"],
        ["tools/emulate_parse.py", "--help"],
        ["tools/dump_decomp.py", "--help"],
        ["tools/gh.py", "--help"],
        ["-m", "mods.build_fw", "modules"],
        ["mods/build_fw.py", "modules"],
    ):
        subprocess.run([sys.executable, "-E", *args], cwd=ROOT, check=True, capture_output=True)


def test_failed_ghidra_response_preserves_previous_dump(tmp_path, monkeypatch):
    import json
    import sys

    import dump_decomp
    import pytest

    monkeypatch.setattr(dump_decomp, "NOTES", tmp_path)
    monkeypatch.setattr(sys, "argv", ["dump_decomp.py", "sysparam", "switch_test"])
    first = tmp_path / "dec_sysparam.c"
    first.write_text("previous")
    responses = iter([{"decompiled": "one"}, {"error": "no program"}])
    monkeypatch.setattr(dump_decomp.gh, "get", lambda *a, **kw: json.dumps(next(responses)))
    with pytest.raises(SystemExit, match="no decompilation"):
        dump_decomp.main()
    assert first.read_text() == "previous"
    assert not (tmp_path / "dec_switch_test.c").exists()
    responses = iter([{"decompiled": "one"}, {"decompiled": "two"}])
    dump_decomp.main()
    assert first.read_text() == "one"
    assert (tmp_path / "dec_switch_test.c").read_text() == "two"


def test_analysis_helpers_handle_boundaries_and_absent_matches(tmp_path):
    import gh
    import pytest

    assert callers.find_callers(b"\x01", callers.BASE) == ([], [])
    assert not gen_seeds.extract_seeds(bytes.fromhex("9f841000000097"))
    assert mkfunc.find_start(bytes.fromhex("97201781"), mkfunc.BASE + 2) == mkfunc.BASE + 2
    assert mkfunc.find_start(b"", mkfunc.BASE + 100) is None
    assert gh.hex_address("0XABCD") == "abcd"
    with pytest.raises(ValueError):
        gh.hex_address("1234,5678")

    assert port_names.find_all(b"aa", b"baaaaa") == [2, 4]
    src, dst, names, out = (tmp_path / name for name in ("a.bin", "b.bin", "a.tsv", "b.tsv"))
    src.write_bytes(bytes.fromhex("17819720"))
    dst.write_bytes(bytes(4))
    names.write_text("10000000\talpha\n-\tpreviously_unmatched\n")
    port_names.main(src, dst, names, out)
    assert "-\talpha\t10000000\tnone(no anchors)" in out.read_text()
    assert "previously_unmatched" not in out.read_text()
    with pytest.raises(ValueError, match="Truncated"):
        port_names.tokens(bytes.fromhex("9f840000"), 0, 8)


def test_checked_in_seed_lists_and_symbol_tables():
    import fr80_asm

    for filename in ("seed_functions.txt", "k5-v116-seeds.txt"):
        entries = [int(v, 16) for v in (ROOT / "notes" / filename).read_text().splitlines()]
        assert entries == sorted(set(entries))
        assert all(gen_seeds.BASE <= v < gen_seeds.BASE + 0xAC0000 and not v % 2 for v in entries)
    mapped = fr80_asm.load_symbols_from_tsv(ROOT / "notes" / "k5-v116-names.tsv")
    assert "op_new" in mapped and "SysParam_load" not in mapped
    body = fr80_asm.load_symbols_from_tsv(ROOT / "notes" / "bodycpu-names.tsv")
    sub = fr80_asm.load_symbols_from_tsv(ROOT / "notes" / "subcpu-names.tsv")
    # The Body-CPU jumps to a copied RAM stub at reset. All other symbols are in ROM.
    assert body.pop("ram_boot_stub") == 0x3E30A
    assert all(0x80000 <= addr < 0x100000 for addr in body.values())
    assert sub and all(0 <= addr < 0x40000 for addr in sub.values())
