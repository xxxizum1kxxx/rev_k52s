import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Execute the stock Body reset and initial peripheral bring-up. No PC or
 * subroutine result is substituted. Stop at the unresolved call to 0x80080. */
final class K5BodyBootChecks extends K5StillChecks {
    private static final int[][] COPIES = {
            {0xFCAB4, 0x3F2A0, 0x468}, {0xFC000, 0x3E000, 0xA52}, {0xFCA54, 0x3EA54, 0x60}
    };
    private static final int RESET_SP = 0x3FFFC;
    private int clocks, serial74Tx, serial74Rx, serial60, adc, serial8c, reads8c, readyF0;
    private int ticks, previous = -1;

    K5BodyBootChecks(DebuggableMemory mem) {
        super(mem, new FrCPUState());
    }

    private int u8(int p) { return mem.loadUnsigned8(p); }
    private int r(int i) { return cpu.getReg(i); }

    private void runTo(int end, int budget) throws Exception {
        while (cpu.pc != end) {
            if (--budget < 0) throw new AssertionError(String.format(
                    "Body reset did not reach %05X, PC=%05X", end, cpu.pc));
            if (cpu.pc != previous) {
                peripheral(cpu.pc);
                previous = cpu.pc;
            }
            emu.onClockTick();
            ticks++;
        }
    }

    private void reset(int vector) throws Exception {
        for (int p = 0x34000; p < 0x40000; p += 4) mem.store32(p, 0x5AA5A55A);
        cpu.clear();
        cpu.setReg(FrCPUState.TBR, K5BodyCpuHarness.TBR_BASE);
        cpu.pc = vector;
        runTo(0x8B576, 60_000);
        expect("reset stack", r(15), RESET_SP);
        for (int p = 0x34000; p < 0x40000; p += 4) expect("cleared RAM", mem.load32(p), 0);

        // Make each copy observable even if the source byte is zero.
        for (int[] row : COPIES) {
            for (int i = 0; i < row[2]; i++) mem.store8(row[1] + i, ~u8(row[0] + i));
        }
        runTo(0x8B61E, 10_000);
        int count = 0;
        for (int[] row : COPIES) {
            for (int i = 0; i < row[2]; i++) expect("copied byte", u8(row[1] + i), u8(row[0] + i));
            count += row[2];
        }
        expect("copy byte count", count, 3866);
        expect("gap after two-byte tail", mem.loadUnsigned16(0x3EA52), 0);
        runTo(0x3E30A, 1000);
        expect("RAM entry caller", previous, 0xC68C8);
        expect("RAM entry return", r(FrCPUState.RP), 0xC68CA);
        expect("RAM entry argument", r(4), 3);
        expect("RAM entry stack", r(15), 0x3FFE4);
        expect("BSS sentinel", mem.load32(0x3FFBC), 0);
        System.out.printf("Reset slice steps=%d stopPc=0x%08X sp=0x%08X bss_word=0x%08X%n",
                ticks, cpu.pc, r(15), mem.load32(0x3FFBC));
        System.out.println("Body reset: 49152 bytes cleared, 3866 bytes copied across 3 regions [PASS]");
    }

    private void peripheral(int pc) {
        switch (pc) {
            case 0x849E2, 0x84A54 -> {
                expect("clock control", u8(0x510), clocks++ == 0 ? 0xE0 : 0xE2);
                mem.store8(0x511, u8(0x510)); // Model immediate clock stabilization.
            }
            case 0x8830E, 0x882EC -> {
                if (pc == 0x8830E) serial74Tx++;
                else serial74Rx++;
                expect("serial 74 TX", mem.loadUnsigned16(0x78), pc == 0x8830E ? r(4) & 0xFFFF : 0);
                mem.store16(0x78, 0);
                mem.store8(0x76, u8(0x76) | 4);
            }
            case 0x88322, 0x88300 -> mem.store8(0x76, u8(0x76) & ~4);
            case 0x85362 -> {
                expect("serial ready base", r(4), 0x60);
                mem.store8(0x62, u8(0x62) | 2);
            }
            case 0x853EA -> {
                expect("serial write base", r(4), 0x60);
                expect("serial 60 TX", mem.loadUnsigned16(0x64), r(5) & 0xFFFF);
                mem.store16(0x64, 0);
                mem.store8(0x62, u8(0x62) | 6);
                serial60++;
            }
            case 0x853F0 -> mem.store8(0x62, u8(0x62) & ~4);
            case 0x874A4 -> {
                expect("F0 status base", r(4), 0xF0);
                mem.store8(0xF2, u8(0xF2) | 1);
                readyF0++;
            }
            case 0x842B6 -> {
                expect("ADC status address", mem.load32(r(4)), 0x190);
                expect("ADC start address", mem.load32(r(4) + 8), 0x194);
                expect("ADC data address", mem.load32(r(4) + 16), 0x196);
                expect("ADC start", u8(0x194) & 1, 1);
                mem.store8(0x194, u8(0x194) & ~1);
                mem.store16(0x196, 512 << 6);
                mem.store8(0x190, u8(0x190) | 0x80);
                adc++;
            }
            case 0xB420E -> mem.store8(0x8E, u8(0x8E) | 2);
            case 0xB4204 -> {
                mem.store8(0x8E, u8(0x8E) | 4);
                mem.store16(0x90, 0);
            }
            case 0xB4218 -> reads8c++;
            case 0xB421E -> serial8c++;
        }
    }

    void verify(int vector) throws Exception {
        reset(vector);
        runTo(0xC6920, 1000);
        expect("RAM clock writes", mem.loadUnsigned16(0x320), 0x0F00);
        runTo(0xC6C32, 8_000_000);
        expect("hardware init returns", previous, 0xC6DDA);
        expect("clock writes", clocks, 2);
        expect("active clock status", u8(0x511), 0xE2);
        runTo(0x80382, 1000);
        expect("application stack", r(15), RESET_SP);
        runTo(0x801A6, 100_000);
        expect("call from application", previous, 0x80536);
        runTo(0x80080, 50);
        expect("unresolved call", previous, 0x801AA);
        expect("unresolved return site", r(FrCPUState.RP), 0x801AC);
        expect("unresolved argument", r(4), 9);
        expect("serial 74 writes", serial74Tx, 242);
        expect("serial 74 reads", serial74Rx, 8);
        expect("serial 60 writes", serial60, 4);
        expect("serial 8C writes", serial8c, 216);
        expect("serial 8C reads", reads8c, 216);
        expect("F0 ready reads", readyF0, 2);
        expect("ADC samples", adc, 32);
        System.out.printf("Body startup: %d steps to %05X, 32 ADC samples, 470 serial transfers [PASS]%n",
                ticks, cpu.pc);
    }
}
