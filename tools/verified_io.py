"""Stage binary outputs beside their destination and verify before replacing it."""

import os
import pathlib
import tempfile


def write_verified(path: pathlib.Path, data: bytes) -> None:
    """Keep the previous file intact on short writes, full disks and read-back errors."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SystemExit(f"Refusing to replace a link or non-file: {path}")
    if path.exists() and not os.access(path, os.W_OK):
        raise SystemExit(f"Refusing to replace a read-only file: {path}")
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = pathlib.Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if staged.read_bytes() != data:
            raise SystemExit(f"Read-back mismatch before replacing {path}")
        staged.replace(path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
