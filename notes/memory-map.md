English | [简体中文](memory-map.zh-CN.md)

# Memory map and basic APIs

## Firmware container layout (`fw/fwdc218b.bin`, 0xAC0000 bytes)

| File range | IV at | Contents | Decoded |
| --- | --- | --- | --- |
| `0x000000–0x0000FF` | - | Plain header: magic `HOKKTKIYHTNTMU`, model code 541 (`0x21D`) at 0x10, script id 77681 (`0x12F71`) at 0x14, version BCD `01 07 18 10` at 0x18, copyright and model strings, `69FDABE0` at 0xFC | - |
| `0x000100–0x9FFFFF` | 0x000000 | FR80 main firmware (reset `0x100F04AE`, `TBR` @ `0x10001C00`) | Mapped at `0x10000000` |
| `0xA00100–0xA7FFFF` | 0xA00000 | **Body Control CPU** (C section, 512 KB, `KB541CPU.BIN`): **Fujitsu FR family (`MB91Fxxx`, BE)**, magic `OIOSMUO`, `TBR` @ `0x000FFC00` (offset `0x7FC00`, 66 valid vectors / 14 unique non-default ISRs), reset `0x0008B55C` (`SP = 0x0003FFFC`); `0x78000–0x7BFFF` (`0x000F8000–0x000FBFFF`) is 16 KB `KB541CPU.ADJ` | Mapped at `0x00080000` |
| `0xA80000–0xABFF7F` | 0xABFF80 | **SR / AH Sub-CPU firmware** (S section, 256 KB): Fujitsu FM3 (`MB9BFxxx`), ARM Cortex-M3 LE Thumb-2 | `fw/subcpu_arm.bin` |
| `0xABFF80–0xABFFFF` | - | IV of the third section | - |

`tools/pentax_fw.py` decodes and encodes the container (`decode` / `encode` / `selftest` / `extract-sub`).
- Decoding and re-encoding reproduces the original byte for byte (`selftest`: `roundtrip identical: True`).
- The first two sections decode identically to pfwtool.
- The full decoded image `fw/fwdc218b_full_dec.bin` has SHA-256 `a31b6c8e88fefc634280235a3540486475aa349927b93137f0cfdf287eb4f4d3`.

The sub-CPU firmware (`fw/subcpu_arm.bin`, Fujitsu FM3 Cortex-M3) starts with a vector table: initial SP `0x200037B8`, reset vector `0x00000231` (Thumb).
- It handles shake reduction (SR), dust removal (`DUST-0/1 end.`), electronic level / accelerometer, and Astrotracer (`AhService_*`). See [subcpu-arm.md](subcpu-arm.md) for the full peripheral map, 23-command IPC table, flash layout, and Unicorn verification (`tools/emulate_subcpu.py`).
- `KB541CPU.BIN` (512 KB) corresponds to the C section (Body Control CPU), **not** the ARM sub-CPU; `0x10000–0x6FFFF` matches byte-for-byte.

The update loader (`fwup_load_image` @ `0x104B6A0E`) checks file sizes:

| File | Expected size |
| --- | --- |
| `FWDC218D.BIN` | 0xA00000 |
| `FWDC218C.BIN` | 0x80000 |
| `FWDC218B.BIN` | 0xA80000 or 0xAC0000 |

## Runtime address space (main CPU, FR80)

| Address | Ghidra block | Description | Evidence |
| --- | --- | --- | --- |
| `0x00000000–0x00000FFF` | `IO_LO` | FR internal IO registers; symbols defined by the plugin pspec | FR architecture convention |
| `0x10000000–0x10ABFFFF` | `ram` (image) | Code and read-only data; header read directly at runtime (`DAT_10000010/14`); `TBR` vector table at `0x10001C00` (256 entries, 51 unique ISRs, `INT #0x40` slot `[0xBF] = 0x100F9442`), reset entry `0x100F04AE` | 78% of indirect call targets land on function prologues |
| `0x6A000000–0x6A017FFF` | (early SRAM) | Early boot stack initialized at reset `0x100F04AE` (`LDI:32 #0x6A017000, R15`) | Reset vector disassembly |
| `0xC0000000–0xC0FFFFFF` | `SDRAM_WORK` | Globals and singletons, e.g. `0xC006C090` (ScriptMode) and `0xC000468C` (0/1/2 mode value that picks the `DEBUG MODE`/`PC VENDOR` label; not the debug flag) | LDI:32 references cluster at 0xC000–0xC00F |
| `0xFFF00000–0xFFFFFFFF` | `IO_HI` | Peripheral registers; references cluster at 0xFFFFFxxx (6858 sites) | LDI:32 reference distribution |

## RTOS and base library

- **Correction:** the firmware **does** use `INT #0x40` (Fujitsu μITRON syscall trap). Static scan of `fw/fwdc218b_dec.bin` finds **112 `LDI:32 R12, target` + `INT #0x40` sites** (forward opcode scan allowing up to 3 setup halfwords), including a 50-target core kernel cluster in `0x100F924E–0x100FDD0C` called via wrappers in `0x101F4B00–0x101F5A00` (e.g. `mutex_lock` `0x101F5510` → `0x100FBFE4`, `mutex_unlock` `0x101F5524` → `0x100FC500`, `sleep_ms` `0x101F5780` → `0x100FA2B8`, `set_flg` `0x101F4E18` → `0x100FAD28`, `clr_flg` `0x101F4E30` → `0x100F9F20`). See [rtos-and-boot.md](rtos-and-boot.md) for the full table.
- The code is C++-style: vtables are `{int16 this_adj, int16 0, fnptr}` and singletons are lazily created by `*_instance()`.
- Named functions (from `tools/names.tsv`, applied to the Ghidra project):
  - Memory and strings: `op_new`, `op_delete`, `sprintf`, `strcmp`
  - File system: `fs_stat`, `FileSystem_instance`
  - Keys: `key_is_pressed` and `key_lookup` (key code → byte index + mask, table at `0x1077C7B0`)
  - Firmware header: `fwhdr_get_model_code`, `fwhdr_get_script_id`
  - Boot flow: `Boot_*`
  - Script mode: `ScriptMode_*`
  - System flags: `SysFlags_*` / `flags_*`

## System flags (persistent)

All flags live in one settings object. `0x5AA5A55A` means on and `0xFFFFFFFF` means off. `SysFlags_commit` writes changes back to storage.

| Offset | Flag | Script command |
| --- | --- | --- |
| +0x04 | DEBUG_MODE | `[DEBUG_MODE EN/DIS]` |
| +0x08 | CFDOOR_OPEN | `[CFDOOR_OPEN EN/DIS]` |
| +0x0C | WRITE_CF_VNDR (presumed) | `[WRITE_CF_VNDR EN/DIS]` |
| +0x10 | SCRIPT_EN_MODE | `[SCRIPT_EN_MODE EN/DIS]` |
| +0x18 | SW_DEBUG_MENU | `[SW_DEBUG_MENU EN/DIS]` |

## Helper tools

| Tool | Purpose |
| --- | --- |
| `tools/gh.py` | Calls the GhidraMCP HTTP API: decompile, xrefs, strings, listings (`lst` needs `GHIDRA_MCP_ALLOW_SCRIPTS=1`) |
| `tools/mkfunc.py` | Walks back from any address to a function prologue and creates the function in Ghidra |
| `tools/callers.py` | Finds callers via 32-bit immediates and relative CALLs, compensating for missing Ghidra xrefs |
