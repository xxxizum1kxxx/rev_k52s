English | [简体中文](osd-and-vram.zh-CN.md)

# OSD, bitmap font engine, and FrEmulator HUD rendering PoC

> Provenance: static disassembly of `fw/fwdc218b_dec.bin` and live execution of the firmware's own font renderer inside Nikon FrEmulator (`tools/fremu/K5OsdRenderHarness.java`). No claims are made from real-camera execution.

## 1. Factory OSD drawing pipeline

| Address | Role | Notes |
| --- | --- | --- |
| `0x1060CF32` | `DISPLAY TEST` screen entry | Calls `factory_osd_draw` (`0x1060C722`) with `0x1079F984` (`"DISPLAY TEST"`) |
| `0x1060C722` | `factory_osd_draw(ctx, row, col, str)` | Gets OSD singleton via `0x10483518` and forwards framebuffer/geometry to `0x1048354A` |
| `0x10483518` | `osd_ctx_instance()` | Lazily initializes global OSD context at `0xC004CF2C` (init flag `0xC004CF30`) |
| `0x1048354A` | `osd_draw_string(ctx, str, x_cell, y_cell, ...)` | Cell step: `x = x_cell * 24` (`0x18`), `y = y_cell * 48` (`0x30`); ASCII `0x20..0x86` |
| `0x104835D0` | `osd_draw_glyph(fb, glyph_ptr, x_px, y_px, ...)` | Decodes RLE/packed 2-bpp glyph into a `0x248`-byte stack buffer via jump table `0x100F8AF0` and blits to 8-bpp framebuffer |
| `0x100F63B0` | Font offset table (103 entries) | `uint32_t` offsets relative to `0x100F654C` (`ASCII 0x20..0x86`) |
| `0x104AC19C` | Screen buffer getter helper | Reads `*(ctx + 0xC4)` → `*(obj + 0x40)` |
| `0x1061B840` | Framebuffer pointer accessor | Reads `*(buf + 0x08)` |

## 2. Exact `osd_draw_string` ABI & 2-bpp palette

Stack frame passed to `0x1048354A(R4=ctx, R5=str, R6=x_cell, R7=y_cell)`:

| Caller `R15` offset | Type | Meaning |
| --- | --- | --- |
| `+0x00` | `uint32_t` | Destination 8-bpp indexed framebuffer pointer (`fb_ptr`) |
| `+0x06` | `uint16_t` | Row stride in pixels/bytes (`width`, e.g. `640`) |
| `+0x0A` | `uint16_t` | Buffer height / reserved |
| `+0x0E` | `uint16_t` | Glyph interior fill index (`R8`) & half-pass step (`1` draws both 12-px halves → 24 px wide) |
| `+0x12` | `uint16_t` | Glyph cell background index (`R9`) |

Inside `osd_draw_glyph` (`0x104837BE..0x104837CC`), the 2-bpp decoded pixels index a 4-entry stack palette at `R14-4..R14-1`:
- `0`: cell background (`R9`, caller `R15+0x12`)
- `1`: `0x00` (1-px dark outline / transparent border)
- `2`, `3`: glyph interior fill (`R8`, caller `R15+0x0E`)

Each character row is 24 px wide (`6` packed bytes × `4` pixels/byte) × 48 px tall (`0x30`).

## 3. UI sprite / icon pack (`0x10100000`)

Separate from the `24×48` debug font, the firmware embeds **799-entry** (Table 0) + **158-entry** (Table 1) compressed 8-bpp UI sprite/icon packs (Stage-1 software Zero-RLE + Stage-2 PRIME II hardware codec @ `0x40090000`) and a **903×21** localized UI string table — see [ui-assets-and-strings.md](ui-assets-and-strings.md) and `tools/dump_ui_assets.py`.

## 4. FrEmulator HUD PNG rendering PoC

`tools/fremu/K5OsdRenderHarness.java` executes the **real FR80 `osd_draw_string` (`0x1048354A`)** against a simulated `640×480` 8-bpp framebuffer (`0xC0800000`) inside FrEmulator RAM — zero firmware bytes modified on disk — and writes a PNG:

```bash
tools/fremu/build.sh --osd-demo --out /tmp/k5iis_osd_hud_poc.png
```

Verified result:
```text
OSD render steps=777514 nonZero=60833 glyphPixels=15016 out=.../k5iis_osd_hud_poc.png
PASS: real firmware osd_draw_string rendered HUD PNG in FrEmulator.
```
Visually inspected rendered PNG: crisp outlined `"PENTAX K-5 IIs 1.07"`, `"ML-HUD POC: 541"`, `"FR80 FONT 24x48"`, and `"TBR 10001C00 OK"` rendered pixel-accurately by Pentax's own font decoder.

## 5. `ENABLE_RELEASE_LAP_TIME_DISPLAY` consumer (`0x102AA564`)

The lap-time UI updater at `0x102AA564` calls `0x104F904C` / `0x104F9018` / `0x104F9096` (on `obj+0x374`), checks `obj+0x350 == 1` via `0x10533E56`, and only then copies `half[0x6E8]` (`0x10533E6E`) into `R9+0x08` with state `R9+0x0C = 3`. That explains why normal single/continuous shooting UI (where `obj+0x350 != 1`) shows no visible overlay.
