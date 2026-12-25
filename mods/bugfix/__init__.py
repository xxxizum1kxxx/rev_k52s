"""Mandatory core bugfix module (all 20 verified FR80 + FM3 stock firmware fixes)."""
from __future__ import annotations

from mods.bugfix.module import (
    BUGFIX_CAVE_ASM,
    FINAL_CAVE_END,
    FINAL_CAVE_START,
    FM3_ASTRO_CAVE_RVA,
    FR80_CAVE_HOOKS,
    FR80_CAVE_INPLACE_BUGFIXES,
    FR80_INPLACE_BUGFIXES,
    apply_bugfix_module,
    apply_fm3_astro_patches,
    apply_fr80_cave_bugfixes,
    assemble_fm3_astro_q8_cave,
    verify_bugfix_emulators,
)

__all__ = [
    "BUGFIX_CAVE_ASM",
    "FINAL_CAVE_END",
    "FINAL_CAVE_START",
    "FM3_ASTRO_CAVE_RVA",
    "FR80_CAVE_HOOKS",
    "FR80_CAVE_INPLACE_BUGFIXES",
    "FR80_INPLACE_BUGFIXES",
    "apply_bugfix_module",
    "apply_fm3_astro_patches",
    "apply_fr80_cave_bugfixes",
    "assemble_fm3_astro_q8_cave",
    "verify_bugfix_emulators",
]
