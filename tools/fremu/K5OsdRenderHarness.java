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
import java.nio.charset.StandardCharsets;

/**
 * In-memory-only FrEmulator OSD rendering PoC for K-5 IIs 1.07.
 * Calls the firmware's own 24x48 anti-aliased bitmap font renderer
 * (osd_draw_string @ 0x1048354A -> osd_draw_glyph @ 0x104835D0, font table @ 0x100F63B0)
 * against a simulated 640x480 8-bpp framebuffer in SDRAM, and exports a PNG.
 * NEVER modifies firmware on disk.
 *
 * Usage:
 *   K5OsdRenderHarness fw/fwdc218b_dec.bin [--out path.png]
 */
public class K5OsdRenderHarness {
    static final int OSD_DRAW_STRING = 0x1048354A;
    static final int FB_BASE = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int CTX_ADDR = 0xC0F00100;
    static final int STR_ADDR = 0xC0F00200;
    static final int STK_ADDR = 0xC0F80000;
    static final int RET_TRAP = 0x10ABFFF0;

    static int drawLine(DebuggableMemory mem, String text, int xCell, int yCell, int fg, int arg0E) throws Exception {
        byte[] bytes = (text + "\0").getBytes(StandardCharsets.US_ASCII);
        for (int i = 0; i < bytes.length; i++) {
            mem.store8(STR_ADDR + i, bytes[i] & 0xFF);
        }

        int sp = STK_ADDR - 0x40;
        // Stack args for osd_draw_string @ 0x1048354A:
        //   sp+0x00 (u32): fb_ptr
        //   sp+0x06 (u16): stride (FB_W)
        //   sp+0x0A (u16): height/pad (FB_H)
        //   sp+0x0E (u16): bg/step (1 for 2x12=24px glyph halves)
        //   sp+0x12 (u16): fg color index
        mem.store32(sp + 0x00, FB_BASE);
        mem.store16(sp + 0x06, FB_W);
        mem.store16(sp + 0x0A, FB_H);
        mem.store16(sp + 0x0E, arg0E);
        mem.store16(sp + 0x12, fg);

        FrCPUState cpu = new FrCPUState();
        cpu.clear();
        cpu.pc = OSD_DRAW_STRING;
        cpu.setReg(15, sp);
        cpu.setReg(14, STK_ADDR);
        cpu.setReg(17, RET_TRAP);
        cpu.setReg(4, CTX_ADDR);
        cpu.setReg(5, STR_ADDR);
        cpu.setReg(6, xCell);
        cpu.setReg(7, yCell);

        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        int steps = 0;
        while (cpu.pc != RET_TRAP && steps < 2_000_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_TRAP) {
            throw new IllegalStateException(
                    String.format("osd_draw_string did not return (pc=0x%08X steps=%d)", cpu.pc, steps));
        }
        return steps;
    }

    static void drawBorder(DebuggableMemory mem, int x0, int y0, int x1, int y1, int color) {
        for (int x = x0; x <= x1; x++) {
            mem.store8(FB_BASE + y0 * FB_W + x, color);
            mem.store8(FB_BASE + y1 * FB_W + x, color);
        }
        for (int y = y0; y <= y1; y++) {
            mem.store8(FB_BASE + y * FB_W + x0, color);
            mem.store8(FB_BASE + y * FB_W + x1, color);
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5OsdRenderHarness <fw_dec.bin> [--out path.png]");
            System.exit(2);
        }
        File image = new File(args[0]);
        String outPath = "/tmp/k5iis_osd_hud_poc.png";
        for (int i = 1; i + 1 < args.length; i++) {
            if ("--out".equals(args[i])) {
                outPath = args[i + 1];
            }
        }

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.setLogMemoryMessages(false);

        int totalSteps = 0;
        // Confirmed from osd_draw_glyph @ 0x104837BE palette slots:
        //   slot 0 (R9, stack+0x12) = glyph cell background
        //   slot 1 (0x00)           = glyph outline (1 px dark border)
        //   slot 2/3 (R8, stack+0x0E) = glyph interior fill (pass 1 -> index 1, triggers 2x12=24px halves)
        totalSteps += drawLine(mem, "PENTAX K-5 IIs 1.07", 2, 1, 0x20, 1);
        totalSteps += drawLine(mem, "ML-HUD POC: 541", 2, 3, 0x21, 1);
        totalSteps += drawLine(mem, "FR80 FONT 24x48", 2, 5, 0x22, 1);
        totalSteps += drawLine(mem, "TBR 10001C00 OK", 2, 7, 0x23, 1);

        // Simple HUD frame around the firmware-rendered glyphs
        drawBorder(mem, 16, 16, FB_W - 17, FB_H - 17, 0x30);
        drawBorder(mem, 18, 18, FB_W - 19, FB_H - 19, 0x30);

        BufferedImage img = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_RGB);
        int nonZero = 0;
        int glyphPixels = 0;
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int idx = mem.loadUnsigned8(FB_BASE + y * FB_W + x);
                int rgb;
                if (idx == 0) {
                    rgb = 0x0E1217; // transparent / dark outline
                } else {
                    nonZero++;
                    if (idx == 1) {
                        // Firmware glyph interior fill (R8=1), colored by row band
                        if (y < 140) {
                            rgb = 0xF5F8FC;
                        } else if (y < 236) {
                            rgb = 0x4CE88A;
                        } else if (y < 332) {
                            rgb = 0x5CC8FF;
                        } else {
                            rgb = 0xFFD24C;
                        }
                        glyphPixels++;
                    } else if (idx == 0x20 || idx == 0x21 || idx == 0x22 || idx == 0x23) {
                        rgb = 0x1E2633; // subtle translucent HUD badge backing
                    } else if (idx == 0x30) {
                        rgb = 0x5CC8FF; // HUD frame border
                    } else {
                        rgb = 0x808080;
                    }
                }
                img.setRGB(x, y, rgb);
            }
        }

        File outFile = new File(outPath);
        if (outFile.getParentFile() != null) {
            outFile.getParentFile().mkdirs();
        }
        ImageIO.write(img, "PNG", outFile);
        System.out.printf("OSD render steps=%d nonZero=%d glyphPixels=%d out=%s%n",
                totalSteps, nonZero, glyphPixels, outFile.getAbsolutePath());
        if (glyphPixels < 5000) {
            System.err.println("FAIL: too few rendered glyph pixels");
            System.exit(1);
        }
        System.out.println("PASS: real firmware osd_draw_string rendered HUD PNG in FrEmulator.");
    }
}
