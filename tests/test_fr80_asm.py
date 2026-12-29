"""Unit tests for tools/fr80_asm.py (100% synthetic)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import fr80_asm as asm  # noqa: E402


def test_core_encodings_match_fr80_spec() -> None:
    src = """
    .org 0x107CD000
    entry:
        ST RP, @-R15
        STM1 (R8,R9)
        LDI:8 #0x13, R5
        LDI:20 #0x00480, R6
        LDI:32 #dummy_fn, R12
        CALL:D @R12
        MOV R4, R8
        CMP #0x0, R8
        BEQ done
        ADDN #0x1, R8
        ADDN2 #-0x04, R15
        ADDSP #0x008
    done:
        LDM1 (R8,R9)
        LD @R15+, RP
        RET
    """
    bundle = asm.assemble(src, symbols={"dummy_fn": 0x104B73A2})
    raw = bytes.fromhex(bundle["bytes_hex"])
    assert bundle["org"] == "0x107CD000"
    assert raw[0:2] == bytes.fromhex("1781")  # ST RP, @-R15
    assert raw[2:4] == bytes.fromhex("8fc0")  # STM1 (R8,R9)
    assert raw[4:6] == bytes.fromhex("c135")  # LDI:8 #0x13, R5
    assert raw[6:10] == bytes.fromhex("9b060480")  # LDI:20 #0x480, R6
    assert raw[10:16] == bytes.fromhex("9f8c104b73a2")  # LDI:32 #dummy_fn, R12
    assert raw[16:18] == bytes.fromhex("9f1c")  # CALL:D @R12
    assert raw[18:20] == bytes.fromhex("8b48")  # MOV R4, R8
    assert raw[20:22] == bytes.fromhex("a808")  # CMP #0, R8
    assert raw[22:24] == bytes.fromhex("e203")  # BEQ done (+6 bytes -> disp=3)
    assert raw[24:26] == bytes.fromhex("a018")  # ADDN #1, R8
    assert raw[26:28] == bytes.fromhex("a1cf")  # ADDN2 #-4, R15
    assert raw[28:30] == bytes.fromhex("a302")  # ADDSP #8
    assert raw[30:32] == bytes.fromhex("8d03")  # LDM1 (R8,R9)
    assert raw[32:34] == bytes.fromhex("0781")  # LD @R15+, RP
    assert raw[34:36] == bytes.fromhex("9720")  # RET


def test_load_stubs_and_data_directives(tmp_path: Path) -> None:
    hdr = tmp_path / "stubs.h"
    hdr.write_text('NSTUB(0x1048354A, osd_draw_string)\nNSTUB(0x106EEA1A, sprintf)\n')
    syms = asm.load_symbols_from_stubs(hdr)
    assert syms["osd_draw_string"] == 0x1048354A
    bundle = asm.assemble(
        """
        .org 0x107CD100
        .asciz "HI"
        .align 4
        .word osd_draw_string
        """,
        symbols=syms,
    )
    assert bundle["bytes_hex"] == "484900001048354a"


def test_backward_branch_and_errors() -> None:
    bundle = asm.assemble(
        """
        .org 0x107CD000
        loop:
            NOP
            BRA loop
        """
    )
    # pc=0x107CD002, tgt=0x107CD000 -> disp = (0 - 4) >> 1 = -2 = 0xFE
    assert bundle["bytes_hex"] == "9fa0e0fe"

    with pytest.raises(asm.AsmError):
        asm.assemble(".org 0x107CD000\nLDI:32 #missing_sym, R12\n")
    with pytest.raises(asm.AsmError):
        asm.assemble(".org 0x107CD000\nLDI:8 #0x1FF, R4\n")


def test_final_bugfix_mnemonics_match_fr80_spec() -> None:
    bundle = asm.assemble(
        """
        .org 0x107D2000
        MOV MDL, R12
        SUBN R11, R12
        MUL R12, R10
        ASR #12, R12
        LSL2 #6, R5
        LDUB @(R14, 0x0F), R0
        """
    )
    raw = bytes.fromhex(bundle["bytes_hex"])
    assert raw[0:2] == bytes.fromhex("b75c")  # MOV MDL, R12
    assert raw[2:4] == bytes.fromhex("aebc")  # SUBN R11, R12
    assert raw[4:6] == bytes.fromhex("afca")  # MUL R12, R10
    assert raw[6:8] == bytes.fromhex("b8cc")  # ASR #12, R12
    assert raw[8:10] == bytes.fromhex("b565")  # LSL2 #6, R5
    assert raw[10:12] == bytes.fromhex("60f0")  # LDUB @(R14, 0x0F), R0


@pytest.mark.parametrize("source", [
    "NOP R0", "LD R1", "ADD R0, R1, R2", "MOV R0,",
    "LD @(R15,0x40),R0", "CALL 3", "CALL:D 3", "BRA 3",
    ".align 0", ".align -4", "again: NOP\nagain: RET", ".byte 0\nNOP",
])
def test_reject_silent_encoding_errors(source):
    with pytest.raises(asm.AsmError, match="Line"):
        asm.assemble(source)
    assert asm.assemble("LD @(R15,0x3C),R0")["bytes_hex"] == "03f0"


def test_all_shipped_sources_and_film_table_match_cli():
    import struct

    from mods import common, filmsim

    syms = asm.load_symbols_from_stubs(common.STUBS_H)
    assert syms == asm.load_symbols_from_tsv(common.ROOT / "tools" / "names.tsv")
    sources = [*(common.ROOT / "mods").rglob("*.s"), *(common.ROOT / "tools" / "fremu").glob("*.s")]
    assert len(sources) == 6
    for path in sources:
        bundle = asm.assemble(path.read_text(), syms)
        raw = bytes.fromhex(bundle["bytes_hex"])
        assert len(raw) == bundle["size"] > 0
        if path != filmsim.FILMSIM_ASM:
            continue
        start = int(bundle["labels"]["film_table"], 16) - int(bundle["org"], 16)
        assert raw[start:start + 7] == b"NATIVE\0"
        for profile in filmsim.list_film_profiles():
            off = start + profile["id"] * 48
            assert raw[off:off + 20].rstrip(b"\0").decode("ascii") == profile["name"]
            assert struct.unpack_from(">9h", raw, off + 20) == profile["r_style"]
            assert raw[off + 38] == profile["mode_id"]
            sliders = profile["default_sliders"]
            fields = (
                "sat", "hue", "contrast", "sharp", "key", "sharp_mode", "hi_sh_en", "hi_cont", "sh_cont"
            )
            assert raw[off + 39:off + 48] == bytes(
                sliders[key] + (0 if key in ("sharp_mode", "hi_sh_en") else 4) for key in fields
            )
