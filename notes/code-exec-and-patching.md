English | [简体中文](code-exec-and-patching.zh-CN.md)

# Code execution surface, integrity audit, and in-memory hook PoC

> Safety notice: this repository **never** modifies firmware files on disk and does **not** recommend flashing modified firmware onto real camera hardware. The trampoline hook PoC runs strictly in memory inside FrEmulator.

## 1. Existing SD / USB entry points (no arbitrary native code loader found)

Across all audited entry points (`00077681.541` + `DEVELOP.MOD`, `AUTORUN.541`, `SYSPARAM.TXT`, `KBCHG.BIN`, `NOWAIT`, `PC VENDOR` broker), the firmware parses text directives or fixed command IDs — **no** unauthenticated SD-card ELF/binary loader equivalent to Canon's `autoexec.bin` was found.

| Entry point | What it loads | Limits |
| --- | --- | --- |
| `00077681.541` + `DEVELOP.MOD` (`ScriptMode_*`) | Text commands (`[DEBUG_MODE EN]`, etc.) | Fixed command table ([debug-script.md](debug-script.md)) |
| `AUTORUN.541` (`AutoTest_*`) | Text commands | Fixed keyword table, requires broker handshake `0x20/0x08` ([autorun.md](autorun.md)) |
| `SYSPARAM.TXT` (`SysParam_load`) | Key/value overrides | Fixed 89-entry getter table ([sysparam.md](sysparam.md)) |
| `FWDC218B/C/D.BIN` (`fwup_load_image`) | Full firmware container | Exact file size checks (`0xA00000`, `0x80000`, `0xA80000`/`0xAC0000`) |

## 2. Firmware integrity & cryptographic signature audit

A case-insensitive string scan across both `fw/fwdc218b_dec.bin` (10 MB FR80 image) and `fw/subcpu_arm.bin` (256 KB FM3 image) found **zero** cryptographic library or algorithm markers:

| Pattern | FR80 hits | FM3 Sub-CPU hits | Notes |
| --- | --- | --- | --- |
| `RSA` / `ECDSA` / `PKCS` / `X509` | 0 | 0 | No asymmetric signature strings |
| `SHA256` / `SHA-256` / `SHA1` / `SHA-1` | 0 | 0 | No SHA strings |
| `AES` / `CMAC` / `HMAC` | 0 | 0 | No symmetric MAC strings |
| `MD5` | 1 (`0x1013C87E`) | 0 | False positive in raw bytes (`\xc9\xb3Md5\xc8\x00\x05\x01\xb1`) |

Known container obfuscation/integrity checks are purely XOR stream obfuscation (`tools/pentax_fw.py`) and zero word-sum checks (not cryptographic signatures). Dynamic verification of the updater's own validation routine on hardware is out of scope without a camera.

## 3. FR80 ROM padding caves (`0xFF` runs ≥ 16 KiB)

Scanning `0x10200000–0x109FFFFF` in `fw/fwdc218b_dec.bin` identifies **two large contiguous `0xFF` caves** suitable for emulator-only code-injection experiments:

| Range | Size | Notes |
| --- | --- | --- |
| `0x107CCF7E–0x107FFFF7` | `209,018` B (204.1 KiB) | Immediately after data/rodata tables, before `0x10800000` |
| `0x109E5F40–0x109FFFEF` | `106,672` B (104.2 KiB) | Tail of the FR80 main image |

## 4. Candidate hook points (for research & emulator testing)

- `fwhdr_get_model_code` (`0x1047E176`) — tiny 10-byte pure leaf function (used in the FrEmulator PoC below).
- `Boot_try_autorun` (`0x105E4A42`) / `Boot_try_script_mode` (`0x105E49FA`) — boot-time decision gates.
- `factory_osd_draw` (`0x1060C722`) — clean OSD hook point for diagnostic overlays.
- `key_is_pressed` (`0x104B73A2`) — central input polling bottleneck.
- `SysParam_load` (`0x104A5ED2`) — runtime configuration injection point.

## 5. In-memory FR80 trampoline hook PoC (FrEmulator)

`tools/fremu/K5HookDemoHarness.java` demonstrates a Magic Lantern-style **in-memory** trampoline hook on `fwhdr_get_model_code` (`0x1047E176`), without modifying `fw/fwdc218b_dec.bin` on disk:

1. Overwrites the first 8 bytes at `0x1047E176` in emulator RAM with `LDI:32 #0x107CD000, R12; JMP @R12`, jumping into the unused 204 KiB `0xFF` cave (`0x107CCF7E–0x107FFFF7`, code at `0x107CD000`, format string at `0x107CD100`).
2. The trampoline saves `RP` and `R8..R9`, reads model code at `0x10000010`, calls the firmware's own `sprintf` (`0x106EEA1A`) with format `"ML-POC:%d"` and `541` (`0x21D`).
3. Restores registers and `RP`, replays the original 10 bytes of `fwhdr_get_model_code`, and returns cleanly to the caller at `0x10ABFFF0` with `R4 = 541`.

Run and verify:
```bash
tools/fremu/build.sh --hook-demo
```

Observed output (FrEmulator):
```text
Original @ 0x1047E176: 9F8C 1000 0010 9F20 04C4
Hook steps=838 pc=0x10ABFFF0 ret=541 (0x21D) buf="ML-POC:541"
PASS: in-memory FR80 trampoline hook called firmware sprintf and returned cleanly.
```

## 6. Symbolic FR80 Micro-Assembler & Interactive ML OSD Menu PoC

`tools/fr80_asm.py` assembles symbolic FR80 source files referencing `notes/k5iis_107_stubs.h` (`NSTUB` entries) into JSON patch bundles loaded purely into FrEmulator RAM (never written to disk firmware).

`tools/fremu/ml_menu_poc.s` (508 B assembled at `0x107CD000`) drives **real firmware** `key_is_pressed` (`0x104B73A2`), `fwhdr_get_model_code` (`0x1047E176`), `sprintf` (`0x106EEA1A`), and `osd_draw_string` (`0x1048354A`) to render an interactive two-page Magic Lantern-style menu (`4WR` `0x13` switches page `0 ↔ 1`, `4WD` `0x12` moves the amber cursor highlight):

```bash
tools/fremu/build.sh --menu-demo --out-dir /tmp/ml_menu
```

Verified FrEmulator output:
```text
Menu patch=508B@0x107CD000 Frame0(page=0 cur=0 steps=829365) Frame1(page=1 cur=1 steps=893625) pixelDiff=32838
PASS: symbolic FR80 ML OSD menu responded to key_is_pressed and rendered both pages.
```
Both `ml_menu_page0.png` (`ML-K5IIs 1/2 [INFO]`, `>MODEL:541 FR80`) and `ml_menu_page1.png` (`ML-K5IIs 2/2 [PARAM]`, `>PHASE_CTL_GUI: ON`) were visually inspected.
