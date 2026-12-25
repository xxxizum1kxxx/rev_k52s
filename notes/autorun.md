English | [简体中文](autorun.zh-CN.md)

# `AUTORUN.541` specification (K-5 IIs, firmware 1.07)

All 25 keywords, error codes, and parser quirks below were verified by running the firmware's own `AutoTest` / `Autorun` FR80 code (`0x106094C8`, `0x1060A3E2`, `0x1060A3EC`, `0x1060A48C`, `0x1060A65E`, `0x1060A75A`) inside Nikon FrEmulator (`tools/fremu/K5AutorunHarness.java`). Raw probe output: [fremulator_autorun_probe.txt](fremulator_autorun_probe.txt).

## 1. Entry condition & format rules

- **Trigger**: `Boot_special_poweron` (`0x105E81D8`) → `Boot_try_autorun` (`0x105E4A42`) runs `C:\AUTORUN.541` (`0x1079F264`, formatted with model code `541`) when **`SCRIPT_EN_MODE` is on** and the file exists.
- **Output log**: `FILEOUT` appends lines (with `\r\n`) to `C:\CHKDAT.541` (`0x1079F274`) via `Autorun_append_chkdat` (`0x10609DA4`).
- **Size limits**:
  - Max file size: `0x4E20` = **20,000 bytes** (`0x1060943A`).
  - Max line length: `0xA0` = **160 bytes** (`0x1060B166`).
- **Line endings**: **CRLF (`0x0D 0x0A`) is mandatory** (`0x1060B138`). Bare LF will not split lines cleanly.
- **Comments & whitespace** (`0x1060B186`, `0x1060B20A`):
  - Leading ASCII spaces, `,`, `\t`, and Shift-JIS fullwidth spaces (`0x81 0x40`) are stripped.
  - `//` starts a line comment (blanked during pre-processing at `0x1060A48C`).
  - Labels end with `:` (`0x3A`, stored at `autorun + 0xA0`, terminated by `-1`).
  - Keywords are **case-insensitive** (`a-z` uppercased at `0x1060A6DE`).
  - Integer literals (`0x1060B226`, format table `0x1079F357`): `0x...` hex, `0...` octal, otherwise decimal.

## 2. Correction: no external camera-command table

Earlier notes suggested that non-keyword lines were forwarded to a camera-command layer. Disassembly and emulation prove that **K-5 IIs 1.07 has no external camera-command table inside `AUTORUN.541`**:

- `0x1060A6D2` scans the 25 fixed entries at `0x1079F068` (9-byte stride, `25 * 9 = 0xE1` bytes).
- When no entry matches, `0x1060A71C` sets `id = 0x1A` and returns `R4 = 1`.
- `0x106094EE` treats any non-zero return as "continue to next line", silently skipping unrecognized lines (`NO_SUCH_CMD` verified in FrEmulator: `OK`, no error).

## 3. Built-in keyword table (25 entries @ `0x1079F068`, jump table @ `0x1079EFD4`)

| # | Keyword | Handler | Risk | Notes |
| --- | --- | --- | --- | --- |
| 00 (`0x00`) | `END` | `0x1060950A` | read-only | terminate script |
| 01 (`0x01`) | `EXIT` | `0x10609510` | read-only | terminate script immediately |
| 02 (`0x02`) | `PAUSE` | `0x10609516` | read-only | wait for key press |
| 03 (`0x03`) | `WAIT` | `0x1060951C` | read-only | sleep for duration |
| 04 (`0x04`) | `GOTO` | `0x10609524` | control-flow | jump to `LABEL:` |
| 05 (`0x05`) | `IFGOTO` | `0x1060952C` | control-flow | conditional jump to `LABEL:` |
| 06 (`0x06`) | `ALLCLR` | `0x10609534` | read-only | clear screen & reset row cursor (`+0x28 = 0`) |
| 07 (`0x07`) | `CLS` | `0x1060953A` | read-only | requires 3 integer arguments; bare `CLS` raises `ERR 0x90` |
| 08 (`0x08`) | `PRINT` | `0x10609542` | read-only | print text line on LCD rows 0..9 (`0x1060A2C6` → `0x10609A98`) |
| 09 (`0x09`) | `LANGUAGE` | `0x1060954A` | read-only | select display language |
| 10 (`0x0A`) | `COLOR` | `0x10609552` | read-only | set text color attribute |
| 11 (`0x0B`) | `$` | `0x1060955A` | control-flow | string variable / assignment |
| 12 (`0x0C`) | `%` | `0x10609562` | control-flow | integer variable / assignment |
| 13 (`0x0D`) | `GOSUB` | `0x1060956A` | control-flow | call subroutine `LABEL:` |
| 14 (`0x0E`) | `IFGOSUB` | `0x10609572` | control-flow | conditional subroutine call |
| 15 (`0x0F`) | `RETURN` | `0x1060957A` | control-flow | return from subroutine |
| 16 (`0x10`) | `IF` | `0x10609580` | control-flow | conditional block |
| 17 (`0x11`) | `ELSE` | `0x10609588` | control-flow | else branch |
| 18 (`0x12`) | `WHILE` | `0x10609590` | control-flow | loop construct |
| 19 (`0x13`) | `INTERVAL` | `0x10609598` | control-flow | interval timing control |
| 20 (`0x14`) | `CYCLE` | `0x106095A0` | control-flow | cycle count control |
| 21 (`0x15`) | `FILEOUT` | `0x106095A8` | sd-append | append line + `\r\n` to `C:\CHKDAT.541` |
| 22 (`0x16`) | `FSEARCH` | `0x106095B0` | read-only | search SD file |
| 23 (`0x17`) | `TIMERON` | `0x106095B8` | read-only | start script timer |
| 24 (`0x18`) | `TIMEROFF` | `0x106095C0` | read-only | stop script timer |

## 4. Error codes (`0x10609C18`, jump table @ `0x1079F21C`)

| Code | Message | Handler |
| --- | --- | --- |
| `0x80` | `Command Error` | `0x10609C36` |
| `0x81` | `Command Not Support` | `0x10609C40` |
| `0x82` | `Command is Rejected` | `0x10609C4A` |
| `0x83` | `Illegal Parameter` | `0x10609C54` |
| `0x90` | `Syntax Error` | `0x10609C5E` |
| `0x91` | `Data Over Flow` | `0x10609C68` |
| other | `Unknown Error` | `0x10609C72` |

After an error, `0x10609C9C` also displays `Script is Finished` (`0x1079F208`).

## 5. Pre-script handshake & `0x82 Command is Rejected` root cause

Before line 1 runs, `AutoTest_start` (`0x10609372`) calls `0x1060B090(this->+0x60)`, which submits command `(group=0x20, cmd=0x08)` with arguments `(param=0x191, value=0)`:

1. `0x1060B090` → `0x1060B7BA(0x20, 0x08)` → `0x1060BC24` → `InternalCmdBroker` (`0x105CD10E` → `0x105CCC68`, distinct from the USB/`PC VENDOR` broker `0x105CD426`).
2. `0x105CCDEE` returns `0x82` immediately if the broker mailbox/queue allocation fails (`0x101F56A0`).
3. Otherwise `0x105CCF94` → `0x105CD042` dispatches `group = 0x20` to the handler registered at `0x105DA3AA` (`0x105E0F14`, vtable `0x1079AB90`, also serving slot `0x21`).
4. **Outer gate (`0x105E101C`)**: checks `0x1049E2F8(mgr, 2) ∈ {2, 3}`; otherwise returns `0x84`.
5. **Inner gate (`0x105E1590` → `0x105E3206(this, 0x191, 0)` → `0x105E31E8`)**: checks `0x1049E2F8(mgr, 0) == 1`; if not equal, returns **`0x82` (`Command is Rejected`)**. When equal, it writes camera setting `0x191` (`0x100 + 0x91`) to `0` via `0x1048E586` (inside transaction helpers `0x1048D0B8`/`0x1048D0DC`) and returns `0x00`.

Broker-status-to-AUTORUN-error mapping (`0x1060BCFC`, jump table `0x1079F498`): `0x02 → 0x80`, `0x04 → 0x81`, `0x08 → 0x82`, `0x10 → 0x83`, `0x20 → 0x84`.

Verified dynamically in FrEmulator (`tools/fremu/build.sh --autorun --probe-handshake`, no real hardware):

| `mode2` (`0x1049E2F8(mgr, 2)`) | `mode0` (`0x1049E2F8(mgr, 0)`) | Result | Setting write |
| --- | --- | --- | --- |
| `0` | `0` | `0x84` (outer gate) | none |
| `2` | `0` or `2` | `0x82` (`Command is Rejected`) | none |
| `2` or `3` | `1` | `0x00` (`OK`) | `(0x191, 0)` |

On cleanup, `0x1060B0CE` sends `(0x00, 0x09)` with `(1, 0)`.

### Concrete State Object & `boot_class` Truth Table (`0x105E7D76`)

`AutorunSlot20_init` (`0x105E0F9E`) stores **`*(settings_c + 0x08)`** (not `settings_c` `0xC005C2F4` itself) into `this+0x10`. The boot-time synchronizer **`0x105E7D76(boot_info)`** (called from `0x105E64F6`, `0x105E6564`, `0x105E67A4`) populates `field 0` (jump table `0x1079B4FC`) and `field 2` (jump table `0x1079B50C`) via `body_state_set` (`0x1049E19E`), and copies persistent flags into fields `3..5` (`DEBUG_MODE` `0x105EC2A2`, `0x105EC2B4`, `WRITE_CF_VNDR` `0x105EC2C6`):

| `boot_class` | `field 0` (needs `1`) | `field 2` (needs `2` or `3`) | Handshake result |
| --- | --- | --- | --- |
| `0` | `3` | `1` or `2` (`subflag ? 1 : 2`) | `0x84` / `0x82` |
| `1` | `2` | `4` | `0x84` |
| **`2`** | **`1`** | **`3`** | **`0x00 OK`** |
| `3` | `1` | `0` | `0x84` |
| `≥ 4` | `0` | `5` (if `4`) / `0` | `0x84` |

Only `boot_class == 2` simultaneously satisfies both gates (`field 0 == 1`, `field 2 == 3`) without patching firmware.

- **Hardware Bench Verification (K-5 IIs 1.07, `DEBUG_MODE + SW_DEBUG_MENU + SCRIPT_EN_MODE` enabled, read-only `AUTORUN.541`)**:
  - Closed-door normal power-on, as well as holding `PLAY (▶)`, `OK`, or `INFO` at power-on, all reproduced **`0x82 Command is Rejected` / `Script is Finished`** (`boot_class == 0`, zero `CHKDAT.541` written).
  - Card-door-open power-on hit the card-door interlock shutdown without running `AUTORUN.541`.
  - Confirms `boot_class == 2` is **not** triggered by standard camera buttons or the card-door switch, requiring external USB/factory-jig boot or an in-firmware handshake bypass at `0x105E1590`.

## 6. Tooling

```bash
python3 tools/make_autorun.py presets
python3 tools/make_autorun.py commands --risk read-only
python3 tools/make_autorun.py check sdcard/autorun-hello/AUTORUN.541 --emulate
tools/fremu/build.sh --autorun --probe-all
tools/fremu/build.sh --autorun --probe-handshake
```
