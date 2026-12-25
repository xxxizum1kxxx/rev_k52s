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
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * FrEmulator verification harness for the unified ML-IQ/Video ROM-cave suite
 * (tools/fremu/ml_iq_video_poc.s @ 0x107CF000, SRAM 0x6A017900 — zero overlap
 * with FilmSim @ 0x107CD800 / 0x6A017800).
 *
 * Verifies:
 *   1. iqv_bayer_nr_hook suppresses forced ISO>1600 BayerPreFilter when true_raw=1.
 *   2. iqv_spi_bounds_guard blocks Bug S1-B1 (reg=0x100 & negative reg) and counts blocks.
 *   3. iqv_hdmi_alpha_hook enforces Clean HDMI (0x400408C0 == 0x0000 even when caller asks 1).
 *   4. iqv_movie_4gb_hook increments mov_rollover when real movie_check_under_4gb hits 0xFCE00000.
 *   5. iqv_lv_mode_override returns 0x11 (HFul), 0x10 (HBin), 0x0A (9Mix).
 *   6. iqv_render_menu renders a live PNG panel using real firmware sprintf + osd_draw_string.
 */
public class K5IqVideoHarness {
    static final int STATE_ADDR = 0x6A017900;
    static final int MAGIC_IQV1 = 0x49515631;
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int OSD_CTX = 0xC004CF2C;
    static final int MOVIE_OBJ = 0xC0902000;
    static final int STK = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

    static int parseHexField(String json, String field) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(field) + "\"\\s*:\\s*\"(0x[0-9a-fA-F]+)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing field: " + field);
        return (int) Long.parseUnsignedLong(m.group(1).substring(2), 16);
    }

    static int parseLabel(String json, String label) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(label) + "\"\\s*:\\s*\"(0x[0-9a-fA-F]+)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing label: " + label);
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

    static long call(FrEmulator emu, FrCPUState cpu, int entry, int[] args) throws Exception {
        cpu.clear();
        cpu.pc = entry;
        for (int i = 0; i < args.length && i < 4; i++) {
            cpu.setReg(4 + i, args[i]);
        }
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 2_500_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(String.format("0x%08X did not return: pc=0x%08X steps=%d",
                    entry, cpu.pc, steps));
        }
        return steps;
    }

    static int[] palette() {
        return new int[] {
            0xFF0B1220, 0xFFF8FAFC, 0xFF1D4ED8, 0xFFB45309
        };
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: K5IqVideoHarness <fw_dec.bin> <patch.json> <out_dir>");
            System.exit(2);
        }
        File image = new File(args[0]);
        String json = Files.readString(Path.of(args[1]));
        Path outDir = Path.of(args[2]);
        Files.createDirectories(outDir);

        int org = parseHexField(json, "org");
        byte[] patch = parseBytesHex(json);
        int fnBayer = parseLabel(json, "iqv_bayer_nr_hook");
        int fnSpiGuard = parseLabel(json, "iqv_spi_bounds_guard");
        int fnHdmi = parseLabel(json, "iqv_hdmi_alpha_hook");
        int fn4gb = parseLabel(json, "iqv_movie_4gb_hook");
        int fnLvMode = parseLabel(json, "iqv_lv_mode_override");
        int fnRender = parseLabel(json, "iqv_render_menu");

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.map(0x6A010000, 0x00010000, true, true, false);
        mem.map(0x40040000, 0x00001000, true, true, false);
        mem.setLogMemoryMessages(false);

        // Verify cave is pristine 0xFF before installing patch in memory
        for (int i = 0; i < patch.length; i++) {
            if (mem.loadUnsigned8(org + i) != 0xFF) {
                throw new IllegalStateException(String.format("Cave not 0xFF @ 0x%08X", org + i));
            }
            mem.store8(org + i, patch[i] & 0xFF);
        }

        // Init state block @ 0x6A017900
        mem.store32(STATE_ADDR + 0x00, MAGIC_IQV1);
        mem.store32(STATE_ADDR + 0x04, 1); // true_raw = ON
        mem.store32(STATE_ADDR + 0x08, 1); // clean_hdmi = ON
        mem.store32(STATE_ADDR + 0x0C, 0); // spi_fix_cnt = 0
        mem.store32(STATE_ADDR + 0x10, 1); // lv_mode_sel = 1 (HFul)
        mem.store32(STATE_ADDR + 0x14, 0); // mov_rollover = 0
        mem.store32(STATE_ADDR + 0x18, 256); // ob_pedestal = 256
        mem.store32(OSD_CTX, 0);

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

        // 1. True-RAW Bayer NR bypass
        call(emu, cpu, fnBayer, new int[] {});
        if (cpu.getReg(4) != 0) throw new AssertionError("Expected true_raw bypass to return 0");

        // 2. SPI S1-B1 bounds fix guard
        call(emu, cpu, fnSpiGuard, new int[] { 0, 0x65 });
        int okSpi = cpu.getReg(4);
        call(emu, cpu, fnSpiGuard, new int[] { 0, 0x100 });
        int blk100 = cpu.getReg(4);
        call(emu, cpu, fnSpiGuard, new int[] { 0, -1 });
        int blkNeg = cpu.getReg(4);
        int spiCnt = mem.load32(STATE_ADDR + 0x0C);
        if (okSpi != 0 || blk100 != 1 || blkNeg != 1 || spiCnt != 2) {
            throw new AssertionError("SPI guard mismatch: " + okSpi + "," + blk100 + "," + blkNeg + " cnt=" + spiCnt);
        }

        // 3. Clean HDMI hook suppresses 0x400408C0 (active-low: forces R5=0 -> 0x8000 DISABLED)
        //    even when caller passes R5=1; rear LCD 0x400400C0 stays 0x0000 (ENABLED).
        mem.store16(0x400408C0, 0x0000);
        mem.store16(0x400400C0, 0x0000); // rear LCD ON (active-low)
        call(emu, cpu, fnHdmi, new int[] { 0, 1 });
        int hdmiReg = mem.loadUnsigned16(0x400408C0);
        int lcdReg = mem.loadUnsigned16(0x400400C0);
        if (hdmiReg != 0x8000 || lcdReg != 0x0000) {
            throw new AssertionError(String.format("Clean HDMI mismatch: hdmi=%04X lcd=%04X", hdmiReg, lcdReg));
        }

        // 4. Movie 4 GiB rollover hook
        mem.store8(MOVIE_OBJ + 0x67C, 0);
        mem.store32(MOVIE_OBJ + 0x01C, 0xFC000000);
        mem.store32(MOVIE_OBJ + 0x6E4, 0);
        call(emu, cpu, fn4gb, new int[] { MOVIE_OBJ });
        int rUnder = mem.load32(STATE_ADDR + 0x14);
        mem.store32(MOVIE_OBJ + 0x01C, 0xFCE00000);
        call(emu, cpu, fn4gb, new int[] { MOVIE_OBJ });
        int rOver = mem.load32(STATE_ADDR + 0x14);
        if (rUnder != 0 || rOver != 1) {
            throw new AssertionError("4GB rollover mismatch: " + rUnder + " -> " + rOver);
        }

        // 5. LV mode override
        List<Integer> lvModes = new ArrayList<>();
        for (int sel = 0; sel <= 3; sel++) {
            mem.store32(STATE_ADDR + 0x10, sel);
            call(emu, cpu, fnLvMode, new int[] {});
            lvModes.add(cpu.getReg(4));
        }
        mem.store32(STATE_ADDR + 0x10, 1); // restore HFul
        if (!lvModes.equals(List.of(0, 0x11, 0x10, 0x0A))) {
            throw new AssertionError("LV mode override mismatch: " + lvModes);
        }

        // 6. Render OSD control panel PNG
        for (int i = 0; i < FB_W * FB_H; i++) {
            mem.store8(FB_ADDR + i, 0);
        }
        long rSteps = call(emu, cpu, fnRender, new int[] { STATE_ADDR, FB_ADDR });
        int[] pal = palette();
        BufferedImage img = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_ARGB);
        int textPx = 0;
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                if (v != 0) textPx++;
                img.setRGB(x, y, v < pal.length ? pal[v] : 0xFF334155);
            }
        }
        Path png = outDir.resolve("ml_iq_video_panel.png");
        ImageIO.write(img, "png", png.toFile());
        if (textPx < 2000) {
            throw new AssertionError("Expected rendered OSD panel pixels >= 2000, got " + textPx);
        }

        System.out.printf("IqVideo patch=%dB@0x%08X spiCnt=%d hdmi=%04X lcd=%04X rollover=%d lv=%s textPx=%d steps=%d%n",
                patch.length, org, spiCnt, hdmiReg, lcdReg, rOver, lvModes, textPx, rSteps);
        System.out.println("PASS: ML-IQ/Video suite verified True-RAW, SPI fix, Clean HDMI, 4GB rollover, LV modes & OSD.");
    }
}
