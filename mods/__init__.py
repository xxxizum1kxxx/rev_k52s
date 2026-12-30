"""Modular firmware improvement package for PENTAX K-5 IIs (1.07).

Modules:
  - bugfix  (mandatory core module, always enabled on every custom build)
  - filmsim (optional feature module: 12-slot 20-language Virtual Film Magazine)
  - video   (optional video enhancement module)
"""
from __future__ import annotations

import pathlib
import sys

_TOOLS_DIR = str(pathlib.Path(__file__).resolve().parent.parent / "tools")
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

__all__ = ["bugfix", "build_fw", "common", "filmsim", "tweaks", "video"]
