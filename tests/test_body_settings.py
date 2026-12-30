"""Independent checks for the FR80 and Body settings fixture."""
from __future__ import annotations

import csv
import struct
from collections import defaultdict
from pathlib import Path

import pytest

from tools.callers import BASE, find_callers

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tools/fremu/fixtures/body-settings.tsv"
FR80 = ROOT / "fw/fwdc218b_dec.bin"
BODY = ROOT / "fw/bodycpu_fr.bin"


def fields() -> list[dict[str, str]]:
    with FIXTURE.open(encoding="ascii", newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def addresses(value: str) -> list[int]:
    return [] if value == "-" else [int(addr, 16) for addr in value.split(",")]


def test_settings_partition_and_effects():
    rows = fields()
    assert [int(row["id"], 16) for row in rows] == list(range(117))
    used = [0] * 76
    for row in rows:
        offset, mask = int(row["offset"]), int(row["mask"], 16)
        assert 0 <= offset < 76 and mask in {0xFF, 0xF0, 0x0F}
        assert not used[offset] & mask
        used[offset] |= mask
        for prefix in ("single", "bulk"):
            for addr in addresses(row[prefix + "_bytes"]):
                assert 0x34577 <= addr <= 0x3460B or 0x34667 <= addr <= 0x3466D or 0x34A02 <= addr <= 0x34A68
            flags = row[prefix + "_flags"]
            if flags != "-":
                for flag in flags.split(","):
                    addr, bits = (int(v, 16) for v in flag.split(":"))
                    assert 0x34629 <= addr <= 0x3463E and 0 < bits <= 255
    assert used == [255] * 76
    assert [i for i, r in enumerate(rows) if r["single_bytes"] == "-"] == [0x2E, 0x2F, 0x37, 0x70]
    assert [i for i, r in enumerate(rows) if r["single_bytes"] != r["bulk_bytes"]] == [2, 0x3A, 0x70]
    assert [i for i, r in enumerate(rows) if r["single_flags"] != r["bulk_flags"]] == [0x18, 0x69, 0x6A, 0x70]
    assert [int(r["offset"]) for r in rows[30:33]] == [23, 24, 25]


@pytest.mark.skipif(not FR80.is_file(), reason="requires the stock FR80 image")
def test_main_packing_and_direct_setting_callers():
    rom = FR80.read_bytes()
    sites: dict[int, set[int]] = defaultdict(set)
    for i, row in enumerate(fields()):
        offset, mask, shift = struct.unpack_from(">IBB", rom, 0x77FA84 + 8 * i)
        assert (offset, mask) == (int(row["offset"]), int(row["mask"], 16))
        assert shift == (4 if mask == 0xF0 else 0)
        for site in addresses(row["sender_ldi32"]):
            sites[site].add(i)

    imm, rel = find_callers(rom, 0x1049E8B4)
    assert not rel
    assert {int(addr, 16) - 2 for addr in imm} == sites.keys()
    assert len(sites) == 48
    assert len(set().union(*sites.values())) == 35
    for site, ids in sites.items():
        p = site - BASE
        assert struct.unpack_from(">HIH", rom, p) == (0x9F8C, 0x1049E8B4, 0x9F1C)
        if site == 0x104B93F8:
            # This one moves R8 to R6. The switch supplies four different R8 literals.
            assert struct.unpack_from(">H", rom, p - 2)[0] == 0x8B86
            switch = struct.iter_unpack(">H", rom[0x4B93B4:0x4B93E0])
            assert {w >> 4 & 255 for w, in switch if w & 0xF00F == 0xC008} == ids == {15, 16, 17, 20}
        else:
            # LDI:8 #field,R6 immediately before the load or in the CALL:D delay slot.
            words = [struct.unpack_from(">H", rom, j)[0] for j in (p - 2, p + 8)]
            assert {w >> 4 & 255 for w in words if w & 0xF00F == 0xC006} == ids
            assert len(ids) == 1


@pytest.mark.skipif(not BODY.is_file(), reason="requires the Body FR image")
def test_body_dispatch_tables():
    rom = BODY.read_bytes()
    rx = struct.unpack_from(">256I", rom, 0xEFC04 - 0x80000)
    assert (rx[5], rx[6], rx[0x1E]) == (0xD7DBA, 0xD8530, 0xD8654)
    table = struct.unpack_from(">117I", rom, 0xF60D4 - 0x80000)
    assert table == tuple(int(row["handler"], 16) for row in fields())
    assert [i for i, p in enumerate(table) if struct.unpack_from(">H", rom, p - 0x80000)[0] == 0x9720] == [
        0x2E, 0x2F, 0x37, 0x70,
    ]
    assert struct.unpack_from(">6I", rom, 0xF62AC - 0x80000) == (
        0xD7DFA, 0xD7EEA, 0xD8022, 0xD80E2, 0xD8284, 0xD83EC,
    )
