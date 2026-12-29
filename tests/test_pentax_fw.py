"""Firmware-free unit tests for tools/pentax_fw.py using synthetic containers."""
import struct

import pentax_fw as pfw
import pytest


def _build_synthetic_decoded(size: int, model: int) -> bytes:
    """Construct a valid synthetic decoded container in memory (zero copyrighted bytes)."""
    buf = bytearray(size)
    # Header magic (also serves as the 16-byte IV at 0x000000) and Copyright signature.
    buf[0x00:0x0E] = b"HOKKTKIYHTNTMU"
    struct.pack_into(">H", buf, 0x0E, 0x1234)
    buf[0x24:0x2D] = b"Copyright"

    # Secondary IV at 0xA00000 and optional sub-CPU IV at 0xABFF80.
    struct.pack_into(">4I", buf, 0xA00000, 0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00)
    if size == pfw.SIZE:
        struct.pack_into(">4I", buf, 0xABFF80, 0xCAFEBABE, 0x01020304, 0x0F1E2D3C, 0x89ABCDEF)

    # Sprinkle deterministic non-zero sample words inside each payload section.
    for off in (0x000240, 0x200000, 0x6F2480, 0xA00200, 0xA40000):
        struct.pack_into(">I", buf, off, (off * 0x9E3779B1) & pfw.M)
    if size == pfw.SIZE:
        struct.pack_into(">I", buf, 0xA90000, 0x200037B8)

    # Populate model code words and 8-byte model markers checked by the updater.
    tag_first = (model * 0x10001) & pfw.M
    for name in pfw.sections_present(buf):
        model_off, marker_offs = pfw.MARKERS[name]
        struct.pack_into(">I", buf, model_off, model)
        for o in marker_offs:
            struct.pack_into(">2I", buf, o, tag_first, pfw.MARKER_TAG)

    # Balance main and sub-CPU 32-bit big-endian word sums to zero.
    for name, (start, end, comp_off) in pfw.SUMS.items():
        if end <= size:
            cur = struct.unpack_from(">I", buf, comp_off)[0]
            s = pfw.word_sum(buf, start, end)
            struct.pack_into(">I", buf, comp_off, (cur - s) & pfw.M)
    return bytes(buf)


@pytest.fixture(scope="module")
def synthetic_k5iis():
    dec = _build_synthetic_decoded(pfw.SIZE, 541)
    enc = pfw.transform(dec)
    return dec, enc


@pytest.fixture(scope="module")
def synthetic_k5():
    dec = _build_synthetic_decoded(0xA80000, 505)
    enc = pfw.transform(dec)
    return dec, enc


def test_roundtrip_and_encoding_detection(synthetic_k5iis, synthetic_k5):
    dec_541, enc_541 = synthetic_k5iis
    assert pfw.is_decoded(dec_541) is True
    assert pfw.is_decoded(enc_541) is False
    # Payload regions must actually change when encoded, while IV headers stay intact.
    assert enc_541[0x100:0x200] != dec_541[0x100:0x200]
    assert enc_541[0xA80000:0xA80100] != dec_541[0xA80000:0xA80100]
    assert enc_541[:0x100] == dec_541[:0x100]
    assert enc_541[0xABFF80:0xAC0000] == dec_541[0xABFF80:0xAC0000]
    assert pfw.transform(enc_541) == dec_541

    dec_505, enc_505 = synthetic_k5
    assert pfw.is_decoded(dec_505) is True
    assert pfw.is_decoded(enc_505) is False
    assert pfw.transform(enc_505) == dec_505


def test_checksum_detects_sum_and_marker_tampering(synthetic_k5iis):
    dec, enc = synthetic_k5iis
    assert pfw.cmd_checksum(dec) is True
    assert pfw.cmd_checksum(enc) is True

    # Flip 1 byte in decoded main section -> word sum fails.
    bad_main = bytearray(dec)
    bad_main[0x6F2481] ^= 0x01
    assert pfw.cmd_checksum(bytes(bad_main)) is False

    # Corrupt one marker while compensating sum -> marker check still fails.
    bad_marker = bytearray(dec)
    struct.pack_into(">I", bad_marker, 0x7FFFF8, 0xDEADBEEF)
    cur = struct.unpack_from(">I", bad_marker, 0x9FFFEC)[0]
    s = pfw.word_sum(bad_marker, 0, 0xA00000)
    struct.pack_into(">I", bad_marker, 0x9FFFEC, (cur - s) & pfw.M)
    assert pfw.word_sum(bad_marker, 0, 0xA00000) == 0
    assert pfw.cmd_checksum(bytes(bad_marker)) is False


def test_cmd_fix_decoded_and_encoded_and_guards(tmp_path, synthetic_k5iis):
    dec, _enc = synthetic_k5iis

    # Mutate both main and sub in decoded form, re-encode, then fix in encoded form.
    edited = bytearray(dec)
    edited[0x6F2481] ^= 0xFF
    edited[0xA90000] ^= 0x80
    edited_enc = pfw.transform(bytes(edited))
    assert pfw.cmd_checksum(edited_enc) is False

    fixed_main = tmp_path / "fixed_main.bin"
    fixed_both = tmp_path / "fixed_both.bin"
    pfw.cmd_fix(edited_enc, fixed_main, "main", None)
    pfw.cmd_fix(fixed_main.read_bytes(), fixed_both, "sub", None)

    result = fixed_both.read_bytes()
    assert pfw.is_decoded(result) is False
    assert pfw.cmd_checksum(result) is True

    # Validation guards: marker overlap, unaligned offset, out-of-section offset, unknown section.
    out = tmp_path / "bad.bin"
    with pytest.raises(SystemExit, match="overlaps a model marker"):
        pfw.cmd_fix(dec, out, "main", 0x1FC)
    with pytest.raises(SystemExit, match="4-byte-aligned"):
        pfw.cmd_fix(dec, out, "main", 0x9FFFED)
    with pytest.raises(SystemExit, match="4-byte-aligned"):
        pfw.cmd_fix(dec, out, "sub", 0x100)
    with pytest.raises(SystemExit, match="unknown section"):
        pfw.cmd_fix(dec, out, "sec2", None)


def test_cli_help_invalid_container_and_extract_sub(tmp_path, capsys, synthetic_k5iis, synthetic_k5):
    pfw.main(["--help"])
    assert "pentax_fw.py decode" in capsys.readouterr().out
    pfw.main([])
    assert "pentax_fw.py checksum" in capsys.readouterr().out

    with pytest.raises(SystemExit, match="unexpected container"):
        pfw.transform(b"not a firmware")

    _dec_541, enc_541 = synthetic_k5iis
    enc_path = tmp_path / "k5iis_enc.bin"
    body_path = tmp_path / "body.bin"
    sub_path = tmp_path / "sub.bin"
    enc_path.write_bytes(enc_541)
    pfw.main(["extract-body", str(enc_path), str(body_path)])
    assert len(body_path.read_bytes()) == 0x80000
    assert struct.unpack_from(">I", body_path.read_bytes(), 0x60)[0] == 541
    pfw.main(["extract-sub", str(enc_path), str(sub_path)])
    assert len(sub_path.read_bytes()) == 0x40000
    assert struct.unpack_from(">I", sub_path.read_bytes(), 0x10000)[0] == 0x200037B8

    _dec_505, enc_505 = synthetic_k5
    k5_path = tmp_path / "k5_enc.bin"
    k5_path.write_bytes(enc_505)
    with pytest.raises(SystemExit, match="no sub-CPU section"):
        pfw.main(["extract-sub", str(k5_path), str(sub_path)])


def test_word_sum_spans_blocks_and_rejects_partial_words():
    words = [0xFFFFFFFF, *range(8193)]
    buf = struct.pack(f">{len(words)}I", *words)
    assert pfw.word_sum(buf, 0, len(buf)) == sum(words) & pfw.M
    assert pfw.word_sum(buf, 4, len(buf)) == sum(words[1:]) & pfw.M
    with pytest.raises(ValueError):
        pfw.word_sum(buf, 0, len(buf) - 1)
    with pytest.raises(SystemExit, match="unexpected container"):
        pfw.cmd_checksum(b"too short")


def test_fix_refuses_model_code_and_malformed_offsets(tmp_path, synthetic_k5iis):
    dec, _ = synthetic_k5iis
    dest = tmp_path / "out.bin"
    with pytest.raises(SystemExit, match="model code"):
        pfw.cmd_fix(dec, dest, "main", pfw.MARKERS["main"][0])
    src = tmp_path / "in.bin"
    src.write_bytes(b"input")
    for opts in (["--at"], ["--at", "bad"], ["--sectoin", "sub"]):
        with pytest.raises(SystemExit) as err:
            pfw.main(["fix", str(src), str(dest), *opts])
        assert err.value.code == 2
    assert not dest.exists()
