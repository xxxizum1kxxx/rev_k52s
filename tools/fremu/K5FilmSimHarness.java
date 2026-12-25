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
 * Full native-call-chain Virtual Film Magazine verification inside Nikon FrEmulator (720x480).
 *
 * Installs ALL 8 real hooks strictly in emulator RAM:
 *   - Screen 0x0113 vtable +0x70 (0x1070FE6C) -> filmsim_ci_enter_hook (onShow)
 *   - Screen 0x0113 vtable +0x78 (0x1070FE74) -> filmsim_ci_exit_hook  (onHide)
 *   - key_is_pressed (0x104B73A2)  -> filmsim_key_hook (strictly read-only!)
 *   - key_is_rising  (0x104B744E)  -> filmsim_rising_hook (sole UI-thread poller)
 *   - key_is_falling (0x104B747C)  -> filmsim_falling_hook
 *   - key_is_repeat  (0x104B74AA)  -> filmsim_repeat_hook
 *   - custom_image_get_ccm_desc (0x104F04F8) -> filmsim_ccm_hook
 *   - 4-byte pointer at 0x104AF652 -> filmsim_osd_commit_hook
 *
 * Verifies:
 *   - T0: INFO home screen / cold-boot isolation (0 bytes touched, ERASE/GREEN+ERASE unswallowed)
 *   - T1: Enter Photo 2 (0x1070FF24), GREEN stays unswallowed, MENU+ERASE kill-switch works
 *   - T2: Single ERASE opens 720x480 full-screen menu; modal swallow across all 4 key hooks
 *   - T3: Full R0..R3 & R6..R11 ABI sentinels, Q13 matmul vs PDCU-MOD (<= 2 LSB), 3-page captures
 *   - T4: Close via OK triggers widget_invalidate_all + ui_screen_request_redraw, same-tick
 *         key_is_falling swallowed by swallow_grace, badge dynamically pixel-centered at
 *         y=352 (x=[244..484) on 720x480; x=[204..444) on real 640x480 LCD),
 *         MUTED slot!=5 hides badge, LiveView (+0x9C->+0x14==1) + Movie (+0xD6==1) STILL active
 *   - T5: Abrupt exit (0x1070FF2C) while menu_open==1 clears state with needs_clear==0,
 *         INFO home screen 720x480 pattern 100% untouched, Playback ERASE returns 1, CCM stays active
 */
public class K5FilmSimHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 720;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;
    static final int SWATCH_BAR_H = 100;

    static final int STATE_BASE = 0x6A017800;
    static final int VIRT_DESC = 0x6A017840;
    static final int KEYOBJ_ADDR = 0xC0900040;
    static final int DISP_OBJ = 0xC0900080;
    static final int HW_DISP_OBJ = 0xC09000C0;
    static final int MAT_DST = 0xC0900100;
    static final int CI_OBJ = 0xC0900200;
    static final int CI_ROOT_WIDGET = 0xC0900400;
    static final int CI_PREVIEW_OBJ = 0xC0900500;
    static final int STUB_COUNTERS = 0xC0900600;
    static final int OSD_CTX = 0xC004CF2C;
    static final int STACK_TOP = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

    static final int LCD_MMIO_BASE = 0x40040000;
    static final int LCD_OSD_WIDTH_REG = 0x400400C4;
    static final int LCD_OSD_HEIGHT_REG = 0x400400C6;
    static final int LCD_OSD_ADDR_REG = 0x400400C8;
    static final int LCD_OSD_PITCH_REG = 0x400400CC;

    static final int KEY_IS_PRESSED = 0x104B73A2;
    static final int KEY_IS_RISING = 0x104B744E;
    static final int KEY_IS_FALLING = 0x104B747C;
    static final int KEY_IS_REPEAT = 0x104B74AA;
    static final int GET_CCM_DESC = 0x104F04F8;
    static final int OSD_DMA_COMMIT = 0x104AF622;
    static final int OSD_COMMIT_PTR_SITE = 0x104AF652;
    static final int LCD_DMA_SET_OSD_ADDR = 0x1069D482;
    static final int OSD_COMMIT_STUB_A = 0x1051C72A;
    static final int OSD_COMMIT_STUB_B = 0x1069D15C;
    static final int CI_PRIMARY_VTABLE = 0x1070FDF8;
    static final int CI_ENTER_VTABLE_SITE = 0x1070FE6C;
    static final int CI_EXIT_VTABLE_SITE = 0x1070FE74;
    static final int CI_SCREEN_ON_SHOW = 0x1023382A;
    static final int CI_SCREEN_ON_HIDE = 0x10233DEA;
    static final int WIDGET_INVALIDATE_ALL = 0x104FB81E;
    static final int UI_SCREEN_REQUEST_REDRAW = 0x10230018;
    static final int CCM_INIT = 0x106360BC;
    static final int MATMUL_Q13 = 0x104EAE70;
    static final int CPP_ATEXIT = 0x106F1402;
    static final int M0_ADDR = 0x107AE890;

    static final int CISC_SENTINEL = 0x43495343;
    static final int FLM1_SENTINEL = 0x464C4D31;

    static final int KEY_SWS = 0x00;
    static final int KEY_OK = 0x06;
    static final int KEY_MENU = 0x07;
    static final int KEY_INFO = 0x09;
    static final int KEY_4WU = 0x11;
    static final int KEY_4WD = 0x12;
    static final int KEY_4WR = 0x13;
    static final int KEY_4WL = 0x14;
    static final int KEY_GREEN = 0x16;
    static final int KEY_ERASE = 0x26;

    static final int[] SWATCH_RGB = {
        0xC8524B, 0xD88C4A, 0xE3C144, 0x4B8B4E,
        0x2E8C99, 0x3B6FB6, 0x7D5BA6, 0xE5E5E0,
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

    static void writeBytes(DebuggableMemory mem, int addr, String hex) {
        for (int i = 0; i < hex.length(); i += 2) {
            mem.store8(addr + i / 2, Integer.parseInt(hex.substring(i, i + 2), 16));
        }
    }

    static void installJumpHook(DebuggableMemory mem, int addr, int target) {
        mem.store8(addr + 0, 0x9F);
        mem.store8(addr + 1, 0x8C);
        mem.store8(addr + 2, (target >>> 24) & 0xFF);
        mem.store8(addr + 3, (target >>> 16) & 0xFF);
        mem.store8(addr + 4, (target >>> 8) & 0xFF);
        mem.store8(addr + 5, target & 0xFF);
        mem.store8(addr + 6, 0x97);
        mem.store8(addr + 7, 0x0C);
    }

    static void fillFb(DebuggableMemory mem, int val) {
        for (int i = 0; i < FB_SIZE; i++) mem.store8(FB_ADDR + i, val & 0xFF);
    }

    static void clearKeys(DebuggableMemory mem) {
        for (int i = 0; i < 0x48; i++) {
            int v = (i >= 0x04 && i < 0x15) ? 0xFF : 0x00;
            mem.store8(KEYOBJ_ADDR + i, v);
        }
    }

    static void setKeyState(DebuggableMemory mem, int byteIdx, int mask, boolean down) {
        int p = mem.loadUnsigned8(KEYOBJ_ADDR + 0x04 + byteIdx);
        mem.store8(KEYOBJ_ADDR + 0x04 + byteIdx, down ? (p & ~mask) : (p | mask));
        int r = mem.loadUnsigned8(KEYOBJ_ADDR + 0x15 + byteIdx);
        int f = mem.loadUnsigned8(KEYOBJ_ADDR + 0x26 + byteIdx);
        int rp = mem.loadUnsigned8(KEYOBJ_ADDR + 0x37 + byteIdx);
        mem.store8(KEYOBJ_ADDR + 0x15 + byteIdx, down ? (r | mask) : (r & ~mask));
        mem.store8(KEYOBJ_ADDR + 0x26 + byteIdx, down ? (f | mask) : (f & ~mask));
        mem.store8(KEYOBJ_ADDR + 0x37 + byteIdx, down ? (rp | mask) : (rp & ~mask));
    }

    static void pressKey(DebuggableMemory mem, int keyCode, boolean down) {
        switch (keyCode) {
            case KEY_SWS: setKeyState(mem, 0, 0x01, down); break;
            case KEY_OK: setKeyState(mem, 0, 0x40, down); break;
            case KEY_MENU: setKeyState(mem, 0, 0x80, down); break;
            case KEY_INFO: setKeyState(mem, 2, 0x01, down); break;
            case KEY_4WU: setKeyState(mem, 3, 0x01, down); break;
            case KEY_4WD: setKeyState(mem, 3, 0x02, down); break;
            case KEY_4WR: setKeyState(mem, 3, 0x04, down); break;
            case KEY_4WL: setKeyState(mem, 3, 0x08, down); break;
            case KEY_GREEN: setKeyState(mem, 3, 0x20, down); break;
            case KEY_ERASE: setKeyState(mem, 6, 0x08, down); break;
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
        while (cpu.pc != RET_SENTINEL && steps < 4_000_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(
                    String.format("Call 0x%08X hung at pc=0x%08X steps=%d", entry, cpu.pc, steps));
        }
        return cpu.getReg(4);
    }

    static int callCcmWithSentinels(FrEmulator emu, FrCPUState cpu, int modeIdx, String label) throws Exception {
        int[] checkRegs = {0, 1, 2, 3, 6, 7, 8, 9, 10, 11};
        int[] sentinels = {
            0xDEADBEEF, 0xCAFEBABE, 0x12345678, 0x87654321,
            0x0F1E2D3C, 0xA55A1234, 0x55AA55AA, 0x13579BDF,
            0x2468ACE0, 0xF0E1D2C3
        };
        cpu.clear();
        cpu.pc = GET_CCM_DESC;
        cpu.setReg(4, 0);
        cpu.setReg(5, modeIdx);
        for (int i = 0; i < checkRegs.length; i++) {
            cpu.setReg(checkRegs[i], sentinels[i]);
        }
        cpu.setReg(FrCPUState.SP, STACK_TOP);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 200_000) {
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(
                    String.format("CCM call (%s) hung at pc=0x%08X", label, cpu.pc));
        }
        for (int i = 0; i < checkRegs.length; i++) {
            int got = cpu.getReg(checkRegs[i]);
            if (got != sentinels[i]) {
                throw new AssertionError(String.format(
                        "ABI clobber in GET_CCM_DESC (%s): R%d expected 0x%08X got 0x%08X",
                        label, checkRegs[i], sentinels[i], got));
            }
        }
        return cpu.getReg(4);
    }

    /** Drives UI-thread key_is_rising (the sole polling hook) for one press+release cycle. */
    static int tapKeyNative(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int keyCode) throws Exception {
        clearKeys(mem);
        pressKey(mem, keyCode, true);
        int riseRet = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, keyCode, 0, 0);
        clearKeys(mem);
        call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, keyCode, 0, 0);
        return riseRet;
    }

    static int countNonZeroPixels(DebuggableMemory mem, int y0, int y1, int x0, int x1) {
        return countNonZeroPixelsPitch(mem, FB_W, y0, y1, x0, x1);
    }

    static int countNonZeroPixelsPitch(DebuggableMemory mem, int pitch, int y0, int y1, int x0, int x1) {
        int nz = 0;
        for (int y = y0; y < y1; y++) {
            for (int x = x0; x < x1; x++) {
                if (mem.loadUnsigned8(FB_ADDR + y * pitch + x) != 0) nz++;
            }
        }
        return nz;
    }

    static int countNonZeroRange(DebuggableMemory mem, int len) {
        int nz = 0;
        for (int i = 0; i < len; i++) {
            if (mem.loadUnsigned8(FB_ADDR + i) != 0) nz++;
        }
        return nz;
    }

    static int countNotEqual(DebuggableMemory mem, int val) {
        int bad = 0;
        for (int i = 0; i < FB_SIZE; i++) {
            if (mem.loadUnsigned8(FB_ADDR + i) != (val & 0xFF)) bad++;
        }
        return bad;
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
        for (int i = 0; i < 9; i++) md = Math.max(md, Math.abs(a[i] - b[i]));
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

    static void captureLiveFbPng(DebuggableMemory mem, short[] rStyle, Path outPng) throws Exception {
        BufferedImage img = new BufferedImage(FB_W, FB_H + SWATCH_BAR_H, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                int argb;
                switch (v) {
                    case 0x00: argb = 0xFF0F172A; break;
                    case 0x7F: argb = 0xFF1E293B; break;
                    case 0x2E: argb = 0xFF0B1120; break;
                    case 0xFF: argb = 0xFFF8FAFC; break;
                    case 0x14: argb = 0xFFFACC15; break;
                    default:   argb = 0xFF475569; break;
                }
                img.setRGB(x, y, argb);
            }
        }
        for (int y = FB_H; y < FB_H + SWATCH_BAR_H; y++) {
            for (int x = 0; x < FB_W; x++) img.setRGB(x, y, 0xFF0B1120);
        }
        int n = SWATCH_RGB.length, margin = 16, gap = 8;
        int sw = (FB_W - 2 * margin - (n - 1) * gap) / n;
        for (int i = 0; i < n; i++) {
            int x0 = margin + i * (sw + gap);
            int origColor = 0xFF000000 | SWATCH_RGB[i];
            int filmColor = applyMatrixRgb(SWATCH_RGB[i], rStyle);
            for (int y = FB_H + 10; y < FB_H + 48; y++) {
                for (int x = x0; x < x0 + sw; x++) img.setRGB(x, y, origColor);
            }
            for (int y = FB_H + 52; y < FB_H + 90; y++) {
                for (int x = x0; x < x0 + sw; x++) img.setRGB(x, y, filmColor);
            }
        }
        ImageIO.write(img, "png", outPng.toFile());
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: K5FilmSimHarness <fw_dec.bin> <patch.json> <out_dir> [--prepatched]");
            System.exit(2);
        }
        File image = new File(args[0]);
        String json = Files.readString(Path.of(args[1]));
        Path outDir = Path.of(args[2]);
        boolean prepatched = args.length >= 4 && "--prepatched".equals(args[3]);
        Files.createDirectories(outDir);

        int org = parseHexField(json, "org");
        byte[] patch = parseBytesHex(json);
        int ciEnterHook = parseHexField(json, "filmsim_ci_enter_hook");
        int ciExitHook = parseHexField(json, "filmsim_ci_exit_hook");
        int keyHook = parseHexField(json, "filmsim_key_hook");
        int risingHook = parseHexField(json, "filmsim_rising_hook");
        int fallingHook = parseHexField(json, "filmsim_falling_hook");
        int repeatHook = parseHexField(json, "filmsim_repeat_hook");
        int ccmHook = parseHexField(json, "filmsim_ccm_hook");
        int osdCommitHook = parseHexField(json, "filmsim_osd_commit_hook");

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0x6A000000, 0x00018000, true, true, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.map(LCD_MMIO_BASE, 0x00001000, true, true, false);
        mem.setLogMemoryMessages(false);

        mem.store16(LCD_OSD_WIDTH_REG, FB_W);
        mem.store16(LCD_OSD_HEIGHT_REG, FB_H);
        mem.store16(LCD_OSD_PITCH_REG, FB_W);
        mem.store32(LCD_OSD_ADDR_REG, 0);
        mem.store32(DISP_OBJ + 0x38, HW_DISP_OBJ);

        // Simulated Screen 0x0113 object (real primary vptr @ 0x1070FDF8, m_isShown @ +0x49)
        mem.store32(CI_OBJ + 0x00, CI_PRIMARY_VTABLE);
        mem.store8(CI_OBJ + 0x49, 0);
        mem.store32(CI_OBJ + 0x54, CI_ROOT_WIDGET);
        mem.store8(CI_OBJ + 0x8C, 0);
        mem.store32(CI_OBJ + 0x9C, CI_PREVIEW_OBJ);
        mem.store8(CI_OBJ + 0xD6, 0);
        mem.store16(CI_OBJ + 0xD8, 5); // FILM (Muted) slot
        mem.store32(CI_PREVIEW_OBJ + 0x14, 0);

        if (prepatched) {
            if (mem.load32(OSD_COMMIT_PTR_SITE) != osdCommitHook
                    || mem.load32(CI_ENTER_VTABLE_SITE) != ciEnterHook
                    || mem.load32(CI_EXIT_VTABLE_SITE) != ciExitHook) {
                throw new AssertionError("Pre-patched firmware missing FilmSim pointer hooks");
            }
            for (int i = 0; i < patch.length; i++) {
                if (mem.loadUnsigned8(org + i) != (patch[i] & 0xFF)) {
                    throw new AssertionError("Pre-patched firmware cave byte mismatch at +" + i);
                }
            }
        } else {
            // Verify stock pointer sites BEFORE patching
            if (mem.load32(OSD_COMMIT_PTR_SITE) != LCD_DMA_SET_OSD_ADDR) {
                throw new AssertionError("Unexpected pointer at OSD_COMMIT_PTR_SITE");
            }
            if (mem.load32(CI_ENTER_VTABLE_SITE) != CI_SCREEN_ON_SHOW) {
                throw new AssertionError("Unexpected vtable pointer at CI_ENTER_VTABLE_SITE");
            }
            if (mem.load32(CI_EXIT_VTABLE_SITE) != CI_SCREEN_ON_HIDE) {
                throw new AssertionError("Unexpected vtable pointer at CI_EXIT_VTABLE_SITE");
            }
        }

        // Stub out external RTOS/UI-manager calls in emulator RAM
        for (int stubAddr : new int[]{CPP_ATEXIT, OSD_COMMIT_STUB_A, OSD_COMMIT_STUB_B}) {
            mem.store8(stubAddr, 0x97);
            mem.store8(stubAddr + 1, 0x20);
        }
        // Realistic onShow (sets +0x49=1, +0x8C=1) and onHide (sets +0x49=0) stubs
        writeBytes(mem, CI_SCREEN_ON_SHOW, "c010c49d1240c8cd12409720");
        writeBytes(mem, CI_SCREEN_ON_HIDE, "c000c49d12409720");
        // Counter stubs: widget_invalidate_all (0xC0900600, R4->+0x08),
        // ui_screen_request_redraw (0xC0900604, R4->+0x08, R5->+0x0C)
        writeBytes(mem, WIDGET_INVALIDATE_ALL, "9f81c09006000410a0101410c08d10149720");
        writeBytes(mem, UI_SCREEN_REQUEST_REDRAW, "9f81c09006040410a0101410c08d1014c0cd10159720");
        for (int i = 0; i < 0x20; i += 4) mem.store32(STUB_COUNTERS + i, 0);

        // Load FilmSim blob (if not already pre-patched) & dirty cold-boot SRAM (0xA5A5A5A5)
        if (!prepatched) {
            for (int i = 0; i < patch.length; i++) mem.store8(org + i, patch[i] & 0xFF);
        }
        mem.store32(OSD_CTX, 0);
        for (int i = 0; i < 0x100; i++) mem.store8(STATE_BASE + i, 0xA5);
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

        // 1) Stock CCM init (works identically when ccm_hook is active with dirty cold-boot SRAM!)
        call(emu, cpu, CCM_INIT, 0, 0, 0, 0);
        if (call(emu, cpu, GET_CCM_DESC, 0, 1, 0, 0) != 0xC006CACC
                || call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0) != 0xC006CBD4) {
            throw new AssertionError("Unexpected stock CCM descriptors");
        }

        // 2) Install ALL 8 real hooks strictly in emulator RAM (when running unpatched stock fw)
        if (!prepatched) {
            mem.store32(CI_ENTER_VTABLE_SITE, ciEnterHook);
            mem.store32(CI_EXIT_VTABLE_SITE, ciExitHook);
            installJumpHook(mem, KEY_IS_PRESSED, keyHook);
            installJumpHook(mem, KEY_IS_RISING, risingHook);
            installJumpHook(mem, KEY_IS_FALLING, fallingHook);
            installJumpHook(mem, KEY_IS_REPEAT, repeatHook);
            installJumpHook(mem, GET_CCM_DESC, ccmHook);
            mem.store32(OSD_COMMIT_PTR_SITE, osdCommitHook);
        }

        // T0: INFO home screen / cold-boot isolation (zero writes, zero swallows)
        fillFb(mem, 0x55);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        if (mem.load32(LCD_OSD_ADDR_REG) != (FB_ADDR & 0x3FFFFFF0) || countNotEqual(mem, 0x55) != 0) {
            throw new AssertionError("T0: INFO home screen modified on cold boot");
        }
        pressKey(mem, KEY_ERASE, true);
        int infoEraseP = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        int infoEraseR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        if (infoEraseP != 1 || infoEraseR != 1 || mem.load32(STATE_BASE) == FLM1_SENTINEL) {
            throw new AssertionError("T0: ERASE intercepted or activated on INFO home screen");
        }
        pressKey(mem, KEY_GREEN, true);
        pressKey(mem, KEY_ERASE, true);
        int infoChordR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        if (infoChordR != 1 || mem.load32(STATE_BASE) == FLM1_SENTINEL) {
            throw new AssertionError("T0: GREEN+ERASE activated on INFO home screen");
        }

        // T1: Enter Photo 2 (Screen 0x0113) via vtable 0x1070FF24
        call(emu, cpu, mem.load32(CI_ENTER_VTABLE_SITE), CI_OBJ, 0, 0, 0);
        if (mem.load32(STATE_BASE + 0x70) != CISC_SENTINEL || mem.load32(STATE_BASE + 0x74) != CI_OBJ) {
            throw new AssertionError("T1: onEnter failed to publish CISC sentinel / ci_this");
        }
        // MENU+ERASE kill-switch inside Photo 2 must NOT activate
        pressKey(mem, KEY_MENU, true);
        pressKey(mem, KEY_ERASE, true);
        int killMenuR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_MENU, 0, 0);
        clearKeys(mem);
        if (killMenuR != 1 || mem.load32(STATE_BASE) == FLM1_SENTINEL) {
            throw new AssertionError("T1: MENU+ERASE kill-switch failed inside Photo 2");
        }
        // GREEN inside Photo 2 (menu closed) stays 100% unswallowed (stock slider reset!)
        pressKey(mem, KEY_GREEN, true);
        int greenP = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_GREEN, 0, 0);
        int greenR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_GREEN, 0, 0);
        clearKeys(mem);
        if (greenP != 1 || greenR != 1) {
            throw new AssertionError("T1: GREEN slider reset was swallowed in Photo 2");
        }

        // T2: Single ERASE activates & opens full-screen 720x480 FilmSim menu
        fillFb(mem, 0);
        pressKey(mem, KEY_ERASE, true);
        int openEraseR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        if (openEraseR != 0 || mem.load32(STATE_BASE) != FLM1_SENTINEL || mem.load32(STATE_BASE + 0x04) != 1) {
            throw new AssertionError("T2: Single ERASE failed to open FilmSim in Photo 2");
        }
        int openPixels = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        int topRightPx = mem.loadUnsigned8(FB_ADDR + (FB_W - 1));
        int midRightPx = mem.loadUnsigned8(FB_ADDR + 200 * FB_W + (FB_W - 1));
        int botLeftPx = mem.loadUnsigned8(FB_ADDR + (FB_H - 1) * FB_W);
        int botRightPx = mem.loadUnsigned8(FB_ADDR + (FB_H - 1) * FB_W + (FB_W - 1));
        if (openPixels < 290_000 || topRightPx != 0x2E || midRightPx != 0x7F
                || botLeftPx != 0x2E || botRightPx != 0x2E) {
            throw new AssertionError(String.format(
                    "T2: Full-screen 720x480 fill failed: openPx=%d tr=0x%02X mr=0x%02X bl=0x%02X br=0x%02X",
                    openPixels, topRightPx, midRightPx, botLeftPx, botRightPx));
        }

        // Modal swallow across ALL 4 key hooks (pressed, rising, falling, repeat)
        pressKey(mem, KEY_4WD, true);
        int modalP = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        int modalR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        int modalF = call(emu, cpu, KEY_IS_FALLING, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        int modalRp = call(emu, cpu, KEY_IS_REPEAT, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        clearKeys(mem);
        call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        if (modalP != 0 || modalR != 0 || modalF != 0 || modalRp != 0) {
            throw new AssertionError("T2: Modal 4WD leaked across key hooks");
        }

        // T3: modalR above already stepped 4WD once (0 -> 1); two more taps reach KYUSHU (3)
        if (mem.load32(STATE_BASE + 0x08) != 1) throw new AssertionError("T3: Expected HARUBENI (1) after modal 4WD");
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (mem.load32(STATE_BASE + 0x08) != 3) throw new AssertionError("T3: Expected KYUSHU (3)");
        int brightDuringMuted = callCcmWithSentinels(emu, cpu, 1, "passthrough-Bright");
        int mutedDuringKyushu = callCcmWithSentinels(emu, cpu, 5, "override-Muted-KYUSHU");
        if (brightDuringMuted != 0xC006CACC || mutedDuringKyushu != VIRT_DESC) {
            throw new AssertionError("T3: Carrier multiplexing failed");
        }
        int rStylePtr = mem.load32(VIRT_DESC + 0x04);
        short[] kyushuR = readMat9(mem, rStylePtr);
        short[] m0 = readMat9(mem, M0_ADDR);
        call(emu, cpu, MATMUL_Q13, 0, MAT_DST, rStylePtr, M0_ADDR);
        short[] fwKyushuAbs = readMat9(mem, MAT_DST);
        int kyushuDiff = maxDiff(fwKyushuAbs, expectedAbsQ13(kyushuR, m0));
        short[] pdcuKyushu = {
            (short) 0x36D0, (short) 0xE1F4, (short) 0x073D,
            (short) 0x02B5, (short) 0x1FF0, (short) 0xFD5B,
            (short) 0xFF61, (short) 0x0379, (short) 0x1D26
        };
        int pdcuDiff = maxDiff(fwKyushuAbs, pdcuKyushu);
        if (kyushuDiff > 1 || pdcuDiff > 2) {
            throw new AssertionError("T3: KYUSHU matmul mismatch");
        }
        captureLiveFbPng(mem, kyushuR, outDir.resolve("filmsim_page1_kyushu.png"));

        tapKeyNative(emu, cpu, mem, KEY_4WR);
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (mem.load32(STATE_BASE + 0x08) != 5) throw new AssertionError("T3: Expected SATOBI (5)");
        callCcmWithSentinels(emu, cpu, 5, "override-Muted-SATOBI");
        short[] satobiR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        captureLiveFbPng(mem, satobiR, outDir.resolve("filmsim_page2_satobi.png"));

        tapKeyNative(emu, cpu, mem, KEY_4WR);
        if (mem.load32(STATE_BASE + 0x08) != 8) throw new AssertionError("T3: Expected CLASSIC CHROME (8)");
        callCcmWithSentinels(emu, cpu, 5, "override-Muted-CCHROME");
        short[] chromeR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        captureLiveFbPng(mem, chromeR, outDir.resolve("filmsim_page3_chrome.png"));

        // T4: Close menu via OK -> native redraw + same-tick falling-edge swallow + badge@(col=10, row=7)
        pressKey(mem, KEY_OK, true);
        int closeOkR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        int invalCount = mem.load32(STUB_COUNTERS + 0x00);
        int redrawCount = mem.load32(STUB_COUNTERS + 0x04);
        int invalR4 = mem.load32(STUB_COUNTERS + 0x08);
        int redrawR4 = mem.load32(STUB_COUNTERS + 0x0C);
        int redrawR5 = mem.load32(STUB_COUNTERS + 0x10);
        if (closeOkR != 0 || mem.load32(STATE_BASE + 0x04) != 0 || mem.load32(STATE_BASE + 0x2C) != 0
                || invalCount != 1 || invalR4 != CI_ROOT_WIDGET
                || redrawCount != 1 || redrawR4 != CI_OBJ || redrawR5 != 1) {
            throw new AssertionError(String.format(
                    "T4: Close/redraw failed: okR=%d open=%d nc=%d inval=%d(0x%08X) redraw=%d(0x%08X,%d)",
                    closeOkR, mem.load32(STATE_BASE + 0x04), mem.load32(STATE_BASE + 0x2C),
                    invalCount, invalR4, redrawCount, redrawR4, redrawR5));
        }

        // Release OK: same-tick rising THEN falling MUST BOTH be swallowed via swallow_grace!
        clearKeys(mem);
        int relOkR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        int relOkF = call(emu, cpu, KEY_IS_FALLING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        if (relOkR != 0 || relOkF != 0) {
            throw new AssertionError("T4: Same-tick OK falling edge leaked! r=" + relOkR + " f=" + relOkF);
        }
        // Next tick clears both swallow_mask and swallow_grace
        call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        if (mem.load32(STATE_BASE + 0x38) != 0 || mem.load32(STATE_BASE + 0x78) != 0) {
            throw new AssertionError("T4: swallow_mask / swallow_grace did not clear next tick");
        }

        // Badge placement strictly pixel-centered on 720x480: x_center=364, len=10 -> x=[244..484), y=[352..400)
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int allBadgePx = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        int boxBadgePx = countNonZeroPixels(mem, 352, 400, 244, 484);
        if (boxBadgePx == 0 || boxBadgePx != allBadgePx) {
            throw new AssertionError(String.format(
                    "T4: Badge leaked outside 720x480 box (x=[244..484), y=[352..400)): box=%d all=%d",
                    boxBadgePx, allBadgePx));
        }
        captureLiveFbPng(mem, chromeR, outDir.resolve("filmsim_photo2_badge.png"));

        // Explicit real-LCD 640x480 dynamic centering check:
        //   [C-CHROME] (10 chars): x_center=324, half_w=120 -> x=[204..444), y=[352..400)
        //   [KATEN]    (7 chars):  x_center=324, half_w=84  -> x=[240..408), y=[352..400)
        mem.store16(LCD_OSD_WIDTH_REG, 640);
        mem.store16(LCD_OSD_PITCH_REG, 640);
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int lcd640AllPx = countNonZeroRange(mem, 640 * 480);
        int lcd640BoxPx = countNonZeroPixelsPitch(mem, 640, 352, 400, 204, 444);
        if (lcd640BoxPx == 0 || lcd640BoxPx != lcd640AllPx || lcd640AllPx != allBadgePx) {
            throw new AssertionError(String.format(
                    "T4: 640x480 [C-CHROME] centering failed: box=%d all=%d exp=%d",
                    lcd640BoxPx, lcd640AllPx, allBadgePx));
        }
        mem.store32(STATE_BASE + 0x08, 2); // KATEN (7 chars)
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int katenAllPx = countNonZeroRange(mem, 640 * 480);
        int katenBoxPx = countNonZeroPixelsPitch(mem, 640, 352, 400, 240, 408);
        if (katenBoxPx == 0 || katenBoxPx != katenAllPx) {
            throw new AssertionError(String.format(
                    "T4: 640x480 [KATEN] centering failed: box=%d all=%d",
                    katenBoxPx, katenAllPx));
        }
        // Restore 720x480 & CLASSIC CHROME (id=8)
        mem.store32(STATE_BASE + 0x08, 8);
        mem.store16(LCD_OSD_WIDTH_REG, FB_W);
        mem.store16(LCD_OSD_PITCH_REG, FB_W);
        int lcd640Ok = 1;

        // MUTED slot gating: switch dial to Bright (slot 1) -> 0 pixels drawn
        mem.store16(CI_OBJ + 0xD8, 1);
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int otherSlotPx = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        if (otherSlotPx != 0) {
            throw new AssertionError("T4: Badge drawn on non-FILM slot in MUTED mode: px=" + otherSlotPx);
        }

        // Positive regression: LiveView ON (+0x9C -> +0x14 == 1) + Movie mode (-MV, +0xD6 == 1)
        // on slot 5 MUST still show the badge and open FilmSim on single ERASE!
        mem.store16(CI_OBJ + 0xD8, 5);
        mem.store32(CI_PREVIEW_OBJ + 0x14, 1);
        mem.store8(CI_OBJ + 0xD6, 1);
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int lvMoviePx = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        int lvMovieBoxPx = countNonZeroPixels(mem, 352, 400, 244, 484);
        if (lvMoviePx == 0 || lvMoviePx != lvMovieBoxPx || lvMoviePx != allBadgePx) {
            throw new AssertionError("T4: LiveView/Movie badge failed: px=" + lvMoviePx + " box=" + lvMovieBoxPx);
        }

        // T5: Re-open menu inside LiveView + Movie mode, then abruptly exit Photo 2 via vtable 0x1070FF2C
        tapKeyNative(emu, cpu, mem, KEY_ERASE);
        if (mem.load32(STATE_BASE + 0x04) != 1) throw new AssertionError("T5: Expected menu re-open in LV/Movie");
        call(emu, cpu, mem.load32(CI_EXIT_VTABLE_SITE), CI_OBJ, 0, 0, 0);
        if (mem.load32(STATE_BASE + 0x70) != 0 || mem.load32(STATE_BASE + 0x74) != 0
                || mem.load32(STATE_BASE + 0x04) != 0 || mem.load32(STATE_BASE + 0x2C) != 0
                || mem.load32(STATE_BASE + 0x38) != 0 || mem.load32(STATE_BASE + 0x78) != 0
                || mem.load32(STATE_BASE + 0x08) != 8) {
            throw new AssertionError("T5: onExit cleanup or active_id preservation failed");
        }
        // INFO home screen pattern MUST be 100% untouched
        fillFb(mem, 0x55);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int infoBadPx = countNotEqual(mem, 0x55);
        pressKey(mem, KEY_ERASE, true);
        int pbEraseR = call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        int ccmAfterExit = callCcmWithSentinels(emu, cpu, 5, "post-exit-CCHROME");
        if (infoBadPx != 0 || pbEraseR != 1 || ccmAfterExit != VIRT_DESC) {
            throw new AssertionError(String.format(
                    "T5: Post-exit check failed: infoBadPx=%d pbEraseR=%d ccm=0x%08X",
                    infoBadPx, pbEraseR, ccmAfterExit));
        }

        // T6: Multi-entry round-trip reproducing the real-hardware preemption race!
        // UiHostClient::show (0x105952AE) posts event #0x02 BEFORE setting +0x49=1,
        // so the initial Photo 2 paint runs while "CISC"==0 and +0x49==0.
        if (mem.loadUnsigned8(CI_OBJ + 0x8C) != 1 || mem.loadUnsigned8(CI_OBJ + 0x49) != 0) {
            throw new AssertionError("T6: Unexpected pre-reentry flags (+0x8C/+0x49)");
        }
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0); // preempted paint (captures FB, draws 0)
        if (countNonZeroPixels(mem, 0, FB_H, 0, FB_W) != 0) {
            throw new AssertionError("T6: Preempted paint drew badge before onShow published CISC");
        }
        call(emu, cpu, mem.load32(CI_ENTER_VTABLE_SITE), CI_OBJ, 0, 0, 0);
        if (mem.load32(STATE_BASE + 0x70) != CISC_SENTINEL
                || mem.loadUnsigned8(CI_OBJ + 0x49) != 1) {
            throw new AssertionError("T6: 2nd onShow failed to re-publish CISC / +0x49");
        }
        // Assert badge is ALREADY stamped by filmsim_ci_enter_hook with NO extra OSD_DMA_COMMIT!
        int reenterPx = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        int reenterBoxPx = countNonZeroPixels(mem, 352, 400, 244, 484);
        if (reenterPx == 0 || reenterPx != reenterBoxPx || reenterPx != allBadgePx) {
            throw new AssertionError("T6: Badge missing immediately after 2nd onShow: px=" + reenterPx);
        }
        // Belt-and-suspenders: if m_isShown (+0x49) drops to 0 without onHide, badge & ERASE disable
        mem.store8(CI_OBJ + 0x49, 0);
        fillFb(mem, 0);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        if (countNonZeroPixels(mem, 0, FB_H, 0, FB_W) != 0) {
            throw new AssertionError("T6: +0x49 m_isShown=0 belt-and-suspenders failed");
        }
        mem.store8(CI_OBJ + 0x49, 1);
        // Summon menu on 2nd entry, pick VELVIA 50 (id=9), close via OK, then exit Photo 2
        tapKeyNative(emu, cpu, mem, KEY_ERASE);
        if (mem.load32(STATE_BASE + 0x04) != 1) {
            throw new AssertionError("T6: Single ERASE failed to summon menu on 2nd entry");
        }
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (mem.load32(STATE_BASE + 0x08) != 9) throw new AssertionError("T6: Expected VELVIA 50 (9)");
        tapKeyNative(emu, cpu, mem, KEY_OK);
        call(emu, cpu, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        call(emu, cpu, mem.load32(CI_EXIT_VTABLE_SITE), CI_OBJ, 0, 0, 0);
        fillFb(mem, 0x55);
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int reexitBad = countNotEqual(mem, 0x55);
        if (reexitBad != 0 || callCcmWithSentinels(emu, cpu, 5, "post-2nd-exit-VELVIA") != VIRT_DESC) {
            throw new AssertionError("T6: 2nd exit leaked pixels or lost CCM: bad=" + reexitBad);
        }

        System.out.printf(
                "FilmSim 720x480 patch=%dB@0x%08X state@0x%08X infoCold=%d greenReset=%d openEraseR=%d "
                        + "openPx=%d modal=(%d,%d,%d,%d) kyushuDiff=%d pdcuDiff=%d "
                        + "inval=%d redraw=%d relOk=(%d,%d) badgePx=%d/%d lcd640Ok=%d otherSlotPx=%d lvMoviePx=%d "
                        + "infoBadPx=%d pbEraseR=%d reenterPx=%d reexitBad=%d ccmAfterExit=0x%08X%n",
                patch.length, org, STATE_BASE, infoEraseR, greenR, openEraseR,
                openPixels, modalP, modalR, modalF, modalRp, kyushuDiff, pdcuDiff,
                invalCount, redrawCount, relOkR, relOkF, boxBadgePx, allBadgePx, lcd640Ok, otherSlotPx, lvMoviePx,
                infoBadPx, pbEraseR, reenterPx, reexitBad, ccmAfterExit);
        System.out.println("PASS: Full native call-chain FilmSim (8 hooks, 720x480, Photo 2 scoped, T0-T6).");
    }
}
