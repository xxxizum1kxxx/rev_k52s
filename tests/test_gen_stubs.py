from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import gen_stubs  # noqa: E402


def test_load_and_verify_real_names_tsv():
    names_path = ROOT / "tools" / "names.tsv"
    entries = gen_stubs.load_names(names_path)
    assert len(entries) >= 250, f"expected >= 250 symbols, got {len(entries)}"
    assert gen_stubs.verify_entries(entries, fw_bytes=None) == []

    # Check header matches generated output
    out_path = ROOT / "notes" / "k5iis_107_stubs.h"
    assert out_path.exists()
    expected = gen_stubs.render_header(entries)
    assert out_path.read_text(encoding="utf-8") == expected
    assert "NSTUB(0x1047E176, fwhdr_get_model_code)" in expected
    assert "NSTUB(0x101F5510, mutex_lock)" in expected
    assert "NSTUB_DATA(0x1078C364, isp_svd_gain_table)" in expected
    assert "NSTUB_DATA(0x106F1D90, uitron_mpl_region_table)" in expected
    assert "NSTUB_DATA(0x100FDFF0, uitron_pool_pointers)" in expected
    assert "NSTUB_DATA(0x100FE27C, boot_initializer_table)" in expected
    declared_data = {
        int(line.split("\t")[0], 16)
        for line in names_path.read_text(encoding="utf-8").splitlines()
        if line.endswith("\tdata")
    }
    assert entries.data == declared_data
    assert expected.count("\nNSTUB_DATA(") == len(declared_data)
    assert expected.count("\nNSTUB(") == len(entries) - len(declared_data)
    assert not entries.data.intersection(
        int(s, 16) for s in (ROOT / "notes/seed_functions.txt").read_text().splitlines()
    )


def test_verify_rejects_bad_entries(tmp_path: pathlib.Path):
    bad = [
        (0x10000001, "unaligned_fn"),
        (0x0FF00000, "below_base"),
        (0x107CD000, "in_rom_cave"),
    ]
    errs = gen_stubs.verify_entries(bad)
    assert len(errs) == 3

    tsv = tmp_path / "dup.tsv"
    tsv.write_text("101f5510\talpha\n101f5510\tbeta\n", encoding="utf-8")
    try:
        gen_stubs.load_names(tsv)
        raise AssertionError("expected ValueError on duplicate addr")
    except ValueError:
        pass


def test_byte_data_can_end_on_an_odd_address(tmp_path: pathlib.Path):
    tsv = tmp_path / "byte.tsv"
    tsv.write_text("10000001\tlast_byte\tdata\n", encoding="utf-8")
    entries = gen_stubs.load_names(tsv)
    assert not gen_stubs.verify_entries(entries, b"\xff\x10")
    assert "NSTUB_DATA(0x10000001, last_byte)" in gen_stubs.render_header(entries)
    assert "beyond firmware" in gen_stubs.verify_entries(entries, b"\xff")[0]
    assert "not halfword-aligned" in gen_stubs.verify_entries(list(entries), b"\xff\x10\x20")[0]
