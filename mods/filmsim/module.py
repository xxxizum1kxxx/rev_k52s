"""Module 2: Optional 12-slot, 20-language Interactive Virtual Film Magazine (`filmsim`).

Occupies FR80 ROM cave 0x107CD800..0x107CEFFF and SRAM state 0x6A017000..0x6A0170FF,
with 9 hooks (8 scoped to Custom Image Screen 0x0113 + 1 NVRAM save guard at 0x1048B4F6).
Zero byte overlap with `bugfix` or `video`.
"""
from __future__ import annotations

import copy
import pathlib
import struct
from typing import Any

import dump_ui_assets as dua
import inspect_custom_image as ici

from mods.common import (
    BASE,
    PatchArtifact,
    assemble_fr80_cave,
    jump_stub,
    reserve_module_sram,
    run_fremu_verify,
)

FILMSIM_ASM = pathlib.Path(__file__).resolve().parent / "filmsim.s"

CAVE_START = 0x7CD800
CAVE_END = 0x7CF000
I18N_CAVE_OFF = 0x7CE800

STR_ROW_619_OFF = (dua.STR_TABLE_ADDR - BASE) + 619 * dua.NUM_LANGS * 4  # 0x025C78
STR_ROW_619_LEN = dua.NUM_LANGS * 4  # 84 bytes
EXPECTED_ID619_EN_PTR = 0x10013121
EXPECTED_ID619_ZH_CN_PTR = 0x109AD73A

# Verified "Film" (14 Latin +9 langs) / "FILM" (custom 1B & 16B CJK glyph indices)
I18N_FILM_STRINGS: dict[str, tuple[tuple[int, ...], bytes]] = {
    "latin": (
        tuple(sorted(dua.SINGLE_BYTE_LATIN_LANGS)),
        bytes((ord(c) - 9) & 0xFF for c in "Film") + b"\x00",
    ),
    "ru_col8": ((8,), bytes([0x43, 0x5A, 0x60, 0x4F, 0x00])),
    "el_col20": ((20,), bytes([0x59, 0x70, 0x8C, 0x61, 0x00])),
    "ja_col10": ((10,), struct.pack(">5H", 0x00B8, 0x00A8, 0x016E, 0x006D, 0x0000)),
    "zh_tw_col11": ((11,), struct.pack(">5H", 0x00AE, 0x01BA, 0x01AC, 0x006D, 0x0000)),
    "zh_cn_col12": ((12,), struct.pack(">5H", 0x00AE, 0x01B8, 0x01AB, 0x006B, 0x0000)),
    "ko_col13": ((13,), struct.pack(">5H", 0x00C0, 0x00EC, 0x014D, 0x0076, 0x0000)),
}

HOOK_KEY_OFF = 0x4B73A2
HOOK_RISING_OFF = 0x4B744E
HOOK_FALLING_OFF = 0x4B747C
HOOK_REPEAT_OFF = 0x4B74AA
EXPECTED_KEY_PROLOGUE = bytes.fromhex("17811708c36caac5")
HOOK_CCM_OFF = 0x4F04F8
HOOK_OSD_PTR_OFF = 0x4AF652
EXPECTED_OSD_PTR = 0x1069D482
HOOK_CI_ENTER_PTR_OFF = 0x70FE6C
EXPECTED_CI_ENTER_PTR = 0x1023382A
HOOK_CI_EXIT_PTR_OFF = 0x70FE74
EXPECTED_CI_EXIT_PTR = 0x10233DEA
HOOK_NVRAM_PTR_OFF = 0x48B4F6
EXPECTED_NVRAM_PTR = 0x10482F62

# Enforced at 0 byte diffs whenever the `filmsim` module is NOT enabled!
FILMSIM_PROTECTED_WHEN_DISABLED: tuple[tuple[int, int, str], ...] = (
    (CAVE_START, CAVE_END, "FilmSim ROM cave 0x7CD800..0x7CEFFF (filmsim disabled)"),
    (STR_ROW_619_OFF, STR_ROW_619_OFF + STR_ROW_619_LEN, "STR_ROW_619 (filmsim disabled)"),
    (HOOK_KEY_OFF, HOOK_KEY_OFF + 8, "key_is_pressed prologue (filmsim disabled)"),
    (HOOK_RISING_OFF, HOOK_RISING_OFF + 8, "key_is_rising prologue (filmsim disabled)"),
    (HOOK_FALLING_OFF, HOOK_FALLING_OFF + 8, "key_is_falling prologue (filmsim disabled)"),
    (HOOK_REPEAT_OFF, HOOK_REPEAT_OFF + 8, "key_is_repeat prologue (filmsim disabled)"),
    (HOOK_CCM_OFF, HOOK_CCM_OFF + 8, "custom_image_get_ccm_desc (filmsim disabled)"),
    (HOOK_OSD_PTR_OFF, HOOK_OSD_PTR_OFF + 4, "OSD DMA commit pointer (filmsim disabled)"),
    (HOOK_CI_ENTER_PTR_OFF, HOOK_CI_ENTER_PTR_OFF + 4, "Screen 0x0113 onShow (filmsim disabled)"),
    (HOOK_CI_EXIT_PTR_OFF, HOOK_CI_EXIT_PTR_OFF + 4, "Screen 0x0113 onHide (filmsim disabled)"),
    (HOOK_NVRAM_PTR_OFF, HOOK_NVRAM_PTR_OFF + 4, "UserSettings NVRAM save pointer (filmsim disabled)"),
)


def list_film_profiles() -> list[dict[str, Any]]:
    return copy.deepcopy(list(ici.FILM_PROFILES))


def apply_filmsim_module(dec: bytearray, stock_dec: bytes) -> PatchArtifact:
    """Install the 12-slot 20-language Virtual Film Magazine into dec."""
    org, blob, cave_off, cave_end, labels = assemble_fr80_cave(
        FILMSIM_ASM, stock_dec, CAVE_START, CAVE_END,
        label="FilmSim", non_empty_msg="FilmSim ROM cave slice is not all 0xFF in stock firmware",
    )
    if cave_end > I18N_CAVE_OFF:
        raise SystemExit(
            f"FilmSim blob end {cave_end:#x} overlaps i18n cave {I18N_CAVE_OFF:#x}"
        )

    orig_en_ptr = struct.unpack_from(">I", stock_dec, STR_ROW_619_OFF + 0 * 4)[0]
    orig_zh_ptr = struct.unpack_from(">I", stock_dec, STR_ROW_619_OFF + 12 * 4)[0]
    if orig_en_ptr != EXPECTED_ID619_EN_PTR or orig_zh_ptr != EXPECTED_ID619_ZH_CN_PTR:
        raise SystemExit(
            f"Unexpected ID=619 pointers: en={orig_en_ptr:#x} zh_cn={orig_zh_ptr:#x}"
        )
    orig_osd_ptr = struct.unpack_from(">I", stock_dec, HOOK_OSD_PTR_OFF)[0]
    if orig_osd_ptr != EXPECTED_OSD_PTR:
        raise SystemExit(
            f"Unexpected pointer at {BASE + HOOK_OSD_PTR_OFF:#x}: "
            f"{orig_osd_ptr:#x} != {EXPECTED_OSD_PTR:#x}"
        )
    orig_ci_enter = struct.unpack_from(">I", stock_dec, HOOK_CI_ENTER_PTR_OFF)[0]
    if orig_ci_enter != EXPECTED_CI_ENTER_PTR:
        raise SystemExit(
            f"Unexpected vtable pointer at {BASE + HOOK_CI_ENTER_PTR_OFF:#x}: "
            f"{orig_ci_enter:#x} != {EXPECTED_CI_ENTER_PTR:#x}"
        )
    orig_ci_exit = struct.unpack_from(">I", stock_dec, HOOK_CI_EXIT_PTR_OFF)[0]
    if orig_ci_exit != EXPECTED_CI_EXIT_PTR:
        raise SystemExit(
            f"Unexpected vtable pointer at {BASE + HOOK_CI_EXIT_PTR_OFF:#x}: "
            f"{orig_ci_exit:#x} != {EXPECTED_CI_EXIT_PTR:#x}"
        )
    orig_nvram_ptr = struct.unpack_from(">I", stock_dec, HOOK_NVRAM_PTR_OFF)[0]
    if orig_nvram_ptr != EXPECTED_NVRAM_PTR:
        raise SystemExit(
            f"Unexpected NVRAM save pointer at {BASE + HOOK_NVRAM_PTR_OFF:#x}: "
            f"{orig_nvram_ptr:#x} != {EXPECTED_NVRAM_PTR:#x}"
        )
    for off, label, expected in (
        (HOOK_KEY_OFF, "key_is_pressed", bytes.fromhex("17818fc08b488b59")),
        (HOOK_CCM_OFF, "custom_image_get_ccm_desc", bytes.fromhex("a895e5269f8d1078")),
        (HOOK_RISING_OFF, "key_is_rising", EXPECTED_KEY_PROLOGUE),
        (HOOK_FALLING_OFF, "key_is_falling", EXPECTED_KEY_PROLOGUE),
        (HOOK_REPEAT_OFF, "key_is_repeat", EXPECTED_KEY_PROLOGUE),
    ):
        if stock_dec[off : off + 8] != expected:
            raise SystemExit(
                f"Unexpected prologue at {label} ({BASE + off:#x}): "
                f"{stock_dec[off : off + 8].hex()}"
            )

    ci_enter_hook = int(labels["filmsim_ci_enter_hook"], 16)
    ci_exit_hook = int(labels["filmsim_ci_exit_hook"], 16)
    key_hook = int(labels["filmsim_key_hook"], 16)
    rising_hook = int(labels["filmsim_rising_hook"], 16)
    falling_hook = int(labels["filmsim_falling_hook"], 16)
    repeat_hook = int(labels["filmsim_repeat_hook"], 16)
    ccm_hook = int(labels["filmsim_ccm_hook"], 16)
    osd_hook = int(labels["filmsim_osd_commit_hook"], 16)
    nvram_hook = int(labels["filmsim_nvram_save_hook"], 16)

    # Validate the complete translation table before writing any part of the module.
    i18n_cur = I18N_CAVE_OFF
    i18n_ptrs: dict[int, int] = {}
    translations = []
    for _tag, (cols, raw) in I18N_FILM_STRINGS.items():
        end_cur = i18n_cur + len(raw)
        if end_cur > min(CAVE_END, len(stock_dec)) or not all(b == 0xFF for b in stock_dec[i18n_cur:end_cur]):
            raise SystemExit(f"i18n cave slice [{i18n_cur:#x}, {end_cur:#x}) not empty 0xFF")
        translations.append((i18n_cur, raw))
        for col in cols:
            if col in i18n_ptrs:
                raise SystemExit(f"Duplicate FilmSim language column {col}")
            i18n_ptrs[col] = BASE + i18n_cur
        i18n_cur = (end_cur + 3) & ~3
    if set(i18n_ptrs) != set(range(dua.NUM_LANGS)) - {9}:
        raise SystemExit("Unexpected FilmSim language columns")
    notes = [
        f"FilmSim 12-slot Virtual Film Magazine cave @ 0x{org:08X} ({len(blob)} B)",
        f"FilmSim 20-language ID=619 ('Film'/'FILM') strings @ 0x{BASE + I18N_CAVE_OFF:08X}",
        "FilmSim 9 hooks (8 Screen-0x0113 UI/key/CCM/OSD + 1 NVRAM save guard @ 0x1048B4F6)",
    ]
    sram_ranges = reserve_module_sram(dec, stock_dec, notes)
    dec[cave_off:cave_end] = blob
    for off, raw in translations:
        dec[off : off + len(raw)] = raw
    for col, ptr in i18n_ptrs.items():
        struct.pack_into(">I", dec, STR_ROW_619_OFF + col * 4, ptr)

    dec[HOOK_KEY_OFF : HOOK_KEY_OFF + 8] = jump_stub(key_hook)
    dec[HOOK_RISING_OFF : HOOK_RISING_OFF + 8] = jump_stub(rising_hook)
    dec[HOOK_FALLING_OFF : HOOK_FALLING_OFF + 8] = jump_stub(falling_hook)
    dec[HOOK_REPEAT_OFF : HOOK_REPEAT_OFF + 8] = jump_stub(repeat_hook)
    dec[HOOK_CCM_OFF : HOOK_CCM_OFF + 8] = jump_stub(ccm_hook)
    struct.pack_into(">I", dec, HOOK_OSD_PTR_OFF, osd_hook)
    struct.pack_into(">I", dec, HOOK_CI_ENTER_PTR_OFF, ci_enter_hook)
    struct.pack_into(">I", dec, HOOK_CI_EXIT_PTR_OFF, ci_exit_hook)
    struct.pack_into(">I", dec, HOOK_NVRAM_PTR_OFF, nvram_hook)

    ranges = [
        *sram_ranges,
        # Column 9 must remain exactly as shipped.
        (STR_ROW_619_OFF, STR_ROW_619_OFF + 9 * 4),
        (STR_ROW_619_OFF + 10 * 4, STR_ROW_619_OFF + STR_ROW_619_LEN),
        (HOOK_KEY_OFF, HOOK_KEY_OFF + 8),
        (HOOK_RISING_OFF, HOOK_RISING_OFF + 8),
        (HOOK_FALLING_OFF, HOOK_FALLING_OFF + 8),
        (HOOK_REPEAT_OFF, HOOK_REPEAT_OFF + 8),
        (HOOK_CCM_OFF, HOOK_CCM_OFF + 8),
        (HOOK_OSD_PTR_OFF, HOOK_OSD_PTR_OFF + 4),
        (HOOK_CI_ENTER_PTR_OFF, HOOK_CI_ENTER_PTR_OFF + 4),
        (HOOK_CI_EXIT_PTR_OFF, HOOK_CI_EXIT_PTR_OFF + 4),
        (HOOK_NVRAM_PTR_OFF, HOOK_NVRAM_PTR_OFF + 4),
        (cave_off, cave_end),
        (I18N_CAVE_OFF, i18n_cur),
    ]
    return PatchArtifact(
        name="filmsim",
        ranges=ranges,
        notes=notes,
        touches_sub=False,
        meta={
            "blob_size": len(blob),
            "i18n_patched_cols": len(i18n_ptrs),
            "hooks": {
                "ci_enter": hex(ci_enter_hook),
                "ci_exit": hex(ci_exit_hook),
                "key": hex(key_hook),
                "rising": hex(rising_hook),
                "falling": hex(falling_hook),
                "repeat": hex(repeat_hook),
                "ccm": hex(ccm_hook),
                "osd_commit": hex(osd_hook),
                "nvram_save": hex(nvram_hook),
            },
        },
    )


def verify_filmsim_emulator(patched_fr80: pathlib.Path) -> None:
    """Execute full T0-T6 FilmSim 9-hook verification in FrEmulator on pre-patched binary."""
    run_fremu_verify(
        "--verify-filmsim", patched_fr80, "FrEmulator FilmSim 9-hook T0-T6 verification gate FAILED"
    )
