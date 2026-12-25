English | [简体中文](bodycpu-fr.zh-CN.md)

# Body Control CPU (`KB541CPU.BIN`, Fujitsu FR `MB91Fxxx`)

> Provenance: static disassembly/Ghidra analysis (`ghidra/K5IIs_BodyCPU.gpr`, `fw/bodycpu_fr.bin`, `fw/fwdc218b_dec.bin`) and dynamic verification in FrEmulator (`tools/fremu/K5BodyCpuHarness.java`). No claims are made from real-camera execution.

## 1. Image layout & Ghidra stats

Extract cleanly with `python3 tools/pentax_fw.py extract-body fw/fwdc218b.bin fw/bodycpu_fr.bin`:
- Size: `0x80000` (512 KiB), SHA-256 `35c19573aa98750a09976c774ac7077254d4037b2f94a17254fc8d9d1293d843`.
- Header (`0x0000–0x007F`): magic `OIOSMUO`, copyright, model string `PENTAX K-5II s`, model code `541` (`0x021D`) at `0x60`, script id `77681` (`0x12F71`) at `0x64`, marker `0x021D021D A55A5AA5` at `0x70`.
- Linear mapping: **`0x00080000–0x000FFFFF`** (big-endian Fujitsu FR `MB91Fxxx`).
- Live calibration sector: `0x78000–0x7BFFF` (`0x000F8000–0x000FBFFF`, 16 KiB **`KB541CPU.ADJ`**, header `[0x00000006, 0x002F0000]`). Updater read-back check `FUN_104B5022` skips word indices `0x1E000..0x1EFFF` (`0x78000..0x7BFFF`) to preserve per-body calibration.
- Ghidra 12.2 (`fr81:BE:16:default`, `fcc911`, 2,524 seeds): **`3,190` functions**, **`179,193` instructions**, **only `1` error bookmark**.
- Top internal IO registers: `0xFFFFFF3E` (59), `0xFFFFFF7F` (52), `0xFFFFFF66` (23), `0xFFFFFF0F` (19), `0xFFFFFF4E` (19), `0xFFFFFF64` (12), `0xFFFFFE52` (11), `0xFFFFFE88` (11), `0xFFFFF942` (9).

## 2. Vector table (`TBR @ 0x000FFC00`) & reset execution

The hardware default `TBR` (`0x000FFC00`, file offset `0x7FC00`) holds 66 valid ROM vectors, with **14 unique non-default ISRs** (default stub `0x000C7DE8`):

| Vector / INT | Handler | Vector / INT | Handler |
| --- | --- | --- | --- |
| `0x00` (Reset) | `0x0008B55C` | `0x29` | `0x000C7CF0` |
| `0x11` | `0x000C7BC0` | `0x2D` | `0x000C7B7A` |
| `0x12` | `0x000C7C2A` | `0x33` | `0x000C7AA2` |
| `0x13` | `0x000C7C92` | `0x35` | `0x000C7AC6` |
| `0x14` | `0x000C7D6C` | `0x36` | `0x000C7AF4` |
| `0x26` | `0x000C7B26` | `0x38` | `0x000C7B22` |
| `0x39` | `0x000C7B24` | `0x3A` | `0x000C7A44` |

### FrEmulator verification (`tools/fremu/build.sh --body-cpu`)

`K5BodyCpuHarness.java` loads `fw/bodycpu_fr.bin` at `0x00080000`, maps executable internal RAM `0x00030000–0x00047FFF`, seeds a BSS sentinel (`0xDEADBEEF` at `0x0003FFBC`), and executes from reset `0x0008B55C`:
```text
Body-CPU magic="OIOSMUO" model="PENTAX K-5II s" code=541 (0x21D) scriptId=77681
TBR=0x000FFC00 reset=0x0008B55C uniqueNonDefaultISRs=14
ADJ@0x000F8000 hdr=[0x00000006, 0x002F0000]
Reset slice steps=40827 stopPc=0x0003E30A sp=0x0003FFE4 bss_word=0x00000000
PASS: Body-CPU FR image verified and reset slice executed in FrEmulator.
```
The reset code initializes `SP = 0x0003FFFC`, zeroes BSS (`0xDEADBEEF → 0x00000000`), copies initialized data from `0x000FCA54`, and jumps into its RAM-resident boot stub at `0x0003E30A` (`RP = 0x000C68CA`).

## 3. FR80 ↔ Body-CPU IPC protocol (62 wrappers, `cmd 0x00–0x3C`)

Main CPU calls `body_ipc_send` (`0x1049D3EA`), indexing two 2-byte-stride descriptor tables:
- **Packet group headers (`0x1077F418`, 16 entries indexed by `R6`)**: `[0]=0x80, [1]=0x81, [2]=0x82, [3]=0x83, [4]=0x84, [5]=0x85, [6]=0x86, [7]=0x87, [8]=0x88, [9]=0x90, [10]=0x91, [11]=0x92, [12]=0x93, [13]=0x94, [14]=0x95, [15]=0x99`.
- **Subcommand/length table (`0x1077F43A`, 62 entries indexed by `R7 = 0x00..0x3D`)**: pairs `(subcmd, wire_len)` (notable long payloads: `0x04` → `0x27` / 39 B, `0x38` → `0x1A` / 26 B, `0x2B` & `0x34` → `0x07` / 7 B).

Complete mapping of all 62 FR80 wrapper functions (`0x1049C11A..0x1049CBF6`):

| Group (`R6`) | Header (`0x1077F418`) | Command IDs (`R7`) | FR80 wrapper range | Notable commands |
| --- | --- | --- | --- | --- |
| `0x02` | `0x82` | `0x00..0x07` (8) | `0x1049C11A..0x1049C258` | `0x04` (39 B payload), `0x05` (4 B) |
| `0x03` | `0x83` | `0x08..0x0B` (4) | `0x1049C286..0x1049C30E` | `0x0A` (3 B) |
| `0x04` | `0x84` | `0x0C..0x10` (6 wrappers; `0x10` ×2) | `0x1049C334..0x1049C432` | `0x10` (4 B) |
| `0x05` | `0x85` | `0x11..0x26` (22) | `0x1049C45A..0x1049C7F2` | **`0x24`** (`body_ipc_af_mode`, `0..3`), **`0x25`** (`body_ipc_af_corr`, BE16 µm) |
| `0x06` | `0x86` | `0x27..0x29` (3) | `0x1049C824..0x1049C880` | `0x27/0x28` (2 B) |
| `0x07` | `0x87` | `0x2A..0x39` (16) | `0x1049C8A6..0x1049CB58` | `0x2B/0x34` (7 B), `0x2D/0x33` (5 B), `0x38` (26 B) |
| `0x08` | `0x88` | `0x3A..0x3C` (3) | `0x1049CB86..0x1049CBF6` | 1 B each (`0x3C` @ `0x1049CBD6`, caller `0x105D5016`) |

Correction from `K5BodyCpuHarness --disasm`: on the Body-CPU side, `0x000EC658` (60 entries) is a 3×3 neighborhood `uint16_t` averaging routine table (`>> 3`), not the wire IPC command dispatcher (`notes/bodycpu-names.tsv`). The real prologue-backed Body-CPU dispatch tables (`0x000EF0B0` 40 entries, `0x000F0B0C` 22 entries, `0x000F5FA4` 342 entries — K-mount lens serial/command dispatcher) and K-mount lens / `KB541ADJ.CSV` protocols are documented in [lens-and-body-ipc.md](lens-and-body-ipc.md). Confirmed Body-CPU bugs (**S4-B7** unchecked `0x000F5FA4` index, **S4-B8** `0xFF→0x00` open-bus timeout collision) are tracked in [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md).

## 4. Major Body-CPU pointer tables

Static scan of `0x00080100..0x000F7FFF` found 29 ROM jump/dispatch tables (≥16 entries each), led by:
- `0x000EC658` (60 entries — `0x00..0x3B` command table)
- `0x000EC908` (545 entries), `0x000EF804` / `0x000EFC04` (two back-to-back 256-entry TX/RX IPC framing tables), `0x000F1724` (1,756 entries), `0x000F68A0` (809 entries). See also Wave 3 SAFOX X `COLOR CORT` (`0x000E5EE6`) and **`W3D-B1/B4/B5/B6`** in [lens-and-body-ipc.md](lens-and-body-ipc.md) and [firmware-bugs-and-audit.md](firmware-bugs-and-audit.md).
