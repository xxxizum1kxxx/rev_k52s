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
    static final int CIS_SPI_TXRX_3B = 0x106988E2;
    static final int CIS_CALC_4CH_PGA = 0x10697890;
    static final int ISP_BAYER_PREFILTER_EVAL = 0x106A112E;
    static final int HDMI_ALPHA_ENABLE = 0x1069F1D4;
    static final int HDMI_CTRL_GET_B6_BUG = 0x1069E314;
    static final int MOVIE_CHECK_4GB = 0x10629B06;

    static final int CIS_OBJ = 0xC0900000;
    static final int PGA_IN = 0xC0901000;
    static final int MOVIE_OBJ = 0xC0902000;
    static final int STK = 0xC0F80000;
    static final int RET_SENTINEL = 0x10ABFFF0;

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
            if (cpu.pc == CIS_SPI_TXRX_3B) {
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
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET_SENTINEL) {
            throw new IllegalStateException(String.format("0x%08X did not return: pc=0x%08X", entry, cpu.pc));
        }
        return steps;
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5Imx071Harness <fw_dec.bin>");
            System.exit(2);
        }
        File image = new File(args[0]);
        DebuggableMemory mem = loadFw(image);
        FrCPUState cpu = new FrCPUState();
        FrEmulator emu = newEmu(mem, cpu);
        List<String> spiLog = new ArrayList<>();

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
