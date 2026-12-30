"""Shared fixtures for optional firmware integration tests."""

import os
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FREMU = ROOT / "tools/fremu"
EMU = ROOT / "tools/nikon-firmware-tools/Java/Emulator"


@pytest.fixture(scope="session")
def fremu_java(tmp_path_factory):
    """Compile the FR test probes together in the harness package, only when requested."""
    out = pathlib.Path(os.environ.get("FREMU_OUT") or "/tmp/fremu")
    java = pathlib.Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else pathlib.Path()
    classes = tmp_path_factory.mktemp("fremu-probes")
    paths = (classes, out / "harness", out / "classes", EMU / "lib/*", FREMU / "fixtures")
    cp = os.pathsep.join(map(str, paths))
    subprocess.run([FREMU / "build.sh"], cwd=ROOT, check=True, timeout=120)
    sources = sorted((ROOT / "tests/fremu").glob("*.java"))
    subprocess.run(
        [java / "javac", "-cp", cp, "-d", classes, *sources],
        cwd=ROOT,
        check=True,
        timeout=60,
    )
    return [java / "java", "-cp", cp]
