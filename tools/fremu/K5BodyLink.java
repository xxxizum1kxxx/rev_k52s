import com.nikonhacker.disassembly.StatementContext;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;

/** Independent Body FR for the scheduled CPUCOM probe. Only GPIO and serial I/O cross CPUs. */
final class K5BodyLink extends K5StillChecks {
    private static final int READY = 0xDFC9C, RELEASE = 0xDFD2E;
    private static final int START_REPORTS = 0xC6EB4, END_REPORTS = 0xC6EC0;
    private static final int IRQ_ENABLE = 0x111, IRQ_STATUS = 0x110;
    private static final int STATUS = 0x102, DATA = 0x104;
    private static final int SP = 0x3FFF0;
    private final FrInterruptController controller;
    private final StatementContext frame = new StatementContext();
    private int savedPs, interrupts, settings, comparedUnequal;
    private int stop = END_REPORTS;
    private boolean inIrq;

    K5BodyLink(File image) throws Exception {
        this(K5EmuSupport.loadFirmware(image, K5BodyCpuHarness.BASE, K5EmuSupport.rw(0, 0x10000),
                K5EmuSupport.rwx(K5BodyCpuHarness.RAM_BASE, K5BodyCpuHarness.RAM_SIZE)), new FrCPUState());
    }

    private K5BodyLink(DebuggableMemory mem, FrCPUState cpu) {
        this(mem, cpu, K5EmuSupport.createPlatform(mem, cpu));
    }

    private K5BodyLink(DebuggableMemory mem, FrCPUState cpu, Platform platform) {
        super(mem, cpu, K5EmuSupport.createEmulator(platform));
        controller = (FrInterruptController) platform.getInterruptController();
        frame.memory = mem;
        frame.cpuState = cpu;
        frame.interruptController = controller;
    }

    private int u8(int a) { return mem.loadUnsigned8(a); }

    void prepare() throws Exception {
        // Use the same synthetic type as the isolated profile probe, without a lens bus.
        mem.store16(0x34126, 0x10);
        mem.store8(0x34113, 0xFD);
        mem.store8(0x34142, 0xFD);
        mem.store8(0x34141, 0xFF);
        mem.store8(0x34102, 3);
        mem.store8(0x34108, 0x92);
        start(0x9E876);
        cpu.setReg(FrCPUState.SP, SP);
        until(RETURN);
        for (int i = 0; i < 16; i++) expect("Body FD lookup", u8(0x34160 + i), u8(0xF34A4 + i));

        // Start at the consecutive stock calls to A6B88 and A706C. Stop before E4CDC.
        start(START_REPORTS);
        cpu.setPS(0x001F0010, false);
        cpu.setReg(FrCPUState.TBR, K5BodyCpuHarness.TBR_BASE);
        cpu.setReg(FrCPUState.SP, SP);
        mem.store8(0x511, 0xE2); // Clock status, C6BF8 returns active mode 2.
        mem.store8(0x34090, 1);
        mem.store8(0x340A3, 1);
        mem.store8(0x340B1, 2);
        until(READY);
    }

    // A separate, explicitly invoked short update, after all queued startup traffic.
    void compact(int selector, int marker) throws Exception {
        expect("compact at rest", request(), 0);
        stop = RETURN;
        mem.store8(0x34102, selector);
        mem.store8(0x34108, marker);
        start(0xA709C);
        cpu.setReg(FrCPUState.SP, SP);
        until(READY);
    }

    int request() { return (u8(4) >> 1) & 1; }

    private void input(int level) {
        mem.store8(3, (u8(3) & ~2) | level << 1);
    }

    private void receiveInterrupt() throws Exception {
        expect("Body interrupted PC", cpu.pc, END_REPORTS);
        expect("Body external interrupt enabled", u8(IRQ_ENABLE) & 2, 2);
        mem.store8(IRQ_STATUS, 2);
        savedPs = cpu.getPS();
        controller.processInterrupt(0x11, cpu.pc, frame);
        expect("Body IRQ 11 via TBR", cpu.pc, 0xC7BC0);
        until(0xA655E);
        until(0xA6744);
        expect("Body IRQ empty header", cpu.getReg(4), 0);
        until(READY);
        interrupts++;
    }

    private int exchangeByte(int mainByte) throws Exception {
        until(0x853E6);
        expect("Body serial write base", cpu.getReg(4), 0x100);
        until(0xDFE42);
        int out = mem.loadUnsigned16(DATA);
        mem.store16(DATA, mainByte);
        mem.store8(STATUS, u8(STATUS) | 4);
        until(0x853EC);
        expect("Body serial read base", cpu.getReg(4), 0x100);
        until(0xDFC46);
        expect("Body serial read", cpu.getReg(4), mainByte);
        mem.store8(STATUS, u8(STATUS) & ~4);
        return out;
    }

    int[] exchange(int[] main) throws Exception {
        input(1);
        inIrq = request() == 0;
        if (inIrq) receiveInterrupt();
        expect("Body request asserted", request(), 1);
        expect("Body waiting for high", cpu.pc, READY);
        int[] reply = new int[16];
        reply[0] = exchangeByte(main[0]);
        reply[1] = exchangeByte(main[1]);
        until(0xDFBD0);
        expect("Body TX dispatch", cpu.getReg(0), mem.load32(0xEF804 + reply[0] * 4));
        expect("Body payload length", mem.load32(0x342C0), 13);
        for (int i = 2; i < 15; i++) reply[i] = exchangeByte(main[i]);
        until(0xDFC0E);
        expect("Body RX dispatch", cpu.getReg(0), mem.load32(0xEFC04 + main[0] * 4));
        expect("Body received header", u8(0x342CE), main[0]);
        expect("Body received segment", u8(0x342D6), main[1]);
        for (int i = 2; i < 15; i++) expect("Body RX byte", u8(0x34344 + i - 2), main[i]);

        // RX dispatch precedes exchange of byte 15. Neither dispatch nor the trailing
        // comparison is bypassed. The raw comparison result is discarded at A6932.
        switch (main[0]) {
            case 4 -> {
                until(0xD7D74);
                until(0xDFC10);
                for (int i = 0; i < 6; i++) expect("Body version field", u8(0x34570 + i), main[i + 2]);
            }
            case 1 -> {
                until(0xD7C7E);
                until(0xDFC10);
                for (int i = 0; i < 8; i++) expect("Body state field", u8(0x34560 + i), main[i + 2]);
                expect("Body state word", mem.loadUnsigned16(0x34AA2), main[10] * 256 + main[11]);
            }
            case 5 -> {
                expect("settings segment", main[1], settings++);
                until(0xD7DBA);
                until(mem.load32(0xF62AC + main[1] * 4));
                until(0x9B95A);
                if (main[1] == 1) {
                    expect("XY dirty", u8(0x34631) & 0xC0, 0xC0);
                    expect("rotation dirty", u8(0x34632) & 1, 1);
                    for (int i = 0; i < 3; i++) expect("composition", u8(0x3458A + i), main[12 + i]);
                }
                until(0xDFC10);
            }
            case 0 -> expect("empty Body RX", cpu.getReg(0), 0xD7C7C);
            default -> throw new AssertionError("Unexpected main command " + main[0]);
        }
        reply[15] = exchangeByte(main[15]);
        until(0xA6932);
        int equal = main[15] == reply[15] ? 1 : 0;
        expect("Body local and peer byte comparison", cpu.getReg(4), 1 - equal);
        comparedUnequal += 1 - equal;
        if (reply[0] == 0x4E) {
            for (int i = 0; i < 7; i++) expect("Body version", reply[2 + i], u8(0xFFBF8 + i));
        }
        until(RELEASE);
        expect("Body request deasserted", request(), 0);
        expect("Body transport status", u8(0x342CD), 0);
        return reply;
    }

    void release(boolean moreReports) throws Exception {
        expect("Body waiting for low", cpu.pc, RELEASE);
        input(0);
        until(0xD54B8);
        if (inIrq) until(0xC7C28);
        until(moreReports ? READY : stop, 200_000);
        if (!moreReports) expect("Body balanced stack", cpu.getReg(FrCPUState.SP), SP);
        if (inIrq) expect("Body RETI PS", cpu.getPS(), savedPs);
        expect("Body pending request", request(), moreReports ? 1 : 0);
    }

    void verify() {
        expect("Body interrupts", interrupts, 8);
        expect("settings", settings, 6);
        if (comparedUnequal == 0) throw new AssertionError("Missing unequal trailer comparison");
    }
}
