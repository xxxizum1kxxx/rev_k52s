import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Magic Lantern-style Video Assist HUD PoC inside Nikon FrEmulator (Phase 3 V7).
 *
 * Loads FR80 machine code assembled by tools/fr80_asm.py (from ml_video_hud_poc.s)
 * into emulator RAM at the unused ROM cave (0x107CD400). Never modifies firmware on disk.
 *
 * Feeds synthetic LiveView luma (160x120 @ 0xC0910000) and stereo 16-bit PCM
 * (64 frames @ 0xC0960000) and renders:
 *   - 2.35:1 cinema cropmarks
 *   - Zebra overexposure stripes (Y >= 235)
 *   - Focus peaking edges (|Gx|+|Gy| >= 48)
 *   - L/R stereo audio VU bars
 *   - Dynamic HUD strings via real firmware sprintf (0x106EEA1A) + osd_draw_string (0x1048354A)
 */
public class K5VideoHudHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;
    static final int Y_ADDR = 0xC0910000;
    static final int Y_W = 160;
    static final int Y_H = 120;
    static final int PCM_ADDR = 0xC0960000;
    static final int PCM_FRAMES = 64;
    static final int OSD_CTX = 0xC004CF2C;
    static final int STACK_TOP = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

    static int parseHexField(String json, String field) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(field) + "\"\\s*:\\s*\"(0x[0-9a-fA-F]+)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing field: " + field);
        return (int) Long.parseUnsignedLong(m.group(1).substring(2), 16);
    }

    static byte[] parseBytesHex(String json) {
        Pattern p = Pattern.compile("\"bytes_hex\"\\s*:\\s*\"([0-9a-fA-F]*)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing bytes_hex");
        String hex = m.group(1);
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }

    static int[] palette() {
        return new int[] {
            0x00000000, // 0: transparent
            0xFFF8FAFC, // 1: crisp white text fg
            0xCC0F172A, // 2: translucent slate bg
            0xFFF59E0B, // 3: amber 2.35:1 cropmarks
            0xFFEF4444, // 4: red-orange zebra / VU peak
            0xFF22C55E, // 5: neon green focus peaking
            0xFF10B981, // 6: VU normal green
        };
    }

    static void seedSyntheticInputs(DebuggableMemory mem) {
        // Synthetic 160x120 LiveView luma plane:
        //  - Smooth dark-to-bright sky gradient across top-right (clipping >= 235 -> Zebra!)
        //  - High-contrast concentric focus target in the center (strong edges -> Peaking!)
        for (int y = 0; y < Y_H; y++) {
            for (int x = 0; x < Y_W; x++) {
                int luma = 36 + (x * 110) / Y_W + (y < 52 ? ((52 - y) * 90) / 52 : 0);
                // Clip highlight patch in upper-right quadrant (guaranteed >= 235)
                if (x >= 100 && x <= 148 && y >= 32 && y <= 58) {
                    luma = 248;
                }
                // High-contrast crisp focus target in center
                int dx = x - 72;
                int dy = y - 64;
                if ((Math.abs(dx) <= 22 && Math.abs(dy) <= 18) &&
                        ((Math.abs(dx) >= 18) || (Math.abs(dy) >= 14) ||
                         (Math.abs(dx) <= 6 && Math.abs(dy) <= 6))) {
                    luma = 220;
                }
                if (Math.abs(dx) == 10 && Math.abs(dy) <= 12) {
                    luma = 20;
                }
                luma = Math.max(0, Math.min(255, luma));
                mem.store8(Y_ADDR + y * Y_W + x, luma);
            }
        }
        // Synthetic 64 stereo int16_t PCM frames (big-endian):
        //  - Left channel peaks near 27000 (-1.7 dBFS -> green + red VU peak!)
        //  - Right channel peaks near 14000 (-7.4 dBFS -> green VU bar!)
        for (int i = 0; i < PCM_FRAMES; i++) {
            int l = (int) Math.round(27000.0 * Math.sin(2.0 * Math.PI * i / 16.0));
            int r = (int) Math.round(14000.0 * Math.sin(2.0 * Math.PI * i / 12.0));
            mem.store16(PCM_ADDR + i * 4, l & 0xFFFF);
            mem.store16(PCM_ADDR + i * 4 + 2, r & 0xFFFF);
        }
    }

    static int blend(int bgRgb, int fgArgb) {
        int a = (fgArgb >>> 24) & 0xFF;
        if (a == 0) return bgRgb;
        int br = (bgRgb >>> 16) & 0xFF, bg = (bgRgb >>> 8) & 0xFF, bb = bgRgb & 0xFF;
        int fr = (fgArgb >>> 16) & 0xFF, fg = (fgArgb >>> 8) & 0xFF, fb = fgArgb & 0xFF;
        int r = (fr * a + br * (255 - a)) / 255;
        int g = (fg * a + bg * (255 - a)) / 255;
        int b = (fb * a + bb * (255 - a)) / 255;
        return 0xFF000000 | (r << 16) | (g << 8) | b;
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: K5VideoHudHarness <fw_dec.bin> <patch.json> <out_dir>");
            System.exit(2);
        }
        File image = new File(args[0]);
        String json = Files.readString(Path.of(args[1]));
        Path outDir = Path.of(args[2]);
        Files.createDirectories(outDir);

        int org = parseHexField(json, "org");
        byte[] patch = parseBytesHex(json);

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.setLogMemoryMessages(false);

        for (int i = 0; i < patch.length; i++) {
            mem.store8(org + i, patch[i] & 0xFF);
        }
        mem.store32(OSD_CTX, 0);
        for (int i = 0; i < FB_SIZE; i++) {
            mem.store8(FB_ADDR + i, 0);
        }
        seedSyntheticInputs(mem);

        FrCPUState cpu = new FrCPUState();
        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        cpu.clear();
        cpu.pc = org;
        cpu.setReg(4, Y_ADDR);
        cpu.setReg(5, PCM_ADDR);
        cpu.setReg(6, FB_ADDR);
        cpu.setReg(FrCPUState.SP, STACK_TOP);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);

        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 4_000_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(
                    String.format("Video HUD did not return cleanly: pc=0x%08X steps=%d", cpu.pc, steps));
        }

        int[] pal = palette();
        BufferedImage composite = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_ARGB);
        int cropPx = 0, zebraPx = 0, peakPx = 0, vuGreenPx = 0, textPx = 0;
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int luma = mem.loadUnsigned8(Y_ADDR + (y / 4) * Y_W + (x / 4));
                int bg = 0xFF000000 | (luma << 16) | (luma << 8) | luma;
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                if (v == 3) cropPx++;
                else if (v == 4) zebraPx++;
                else if (v == 5) peakPx++;
                else if (v == 6) vuGreenPx++;
                else if (v == 1) textPx++;
                int fg = v < pal.length ? pal[v] : 0xFF334155;
                composite.setRGB(x, y, blend(bg, fg));
            }
        }
        Path outPng = outDir.resolve("ml_video_hud.png");
        ImageIO.write(composite, "png", outPng.toFile());

        System.out.printf(
                "VideoHUD patch=%dB@0x%08X steps=%d cropPx=%d zebraRedPx=%d peakGreenPx=%d vuGreenPx=%d textPx=%d out=%s%n",
                patch.length, org, steps, cropPx, zebraPx, peakPx, vuGreenPx, textPx, outPng);
        if (cropPx < 1000 || zebraPx < 500 || peakPx < 200 || vuGreenPx < 500 || textPx < 1000) {
            System.err.println("FAIL: missing expected Video HUD overlay elements");
            System.exit(1);
        }
        System.out.println("PASS: FR80 Video Assist HUD rendered cropmarks, zebra, peaking, VU bars, and text.");
    }
}
