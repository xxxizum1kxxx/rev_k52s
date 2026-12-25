"""Unit tests for FR80 analysis helpers (port_names, callers, gen_seeds, mkfunc) and doc links."""
import pathlib
import re
import struct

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

    for md in md_files:
        stripped = fence_re.sub("", md.read_text(encoding="utf-8"))
        for raw_target in link_re.findall(stripped):
            target = raw_target.strip()
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            rel_path = target.split("#", 1)[0]
            resolved = (md.parent / rel_path).resolve()
            assert resolved.exists(), f"broken link {raw_target!r} in {md.relative_to(ROOT)}"
