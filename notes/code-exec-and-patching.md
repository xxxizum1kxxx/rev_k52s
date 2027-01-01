English | [简体中文](code-exec-and-patching.zh-CN.md)

# Code execution surface, integrity audit, and in-memory hook PoC

> Safety notice: this repository **never** modifies firmware files on disk and does **not** recommend flashing modified firmware onto real camera hardware. The trampoline hook PoC runs strictly in memory inside FrEmulator.

## 1. Existing SD / USB entry points (no arbitrary native code loader found)

Across all audited entry points (`00077681.541` + `DEVELOP.MOD`, `AUTORUN.541`, `SYSPARAM.TXT`, `KBCHG.BIN`, `NOWAIT`, `PC VENDOR` broker), the firmware parses text directives or fixed command IDs — **no** unauthenticated SD-card ELF/binary loader equivalent to Canon's `autoexec.bin` was found.

| Entry point | What it loads | Limits |
| --- | --- | --- |
| `00077681.541` + `DEVELOP.MOD` (`ScriptMode_*`) | Text commands (`[DEBUG_MODE EN]`, etc.) | Fixed command table ([debug-script.md](debug-script.md)) |
| `AUTORUN.541` (`AutoTest_*`) | Text commands | Fixed keyword table, requires broker handshake `0x20/0x08` ([autorun.md](autorun.md)) |
| `SYSPARAM.TXT` (`SysParam_load`) | Key/value overrides | 93 keys (89-entry getter jump table + 4 tail-helper keys; [sysparam.md](sysparam.md)) |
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

## 7. Real-Hardware Flash & Boot-Recovery Readiness Checklist (Track F4 Audit)

> Safety notice: static read-only audit only. **Do NOT flash modified firmware without an independent hardware recovery plan.**

1. **Early boot recovery loader (`boot_recovery_updater` @ `0x100F0CA4`)**:
   - Invoked directly from reset (`0x100F04CE`) **before** `boot_crt0` (`0x100F242A`).
   - Dual GPIO gate: `(*(0x000005A3) & 0x40) != 0` (`0x100F0D3C`) AND card-slot check via `0x100F0E94(0x1E)` / `(*(0x000005A8) & 0x01)` (`0x100F0D50`).
   - Reads raw SD sectors `0..0x4FFF` (step `0x100` sectors via `0x100F0F3C` → `0x100F10B6`), checks K-5 IIs model marker table `0x100F23F0` (`541`, `0xA55A5AA5`) via `0x100F0D6C`, copies RAM flasher (`0x100F0514` / `0x100F0534`) to `0xC0000000`, and executes `0xC0000002`.
2. **Same-version re-flash gate (`fwup_version_check` @ `0x101F7280`, caller `0x104B4FCE`)**:
   - For section `0` (main FR80), packs current and file BCD versions, masks off the minor byte (`& 0xFFFF00FF`), and performs an unsigned compare `CMP R1, R12; BC fail` — meaning **`file_ver >= cur_ver` (including `1.07 → 1.07` same-version re-flash) is accepted**.
   - Sections `1` (Body CPU) and `4` (Sub-CPU) unconditionally return `1`.
   - Any byte edit requires restoring the big-endian zero word-sum at `0x9FFFEC` (`tools/pentax_fw.py fix`).
3. **UI-thread safe OSD commit hook point & live pitch register**:
   - `lcd_dma_set_osd_addr` (`0x1069D482`, register `0x400400C8`) has a single direct caller at **`0x104AF650`** inside `osd_dma_commit` (`0x104AF622..0x104AF660`), taking `(R4=hw_disp, R5=fb_ptr)`.
   - Replacing only the 4-byte immediate operand at **`0x104AF652`** (`0x1069D482` → `filmsim_osd_commit_hook`) intercepts every UI frame commit cleanly without touching instruction boundaries or ISRs.
   - Hardware OSD pitch is read via `lcd_dma_get_osd_pitch` (`0x1069D5B8`, `*(u16*)0x400400CC & 0x3FF0`).
   - Verified real-camera 8-bpp CLUT indices (from `0x10401BCC..0x10401BDA` & `0x100F315E..0x100F3180`): **`0x00`** (transparent), **`0x7F`** (translucent dark OSD bg), **`0x2E`** (dark header bar), **`0xFF`** (crisp white text), **`0x14`** (highlight yellow text).
4. **Main flasher sector map (`fwup_ram_flasher_main` @ `0x100F32B8`, sector loop `fwup_ram_flash_sectors` @ `0x100F3488`)**:
   - Explicitly **skips** `0x10002000..0x10003FFF` (factory identity) and `0x10030000..0x100EFFFF` (`R8=0x0A..0x15`, `ADJ` calibration, shutter count, and logs).
   - Writes `0x10000000`, `0x10004000..0x1000FFFF`, and `0x100F0000..0x100FFFFF` in Bank 0 tail (`0x100F3730..0x100F37EA`): patches must keep protected regions untouched — FR80 BootROM/reset (`0x000000..0x00FFFF`), ADJ/recovery (`0x030000..0x0FFFFF`), Body-CPU Section C (`0xA00000..0xA7FFFF`), FM3 vectors (`0xA80000..0xA801FF`), and FM3 self-flasher (`0xAB0000..0xAB050B`) — and always flash on a full battery. (`mods/bugfix` modifies only verified AstroTracer/O-GPS1 sites in FM3 Section S `0xA80000..0xABFFFF`.)
5. **Non-flash RAM write / `KB541.USR` audit**:
   - `ScriptMode_load_script` (`0x1060F700`) allocates its `0x400` and `0x80` line buffers on the heap via `op_new_array` (`0x101F55F0`), not on the stack.
   - `DSP_USR_DAT_WRITE` (`0x10618D80`, string `0x107A0184`) and `PC VENDOR` handlers expose no raw arbitrary-memory `poke` command; `"KB541.USR"` is not stored as a literal string in the FR80 image.
6. **Virtual Film Magazine with eight screen hooks and one NVRAM save guard**
   - `mods/filmsim/filmsim.s` (`4,064 B @ 0x107CD800`, SRAM state `@ 0x6A017000`) hooks `Screen 0x0113` primary vtable (`0x1070FDF8`) `+0x70` (`0x1070FE6C`, stock `0x1023382A` `ci_screen_on_show`, 1 ref in entire FW; immediately stamps the badge via `filmsim_refresh_live_osd` when `active_id != 0` to eliminate the `UiHostClient::show` `#0x02` preemption race) and `+0x78` (`0x1070FE74`, stock `0x10233DEA` `ci_screen_on_hide`, 1 ref in entire FW) plus all 4 `key_*` functions (`key_is_rising` `0x104B744E` is the sole UI-thread poller; `key_is_pressed` `0x104B73A2` is strictly read-only), `custom_image_get_ccm_desc` (`0x104F04F8` with full `R0..R3` preservation), and the 4-byte `osd_dma_commit` pointer at `0x104AF652`. A ninth hook at `0x1048B4F6` protects the stock UserSettings values during NVRAM saves.
   - Uses cold-boot dirty-SRAM sentinels (`"FLM1"`, `"POLL"`, `"FBV1"`, `"CISC"`), live `vptr` (`0x1070FDF8`) + `UiHostClient::m_isShown` (`+0x49`) verification, single-button `ERASE(0x26)` summon inside `Screen 0x0113` (preserving stock `GREEN` slider reset), active across repeated entries/exits in **OVF, LiveView, and Movie (`-MV`)**, 2-phase `swallow_grace` latch, native full-screen redraw (`0x104FB81E` + `0x10230018`) on menu close, compact slot-gated badge dynamically pixel-centered at `x_center = live_w/2 + 4, y = 352` (`x = 204..444, y = 352..399` for 10-char badges like `[C-CHROME]` on real `640×480` LCD), and zero visual/input side effects on the INFO home screen.
   - `python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_filmsim.bin` includes the mandatory `bugfix` module, checks the byte whitelist (including the 20-language strings for `ID=619` at `0x107CE800`) and section sums, and runs the nine-hook FrEmulator checks by default. `write-sd` also reads back the file. See the [FilmSim manual](../docs/mods/filmsim.md) and [Custom Image analysis](custom-image-and-filmsim.md).
