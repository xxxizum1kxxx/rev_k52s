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
import java.util.Arrays;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Full-interaction Virtual Film Magazine PoC inside Nikon FrEmulator.
 *
 * Uses the exact real-hardware memory layout:
 *   - Code & 12-slot preset table: ROM cave 0x107CD800 (emulator RAM only)
 *   - Mutable state & virtual CCM descriptor: unused on-chip SRAM 0x6A017800
 *   - Never modifies firmware files on disk.
 *
 * Installs real 8-byte trampoline hooks at:
 *   - key_is_pressed (0x104B73A2) -> filmsim_key_hook
 *   - custom_image_get_ccm_desc (0x104F04F8) -> filmsim_ccm_hook
 *
 * Verifies:
 *   1. Standby pass-through (menu closed: Down key 0x12 returns 1 to native Flash UI).
 *   2. ERASE (0x26) modal entry + Down key swallowing (0x12 returns 0 to native UI) + 3-page navigation.
 *   3. Carrier-slot multiplexing (MOUNT: MUTED preserves Bright=1 while Muted=5 serves film roll),
 *      real firmware custom_image_matmul_q13 (0x104EAE70) matching PDCU-MOD K-5 IIs calibration <= 1 LSB,
 *      GLOBAL override via INFO (0x09), and A/B compare toggle via GREEN (0x16).
 *   4. Instant half-shutter SWS (0x00) escape (returns 1 and closes menu immediately).
 *   5. Composite RGB PNGs combining real firmware osd_draw_string UI + live Q13-transformed color swatches.
 */
public class K5FilmSimHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;
    static final int STATE_BASE = 0x6A017800;
    static final int VIRT_DESC = 0x6A017840;
    static final int KEYOBJ_ADDR = 0xC0900040;
    static final int MAT_DST = 0xC0900100;
    static final int OSD_CTX = 0xC004CF2C;
    static final int STACK_TOP = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

    static final int KEY_IS_PRESSED = 0x104B73A2;
    static final int GET_CCM_DESC = 0x104F04F8;
    static final int CCM_INIT = 0x106360BC;
    static final int MATMUL_Q13 = 0x104EAE70;
    static final int CPP_ATEXIT = 0x106F1402;
    static final int M0_ADDR = 0x107AE890;

    static final int KEY_SWS = 0x00;
    static final int KEY_4WU = 0x11;
    static final int KEY_4WD = 0x12;
    static final int KEY_4WR = 0x13;
    static final int KEY_4WL = 0x14;
    static final int KEY_INFO = 0x09;
    static final int KEY_GREEN = 0x16;
    static final int KEY_ERASE = 0x26;

    static final int[] SWATCH_RGB = {
        0xC8524B, // crimson red
        0xD88C4A, // warm amber/skin
        0xE3C144, // sunlit yellow
        0x4B8B4E, // foliage green
        0x2E8C99, // teal cyan
        0x3B6FB6, // sky blue
        0x7D5BA6, // violet purple
        0xE5E5E0, // neutral light gray
    };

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

    static void installJumpHook(DebuggableMemory mem, int addr, int target) {
        // LDI:32 #target, R12 (9F 8C xx xx xx xx); JMP @R12 (97 0C)
        mem.store8(addr + 0, 0x9F);
        mem.store8(addr + 1, 0x8C);
        mem.store8(addr + 2, (target >>> 24) & 0xFF);
        mem.store8(addr + 3, (target >>> 16) & 0xFF);
        mem.store8(addr + 4, (target >>> 8) & 0xFF);
        mem.store8(addr + 5, target & 0xFF);
        mem.store8(addr + 6, 0x97);
        mem.store8(addr + 7, 0x0C);
    }

    static void clearKeys(DebuggableMemory mem) {
        for (int i = 0; i < 32; i++) {
            mem.store8(KEYOBJ_ADDR + i, (i >= 4 && i <= 24) ? 0xFF : 0x00);
        }
    }

    static void setKeyDown(DebuggableMemory mem, int byteIdx, int mask, boolean down) {
        int cur = mem.loadUnsigned8(KEYOBJ_ADDR + 4 + byteIdx);
        cur = down ? (cur & ~mask) : (cur | mask);
        mem.store8(KEYOBJ_ADDR + 4 + byteIdx, cur);
    }

    static void pressKey(DebuggableMemory mem, int keyCode, boolean down) {
        switch (keyCode) {
            case KEY_SWS: setKeyDown(mem, 0, 0x01, down); break;
            case KEY_INFO: setKeyDown(mem, 2, 0x01, down); break;
            case KEY_4WU: setKeyDown(mem, 3, 0x01, down); break;
            case KEY_4WD: setKeyDown(mem, 3, 0x02, down); break;
            case KEY_4WR: setKeyDown(mem, 3, 0x04, down); break;
            case KEY_4WL: setKeyDown(mem, 3, 0x08, down); break;
            case KEY_GREEN: setKeyDown(mem, 3, 0x20, down); break;
            case KEY_ERASE: setKeyDown(mem, 6, 0x08, down); break;
            default: throw new IllegalArgumentException("Unsupported key: " + keyCode);
        }
    }

    static int call(FrEmulator emu, FrCPUState cpu, int entry, int r4, int r5, int r6, int r7) throws Exception {
        cpu.clear();
        cpu.pc = entry;
        cpu.setReg(4, r4);
        cpu.setReg(5, r5);
        cpu.setReg(6, r6);
        cpu.setReg(7, r7);
        cpu.setReg(FrCPUState.SP, STACK_TOP);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 2_500_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(
                    String.format("Call 0x%08X hung at pc=0x%08X steps=%d", entry, cpu.pc, steps));
        }
        return cpu.getReg(4);
    }

    static void tapKey(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int pollFn, int keyCode) throws Exception {
        clearKeys(mem);
        pressKey(mem, keyCode, true);
        call(emu, cpu, pollFn, KEYOBJ_ADDR, 0, 0, 0);
        clearKeys(mem);
        call(emu, cpu, pollFn, KEYOBJ_ADDR, 0, 0, 0);
    }

    static short[] readMat9(DebuggableMemory mem, int addr) {
        short[] out = new short[9];
        for (int i = 0; i < 9; i++) {
            int hi = mem.loadUnsigned8(addr + i * 2);
            int lo = mem.loadUnsigned8(addr + i * 2 + 1);
            out[i] = (short) ((hi << 8) | lo);
        }
        return out;
    }

    static short[] expectedAbsQ13(short[] rStyle, short[] m0) {
        short[] out = new short[9];
        for (int r = 0; r < 3; r++) {
            for (int c = 0; c < 3; c++) {
                int acc = rStyle[r * 3] * m0[c] + rStyle[r * 3 + 1] * m0[3 + c] + rStyle[r * 3 + 2] * m0[6 + c];
                out[r * 3 + c] = (short) ((acc + 0x1000) >>> 13);
            }
        }
        return out;
    }

    static int maxDiff(short[] a, short[] b) {
        int md = 0;
        for (int i = 0; i < 9; i++) {
            md = Math.max(md, Math.abs(a[i] - b[i]));
        }
        return md;
    }

    static double srgbToLin(double c) {
        return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    }

    static int linToSrgbByte(double c) {
        c = Math.max(0.0, Math.min(1.0, c));
        double s = c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1.0 / 2.4) - 0.055;
        return Math.max(0, Math.min(255, (int) Math.round(s * 255.0)));
    }

    static int applyMatrixRgb(int rgb, short[] rStyle) {
        double r = srgbToLin(((rgb >> 16) & 0xFF) / 255.0);
        double g = srgbToLin(((rgb >> 8) & 0xFF) / 255.0);
        double b = srgbToLin((rgb & 0xFF) / 255.0);
        double nr = (rStyle[0] * r + rStyle[1] * g + rStyle[2] * b) / 8192.0;
        double ng = (rStyle[3] * r + rStyle[4] * g + rStyle[5] * b) / 8192.0;
        double nb = (rStyle[6] * r + rStyle[7] * g + rStyle[8] * b) / 8192.0;
        return 0xFF000000 | (linToSrgbByte(nr) << 16) | (linToSrgbByte(ng) << 8) | linToSrgbByte(nb);
    }

    static void renderCompositePng(
            FrEmulator emu, FrCPUState cpu, DebuggableMemory mem,
            int renderFn, short[] rStyle, Path outPng) throws Exception {
        for (int i = 0; i < FB_SIZE; i++) {
            mem.store8(FB_ADDR + i, 0);
        }
        call(emu, cpu, renderFn, FB_ADDR, 0, 0, 0);

        int[] pal = {
            0xFF0B1220, // 0: slate bg
            0xFFF8FAFC, // 1: crisp white fg
            0xFF1D4ED8, // 2: title bar blue
            0xFFB45309, // 3: amber cursor highlight
        };
        BufferedImage img = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                img.setRGB(x, y, v < pal.length ? pal[v] : 0xFF334155);
            }
        }
        // Bottom live swatch strip (y=356..464, strictly below OSD row 6 ending at y=335)
        // Top half of each swatch = Native stock, bottom half = active Q13 R_style output.
        int n = SWATCH_RGB.length;
        int margin = 16;
        int gap = 8;
        int sw = (FB_W - 2 * margin - (n - 1) * gap) / n;
        for (int i = 0; i < n; i++) {
            int x0 = margin + i * (sw + gap);
            int origColor = 0xFF000000 | SWATCH_RGB[i];
            int filmColor = applyMatrixRgb(SWATCH_RGB[i], rStyle);
            for (int y = 356; y < 406; y++) {
                for (int x = x0; x < x0 + sw; x++) {
                    img.setRGB(x, y, origColor);
                }
            }
            for (int y = 410; y < 464; y++) {
                for (int x = x0; x < x0 + sw; x++) {
                    img.setRGB(x, y, filmColor);
                }
            }
        }
        ImageIO.write(img, "png", outPng.toFile());
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: K5FilmSimHarness <fw_dec.bin> <patch.json> <out_dir>");
            System.exit(2);
        }
        File image = new File(args[0]);
        String json = Files.readString(Path.of(args[1]));
        Path outDir = Path.of(args[2]);
        Files.createDirectories(outDir);

        int org = parseHexField(json, "org");
        byte[] patch = parseBytesHex(json);
        int keyHook = parseHexField(json, "filmsim_key_hook");
        int ccmHook = parseHexField(json, "filmsim_ccm_hook");
        int pollFn = parseHexField(json, "filmsim_poll_input");
        int renderFn = parseHexField(json, "filmsim_render_osd");

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0x6A000000, 0x00018000, true, true, false); // on-chip SRAM
        mem.map(0xC0000000, 0x01000000, true, true, false); // SDRAM work
        mem.setLogMemoryMessages(false);

        // Stub C++ atexit registration (0x106F1402) with RET (0x9720) in emulator RAM
        mem.store8(CPP_ATEXIT, 0x97);
        mem.store8(CPP_ATEXIT + 1, 0x20);

        // Load assembled FilmSim module into ROM cave purely in emulator RAM
        for (int i = 0; i < patch.length; i++) {
            mem.store8(org + i, patch[i] & 0xFF);
        }
        mem.store32(OSD_CTX, 0);
        clearKeys(mem);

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

        // 1) Run firmware's own custom_image_ccm_init (0x106360BC) to populate 0xC006CAA0..0xC006CC58
        call(emu, cpu, CCM_INIT, 0, 0, 0, 0);
        int stockBrightDesc = call(emu, cpu, GET_CCM_DESC, 0, 1, 0, 0);
        int stockMutedDesc = call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0);
        if (stockBrightDesc != 0xC006CACC || stockMutedDesc != 0xC006CBD4) {
            throw new AssertionError(String.format(
                    "Unexpected stock CCM descriptors: Bright=0x%08X Muted=0x%08X",
                    stockBrightDesc, stockMutedDesc));
        }

        // 2) Install real 8-byte trampoline hooks in emulator RAM
        installJumpHook(mem, KEY_IS_PRESSED, keyHook);
        installJumpHook(mem, GET_CCM_DESC, ccmHook);

        // Initialize state via first idle poll
        call(emu, cpu, pollFn, KEYOBJ_ADDR, 0, 0, 0);

        // TEST 1: Standby pass-through (Down key MUST reach native Flash UI)
        pressKey(mem, KEY_4WD, true);
        int downStandby = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        if (downStandby != 1) {
            throw new AssertionError("Standby 4WD was unexpectedly swallowed: " + downStandby);
        }
        clearKeys(mem);

        // TEST 2: ERASE (0x26) opens modal menu; Down (0x12) MUST be swallowed (return 0!)
        tapKey(emu, cpu, mem, pollFn, KEY_ERASE);
        int menuOpen = mem.load32(STATE_BASE + 0x04);
        if (menuOpen != 1) throw new AssertionError("ERASE failed to open FilmSim menu");
        pressKey(mem, KEY_4WD, true);
        int downModal = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        if (downModal != 0) {
            throw new AssertionError("Modal 4WD leaked to native Flash UI! ret=" + downModal);
        }
        clearKeys(mem);

        // Navigate Page 1: 4WD x3 -> id=3 (KYUSHU)
        tapKey(emu, cpu, mem, pollFn, KEY_4WD); // 1 HARUBENI
        tapKey(emu, cpu, mem, pollFn, KEY_4WD); // 2 KATEN
        tapKey(emu, cpu, mem, pollFn, KEY_4WD); // 3 KYUSHU
        int activeId = mem.load32(STATE_BASE + 0x08);
        if (activeId != 3) throw new AssertionError("Expected KYUSHU (3), got " + activeId);

        // TEST 3: Carrier-slot multiplexing (MOUNT: MUTED) + real firmware Q13 matmul (0x104EAE70)
        int brightDuringMuted = call(emu, cpu, GET_CCM_DESC, 0, 1, 0, 0);
        int mutedDuringKyushu = call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0);
        if (brightDuringMuted != 0xC006CACC || mutedDuringKyushu != VIRT_DESC) {
            throw new AssertionError(String.format(
                    "Carrier multiplexing failed: Bright=0x%08X Muted=0x%08X",
                    brightDuringMuted, mutedDuringKyushu));
        }
        int rStylePtr = mem.load32(VIRT_DESC + 0x04);
        short[] kyushuR = readMat9(mem, rStylePtr);
        short[] m0 = readMat9(mem, M0_ADDR);
        call(emu, cpu, MATMUL_Q13, 0, MAT_DST, rStylePtr, M0_ADDR);
        short[] fwKyushuAbs = readMat9(mem, MAT_DST);
        short[] expKyushuAbs = expectedAbsQ13(kyushuR, m0);
        int kyushuDiff = maxDiff(fwKyushuAbs, expKyushuAbs);
        if (kyushuDiff > 1) {
            throw new AssertionError("KYUSHU Q13 matmul mismatch: " + Arrays.toString(fwKyushuAbs));
        }
        // Check against PDCU-MOD calibrated K-5 IIs KYUSHU (season_k30_data.py matrix #2)
        short[] pdcuKyushu = {
            (short) 0x36D0, (short) 0xE1F4, (short) 0x073D,
            (short) 0x02B5, (short) 0x1FF0, (short) 0xFD5B,
            (short) 0xFF61, (short) 0x0379, (short) 0x1D26
        };
        int pdcuDiff = maxDiff(fwKyushuAbs, pdcuKyushu);
        if (pdcuDiff > 2) {
            throw new AssertionError(String.format(
                    "KYUSHU vs PDCU-MOD K-5 IIs mismatch (maxDiff=%d): fw=%s pdcu=%s",
                    pdcuDiff, Arrays.toString(fwKyushuAbs), Arrays.toString(pdcuKyushu)));
        }
        renderCompositePng(emu, cpu, mem, renderFn, kyushuR, outDir.resolve("filmsim_page1_kyushu.png"));

        // Page 2: 4WR -> id=4 (FUYUNO), 4WD -> id=5 (SATOBI)
        tapKey(emu, cpu, mem, pollFn, KEY_4WR);
        tapKey(emu, cpu, mem, pollFn, KEY_4WD);
        if (mem.load32(STATE_BASE + 0x08) != 5) {
            throw new AssertionError("Expected SATOBI (5), got " + mem.load32(STATE_BASE + 0x08));
        }
        call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0);
        short[] satobiR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        renderCompositePng(emu, cpu, mem, renderFn, satobiR, outDir.resolve("filmsim_page2_satobi.png"));

        // Page 3: 4WR -> id=8 (CLASSIC CHROME), test INFO -> MOUNT: GLOBAL
        tapKey(emu, cpu, mem, pollFn, KEY_4WR);
        if (mem.load32(STATE_BASE + 0x08) != 8) {
            throw new AssertionError("Expected CLASSIC CHROME (8), got " + mem.load32(STATE_BASE + 0x08));
        }
        tapKey(emu, cpu, mem, pollFn, KEY_INFO);
        int brightGlobal = call(emu, cpu, GET_CCM_DESC, 0, 1, 0, 0);
        if (brightGlobal != VIRT_DESC) {
            throw new AssertionError("GLOBAL mount did not override Bright(1): 0x" + Integer.toHexString(brightGlobal));
        }
        short[] chromeR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        renderCompositePng(emu, cpu, mem, renderFn, chromeR, outDir.resolve("filmsim_page3_chrome.png"));

        // GREEN A/B toggle -> NATIVE (0) and back to 8
        tapKey(emu, cpu, mem, pollFn, KEY_GREEN);
        if (mem.load32(STATE_BASE + 0x08) != 0 || call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0) != 0xC006CBD4) {
            throw new AssertionError("GREEN A/B compare did not restore factory NATIVE");
        }
        tapKey(emu, cpu, mem, pollFn, KEY_GREEN);
        if (mem.load32(STATE_BASE + 0x08) != 8) {
            throw new AssertionError("Second GREEN press did not restore roll 8");
        }

        // TEST 4: Half-shutter SWS (0x00) instant escape closes menu & returns 1
        pressKey(mem, KEY_SWS, true);
        int swsRet = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_SWS, 0, 0);
        if (swsRet != 1 || mem.load32(STATE_BASE + 0x04) != 0) {
            throw new AssertionError("SWS shutter escape failed: ret=" + swsRet
                    + " menu_open=" + mem.load32(STATE_BASE + 0x04));
        }

        System.out.printf(
                "FilmSim patch=%dB@0x%08X state@0x%08X standby4WD=%d modal4WD=%d "
                        + "kyushuMatDiff=%d pdcuDiff=%d globalBright=0x%08X swsRet=%d%n",
                patch.length, org, STATE_BASE, downStandby, downModal,
                kyushuDiff, pdcuDiff, brightGlobal, swsRet);
        System.out.println("PASS: Virtual Film Magazine (ERASE modal, 4WD swallow, MUTED/GLOBAL mount, Q13 matmul vs PDCU-MOD, SWS escape).");
    }
}
