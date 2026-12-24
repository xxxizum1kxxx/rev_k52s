[English](osd-and-vram.md) | 简体中文

# OSD、点阵字库引擎与 FrEmulator HUD 渲染 PoC

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态反汇编与 Nikon FrEmulator 实时执行固件自身字体渲染器（`tools/fremu/K5OsdRenderHarness.java`）。本文未在实机上验证。

## 1. 工厂 OSD 绘制管线

| 地址 | 角色 | 说明 |
| --- | --- | --- |
| `0x1060CF32` | `DISPLAY TEST` 界面入口 | 以 `"DISPLAY TEST"`（`0x1079F984`）调用 `factory_osd_draw`（`0x1060C722`） |
| `0x1060C722` | `factory_osd_draw(ctx, row, col, str)` | 经 `0x10483518` 获取 OSD 单例并把显存/几何参数传给 `0x1048354A` |
| `0x10483518` | `osd_ctx_instance()` | 懒初始化位于 `0xC004CF2C` 的全局 OSD 上下文（标志 `0xC004CF30`） |
| `0x1048354A` | `osd_draw_string(ctx, str, x_cell, y_cell, ...)` | 字符网格步长：`x = x_cell * 24`（`0x18`），`y = y_cell * 48`（`0x30`）；覆盖 ASCII `0x20..0x86` |
| `0x104835D0` | `osd_draw_glyph(fb, glyph_ptr, x_px, y_px, ...)` | 经跳转表 `0x100F8AF0` 解压 2-bpp 字形至 `0x248` 字节栈缓冲并写入 8-bpp 显存 |
| `0x100F63B0` | 字库偏移表（103 项） | 相对 `0x100F654C` 的 `uint32_t` 偏移（ASCII `0x20..0x86`） |
| `0x104AC19C` | 屏幕缓冲获取辅助 | 读取 `*(ctx + 0xC4)` → `*(obj + 0x40)` |
| `0x1061B840` | 显存指针访问器 | 读取 `*(buf + 0x08)` |

## 2. `osd_draw_string` 精确调用约定与 2-bpp 调色板

传给 `0x1048354A(R4=ctx, R5=str, R6=x_cell, R7=y_cell)` 的栈参数：

| 调用方 `R15` 偏移 | 类型 | 含义 |
| --- | --- | --- |
| `+0x00` | `uint32_t` | 目标 8-bpp 索引色帧缓冲指针（`fb_ptr`） |
| `+0x06` | `uint16_t` | 行步长 stride（像素/字节，如 `640`） |
| `+0x0A` | `uint16_t` | 缓冲区高度 / 保留 |
| `+0x0E` | `uint16_t` | 字形内部填充色索引（`R8`）与半宽步进（填 `1` 依次绘制左右两个 12 px 半块 = 24 px） |
| `+0x12` | `uint16_t` | 字符单元背景色索引（`R9`） |

`osd_draw_glyph`（`0x104837BE..0x104837CC`）在 `R14-4..R14-1` 建立 4 项 2-bpp 调色板：
- `0`：单元背景色（`R9`，调用方 `R15+0x12`）
- `1`：`0x00`（1 px 深色描边 / 透明边框）
- `2`、`3`：字形内部填充色（`R8`，调用方 `R15+0x0E`）

每个字形尺寸为 24 px 宽（`6` 字节压缩 × `4` 像素/字节）× 48 px 高（`0x30`）。

## 3. UI 精灵/图标资源包（`0x10100000`）

除 `24×48` 调试字库外，固件内嵌 **799 项（Table 0）+ 158 项（Table 1）** 压缩 8-bpp UI 精灵/图标包（Stage-1 软件 Zero-RLE + Stage-2 PRIME II 硬件解码 @ `0x40090000`）与 **903×21** 多语言 UI 字符串表，详见 [ui-assets-and-strings.zh-CN.md](ui-assets-and-strings.zh-CN.md) 与 `tools/dump_ui_assets.py`。

## 4. FrEmulator HUD PNG 渲染 PoC

`tools/fremu/K5OsdRenderHarness.java` 在 FrEmulator 内存中直接调用**固件原生 FR80 `osd_draw_string`（`0x1048354A`）**绘制到模拟 `640×480` 8-bpp 帧缓冲（`0xC0800000`），不修改磁盘上的任何固件字节，并导出离线 PNG：

```bash
tools/fremu/build.sh --osd-demo --out /tmp/k5iis_osd_hud_poc.png
```

实测输出：
```text
OSD render steps=777514 nonZero=60833 glyphPixels=15016 out=.../k5iis_osd_hud_poc.png
PASS: real firmware osd_draw_string rendered HUD PNG in FrEmulator.
```
人工目视核验 PNG：`"PENTAX K-5 IIs 1.07"`、`"ML-HUD POC: 541"`、`"FR80 FONT 24x48"`、`"TBR 10001C00 OK"` 均带清晰 1 px 描边，确认由原厂字库解码器准确渲染。

## 5. `ENABLE_RELEASE_LAP_TIME_DISPLAY` 消费方（`0x102AA564`）

`0x102AA564` 内部调用 `obj+0x374` 的状态检查（`0x104F904C` / `0x104F9018` / `0x104F9096`），并通过 `0x10533E56` 校验 `obj+0x350 == 1`，仅当成立时才把 `half[0x6E8]`（`0x10533E6E`）写入 `R9+0x08`（`R9+0x0C = 3`），解释了常规单拍与连拍界面为何无叠加显示。
