"""The optional overlays must own their SRAM before the stock allocator can use it."""
from __future__ import annotations

import struct

import pytest

from mods import common, filmsim, video

CHANGES = (0x6F1D6E, 0x6F1D8E, 0x6F1E06, 0x6F1E0A)
NEEDS_IMAGE = pytest.mark.skipif(not common.STOCK_DEC.is_file(), reason="requires local 1.07 image")


@pytest.fixture(scope="module")
def minimal() -> bytes:
    """A synthetic table is sufficient for the fail-closed checks without firmware."""
    buf = bytearray(0x6F1E10)
    for idx, size, base in ((6, 0x1800, 0x6A015800), (7, 0x19000, 0x6A017000)):
        struct.pack_into(">I", buf, 0x6F1D50 + 4 * idx, size)
        struct.pack_into(">I", buf, 0x6F1D70 + 4 * idx, base)
        struct.pack_into(">4I", buf, 0x6F1D90 + 16 * idx, 0, size, base, 0x100)
    return bytes(buf)


def check_layout(buf):
    assert struct.unpack_from(">I", buf, 0x6F1D6C) == (0x18E00,)
    assert struct.unpack_from(">I", buf, 0x6F1D8C) == (0x6A017200,)
    assert struct.unpack_from(">4I", buf, 0x6F1E00) == (0, 0x18E00, 0x6A017200, 0x100)


def test_reserve_once_or_reject_partial_layout(minimal):
    buf = bytearray(minimal)
    notes = []
    assert common.reserve_module_sram(buf, minimal, notes) == [(i, i + 1) for i in CHANGES]
    check_layout(buf)
    assert common.reserve_module_sram(buf, minimal, notes) == []
    assert len(notes) == 1
    assert common.diff_offsets(minimal, buf) == list(CHANGES)
    for mask in range(1, 15):
        mixed = bytearray(minimal)
        for bit, offset in enumerate(CHANGES):
            if mask & (1 << bit):
                mixed[offset] = buf[offset]
        before = bytes(mixed)
        with pytest.raises(SystemExit, match="Partial or conflicting"):
            common.reserve_module_sram(mixed, minimal, notes)
        assert mixed == before and len(notes) == 1


def test_bad_stock_or_truncated_table_does_not_write(minimal):
    for off in (0x6F1D50, *CHANGES, 0x6F1E0E, 0x6F1DFE):
        buf = bytearray(minimal)
        buf[off] ^= 1
        before = bytes(buf)
        with pytest.raises(SystemExit, match="SRAM pool"):
            common.reserve_module_sram(buf, before, [])
        assert buf == before
    truncated = minimal[:-1]
    with pytest.raises(SystemExit, match="Truncated"):
        common.reserve_module_sram(bytearray(minimal), truncated, [])


@NEEDS_IMAGE
def test_reservation_follows_first_module_in_either_order():
    stock = common.STOCK_DEC.read_bytes()
    first, second = filmsim.apply_filmsim_module, video.apply_video_module
    results = []
    for one, two in ((first, second), (second, first)):
        buf = bytearray(stock)
        a = one(buf, stock)
        check_layout(buf)
        b = two(buf, stock)
        check_layout(buf)
        common.verify_disjoint_artifacts([a, b])
        for offset in CHANGES:
            assert (offset, offset + 1) in a.ranges
            assert not any(lo <= offset < hi for lo, hi in b.ranges)
        diffs = common.verify_whitelist_and_protected(
            label="filmsim+video", stock_dec=stock, patched_dec=buf, whitelist=a.ranges + b.ranges
        )
        assert tuple(i for i in diffs if 0x6F1D50 <= i < 0x6F1E10) == CHANGES
        assert struct.unpack_from(">I", buf, 0xF04B0) == (0x6A017000,)
        results.append(buf)
    assert results[0] == results[1]


@NEEDS_IMAGE
@pytest.mark.parametrize("install", [filmsim.apply_filmsim_module, video.apply_video_module])
def test_bad_reservation_aborts_before_module_install(install):
    stock = common.STOCK_DEC.read_bytes()
    buf = bytearray(stock)
    buf[0x6F1E06] = 0x8E
    before = bytes(buf)
    with pytest.raises(SystemExit, match="Partial or conflicting"):
        install(buf, stock)
    assert buf == before
