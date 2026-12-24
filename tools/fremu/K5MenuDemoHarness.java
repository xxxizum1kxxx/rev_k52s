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
 * Interactive multi-page Magic Lantern-style OSD menu PoC inside Nikon FrEmulator.
 *
 * Loads FR80 machine code assembled by tools/fr80_asm.py (from ml_menu_poc.s)
 * into emulator RAM at the unused 204 KiB ROM cave (0x107CD000).
 * Never modifies firmware files on disk.
 *
 * Demonstrates two frames driven by the real firmware key_is_pressed (0x104B73A2),
 * fwhdr_get_model_code (0x1047E176), sprintf (0x106EEA1A), and osd_draw_string (0x1048354A):
 *   - Frame 0: no buttons pressed -> Page 0 [INFO], cursor row 0
 *   - Frame 1: 4WR (0x13) + 4WD (0x12) active-LOW pressed -> Page 1 [PARAM], cursor row 1
 *
 * Usage:
 *   K5MenuDemoHarness fw/fwdc218b_dec.bin <patch.json> <out_dir>
 */
public class K5MenuDemoHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;
    static final int STATE_ADDR = 0xC0900000;
    static final int KEYOBJ_ADDR = 0xC0900040;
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

    static int[] renderPalette() {
        return new int[] {
            0xFF0B1220, // 0: translucent dark slate bg
            0xFFF8FAFC, // 1: crisp white fg
            0xFF1D4ED8, // 2: title bar blue
            0xFFB45309, // 3: cursor highlight amber
        };
    }

    static BufferedImage dumpFb(DebuggableMemory mem) {
        int[] pal = renderPalette();
        BufferedImage img = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                int rgb = v < pal.length ? pal[v] : 0xFF334155;
                img.setRGB(x, y, rgb);
            }
        }
        return img;
    }

    static long runFrame(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int entry) throws Exception {
        for (int i = 0; i < FB_SIZE; i++) {
            mem.store8(FB_ADDR + i, 0);
        }
        cpu.clear();
        cpu.pc = entry;
        cpu.setReg(4, STATE_ADDR);
        cpu.setReg(5, KEYOBJ_ADDR);
        cpu.setReg(6, FB_ADDR);
        cpu.setReg(FrCPUState.SP, STACK_TOP);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 2_500_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(
                    String.format("Menu frame did not return cleanly: pc=0x%08X steps=%d", cpu.pc, steps));
        }
        return steps;
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: K5MenuDemoHarness <fw_dec.bin> <patch.json> <out_dir>");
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

        // Load assembled symbolic patch into ROM cave purely in emulator RAM.
        for (int i = 0; i < patch.length; i++) {
            mem.store8(org + i, patch[i] & 0xFF);
        }
        // Initialize OSD context sentinel & menu state (page=0, cursor=0).
        mem.store32(OSD_CTX, 0);
        mem.store32(STATE_ADDR, 0);
        mem.store32(STATE_ADDR + 4, 0);
        // Initialize active-LOW key_obj buffer: 0xFF = all buttons released.
        for (int i = 0; i < 32; i++) {
            mem.store8(KEYOBJ_ADDR + i, (i >= 4 && i <= 24) ? 0xFF : 0x00);
        }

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

        long s0 = runFrame(emu, cpu, mem, org);
        BufferedImage img0 = dumpFb(mem);
        Path p0 = outDir.resolve("ml_menu_page0.png");
        ImageIO.write(img0, "png", p0.toFile());
        int page0 = mem.load32(STATE_ADDR);
        int cur0 = mem.load32(STATE_ADDR + 4);

        // Press 4WR (key 0x13: byte 3 mask 0x04) and 4WD (key 0x12: byte 3 mask 0x02), active-LOW.
        mem.store8(KEYOBJ_ADDR + 4 + 3, 0xFF & ~(0x04 | 0x02));
        long s1 = runFrame(emu, cpu, mem, org);
        BufferedImage img1 = dumpFb(mem);
        Path p1 = outDir.resolve("ml_menu_page1.png");
        ImageIO.write(img1, "png", p1.toFile());
        int page1 = mem.load32(STATE_ADDR);
        int cur1 = mem.load32(STATE_ADDR + 4);

        int diff = 0;
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                if (img0.getRGB(x, y) != img1.getRGB(x, y)) diff++;
            }
        }
        System.out.printf(
                "Menu patch=%dB@0x%08X Frame0(page=%d cur=%d steps=%d) Frame1(page=%d cur=%d steps=%d) pixelDiff=%d%n",
                patch.length, org, page0, cur0, s0, page1, cur1, s1, diff);
        if (page0 != 0 || cur0 != 0 || page1 != 1 || cur1 != 1 || diff <= 1000) {
            System.err.println("FAIL: unexpected interactive menu transition state");
            System.exit(1);
        }
        System.out.println("PASS: symbolic FR80 ML OSD menu responded to key_is_pressed and rendered both pages.");
    }
}
