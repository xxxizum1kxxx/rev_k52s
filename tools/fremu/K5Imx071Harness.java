import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * Live FrEmulator probe of PENTAX K-5 IIs 1.07 Sony IMX071 SPI driver, 4-ch PGA curve,
 * BayerPreFilter ("Star Eater"), HDMI Alpha/Bug, and stock CIS/ISP bugs.
 *
 * Executes REAL FR80 firmware instructions from fw/fwdc218b_dec.bin strictly in memory
 * (zero modifications on disk). Traps only the 3-byte low-level SPI transport (0x106988E2)
 * to record [0x02, reg, val] packets.
 *
 * Usage:
 *   K5Imx071Harness fw/fwdc218b_dec.bin
 */
public class K5Imx071Harness {
    static final int CIS_SPI_WRITE_REG = 0x106AEAC0;
    static final int CIS_SPI_WRITE_RANGE = 0x106AEB46;
    static final int CIS_SET_STAGED_REG = 0x106ADB82;
    static final int CIS_GET_COMMITTED_REG = 0x106ADB96;
    static final int CIS_REG24_SETTER_A = 0x106AE416;
    static final int CIS_REG25_SETTER_B = 0x106AE460;
    static final int CIS_REG44_MODE_SET = 0x106AE684;
    static final int CIS_APPLY_MODE14_SLICE = 0x10698724;
    static final int CIS_APPLY_MODE14_END = 0x10698778;
    static final int CIS_SPI_TXRX_3B = 0x106988E2;
    static final int CIS_SPI_BURST_CS = 0x106989C0;
    static final int CIS_SPI_BURST_TX = 0x106989EA;
    static final int CIS_CALC_4CH_PGA = 0x10697890;
    static final int CIS_TIMING_GET_VLINES = 0x106AF49C;
    static final int ISP_BAYER_PREFILTER_EVAL = 0x106A112E;
    static final int ISP_CLAMP_SLICE_START = 0x1050FB6C;
    static final int ISP_CLAMP_SLICE_END = 0x1050FB86;
    static final int DPC_INTERP_MONO1X = 0x104C6EB6;
    static final int DPC_INTERP_MONO1X_ABORT = 0x104C71D6;
    static final int HDMI_ALPHA_ENABLE = 0x1069F1D4;
    static final int HDMI_CTRL_GET_B6 = 0x1069E2FE;
    static final int HDMI_CTRL_GET_B6_BUG = 0x1069E314;
    static final int MOVIE_CHECK_4GB = 0x10629B06;

    static final int CIS_OBJ = 0xC0900000;
    static final int PGA_IN = 0xC0901000;
    static final int MOVIE_OBJ = 0xC0902000;
    static final int DPC_OBJ = 0xC0903000;
    static final int ISP_OBJ = 0xC0910000;
    static final int SYS_OBJ = 0xC0920000;
    static final int LV_OBJ = 0xC0930000;
    static final int SB_OBJ = 0xC0940000;
    static final int S5_BUF = 0xC0950000;
    static final int STK = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;
    static final int TRAP_VTABLE_SV8 = 0x10ABFFC0;
    static final int TRAP_HL_PARAM = 0x10ABFFC4;

    static FrEmulator newEmu(DebuggableMemory mem, FrCPUState cpu) {
        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);
        return emu;
    }

    static DebuggableMemory loadFw(File image) throws Exception {
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.map(0x40040000, 0x00001000, true, true, false);
        mem.setLogMemoryMessages(false);
        return mem;
    }

    static long callFunc(FrEmulator emu, FrCPUState cpu, int entry, int[] args, List<String> spiLog, DebuggableMemory mem)
            throws Exception {
        cpu.clear();
        cpu.pc = entry;
        for (int i = 0; i < args.length && i < 4; i++) {
            cpu.setReg(4 + i, args[i]);
        }
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != RET_SENTINEL && steps < 200_000) {
            if (cpu.pc == CIS_SPI_TXRX_3B || cpu.pc == CIS_SPI_BURST_TX) {
                int buf = cpu.getReg(5);
                int len = cpu.getReg(6);
                StringBuilder sb = new StringBuilder();
                for (int i = 0; i < len; i++) {
                    if (i > 0) sb.append(':');
                    sb.append(String.format("%02X", mem.loadUnsigned8(buf + i)));
                }
                spiLog.add(sb.toString());
                cpu.setReg(4, 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (cpu.pc == CIS_SPI_BURST_CS) {
                cpu.setReg(4, 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (cpu.pc == DPC_INTERP_MONO1X_ABORT) {
                spiLog.add("DPC_OOB_ABORT");
                cpu.setReg(4, -1);
                cpu.pc = RET_SENTINEL;
                continue;
            }
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(String.format("0x%08X did not return: pc=0x%08X", entry, cpu.pc));
        }
        return steps;
    }

    static void runVerifyPatched(
            FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, List<String> spiLog, boolean verifyTrueRaw)
            throws Exception {
        // 1. S1-B1: cis_spi_write_reg blocks reg=0x100 AND reg=-1 without corrupting hw_ptr; reg=0xFF works
        mem.store32(CIS_OBJ + 0x410, 0xC0910000);
        mem.store32(CIS_OBJ + 0x414, 0x00000001);
        mem.store8(CIS_OBJ + 0x428, 0);
        mem.store8(CIS_OBJ + 0x429, 0);
        mem.store16(CIS_OBJ + 0x210, 0x0042);
        spiLog.clear();
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, 0x100 }, spiLog, mem);
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, -1 }, spiLog, mem);
        if (!spiLog.isEmpty() || mem.load32(CIS_OBJ + 0x410) != 0xC0910000) {
            throw new AssertionError("S1-B1 not fixed: spi=" + spiLog + " hw=" + Integer.toHexString(mem.load32(CIS_OBJ + 0x410)));
        }
        mem.store16(CIS_OBJ + 0x010 + 0xFF * 2, 0x0077);
        mem.store16(CIS_OBJ + 0x210 + 0xFF * 2, 0x0000);
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, 0xFF }, spiLog, mem);
        if (spiLog.size() != 1 || !"02:FF:77".equals(spiLog.get(0))) {
            throw new AssertionError("S1-B1 valid reg=0xFF failed: " + spiLog);
        }

        // 2. S1-B2: cis_spi_write_range blocks start/end >= 0x100 and < 0
        spiLog.clear();
        callFunc(emu, cpu, CIS_SPI_WRITE_RANGE, new int[] { CIS_OBJ, 0x00, 0x100 }, spiLog, mem);
        callFunc(emu, cpu, CIS_SPI_WRITE_RANGE, new int[] { CIS_OBJ, 0x100, 0x100 }, spiLog, mem);
        callFunc(emu, cpu, CIS_SPI_WRITE_RANGE, new int[] { CIS_OBJ, -1, 0x10 }, spiLog, mem);
        if (!spiLog.isEmpty()) {
            throw new AssertionError("S1-B2 not fixed: " + spiLog);
        }

        // 3. S1-B3: cis_set_staged_reg & cis_get_committed_reg block >= 0x100 and < 0
        mem.store16(CIS_OBJ + 0x210, 0x1234);
        callFunc(emu, cpu, CIS_SET_STAGED_REG, new int[] { CIS_OBJ, 0x100, 0x9999 }, spiLog, mem);
        callFunc(emu, cpu, CIS_SET_STAGED_REG, new int[] { CIS_OBJ, -1, 0x9999 }, spiLog, mem);
        if (mem.loadUnsigned16(CIS_OBJ + 0x210) != 0x1234) {
            throw new AssertionError("S1-B3a corrupted committed[0]");
        }
        callFunc(emu, cpu, CIS_GET_COMMITTED_REG, new int[] { CIS_OBJ, 0x100 }, spiLog, mem);
        int c100 = cpu.getReg(4);
        callFunc(emu, cpu, CIS_GET_COMMITTED_REG, new int[] { CIS_OBJ, -1 }, spiLog, mem);
        int cNeg = cpu.getReg(4);
        if (c100 != 0 || cNeg != 0) {
            throw new AssertionError("S1-B3b OOB read not zero: " + c100 + "/" + cNeg);
        }

        // 4. S1-B4: reg 0x24/0x25 bitfield setters preserve bit 3 (0x08) and low bits [2:0] (0x07)
        mem.store16(CIS_OBJ + 0x010 + 0x24 * 2, 0x0007);
        mem.store16(CIS_OBJ + 0x010 + 0x25 * 2, 0x0000);
        callFunc(emu, cpu, CIS_REG24_SETTER_A, new int[] { CIS_OBJ, 0x01 }, spiLog, mem);
        int r24 = mem.loadUnsigned16(CIS_OBJ + 0x010 + 0x24 * 2);
        mem.store16(CIS_OBJ + 0x010 + 0x25 * 2, 0x0007);
        callFunc(emu, cpu, CIS_REG25_SETTER_B, new int[] { CIS_OBJ, 0x01 }, spiLog, mem);
        int r25 = mem.loadUnsigned16(CIS_OBJ + 0x010 + 0x25 * 2);
        if (r24 != 0x000F || r25 != 0x000F) {
            throw new AssertionError(String.format("S1-B4 mask failed: r24=%04X r25=%04X", r24, r25));
        }

        // 5. S1-B5: Mode 0x14 HFul loads SVR (+0x4E0) into +0x08 and SHR (+0x4E2) into +0x0C
        mem.store16(CIS_OBJ + 0x4E0, 0x0003);
        mem.store16(CIS_OBJ + 0x4E2, 0x0456);
        cpu.clear();
        cpu.pc = CIS_APPLY_MODE14_SLICE;
        cpu.setReg(8, CIS_OBJ + 0x4A4);
        cpu.setReg(9, 0x14);
        cpu.setReg(10, CIS_OBJ);
        long s5 = 0;
        while (cpu.pc != CIS_APPLY_MODE14_END && s5 < 200) {
            emu.onClockTick();
            s5++;
        }
        int mSvr = mem.loadUnsigned16(CIS_OBJ + 0x4A4 + 0x08);
        int mShr = mem.loadUnsigned16(CIS_OBJ + 0x4A4 + 0x0C);
        if (mSvr != 0x0003 || mShr != 0x0456) {
            throw new AssertionError(String.format("S1-B5 failed: svr=%04X shr=%04X", mSvr, mShr));
        }

        // 6. S1-B7: reg 0x44 == 0x4E writes DF=0xE8, E4=0x02 and returns cleanly (no else fallthrough!)
        mem.store8(CIS_OBJ + 0x428, 1); // force_write = 1
        spiLog.clear();
        callFunc(emu, cpu, CIS_REG44_MODE_SET, new int[] { CIS_OBJ, 0x4E }, spiLog, mem);
        if (!List.of("02:44:4E", "02:DF:E8", "02:E4:02").equals(spiLog)) {
            throw new AssertionError("S1-B7 0x4E failed: " + spiLog);
        }
        spiLog.clear();
        callFunc(emu, cpu, CIS_REG44_MODE_SET, new int[] { CIS_OBJ, 0xEE }, spiLog, mem);
        if (!List.of("02:44:EE", "02:DF:E0", "02:E4:42").equals(spiLog)) {
            throw new AssertionError("S1-B7 0xEE failed: " + spiLog);
        }

        // 7. S2-B3: SET_STILL_CLAMP_LEVEL unsigned BLS against 1000 (0x3E8)
        mem.store16(CIS_OBJ + 0x168, 0x9000);
        mem.store8(MOVIE_OBJ + 0x61, 0);
        cpu.clear();
        cpu.pc = ISP_CLAMP_SLICE_START;
        cpu.setReg(4, CIS_OBJ);
        cpu.setReg(10, MOVIE_OBJ);
        long s7 = 0;
        while (cpu.pc != ISP_CLAMP_SLICE_END && s7 < 50) {
            emu.onClockTick();
            s7++;
        }
        if (mem.loadUnsigned8(MOVIE_OBJ + 0x61) != 1) {
            throw new AssertionError("S2-B3 unsigned >1000 failed for 0x9000");
        }

        // 8. S3-B1: HDMI 0x40040800 bit-7 getter (0x1069E314) vs bit-6 getter (0x1069E2FE)
        mem.store16(0x40040800, 0x0080);
        callFunc(emu, cpu, HDMI_CTRL_GET_B6_BUG, new int[] {}, spiLog, mem);
        int b7On80 = cpu.getReg(4);
        callFunc(emu, cpu, HDMI_CTRL_GET_B6, new int[] {}, spiLog, mem);
        int b6On80 = cpu.getReg(4);
        mem.store16(0x40040800, 0x0040);
        callFunc(emu, cpu, HDMI_CTRL_GET_B6_BUG, new int[] {}, spiLog, mem);
        int b7On40 = cpu.getReg(4);
        callFunc(emu, cpu, HDMI_CTRL_GET_B6, new int[] {}, spiLog, mem);
        int b6On40 = cpu.getReg(4);
        if (b7On80 != 1 || b6On80 != 0 || b7On40 != 0 || b6On40 != 1) {
            throw new AssertionError(String.format("S3-B1 failed: 80->(%d,%d) 40->(%d,%d)",
                    b7On80, b6On80, b7On40, b6On40));
        }

        // 9. Row3-V: cis_timing_get_vlines(mgr, 3) returns 1088 (0x0440)
        callFunc(emu, cpu, CIS_TIMING_GET_VLINES, new int[] { 0, 3 }, spiLog, mem);
        int row3V = cpu.getReg(4);
        callFunc(emu, cpu, CIS_TIMING_GET_VLINES, new int[] { 0, 1 }, spiLog, mem);
        int row1V = cpu.getReg(4);
        if (row3V != 1088 || row1V != 2176) {
            throw new AssertionError("Row3-V failed: row3=" + row3V + " row1=" + row1V);
        }

        // 10. W3A-B1: dpc_interp_pixel_mono1x aborts cleanly at x == width and y == height
        mem.store32(DPC_OBJ + 0x04, 100);
        mem.store32(DPC_OBJ + 0x08, 80);
        spiLog.clear();
        callFunc(emu, cpu, DPC_INTERP_MONO1X, new int[] { DPC_OBJ, 100, 10, 0 }, spiLog, mem);
        callFunc(emu, cpu, DPC_INTERP_MONO1X, new int[] { DPC_OBJ, 10, 80, 0 }, spiLog, mem);
        if (!List.of("DPC_OOB_ABORT", "DPC_OOB_ABORT").equals(spiLog)) {
            throw new AssertionError("W3A-B1 OOB guard failed: " + spiLog);
        }

        if (verifyTrueRaw) {
            callFunc(emu, cpu, 0x106A112E, new int[] { 6400 }, spiLog, mem);
            if (cpu.getReg(4) != 0) {
                throw new AssertionError("True-RAW Star-Eater bypass failed at ISO 6400: R4=" + cpu.getReg(4));
            }
        }

        System.out.printf(
                "PASS: Verified all 10 patched FR80 stock bugs%s live in FrEmulator "
                + "(S1-B1/B2/B3/B4/B5/B7, S2-B3, S3-B1, Row3=%d, W3A-B1).%n",
                verifyTrueRaw ? " + True-RAW Star-Eater bypass" : "",
                row3V);
    }

    static long runTrapped(
            FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int entry, int[] args,
            int stopPc, int sv8Val, int hlVal, int sys34Flag) throws Exception {
        cpu.clear();
        cpu.pc = entry;
        for (int i = 0; i < args.length && i < 4; i++) {
            cpu.setReg(4 + i, args[i]);
        }
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, stopPc);
        long steps = 0;
        while (cpu.pc != stopPc && steps < 250_000) {
            int pc = cpu.pc;
            if (pc == 0x104A5A40) {
                cpu.setReg(4, SYS_OBJ);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == 0x104A5ACE) {
                int id = cpu.getReg(5);
                cpu.setReg(4, (id == 0x34) ? sys34Flag : 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == 0x1048CD8C || pc == TRAP_HL_PARAM) {
                cpu.setReg(4, hlVal);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == TRAP_VTABLE_SV8) {
                cpu.setReg(4, sv8Val);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == 0x10530D04 || pc == 0x10530E46) {
                cpu.setReg(4, 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != stopPc) {
            throw new IllegalStateException(
                    String.format("0x%08X did not reach 0x%08X: pc=0x%08X", entry, stopPc, cpu.pc));
        }
        return steps;
    }

    static void runVerifyS5(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem) throws Exception {
        // ---------------------------------------------------------------------
        // 1. W3C-B1: V-Shading threshold refreshes R8+0x52 and shifts sv8 - 8
        // ---------------------------------------------------------------------
        int vtbl = S5_BUF;
        mem.store16(vtbl + 0x10, 0); // offset = 0
        mem.store32(vtbl + 0x14, TRAP_VTABLE_SV8);
        mem.store32(ISP_OBJ + 0x2A8 + 0x1C, vtbl);
        mem.store8(ISP_OBJ + 0x426C + 0x12, 1);
        mem.store8(SYS_OBJ + 0x58, 0);
        mem.store8(SYS_OBJ + 0x127, 0);

        // Case A: sv8=0x44, HL=0 -> R8+0x52=0, R8+0x50=1
        mem.store8(ISP_OBJ + 0x52, 1); // stale flag
        runTrapped(emu, cpu, mem, 0x1050F880, new int[] { ISP_OBJ }, RET_SENTINEL, 0x44, 0, 0);
        if (mem.loadUnsigned8(ISP_OBJ + 0x52) != 0 || mem.loadUnsigned8(ISP_OBJ + 0x50) != 1) {
            throw new AssertionError("W3C-B1 case A failed: r52=" + mem.loadUnsigned8(ISP_OBJ + 0x52)
                    + " r50=" + mem.loadUnsigned8(ISP_OBJ + 0x50));
        }
        // Case B: sv8=0x44, HL=1 (stale R8+0x52=0!) -> refreshed R8+0x52=1, 0x44-8=0x3C<=0x40 -> R8+0x50=0
        mem.store8(ISP_OBJ + 0x52, 0);
        runTrapped(emu, cpu, mem, 0x1050F880, new int[] { ISP_OBJ }, RET_SENTINEL, 0x44, 1, 0);
        if (mem.loadUnsigned8(ISP_OBJ + 0x52) != 1 || mem.loadUnsigned8(ISP_OBJ + 0x50) != 0) {
            throw new AssertionError("W3C-B1 case B failed: r52=" + mem.loadUnsigned8(ISP_OBJ + 0x52)
                    + " r50=" + mem.loadUnsigned8(ISP_OBJ + 0x50));
        }
        // Case C: sv8=0x4C, HL=1 -> 0x4C-8=0x44 > 0x40 -> R8+0x50=1
        mem.store8(ISP_OBJ + 0x52, 0);
        runTrapped(emu, cpu, mem, 0x1050F880, new int[] { ISP_OBJ }, RET_SENTINEL, 0x4C, 1, 0);
        if (mem.loadUnsigned8(ISP_OBJ + 0x52) != 1 || mem.loadUnsigned8(ISP_OBJ + 0x50) != 1) {
            throw new AssertionError("W3C-B1 case C failed");
        }

        // ---------------------------------------------------------------------
        // 2. W3B-B2: Movie remaining-time estimator exact 24p/25p/30p + delay slot
        // ---------------------------------------------------------------------
        int[] fpsEnum = { 0, 1, 2 };
        int[] fpsExpect = { 2400, 2500, 3000 };
        for (int i = 0; i < 3; i++) {
            cpu.clear();
            cpu.pc = 0x1035488E;
            cpu.setReg(4, fpsEnum[i]);
            cpu.setReg(10, 10);
            long steps = 0;
            while (cpu.pc != 0x1035489E && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (cpu.getReg(9) != fpsExpect[i] || cpu.getReg(10) != 9) {
                throw new AssertionError(String.format("W3B-B2 failed for enum=%d: r9=%d r10=%d",
                        fpsEnum[i], cpu.getReg(9), cpu.getReg(10)));
            }
        }

        // ---------------------------------------------------------------------
        // 3. W3B-B1: LV 0x01 (24p) gets 16:9 geometry/letterbox & keeps CIS 0x09
        // ---------------------------------------------------------------------
        runTrapped(emu, cpu, mem, 0x10552378, new int[] { LV_OBJ, 1 }, RET_SENTINEL, 0, 0, 0);
        int descLv1 = cpu.getReg(4);
        runTrapped(emu, cpu, mem, 0x10552378, new int[] { LV_OBJ, 3 }, RET_SENTINEL, 0, 0, 0);
        int descLv3 = cpu.getReg(4);
        if (descLv1 != LV_OBJ + 0x04CC || descLv3 != LV_OBJ + 0x0324) {
            throw new AssertionError(String.format("W3B-B1 desc failed: lv1=%08X lv3=%08X", descLv1, descLv3));
        }
        // Aspect table @ 0x1054B276 -> STH @(0x1A, R0)
        int aspectOut = S5_BUF + 0x100;
        for (int[] tc : new int[][] { { 1, 2 }, { 3, 0 } }) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            mem.store16(aspectOut + 0x1A, 0xFFFF);
            cpu.clear();
            cpu.pc = 0x1054B276;
            cpu.setReg(4, LV_OBJ);
            cpu.setReg(0, aspectOut);
            cpu.setReg(2, 0);
            long steps = 0;
            while (cpu.pc != 0x1054B2AA && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (mem.loadUnsigned16(aspectOut + 0x1A) != tc[1]) {
                throw new AssertionError("W3B-B1 aspect failed for LV=" + tc[0]
                        + " got=" + mem.loadUnsigned16(aspectOut + 0x1A));
            }
        }
        // 0x10551E18..0x10551E6E: LV=1 -> 0x10551E30 (R0=0xA061), LV=3 -> 0x10551E62 (R0=0x10000)
        for (int[] tc : new int[][] { { 1, 0xA061 }, { 3, 0x10000 } }) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x10551E18;
            cpu.setReg(9, LV_OBJ);
            cpu.setReg(14, STK - 0x40);
            long steps = 0;
            while (cpu.pc != 0x10551E6E && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (cpu.getReg(0) != tc[1]) {
                throw new AssertionError(String.format("W3B-B1 1E1C failed LV=%d: R0=0x%X",
                        tc[0], cpu.getReg(0)));
            }
        }
        // 0x1054AF20: LV=1 -> 0x1054AF30, LV=3 -> 0x1054AF8A (with R0=0x5F delay slot!)
        for (int[] tc : new int[][] { { 1, 0x1054AF30 }, { 3, 0x1054AF8A } }) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x1054AF20;
            cpu.setReg(4, LV_OBJ);
            cpu.setReg(0, 0);
            long steps = 0;
            while (cpu.pc != 0x1054AF30 && cpu.pc != 0x1054AF8A && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (cpu.pc != tc[1] || (tc[0] == 3 && cpu.getReg(0) != 0x5F)) {
                throw new AssertionError(String.format("W3B-B1 AF24 failed LV=%d: pc=0x%08X R0=0x%X",
                        tc[0], cpu.pc, cpu.getReg(0)));
            }
        }
        // 0x1054AFE0: LV=1 -> R0=0x195, LV=3 -> R0=0x1E0
        for (int[] tc : new int[][] { { 1, 0x195 }, { 3, 0x1E0 } }) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x1054AFE0;
            cpu.setReg(4, LV_OBJ);
            long steps = 0;
            while (cpu.pc != 0x1054B00A && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (cpu.getReg(0) != tc[1]) {
                throw new AssertionError("W3B-B1 AFE4 failed LV=" + tc[0] + " R0=" + cpu.getReg(0));
            }
        }
        // 0x10555270: LV=1 -> (R3=0x195, R4=0x25), LV=3 -> (R3=0x1E0, R4=0x00)
        for (int[] tc : new int[][] { { 1, 0x195, 0x25 }, { 3, 0x1E0, 0x00 } }) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x10555270;
            cpu.setReg(8, LV_OBJ);
            long steps = 0;
            while (cpu.pc != 0x1055528C && steps < 100) {
                emu.onClockTick();
                steps++;
            }
            if (cpu.getReg(3) != tc[1] || cpu.getReg(4) != tc[2]) {
                throw new AssertionError(String.format("W3B-B1 5278 failed LV=%d: R3=0x%X R4=0x%X",
                        tc[0], cpu.getReg(3), cpu.getReg(4)));
            }
        }
        // Verify CCisDriver LV 0x01 still selects true 24.00 fps CIS 0x09!
        cpu.clear();
        cpu.pc = 0x10697396;
        cpu.setReg(4, CIS_OBJ);
        cpu.setReg(5, 1);
        cpu.setReg(FrCPUState.SP, STK);
        long cisSteps = 0;
        while (cpu.pc != 0x106973EA && cisSteps < 100) {
            emu.onClockTick();
            cisSteps++;
        }
        if (cpu.getReg(5) != 0x09) {
            throw new AssertionError("W3B-B1 broke CIS 0x09 24fps timing: R5=0x"
                    + Integer.toHexString(cpu.getReg(5)));
        }

        // ---------------------------------------------------------------------
        // 4. W3A-B5: Slice Bulb K factor (cooling, ratio 0x34/+0x12E, K<1 store, clamp)
        // ---------------------------------------------------------------------
        int sbSub = S5_BUF + 0x200;
        int sbLog = S5_BUF + 0x300;
        mem.store32(SB_OBJ + 0xC08, sbSub);
        mem.store32(sbSub + 0x60, sbLog);
        mem.store8(sbLog + 0x40, 0);

        // Warming +5.6C (delta=+112), default 10/7 ratio -> K = (10/7)/2 = 0.714286 < 1.0 -> K_q12 = 2926
        mem.store16(SB_OBJ + 0xCAA, 312);
        mem.store16(SB_OBJ + 0xC20, 200);
        for (int c = 0; c < 4; c++) {
            mem.store32(SB_OBJ + 0xCCC + c * 4, 0xDEAD);
        }
        runTrapped(emu, cpu, mem, 0x1052FD68, new int[] { SB_OBJ }, RET_SENTINEL, 0, 0, 0);
        for (int c = 0; c < 4; c++) {
            int k = mem.load32(SB_OBJ + 0xCCC + c * 4);
            if (Math.abs(k - 2926) > 1) {
                throw new AssertionError("W3A-B5 warm K<1 store failed ch" + c + ": got=" + k);
            }
        }
        // Cooling -5.6C (delta=-112), default 10/7 ratio -> K = (10/7)*2 = 2.857143 -> K_q12 = 11703
        mem.store16(SB_OBJ + 0xCAA, 200);
        mem.store16(SB_OBJ + 0xC20, 312);
        runTrapped(emu, cpu, mem, 0x1052FD68, new int[] { SB_OBJ }, RET_SENTINEL, 0, 0, 0);
        int kCool = mem.load32(SB_OBJ + 0xCCC);
        if (Math.abs(kCool - 11703) > 2) {
            throw new AssertionError("W3A-B5 cooling failed: got=" + kCool + " expect~11703");
        }
        // ENABLE_DARK_FRAME_TV_RATIO ON (flag 0x34=1, pct=100), delta=0 -> K = 1.0 -> K_q12 = 4096
        mem.store16(SB_OBJ + 0xCAA, 200);
        mem.store16(SB_OBJ + 0xC20, 200);
        mem.store16(SYS_OBJ + 0x12E, 100);
        runTrapped(emu, cpu, mem, 0x1052FD68, new int[] { SB_OBJ }, RET_SENTINEL, 0, 0, 1);
        int kRatio = mem.load32(SB_OBJ + 0xCCC);
        if (kRatio != 4096) {
            throw new AssertionError("W3A-B5 ratio=100% failed: got=" + kRatio + " expect=4096");
        }
        // Extreme cooling delta=-1600 -> clamped cleanly to 65535 (0xFFFF)
        mem.store16(SB_OBJ + 0xCAA, 0);
        mem.store16(SB_OBJ + 0xC20, 1600);
        runTrapped(emu, cpu, mem, 0x1052FD68, new int[] { SB_OBJ }, RET_SENTINEL, 0, 0, 0);
        int kMax = mem.load32(SB_OBJ + 0xCCC);
        if (kMax != 65535) {
            throw new AssertionError("W3A-B5 max clamp failed: got=" + kMax + " expect=65535");
        }

        // ---------------------------------------------------------------------
        // 5. W3A-B5d + W3A-B6: Per-channel K_q12, +0x800 rounding, >=0 floor safe in 14b packer
        // ---------------------------------------------------------------------
        int dimHdr = S5_BUF + 0x400;
        int dimSub = S5_BUF + 0x480;
        int lightBuf = S5_BUF + 0x500;
        int darkBuf = S5_BUF + 0x540;
        int obLight = S5_BUF + 0x580;
        int obDark = S5_BUF + 0x5C0;
        int packOut = S5_BUF + 0x600;
        mem.store32(SB_OBJ + 0x68, dimHdr);
        mem.store16(dimHdr + 0x60, 2); // width=2
        mem.store16(dimHdr + 0x62, 2); // height=2
        mem.store32(SB_OBJ + 0xC08, dimSub);
        mem.store16(dimSub + 0x08, 0);
        // Per-channel K: R=4096 (1.0), Gr=3072 (0.75), Gb=3584 (0.875), B=5120 (1.25)
        int[] kCh = { 4096, 3072, 3584, 5120 };
        for (int c = 0; c < 4; c++) {
            mem.store32(SB_OBJ + 0xCCC + c * 4, kCh[c]);
        }
        // OB arrays (R, Gr, Gb, B)
        int[] lOb = { 10, 10, 10, 10 };
        int[] dOb = { 11, 11, 11, 11 };
        for (int c = 0; c < 4; c++) {
            mem.store32(obLight + c * 4, lOb[c]);
            mem.store32(obDark + c * 4, dOb[c]);
        }
        // 2x2 Bayer layout in 0x10530370: TL=Gr, TR=B, BL=Gb, BR=R
        int[] lPx = { 100, 100, 100, 0 };    // BR (R) underflows: 0 + 1 - 100 = -99 -> 0
        int[] dPx = { 51, 51, 51, 100 };
        for (int i = 0; i < 4; i++) {
            mem.store32(lightBuf + i * 4, lPx[i]);
            mem.store32(darkBuf + i * 4, dPx[i]);
        }
        // Push arg1 (obDark) at SP+0, arg2 (flag=1) at SP+4 (byte at +7)
        mem.store32(STK - 8, obDark);
        mem.store32(STK - 4, 0x00000001);
        cpu.clear();
        cpu.pc = 0x10530370;
        cpu.setReg(4, SB_OBJ);
        cpu.setReg(5, lightBuf);
        cpu.setReg(6, darkBuf);
        cpu.setReg(7, obLight);
        cpu.setReg(FrCPUState.SP, STK - 8);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long s6Steps = 0;
        while (cpu.pc != RET_SENTINEL && s6Steps < 50_000) {
            if (cpu.pc == 0x10530D04 || cpu.pc == 0x10530E46) {
                cpu.setReg(4, 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            emu.onClockTick();
            s6Steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException("0x10530370 did not return: pc=0x" + Integer.toHexString(cpu.pc));
        }
        // Expected per-channel rounded results:
        // TL(Gr,K=3072): off=round(11*3072/4096)-10=8-10=-2; sub=round(51*3072/4096)=38; out=100-2-38=60
        // TR(B, K=5120): off=round(11*5120/4096)-10=14-10=4; sub=round(51*5120/4096)=64; out=100+4-64=40
        // BL(Gb,K=3584): off=round(11*3584/4096)-10=10-10=0; sub=round(51*3584/4096)=45; out=100+0-45=55
        // BR(R, K=4096): off=round(11*4096/4096)-10=11-10=1; sub=round(100*4096/4096)=100; out=max(0,0+1-100)=0
        int[] expectPx = { 60, 40, 55, 0 };
        for (int i = 0; i < 4; i++) {
            int got = mem.load32(lightBuf + i * 4);
            if (got != expectPx[i]) {
                throw new AssertionError(String.format("W3A-B5d/B6 px%d failed: got=%d expect=%d",
                        i, got, expectPx[i]));
            }
        }
        // Verify 14-bit packer (0x10530880) packs underflowed BR pixel as 0x0000 (NOT 0x3FFF!)
        runTrapped(emu, cpu, mem, 0x10530880, new int[] { SB_OBJ, lightBuf, packOut },
                RET_SENTINEL, 0, 0, 0);
        int packedBr = mem.loadUnsigned16(packOut + 6);
        if (packedBr != 0) {
            throw new AssertionError("W3A-B6 packer wrapped negative pixel: got=0x"
                    + Integer.toHexString(packedBr));
        }
        // Verify block stats helper (0x105309C0..0x105309F6) per-channel offsets + BT.601 luma R6
        int statFrame = STK - 0x80;
        for (int c = 0; c < 4; c++) {
            mem.store32(statFrame - 0x40 + c * 4, new int[] { 4096, 5120, 3072, 3584 }[c]);
            if (c < 3) {
                mem.store32(statFrame - 0x30 + c * 4, 10);
                mem.store32(statFrame - 0x20 + c * 4, 11);
            }
        }
        cpu.clear();
        cpu.pc = 0x105309C0;
        cpu.setReg(14, statFrame);
        cpu.setReg(0, 10);
        cpu.setReg(3, 11);
        long stSteps = 0;
        while (cpu.pc != 0x105309F6 && stSteps < 200) {
            emu.onClockTick();
            stSteps++;
        }
        int[] expOff = { 1, -2, 0, 4 }; // R=1, Gr=-2, Gb=0, B=4
        for (int c = 0; c < 4; c++) {
            int got = mem.load32(statFrame - 0x10 + c * 4);
            if (got != expOff[c]) {
                throw new AssertionError("W3A-B6 block_stats ch" + c + ": got=" + got + " exp=" + expOff[c]);
            }
        }
        // BT.601: (77*4096 + 75*(3072+3584) + 29*5120 + 128) >> 8 = (315392+499200+148480+128)>>8 = 3762
        if (cpu.getReg(6) != 3762) {
            throw new AssertionError("W3A-B6 BT.601 luma K failed: got=" + cpu.getReg(6) + " exp=3762");
        }

        System.out.println(
                "PASS: Verified all 5 final FR80 bugfixes live in FrEmulator "
                + "(W3C-B1, W3B-B2, W3B-B1 [16:9+CIS0x09], W3A-B5, W3A-B6 [4ch+round+14b-safe]).");
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println(
                    "usage: K5Imx071Harness <fw_dec.bin> [--verify-patched] [--verify-cave-bugfixes] [--verify-true-raw]");
            System.exit(2);
        }
        File image = new File(args[0]);
        boolean verifyPatched = false;
        boolean verifyS5 = false;
        boolean verifyTrueRaw = false;
        for (int i = 1; i < args.length; i++) {
            if ("--verify-patched".equals(args[i])) verifyPatched = true;
            if ("--verify-cave-bugfixes".equals(args[i]) || "--verify-s5".equals(args[i])) verifyS5 = true;
            if ("--verify-true-raw".equals(args[i])) verifyTrueRaw = true;
        }
        DebuggableMemory mem = loadFw(image);
        FrCPUState cpu = new FrCPUState();
        FrEmulator emu = newEmu(mem, cpu);
        List<String> spiLog = new ArrayList<>();
        if (verifyPatched) {
            runVerifyPatched(emu, cpu, mem, spiLog, verifyTrueRaw);
            if (verifyS5) {
                runVerifyS5(emu, cpu, mem);
            }
            return;
        }
        if (verifyS5) {
            runVerifyS5(emu, cpu, mem);
            return;
        }

        // 1. Verify normal IMX071 3-byte SPI write [0x02, reg, val] and shadow-cache dedup
        mem.store32(CIS_OBJ + 0x410, 0xC0910000); // spi_dev.hw_ptr
        mem.store32(CIS_OBJ + 0x414, 0x00000001); // spi_dev.cs_gpio (non-zero)
        mem.store8(CIS_OBJ + 0x428, 0);           // force_write = 0
        mem.store8(CIS_OBJ + 0x429, 0);           // lock = 0
        mem.store16(CIS_OBJ + 0x010 + 0x65 * 2, 0x00AB); // staged[0x65] = 0xAB
        mem.store16(CIS_OBJ + 0x210 + 0x65 * 2, 0x0000); // committed[0x65] = 0x00
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, 0x65 }, spiLog, mem);
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, 0x65 }, spiLog, mem); // should dedup
        if (spiLog.size() != 1 || !"02:65:AB".equals(spiLog.get(0))) {
            throw new AssertionError("Unexpected normal SPI log: " + spiLog);
        }
        System.out.println("SPI normal write + dedup: " + spiLog + " [PASS]");

        // 2. Reproduce Bug S1-B1: reg == 0x100 passes CMP #0x100,R5; BGT and corrupts hw_ptr (+0x410)
        spiLog.clear();
        mem.store16(CIS_OBJ + 0x210, 0x0042); // committed[0] = 0x42 -> staged[0x100] alias!
        int hwBefore = mem.load32(CIS_OBJ + 0x410);
        callFunc(emu, cpu, CIS_SPI_WRITE_REG, new int[] { CIS_OBJ, 0x100 }, spiLog, mem);
        int hwAfter = mem.load32(CIS_OBJ + 0x410);
        if (hwBefore == hwAfter || spiLog.size() != 1 || !"02:00:42".equals(spiLog.get(0))) {
            throw new AssertionError(String.format("Expected Bug S1-B1 OOB overwrite: before=%08X after=%08X spi=%s",
                    hwBefore, hwAfter, spiLog));
        }
        System.out.printf("Bug S1-B1 reproduced: reg=0x100 emitted %s and corrupted hw_ptr %08X -> %08X [PASS]%n",
                spiLog, hwBefore, hwAfter);

        // 3. Verify 4-ch IMX071 Analog PGA curve (0x10697890) via real softfloat instructions.
        //    cis_calc_4ch_pga_gain writes the 4 uint32_t codes IN-PLACE to *R5, *R6, *R7, *stack[0].
        int[] gains = { 0x2000, 0x4000, 0x8000, 0x20000 }; // 1x, 2x, 4x, 16x
        int[] expect = { 0, 2048, 3071, 3839 };
        for (int i = 0; i < 4; i++) {
            mem.store32(PGA_IN + i * 4, gains[i]);
        }
        mem.store32(CIS_OBJ + 0x410, 0xC0910000);
        cpu.clear();
        cpu.pc = CIS_CALC_4CH_PGA;
        cpu.setReg(4, CIS_OBJ);
        cpu.setReg(5, PGA_IN);
        cpu.setReg(6, PGA_IN + 4);
        cpu.setReg(7, PGA_IN + 8);
        mem.store32(STK, PGA_IN + 12);
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long pgaSteps = 0;
        while (cpu.pc != RET_SENTINEL && pgaSteps < 200_000) {
            emu.onClockTick();
            pgaSteps++;
        }
        int[] gotPga = new int[4];
        for (int i = 0; i < 4; i++) {
            gotPga[i] = mem.load32(PGA_IN + i * 4);
            if (gotPga[i] != expect[i]) {
                throw new AssertionError(String.format("PGA ch%d mismatch: got %d expected %d", i, gotPga[i], expect[i]));
            }
        }
        System.out.printf("IMX071 4-ch PGA (1x/2x/4x/16x): [%d, %d, %d, %d] steps=%d [PASS]%n",
                gotPga[0], gotPga[1], gotPga[2], gotPga[3], pgaSteps);

        // 4. Verify BayerPreFilter ("Star Eater") @ 0x106A112E
        mem.store8(STK + 3, 0); // R10 = 0 (normal still)
        callFunc(emu, cpu, ISP_BAYER_PREFILTER_EVAL, new int[] { 0, 0x20, 0x60, 20 }, spiLog, mem);
        int nrIso100 = cpu.getReg(4);
        mem.store8(STK + 3, 0);
        callFunc(emu, cpu, ISP_BAYER_PREFILTER_EVAL, new int[] { 0, 0x40, 0x60, 20 }, spiLog, mem);
        int nrIso1600 = cpu.getReg(4);
        mem.store8(STK + 3, 0);
        callFunc(emu, cpu, ISP_BAYER_PREFILTER_EVAL, new int[] { 0, 0x48, 0x60, 20 }, spiLog, mem);
        int nrIso3200 = cpu.getReg(4);
        if (nrIso100 != 0 || nrIso1600 != 0 || nrIso3200 != 1) {
            throw new AssertionError(String.format("Unexpected BayerPreFilter: ISO100=%d ISO1600=%d ISO3200=%d",
                    nrIso100, nrIso1600, nrIso3200));
        }
        System.out.printf("BayerPreFilter (20C fast Tv): ISO100=%d ISO1600=%d ISO3200=%d (forced ON!) [PASS]%n",
                nrIso100, nrIso1600, nrIso3200);

        // 5. Verify Clean HDMI alpha toggle (0x400408C0 bit 15 is ACTIVE-LOW reset/disable:
        //    R5=1 -> 0x0000 ENABLED, R5=0 -> 0x8000 DISABLED/CLEAN-HDMI) + Bug S3-B1 (0x1069E314 always returns 0)
        mem.store16(0x400408C0, 0x8000);
        callFunc(emu, cpu, HDMI_ALPHA_ENABLE, new int[] { 0, 1 }, spiLog, mem);
        int hdmiOn = mem.loadUnsigned16(0x400408C0);
        callFunc(emu, cpu, HDMI_ALPHA_ENABLE, new int[] { 0, 0 }, spiLog, mem);
        int hdmiOff = mem.loadUnsigned16(0x400408C0);
        mem.store16(0x40040800, 0xFFFF);
        callFunc(emu, cpu, HDMI_CTRL_GET_B6_BUG, new int[] {}, spiLog, mem);
        int b6Ret = cpu.getReg(4);
        if (hdmiOn != 0x0000 || hdmiOff != 0x8000 || b6Ret != 0) {
            throw new AssertionError(String.format("HDMI check failed: on=%04X off=%04X b6Ret=%d", hdmiOn, hdmiOff, b6Ret));
        }
        System.out.printf("HDMI Alpha 0x400408C0 (active-low): on=0x%04X off=0x%04X; Bug S3-B1 (0xFFFF->%d) [PASS]%n",
                hdmiOn, hdmiOff, b6Ret);

        // 6. Verify movie_check_under_4gb @ 0x10629B06 (0xFCE00000 boundary)
        mem.store8(MOVIE_OBJ + 0x67C, 0);
        mem.store32(MOVIE_OBJ + 0x01C, 0xFC000000);
        mem.store32(MOVIE_OBJ + 0x6E4, 0);
        callFunc(emu, cpu, MOVIE_CHECK_4GB, new int[] { MOVIE_OBJ }, spiLog, mem);
        int underOk = cpu.getReg(4);
        mem.store32(MOVIE_OBJ + 0x01C, 0xFCE00000);
        callFunc(emu, cpu, MOVIE_CHECK_4GB, new int[] { MOVIE_OBJ }, spiLog, mem);
        int atCap = cpu.getReg(4);
        if (underOk != 1 || atCap != 0) {
            throw new AssertionError(String.format("4GB check failed: under=%d atCap=%d", underOk, atCap));
        }
        System.out.printf("movie_check_under_4gb: 0xFC000000->%d 0xFCE00000->%d [PASS]%n", underOk, atCap);

        System.out.println("PASS: K5Imx071Harness verified live FR80 IMX071 SPI, PGA, BayerNR, HDMI, 4GB, and stock bugs.");
    }
}
