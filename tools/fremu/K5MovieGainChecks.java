import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Stock gain splitting, six-frame AE buffers, SPI commands and ISP writes after the video hooks. */
final class K5MovieGainChecks {
    private static final int LV = K5VideoModHarness.LV_OBJ;
    private static final int STATE = K5VideoModHarness.VID_STATE;
    private static final int AE = LV + 0x3328;
    private static final int SENSOR = K5VideoModHarness.CIS_OBJ + 0x14;
    private static final int FP = K5VideoModHarness.STACK_TOP - 0x40;
    private static final int ISP = 0xC09C0000;
    private static final int SHUTTER = 0x10ABFFD8;
    private static final int OPTIONS = 0xC005C868;
    private static final int[] GAINS = {0x2000, 0x3000, 0x4000, 0x6000, 0x10000, 0x20000};
    private static final int[] SHR = {1080, 1074, 1070, 1050, 1000, 41};
    private final FrEmulator emu;
    private final FrCPUState cpu;
    private final DebuggableMemory mem;
    private final int[] spi = new int[10];
    private int bytes, edges, shutters, coefficient, split, transfers;

    K5MovieGainChecks(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem) {
        this.emu = emu;
        this.cpu = cpu;
        this.mem = mem;
    }

    private static void expect(String label, int actual, int expected) {
        K5Rtos.expect("Movie " + label, actual, expected);
    }

    private void begin(int address) {
        cpu.clear();
        cpu.pc = address;
        cpu.setReg(FrCPUState.SP, FP - 0x300);
        cpu.setReg(FrCPUState.RP, K5VideoModHarness.RET_SENTINEL);
        cpu.setReg(14, FP);
        cpu.setReg(8, LV);
        cpu.setReg(4, LV);
        bytes = edges = shutters = 0;
    }

    private void run(int end) throws Exception {
        for (int step = 0; step < 50000 && cpu.pc != end; step++) {
            if (cpu.pc == SHUTTER) {
                expect("shutter SVR", cpu.getReg(5), 0);
                expect("shutter SHR", cpu.getReg(6), 1075);
                shutters++;
            } else if (cpu.pc == K5Imx071Harness.CIS_SPI_BURST_CS) {
                expect("chip select", cpu.getReg(5), edges == 0 ? 1 : 0);
                edges++;
            } else if (cpu.pc == K5Imx071Harness.CIS_SPI_BURST_TX) {
                expect("SPI selected", edges, 1);
                int size = cpu.getReg(6);
                expect("SPI transfer size", size, bytes == 0 ? 3 : 1);
                for (int i = 0; i < size; i++) spi[bytes++] = mem.loadUnsigned8(cpu.getReg(5) + i);
            } else {
                if (!K5VideoModHarness.handleTraps(cpu, mem)) emu.onClockTick();
                continue;
            }
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
        }
        expect("stop PC", cpu.pc, end);
    }

    private void initialize() {
        K5VideoModHarness.setUiMovieLive(mem, true, true, K5VideoModHarness.LV_HOME_SCREEN_OBJ);
        K5VideoModHarness.mockCisTvdUs = 41666;
        K5VideoModHarness.mockCisThNs = 38518;
        mem.store16(K5VideoModHarness.CIS_VTABLE + 0x78, 0);
        mem.store32(K5VideoModHarness.CIS_VTABLE + 0x7C, SHUTTER);
        mem.store32(SENSOR + 0x410, 0xC0910000);
        mem.store32(SENSOR + 0x414, 1);
        mem.store32(LV + 0x88, ISP);
        for (int i = 0; i < 4; i++) mem.store32(ISP + 0x4C + i * 20, ISP + 0x1000 + i * 0x200);

        // Seed the settings object from the distributed image, not a camera's individual adjustment data.
        mem.store16(0xC004D244, mem.loadUnsigned16(0x10008164));
        mem.store16(0xC004D246, mem.loadUnsigned16(0x10008166));
        mem.store32(0xC005CA00, 1);
        mem.store8(OPTIONS, 1);
        for (int offset : new int[]{0x21, 0x91, 0x154}) mem.store8(OPTIONS + offset, 0);
        mem.store32(STATE + 8, 2);
        mem.store32(STATE + 12, 19);  // TAv, 1/4000 s
        mem.store32(STATE + 0x14, 0);
        mem.store8(LV + 0x3628, 1);
        mem.store8(LV + 0x3629, 1);
        mem.store32(LV + 0x3574, 2);
    }

    private void configure(int mode, int unity) throws Exception {
        mem.store8(OPTIONS + 0x176, unity);  // option 0x52
        mem.store32(LV + 0x3770, mode);
        begin(0x10551DBA);
        cpu.setReg(9, LV);
        cpu.setReg(10, AE);
        run(0x105520FE);
        coefficient = unity != 0 ? 8192 : 11703;
        split = ((mode == 4 ? 41057 : 65536) * 8192 + coefficient / 2) / coefficient;
        expect("Q13 calibration", mem.load32(AE + 0x140), coefficient);
        expect("analog split", mem.load32(LV + 0x42AC), split);
    }

    private void checkTransfer(int index, int iso, boolean service) {
        int aeTime = Math.max(250, (1081 - SHR[index]) * 38518 / 1000);
        int request = iso == 0 ? K5VideoModHarness.compensatedGain(GAINS[index], aeTime, 250)
                : K5VideoModHarness.MANUAL_GAINS[iso - 1];
        int applied = Math.min(request, 8 * split - 1);
        int analog = Math.min(applied, split);
        int digital = (applied << 10) / analog;
        expect("shutter calls", shutters, 1);
        expect("AE time", mem.load32(STATE + 0x4C), aeTime);
        expect("locked time", mem.load32(STATE + 0x50), 250);
        expect("AE-L source", mem.load32(STATE + 0x54), applied);
        if (service) expect("service gain", mem.load32(LV + 0x3550), applied);
        expect("Q10 scale", mem.load32(LV + 0x3624), digital);
        for (int i = 0; i < 6; i++) {
            expect("gain source", mem.load32(AE + 0xD0 + i * 4), GAINS[i]);
            expect("gain slot", mem.load32(LV + 0x3588 + i * 4), GAINS[i]);
        }

        // Check all 16 actual halfword stores. The 11-bit mask must never reduce the expected scale.
        for (int bank = 0; bank < 4; bank++) {
            for (int channel = 0; channel < 4; channel++) {
                int address = ISP + 0x10D4 + bank * 0x200 + 2 * channel;
                expect("ISP Q8", mem.loadUnsigned16(address), digital >> 2);
                mem.store16(address, 0xFFFF);
            }
        }

        int q13 = Math.max(8192, ((analog >> 3) * (coefficient >> 3)) >> 7);
        int pga = Math.min(0xEFF, (int) Math.round((1 - 8192.0 / q13) * 4095));
        for (int i = 0; i < 4; i++) expect("PGA code", mem.load32(LV + 0x3614 + i * 4), pga);
        expect("SPI edges", edges, 2);
        expect("SPI bytes", bytes, 10);
        expect("SPI write", spi[0], 2);
        expect("first register", spi[1], 0x2C);
        expect("first PGA pair", (spi[2] >> 4) | (spi[3] << 4), pga);
        for (int i = 4; i < 10; i += 2) expect("PGA pair", spi[i] | ((spi[i + 1] & 15) << 8), pga);
        transfers++;
    }

    private void sequence(int iso) throws Exception {
        mem.store32(STATE + 0x10, iso);
        // Supply six AE samples where the stock solver returns. Let the firmware copy and index them.
        for (int i = 0; i < 6; i++) {
            mem.store32(AE + 0xD0 + 4 * i, GAINS[i]);
            mem.store32(AE + 0xE8 + 4 * i, 0);
            mem.store32(AE + 0x100 + 4 * i, 0);
            mem.store32(AE + 0x118 + 4 * i, SHR[i]);
        }
        for (int recording = 0; recording <= 1; recording++) {
            mem.store32(FP - 0x220, AE);
            mem.store32(FP - 0x214, 0);
            mem.store32(FP - 0x20C, recording);
            K5VideoModHarness.lastCisScale = -1;
            begin(0x1055195E);
            run(0x10551B8E);
            expect("standby scale", K5VideoModHarness.lastCisScale, recording == 0 ? 0x400 : -1);
            checkTransfer(2, iso, true);
        }
        int serviceGain = mem.load32(LV + 0x3550);
        for (int frame = 0; frame < 7; frame++) {
            begin(0x105474B8);
            run(K5VideoModHarness.RET_SENTINEL);
            checkTransfer(Math.min(5, frame), iso, false);
            expect("service copy", mem.load32(LV + 0x3550), serviceGain);
            expect("shutter index", mem.loadUnsigned16(LV + 0x3570), Math.min(5, frame + 1));
            expect("gain index", mem.loadUnsigned16(LV + 0x3572), Math.min(5, frame + 1));
        }
    }

    void verify() throws Exception {
        initialize();
        for (int mode : new int[]{0x10, 2, 4}) {
            for (int unity = 0; unity <= 1; unity++) {
                configure(mode, unity);
                for (int iso = 0; iso <= 15; iso++) sequence(iso);
            }
        }
        System.out.printf("Movie gain: %d SPI bursts and ISP updates [PASS]%n", transfers);
    }
}
