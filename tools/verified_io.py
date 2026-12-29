"""Stage binary outputs beside their destination and verify before replacing it."""

import os
import pathlib
import tempfile
from collections.abc import Mapping
from contextlib import ExitStack


def write_verified(path: pathlib.Path, data: bytes) -> None:
    """Keep the previous file intact on short writes, full disks and read-back errors."""
    write_verified_files({path: data})


def write_derived_text(path: pathlib.Path, text: str, *inputs: pathlib.Path | None) -> None:
    """Never let a generated listing, header or bundle replace one of its inputs."""
    if path.exists() and any(src is not None and path.samefile(src) for src in inputs):
        raise SystemExit(f"Refusing to overwrite an input file: {path}")
    write_verified(path, text.encode("utf-8"))


def write_verified_files(outputs: Mapping[pathlib.Path, bytes]) -> None:
    """Check every destination and staged file before publishing any of them.

    Each final rename is atomic. A filesystem cannot commit several renames at once.
    """
    for path in outputs:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SystemExit(f"Refusing to replace a link or non-file: {path}")
        if path.exists() and (not path.stat().st_mode & 0o222 or not os.access(path, os.W_OK)):
            raise SystemExit(f"Refusing to replace a read-only file: {path}")

    with ExitStack() as cleanup:
        staged = {}
        for path, data in outputs.items():
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temp = pathlib.Path(stream.name)
                cleanup.callback(temp.unlink, missing_ok=True)
                stream.write(data)
                stream.flush()
                if path.is_file() and os.name == "posix":
                    mode = path.stat().st_mode & 0o777
                    if mode != temp.stat().st_mode & 0o777:
                        os.fchmod(stream.fileno(), mode)
                os.fsync(stream.fileno())
            if temp.read_bytes() != data:
                raise SystemExit(f"Read-back mismatch before replacing {path}")
            staged[path] = temp
        for path, temp in staged.items():
            temp.replace(path)
