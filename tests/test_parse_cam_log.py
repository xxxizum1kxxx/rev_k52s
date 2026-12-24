"""Unit tests for read-only K-5 IIs log and ADJ structural parser (synthetic data only)."""
import json

import parse_cam_log
import pytest


def test_inspect_cam_log_synthetic():
    buf = bytearray(b"\xFF" * parse_cam_log.CAM_LOG_SIZE)
    buf[0x0000:0x0010] = b"\x01\x02\x03\x04" * 4
    buf[0x1000:0x1010] = b"\x00" * 16
    buf[0x1010:0x1014] = b"\xAA\xBB\xCC\xDD"
    report = parse_cam_log.inspect_cam_log(bytes(buf))
    assert report["size"] == 0x2000
    assert report["flash_partition"] == "0x01"
    assert report["pages"][0]["active_bytes"] == 16
    assert report["pages"][1]["active_bytes"] == 4
    assert report["pages"][1]["zero_bytes"] == 16


def test_inspect_cam_log_rejects_bad_size():
    with pytest.raises(ValueError, match="expected 8192 bytes"):
        parse_cam_log.inspect_cam_log(b"\xFF" * 100)


def test_inspect_dsp_adj_synthetic():
    buf = bytearray(b"\xFF" * parse_cam_log.DSP_ADJ_SIZE)
    # Touch partition 0x0E (0x00000) and partition 0x0B (0xB0000)
    buf[0x00000:0x00008] = b"\x12" * 8
    buf[0xB0000:0xB0004] = b"\x00" * 4
    report = parse_cam_log.inspect_dsp_adj(bytes(buf))
    assert report["partition_count"] == 12
    assert report["partitions"][0]["partition_id"] == "0x0E"
    assert report["partitions"][0]["active_bytes"] == 8
    assert report["partitions"][-1]["partition_id"] == "0x0B"
    assert report["partitions"][-1]["zero_bytes"] == 4


def test_inspect_cpu_adj_synthetic_and_cli(tmp_path, capsys):
    adj = bytearray(b"\xFF" * parse_cam_log.CPU_ADJ_SIZE)
    adj[0x0000:0x0020] = b"\x5A" * 32
    cpu_bin = bytearray(b"\xFF" * parse_cam_log.CPU_BIN_SIZE)
    cpu_bin[0x78000 : 0x78000 + len(adj)] = adj

    adj_p = tmp_path / "synth.adj"
    bin_p = tmp_path / "synth.bin"
    adj_p.write_bytes(adj)
    bin_p.write_bytes(cpu_bin)

    rc = parse_cam_log.main(["inspect-cpu-adj", str(adj_p), "--cpu-bin", str(bin_p), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["blocks_2k"][0]["active_bytes"] == 32
    assert out["matches_cpu_bin_0x78000"] is True
