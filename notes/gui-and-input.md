English | [简体中文](gui-and-input.zh-CN.md)

# GUI, OSD, key matrix, and mode dial

> Provenance: static analysis of `fw/fwdc218b_dec.bin` (binary table dumps, disassembly, and string references). No claims are made from real-camera execution.

## 1. OSD and screen framework

| Address | Symbol / role | Notes |
| --- | --- | --- |
| `0x101F756E` | `ui_set_text` | General UI text setter |
| `0x10245F40` | `ui_show_debug_mode_label` | Displays `DEBUG MODE` / `PC VENDOR` depending on `0xC000468C` |
| `0x102A6CE6` | Screen Manager path | Dispatches active screens; vtable slots observed: draw = 37, key = 45 |
| `0x1060C722` | `factory_osd_draw` | Factory/test-mode OSD draw entry (calls `0x104AC19C` and `0x1061B840`) |
| `0x104AC19C` | OSD draw helper | Field getter/setter helper used by `factory_osd_draw` |
| `0x1061B840` | OSD text/layout helper | Companion helper used by `factory_osd_draw` |
| `0x106141CA` | `SwitchTest_instance` | Singleton for `SW TEST` diagnostic screen |
| `0x10614978` | `SwitchTest_draw` | Draws physical switch/dial names from the key matrix |
| `0x1002B75C` | String table base (`+9`) | Localized/label string table reference |

## 2. Complete 54-entry key matrix (`key_lookup` @ `0x104B72D8`)

`key_lookup` (`0x104B72D8`) maps key codes `0x00–0x35` to `{uint32 byte_idx, uint8 mask, ...}` (stride 8 bytes), read by `key_is_pressed` (`0x104B73A2`).
- Entries **`0x00–0x2B`** live at **`0x1077C7B0`** (44 entries).
- Entries **`0x2C–0x35`** live at **`0x1078191C`** (10 entries).
- **`0x2A` (`FDL`) and `0x2B` (`RDL`)** e-dials are **active-HIGH** (`mask=0xFF`); all other switch bits are active-LOW.
- Labels below come from `SwitchTest_draw` (`0x10614978`); blank labels are unmapped in that screen.

| Code | Byte idx | Mask | Extra `(b5,b6,b7)` | `SwitchTest_draw` label |
| --- | --- | --- | --- | --- |
| `0x00` | 0 | `0x01` | `(0,0,0)` | `SWS` (half-press shutter) |
| `0x01` | 0 | `0x02` | `(0,0,0)` | `SWR` (full-press shutter) |
| `0x02` | 0 | `0x04` | `(0,0,0)` | — |
| `0x03` | 0 | `0x08` | `(0,0,0)` | `CARD` |
| `0x04` | 0 | `0x10` | `(0,0,0)` | — |
| `0x05` | 0 | `0x20` | `(0,0,0)` | `AF` |
| `0x06` | 0 | `0x40` | `(0,0,0)` | `4WOK` (OK) |
| `0x07` | 0 | `0x80` | `(0,0,0)` | `MENU` |
| `0x08` | 1 | `0x70` | `(4,0,0)` | `POS` |
| `0x09` | 2 | `0x01` | `(0,0,0)` | `INFO` |
| `0x0A` | 2 | `0x02` | `(0,0,0)` | `DISP` (play/display) |
| `0x0B` | 2 | `0x04` | `(0,0,0)` | — |
| `0x0C` | 2 | `0x08` | `(0,0,0)` | — |
| `0x0D` | 2 | `0x10` | `(0,0,0)` | `AC` |
| `0x0E` | 2 | `0x20` | `(0,0,0)` | — |
| `0x0F` | 2 | `0x40` | `(0,0,0)` | — |
| `0x10` | 2 | `0x80` | `(0,0,0)` | — |
| `0x11` | 3 | `0x01` | `(0,0,0)` | `4WU` (Up) |
| `0x12` | 3 | `0x02` | `(0,0,0)` | `4WD` (Down) |
| `0x13` | 3 | `0x04` | `(0,0,0)` | `4WR` (Right) |
| `0x14` | 3 | `0x08` | `(0,0,0)` | `4WL` (Left) |
| `0x15` | 3 | `0x10` | `(0,0,0)` | `AEL` (AE-L) |
| `0x16` | 3 | `0x20` | `(0,0,0)` | `GREEN` |
| `0x17` | 3 | `0x40` | `(0,0,0)` | `XVAVSET` (EV / Av) |
| `0x18` | 3 | `0x80` | `(0,0,0)` | `PRV` (Preview) |
| `0x19` | 4 | `0x0F` | `(0,0,0)` | `MODE` |
| `0x1A` | 4 | `0x30` | `(0,0,0)` | — |
| `0x1B` | 4 | `0xC0` | `(0,0,0)` | — |
| `0x1C` | 5 | `0x01` | `(0,0,0)` | — |
| `0x1D` | 5 | `0x02` | `(0,0,0)` | `FLPOP` (Flash pop-up) |
| `0x1E` | 5 | `0x04` | `(0,0,0)` | `DOOR` |
| `0x1F` | 5 | `0x08` | `(0,0,0)` | — |
| `0x20` | 5 | `0x10` | `(0,0,0)` | `GP` |
| `0x21` | 5 | `0x20` | `(0,0,0)` | `ISO` |
| `0x22` | 5 | `0x40` | `(0,0,0)` | `LIVE` (Live View) |
| `0x23` | 5 | `0x80` | `(0,0,0)` | `36` |
| `0x24` | 6 | `0x03` | `(0,0,0)` | `AEMD` |
| `0x25` | 6 | `0x04` | `(0,0,0)` | `RAW` |
| `0x26` | 6 | `0x08` | `(0,0,0)` | `ERASE` (Delete) |
| `0x27` | 7 | `0x01` | `(0,0,0)` | — |
| `0x28` | 7 | `0x02` | `(0,0,0)` | — |
| `0x29` | 7 | `0x04` | `(0,0,0)` | — |
| `0x2A` | 9 | `0xFF` | `(0,0,0)` | `FDL` (Front e-dial, active-HIGH) |
| `0x2B` | 10 | `0xFF` | `(0,0,0)` | `RDL` (Rear e-dial, active-HIGH) |
| `0x2C` | 11 | `0x01` | `(0,0,0)` | — (`0x1078191C`) |
| `0x2D` | 11 | `0x02` | `(0,0,0)` | — (`0x1078191C`) |
| `0x2E` | 11 | `0x04` | `(0,0,0)` | — (`0x1078191C`) |
| `0x2F` | 12 | `0x0F` | `(0,0,0)` | — (`0x1078191C`) |
| `0x30` | 13 | `0xFF` | `(0,0,0)` | — (`0x1078191C`) |
| `0x31` | 14 | `0xFF` | `(0,0,0)` | — (`0x1078191C`) |
| `0x32` | 15 | `0x0F` | `(0,0,0)` | — (`0x1078191C`) |
| `0x33` | 16 | `0x01` | `(0,0,0)` | — (`0x1078191C`) |
| `0x34` | 16 | `0x02` | `(0,0,0)` | — (`0x1078191C`) |
| `0x35` | 16 | `0x04` | `(0,0,0)` | — (`0x1078191C`) |

## 3. 16-entry mode dial jump table (`0x107A10D0`)

| Value | Target handler | Label |
| --- | --- | --- |
| `0x00–0x04` | `0x10615504` | `-P` (Program) |
| `0x05` | `0x10615534` | `-X` (Flash X-sync) |
| `0x06` | `0x10615524` | `-S` (Sv) |
| `0x07` | `0x1061554C` | `-B` (Bulb) |
| `0x08–0x09` | `0x1061550C` | `-MV` (Movie) |
| `0x0A` | `0x1061551C` | `-A` (Av) |
| `0x0B` | `0x10615544` | `-TA` (TAv) |
| `0x0C` | `0x10615514` | `-G` (Green) |
| `0x0D` | `0x1061553C` | `-U` (User) |
| `0x0E` | `0x1061552C` | `-T` (Tv) |
| `0x0F` | `0x10615554` | `-M` (Manual) |
