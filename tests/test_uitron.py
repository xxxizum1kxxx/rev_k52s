"""Cross-check the kernel trace against ROM data independently of the FR emulator."""
from __future__ import annotations

import csv
import re
import struct
from collections import Counter
from pathlib import Path

import pytest

from tools.callers import BASE, IMG, find_callers

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FIXTURES = TOOLS / "fremu" / "fixtures"


def read_rows(filename: str) -> list[dict[str, str]]:
    with (FIXTURES / filename).open(encoding="ascii") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def service_map() -> dict[int, int]:
    rows = read_rows("uitron.tsv")
    names = {}
    for line in (TOOLS / "names.tsv").read_text(encoding="utf-8").splitlines():
        addr, name, *_ = line.split("\t")
        if name.startswith("uitron_kern_"):
            names[addr] = name.removeprefix("uitron_kern_")
    assert len(names) == len(rows) == 50
    assert names == {row["entry"]: row["role"] for row in rows}
    services = {}
    for row in rows:
        for token in row["int40_sites"].split(","):
            site = int(token, 16)
            assert site % 2 == 0 and site not in services
            services[site] = int(row["entry"], 16)
    assert len(services) == 110
    return services


def test_service_and_task_fixtures():
    assert len(set(service_map().values())) == 50
    tasks = read_rows("tasks.tsv")
    assert [int(task["id"]) for task in tasks] == list(range(2, 62))
    assert sum(int(task["stack_bytes"]) for task in tasks) == 271360
    assert sum(task["entry"] == "101f523e" for task in tasks) == 36
    for task in tasks:
        for field in ("mbx", "handler", "handler_delta"):
            assert (task[field] != "-") == (task["entry"] == "101f523e")
    extra = read_rows("service-tasks.tsv")
    assert [int(task["id"]) for task in extra] == list(range(62, 72))
    assert sum(int(task["stack_bytes"]) for task in extra) == 51200


def test_pool_8_trace_fits_after_reservation():
    requests = read_rows("usb-pool.tsv")
    assert len(requests) == 45
    assert sum(int(req["requested_bytes"]) for req in requests) == 68328
    cursor = 0x6A02F900
    for req in requests:
        cursor -= (int(req["requested_bytes"]) + 255) & ~255
        assert cursor == int(req["address"], 16)
    assert cursor - 0x6A017200 == 0x5700


@pytest.fixture(scope="module")
def rom() -> bytes:
    if not IMG.is_file():
        pytest.skip("requires local 1.07 FR80 image")
    return IMG.read_bytes()


def test_trap_encodings_and_vectors(rom):
    # Match R12 and the observed argument setup instructions. Looking for 1F40
    # anywhere after an LDI:32 also matches two LDI:20 immediate fields.
    pattern = rb"\x9f\x8c(\x10\x0f..)(\x97\xa4|\xa2\xb8\x8b\x84)?\x1f\x40"
    sites = [m for m in re.finditer(pattern, rom, re.DOTALL) if m.start() % 2 == 0]
    assert Counter(m[2] for m in sites) == {None: 102, b"\x97\xa4": 7, b"\xa2\xb8\x8b\x84": 1}
    assert {BASE + m.end() - 2: int.from_bytes(m[1], "big") for m in sites} == service_map()
    for site in (0x1025C336, 0x1045E8B2):
        assert rom[site - BASE - 2:site - BASE + 2] == b"\x9b\x06\x1f\x40"
    assert Counter(m.start() % 2 for m in re.finditer(rb"\x1f\x40", rom)) == {0: 168, 1: 192}
    vectors = struct.unpack_from(">256I", rom, 0x1C00)[::-1]
    assert len(set(vectors)) == 51 and vectors.count(0x100FA348) == 206
    assert vectors[0] == 0x100F04AE and vectors[0x18] == 0x100F251A
    assert vectors[0x3F:0x41] == (0x100F8EE4, 0x100F9442)
    for vector in range(0x10, 0x3E):
        if vector != 0x18:
            assert vectors[vector] == 0x1069FEC0 + (vector - 0x10) * 0x28


def test_task_callers_and_virtual_slots(rom):
    # Return PC skips the optional delay slot. Vtable pointers alone do not count.
    returns = {}
    for target, count, relative in (
        (0x101F4B20, 28, 0), (0x101F4B40, 28, 0), (0x101F4B78, 28, 0), (0x101F4B9C, 19, 0),
        (0x101F4C3C, 10, 0), (0x101F4C5C, 10, 1), (0x101F57E8, 79, 0), (0x101F5844, 78, 0),
        (0x101F596A, 0, 1), (0x101F5678, 54, 0), (0x101F5500, 62, 0), (0x101F5510, 184, 0),
    ):
        pointers, rel = find_callers(rom, target)
        assert len(rel) == relative
        return_pcs = set()
        for token in pointers:
            offset = int(token, 16) - BASE
            if rom[offset - 2:offset] != b"\x9f\x8c":
                continue
            call = rom[offset + 4:offset + 6]
            assert call in (b"\x97\x1c", b"\x9f\x1c")
            return_pcs.add(BASE + offset + (8 if call[0] == 0x9F else 6))
        assert len(return_pcs) == count
        returns[target] = return_pcs

    for task in read_rows("tasks.tsv") + read_rows("service-tasks.tsv"):
        assert int(task["create_rp"], 16) in returns[0x101F57E8]
        assert int(task["start_rp"], 16) in returns[0x101F5844]
        table = int(task["vtable"], 16) - BASE
        for slot, delta, method in ((16, "this_delta", "entry"), (24, "handler_delta", "handler")):
            if task.get(method, "-") != "-":
                expected = (int(task[delta]), 0, int(task[method], 16))
                assert struct.unpack_from(">hHI", rom, table + slot) == expected


def test_all_direct_pool_8_requests_executed(rom):
    # R6 is the zero-based manager slot. A CALL:D loads #7 in its delay slot.
    pattern = bytes.fromhex("9f8c 101f52b4 9f1c c076")
    returns = {BASE + m.end() for m in re.finditer(re.escape(pattern), rom) if m.start() % 2 == 0}
    assert len(returns) == 15
    assert {int(req["alloc_rp"], 16) for req in read_rows("usb-pool.tsv")} == returns
    pointers, relative = find_callers(rom, 0x101F52B4)
    assert len(pointers) == 106 and not relative
