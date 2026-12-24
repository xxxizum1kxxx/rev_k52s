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
 * Full native-call-chain Virtual Film Magazine verification inside Nikon FrEmulator (Tracks H1-H4).
 *
 * Uses the exact real-hardware memory layout:
 *   - Code & 12-slot preset table: ROM cave 0x107CD800 (emulator RAM only)
 *   - Mutable state & virtual CCM descriptor: unused on-chip SRAM 0x6A017800
 *   - Never modifies firmware files on disk.
 *
 * Installs ALL 3 real hooks in emulator RAM:
 *   - 8-byte jump at key_is_pressed (0x104B73A2) -> filmsim_key_hook
 *   - 8-byte jump at custom_image_get_ccm_desc (0x104F04F8) -> filmsim_ccm_hook
 *   - 4-byte pointer at 0x104AF652 (replaces 0x1069D482 inside osd_dma_commit 0x104AF622)
 *     -> filmsim_osd_commit_hook
 *
 * Strictly drives ONLY real firmware entry points (NEVER calls filmsim_poll_input or
 * filmsim_render_osd directly):
 *   - T0: Cold boot zero side effects + MENU+Power-ON kill-switch
 *   - T1: Playback single ERASE (0x26) & Standby single 4WD (0x12) pass-through
 *   - T2: GREEN+ERASE chord activation, modal 4WD swallow, static-screen live redraw
 *   - T3: Full R0..R3 & R6..R11 ABI sentinel preservation in filmsim_ccm_hook
 *   - T4: Q13 matmul vs PDCU-MOD K-5 IIs (<= 2 LSB), 3 pages, MUTED/GLOBAL, GREEN A/B,
 *         realistic K-5 IIs 8-bpp CLUT PNG captures
 *   - T5: SWS instant shutter escape + transparent 0x00 clear of rows 0..6
 */
public class K5FilmSimHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 640;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;
    static final int CLEAR_ROWS = 336; // 7 rows * 48 px
    static final int STATE_BASE = 0x6A017800;
    static final int VIRT_DESC = 0x6A017840;
    static final int KEYOBJ_ADDR = 0xC0900040;
    static final int DISP_OBJ = 0xC0900080;
    static final int HW_DISP_OBJ = 0xC09000C0;
    static final int MAT_DST = 0xC0900100;
    static final int OSD_CTX = 0xC004CF2C;
    static final int STACK_TOP = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

    static final int LCD_MMIO_BASE = 0x40040000;
    static final int LCD_OSD_ADDR_REG = 0x400400C8;
    static final int LCD_OSD_PITCH_REG = 0x400400CC;

    static final int KEY_IS_PRESSED = 0x104B73A2;
    static final int GET_CCM_DESC = 0x104F04F8;
    static final int OSD_DMA_COMMIT = 0x104AF622;
    static final int OSD_COMMIT_PTR_SITE = 0x104AF652;
    static final int LCD_DMA_SET_OSD_ADDR = 0x1069D482;
    static final int OSD_COMMIT_STUB_A = 0x1051C72A;
    static final int OSD_COMMIT_STUB_B = 0x1069D15C;
    static final int CCM_INIT = 0x106360BC;
    static final int MATMUL_Q13 = 0x104EAE70;
    static final int CPP_ATEXIT = 0x106F1402;
    static final int M0_ADDR = 0x107AE890;

    static final int KEY_SWS = 0x00;
    static final int KEY_MENU = 0x07;
    static final int KEY_INFO = 0x09;
    static final int KEY_4WU = 0x11;
    static final int KEY_4WD = 0x12;
    static final int KEY_4WR = 0x13;
    static final int KEY_4WL = 0x14;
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
            case KEY_MENU: setKeyDown(mem, 0, 0x80, down); break;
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

    static int tapKeyNative(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int keyCode) throws Exception {
        clearKeys(mem);
        pressKey(mem, keyCode, true);
        int downRet = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, keyCode, 0, 0);
        clearKeys(mem);
        call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, keyCode, 0, 0);
        return downRet;
    }

    static int countNonZeroPixels(DebuggableMemory mem, int rows) {
        int nz = 0;
        for (int y = 0; y < rows; y++) {
            for (int x = 0; x < FB_W; x++) {
                if (mem.loadUnsigned8(FB_ADDR + y * FB_W + x) != 0) nz++;
            }
        }
        return nz;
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

    /**
     * Converts the live 8-bpp OSD framebuffer (committed via native osd_dma_commit / key_is_pressed)
     * into an RGB composite PNG using realistic K-5 IIs 8-bpp CLUT colors:
     *   0x00 = transparent backdrop, 0x7F = translucent dark OSD bg,
     *   0x2E = dark header bar, 0xFF = crisp white text, 0x14 = highlight yellow text.
     */
    static void captureLiveFbPng(DebuggableMemory mem, short[] rStyle, Path outPng) throws Exception {
        BufferedImage img = new BufferedImage(FB_W, FB_H, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < FB_H; y++) {
            for (int x = 0; x < FB_W; x++) {
                int v = mem.loadUnsigned8(FB_ADDR + y * FB_W + x);
                int argb;
                switch (v) {
                    case 0x00: argb = 0xFF0F172A; break; // transparent backdrop over dark slate
                    case 0x7F: argb = 0xFF1E293B; break; // translucent dark OSD row bg
                    case 0x2E: argb = 0xFF0B1120; break; // dark title header bar
                    case 0xFF: argb = 0xFFF8FAFC; break; // crisp white fg
                    case 0x14: argb = 0xFFFACC15; break; // highlight yellow fg
                    default:   argb = 0xFF475569; break;
                }
                img.setRGB(x, y, argb);
            }
        }
        // Bottom live swatch strip (y=356..464, strictly below OSD row 6 ending at y=335)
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
        int osdCommitHook = parseHexField(json, "filmsim_osd_commit_hook");

        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0x6A000000, 0x00018000, true, true, false); // on-chip SRAM
        mem.map(0xC0000000, 0x01000000, true, true, false); // SDRAM work
        mem.map(LCD_MMIO_BASE, 0x00001000, true, true, false); // LCD DMA MMIO
        mem.setLogMemoryMessages(false);

        // Initialize LCD OSD pitch register (0x400400CC) to 640 px (0x0280)
        mem.store16(LCD_OSD_PITCH_REG, FB_W);
        mem.store32(LCD_OSD_ADDR_REG, 0);
        mem.store32(DISP_OBJ + 0x38, HW_DISP_OBJ);

        // Verify original 4-byte pointer at 0x104AF652 == lcd_dma_set_osd_addr (0x1069D482)
        int origCommitPtr = mem.load32(OSD_COMMIT_PTR_SITE);
        if (origCommitPtr != LCD_DMA_SET_OSD_ADDR) {
            throw new AssertionError(String.format(
                    "Unexpected pointer at 0x%08X: 0x%08X (expected 0x%08X)",
                    OSD_COMMIT_PTR_SITE, origCommitPtr, LCD_DMA_SET_OSD_ADDR));
        }

        // Stub C++ atexit (0x106F1402) and osd_dma_commit helpers (0x1051C72A / 0x1069D15C) with RET
        for (int stubAddr : new int[]{CPP_ATEXIT, OSD_COMMIT_STUB_A, OSD_COMMIT_STUB_B}) {
            mem.store8(stubAddr, 0x97);
            mem.store8(stubAddr + 1, 0x20);
        }

        // Load assembled FilmSim module into ROM cave purely in emulator RAM
        for (int i = 0; i < patch.length; i++) {
            mem.store8(org + i, patch[i] & 0xFF);
        }
        mem.store32(OSD_CTX, 0);
        // Simulate uninitialized dirty cold-boot on-chip SRAM (0xA5A5A5A5)
        for (int i = 0; i < 0x100; i++) {
            mem.store8(STATE_BASE + i, 0xA5);
        }
        clearKeys(mem);
        for (int i = 0; i < FB_SIZE; i++) {
            mem.store8(FB_ADDR + i, 0);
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

        // 1) Run firmware's own custom_image_ccm_init (0x106360BC)
        call(emu, cpu, CCM_INIT, 0, 0, 0, 0);
        int stockBrightDesc = call(emu, cpu, GET_CCM_DESC, 0, 1, 0, 0);
        int stockMutedDesc = call(emu, cpu, GET_CCM_DESC, 0, 5, 0, 0);
        if (stockBrightDesc != 0xC006CACC || stockMutedDesc != 0xC006CBD4) {
            throw new AssertionError(String.format(
                    "Unexpected stock CCM descriptors: Bright=0x%08X Muted=0x%08X",
                    stockBrightDesc, stockMutedDesc));
        }

        // 2) Install ALL 3 real hooks strictly in emulator RAM
        installJumpHook(mem, KEY_IS_PRESSED, keyHook);
        installJumpHook(mem, GET_CCM_DESC, ccmHook);
        mem.store32(OSD_COMMIT_PTR_SITE, osdCommitHook);

        // T0: Cold boot zero side effects + MENU+Power-ON kill-switch
        call(emu, cpu, OSD_DMA_COMMIT, DISP_OBJ, FB_ADDR, 0, 0);
        int expectedDmaAddr = FB_ADDR & 0x3FFFFFF0;
        if (mem.load32(LCD_OSD_ADDR_REG) != expectedDmaAddr) {
            throw new AssertionError(String.format(
                    "T0: OSD_DMA_COMMIT did not latch 0x%08X: got 0x%08X",
                    expectedDmaAddr, mem.load32(LCD_OSD_ADDR_REG)));
        }
        if (countNonZeroPixels(mem, FB_H) != 0) {
            throw new AssertionError("T0: Cold boot unexpectedly drew OSD pixels");
        }
        pressKey(mem, KEY_MENU, true);
        pressKey(mem, KEY_GREEN, true);
        pressKey(mem, KEY_ERASE, true);
        int menuKillRet = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_MENU, 0, 0);
        if (menuKillRet != 1 || mem.load32(STATE_BASE) == 0x464C4D31) {
            throw new AssertionError(String.format(
                    "T0: MENU+Power-ON kill-switch failed: ret=%d magic=0x%08X",
                    menuKillRet, mem.load32(STATE_BASE)));
        }
        clearKeys(mem);

        // T1: Playback single ERASE (0x26) & Standby single 4WD (0x12) pass through untouched
        pressKey(mem, KEY_ERASE, true);
        int eraseSingle = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        if (eraseSingle != 1 || mem.load32(STATE_BASE) == 0x464C4D31) {
            throw new AssertionError("T1: Single ERASE in Playback was intercepted: ret=" + eraseSingle);
        }
        pressKey(mem, KEY_4WD, true);
        int downStandby = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_4WD, 0, 0);
        clearKeys(mem);
        if (downStandby != 1) {
            throw new AssertionError("T1: Standby 4WD was unexpectedly swallowed: " + downStandby);
        }

        // T2: GREEN+ERASE chord activation + static-screen auto-redraw + modal 4WD swallow
        mem.store32(LCD_OSD_ADDR_REG, 0);
        pressKey(mem, KEY_GREEN, true);
        pressKey(mem, KEY_ERASE, true);
        int chordEraseRet = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        int openPixels = countNonZeroPixels(mem, CLEAR_ROWS);
        if (chordEraseRet != 0 || mem.load32(STATE_BASE) != 0x464C4D31 || mem.load32(STATE_BASE + 0x04) != 1) {
            throw new AssertionError(String.format(
                    "T2: GREEN+ERASE chord failed: ret=%d magic=0x%08X open=%d",
                    chordEraseRet, mem.load32(STATE_BASE), mem.load32(STATE_BASE + 0x04)));
        }
        if (openPixels == 0 || mem.load32(LCD_OSD_ADDR_REG) != expectedDmaAddr) {
            throw new AssertionError(String.format(
                    "T2: Static-screen auto-redraw failed: openPixels=%d dma=0x%08X",
                    openPixels, mem.load32(LCD_OSD_ADDR_REG)));
        }

        // Navigate Page 1 via native KEY_IS_PRESSED only: 4WD x3 -> id=3 (KYUSHU)
        int downModal1 = tapKeyNative(emu, cpu, mem, KEY_4WD); // 1 HARUBENI
        int downModal2 = tapKeyNative(emu, cpu, mem, KEY_4WD); // 2 KATEN
        int downModal3 = tapKeyNative(emu, cpu, mem, KEY_4WD); // 3 KYUSHU
        if (downModal1 != 0 || downModal2 != 0 || downModal3 != 0) {
            throw new AssertionError("T2: Modal 4WD leaked to native Flash UI!");
        }
        int activeId = mem.load32(STATE_BASE + 0x08);
        if (activeId != 3) throw new AssertionError("T2: Expected KYUSHU (3), got " + activeId);

        // T3: Full R0..R3 & R6..R11 ABI sentinel preservation in filmsim_ccm_hook
        int brightDuringMuted = callCcmWithSentinels(emu, cpu, 1, "passthrough-Bright");
        int mutedDuringKyushu = callCcmWithSentinels(emu, cpu, 5, "override-Muted-KYUSHU");
        if (brightDuringMuted != 0xC006CACC || mutedDuringKyushu != VIRT_DESC) {
            throw new AssertionError(String.format(
                    "T3: Carrier multiplexing failed: Bright=0x%08X Muted=0x%08X",
                    brightDuringMuted, mutedDuringKyushu));
        }

        // T4: Q13 matmul vs PDCU-MOD K-5 IIs (<= 2 LSB) + live FB captures across all 3 pages
        int rStylePtr = mem.load32(VIRT_DESC + 0x04);
        short[] kyushuR = readMat9(mem, rStylePtr);
        short[] m0 = readMat9(mem, M0_ADDR);
        call(emu, cpu, MATMUL_Q13, 0, MAT_DST, rStylePtr, M0_ADDR);
        short[] fwKyushuAbs = readMat9(mem, MAT_DST);
        short[] expKyushuAbs = expectedAbsQ13(kyushuR, m0);
        int kyushuDiff = maxDiff(fwKyushuAbs, expKyushuAbs);
        if (kyushuDiff > 1) {
            throw new AssertionError("T4: KYUSHU Q13 matmul mismatch: " + Arrays.toString(fwKyushuAbs));
        }
        short[] pdcuKyushu = {
            (short) 0x36D0, (short) 0xE1F4, (short) 0x073D,
            (short) 0x02B5, (short) 0x1FF0, (short) 0xFD5B,
            (short) 0xFF61, (short) 0x0379, (short) 0x1D26
        };
        int pdcuDiff = maxDiff(fwKyushuAbs, pdcuKyushu);
        if (pdcuDiff > 2) {
            throw new AssertionError(String.format(
                    "T4: KYUSHU vs PDCU-MOD K-5 IIs mismatch (maxDiff=%d): fw=%s pdcu=%s",
                    pdcuDiff, Arrays.toString(fwKyushuAbs), Arrays.toString(pdcuKyushu)));
        }
        captureLiveFbPng(mem, kyushuR, outDir.resolve("filmsim_page1_kyushu.png"));

        // Page 2: 4WR -> id=4 (FUYUNO), 4WD -> id=5 (SATOBI)
        tapKeyNative(emu, cpu, mem, KEY_4WR);
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (mem.load32(STATE_BASE + 0x08) != 5) {
            throw new AssertionError("T4: Expected SATOBI (5), got " + mem.load32(STATE_BASE + 0x08));
        }
        callCcmWithSentinels(emu, cpu, 5, "override-Muted-SATOBI");
        short[] satobiR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        captureLiveFbPng(mem, satobiR, outDir.resolve("filmsim_page2_satobi.png"));

        // Page 3: 4WR -> id=8 (CLASSIC CHROME), test INFO -> MOUNT: GLOBAL
        tapKeyNative(emu, cpu, mem, KEY_4WR);
        if (mem.load32(STATE_BASE + 0x08) != 8) {
            throw new AssertionError("T4: Expected CLASSIC CHROME (8), got " + mem.load32(STATE_BASE + 0x08));
        }
        tapKeyNative(emu, cpu, mem, KEY_INFO);
        int brightGlobal = callCcmWithSentinels(emu, cpu, 1, "override-GLOBAL-Bright");
        if (brightGlobal != VIRT_DESC) {
            throw new AssertionError("T4: GLOBAL mount did not override Bright(1): 0x" + Integer.toHexString(brightGlobal));
        }
        short[] chromeR = readMat9(mem, mem.load32(VIRT_DESC + 0x04));
        captureLiveFbPng(mem, chromeR, outDir.resolve("filmsim_page3_chrome.png"));

        // GREEN A/B toggle -> NATIVE (0) and back to 8
        tapKeyNative(emu, cpu, mem, KEY_GREEN);
        if (mem.load32(STATE_BASE + 0x08) != 0
                || callCcmWithSentinels(emu, cpu, 5, "passthrough-AB-NATIVE") != 0xC006CBD4) {
            throw new AssertionError("T4: GREEN A/B compare did not restore factory NATIVE");
        }
        tapKeyNative(emu, cpu, mem, KEY_GREEN);
        if (mem.load32(STATE_BASE + 0x08) != 8) {
            throw new AssertionError("T4: Second GREEN press did not restore roll 8");
        }

        // T5: Half-shutter SWS (0x00) escape closes menu, returns 1, and clears menu area to 0x00
        // Set active_id back to 0 first via GREEN so standby badge doesn't re-draw on clear check
        tapKeyNative(emu, cpu, mem, KEY_GREEN);
        pressKey(mem, KEY_SWS, true);
        int swsRet = call(emu, cpu, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_SWS, 0, 0);
        clearKeys(mem);
        int clearedPixels = countNonZeroPixels(mem, CLEAR_ROWS);
        if (swsRet != 1 || mem.load32(STATE_BASE + 0x04) != 0 || clearedPixels != 0) {
            throw new AssertionError(String.format(
                    "T5: SWS shutter escape/clear failed: ret=%d menu_open=%d nonzero_after_clear=%d",
                    swsRet, mem.load32(STATE_BASE + 0x04), clearedPixels));
        }

        System.out.printf(
                "FilmSim patch=%dB@0x%08X state@0x%08X menuKill=%d singleErase=%d standby4WD=%d "
                        + "chordErase=%d modal4WD=%d openPx=%d kyushuMatDiff=%d pdcuDiff=%d "
                        + "globalBright=0x%08X swsRet=%d clearedPx=%d%n",
                patch.length, org, STATE_BASE, menuKillRet, eraseSingle, downStandby,
                chordEraseRet, downModal1, openPixels, kyushuDiff, pdcuDiff,
                brightGlobal, swsRet, clearedPixels);
        System.out.println("PASS: Full native call-chain FilmSim (T0-T5: kill-switch, Playback ERASE, GREEN+ERASE, ABI R0..R3, Q13 vs PDCU-MOD, SWS clear).");
    }
}
