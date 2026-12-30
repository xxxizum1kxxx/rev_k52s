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

    private void begin(int pc) {
        start(pc);
        cpu.setPS(0x001F0010, false);
        cpu.setReg(FrCPUState.TBR, K5BodyCpuHarness.TBR_BASE);
        cpu.setReg(FrCPUState.SP, SP);
    }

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
        begin(START_REPORTS);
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
        begin(0xA709C);
        until(READY);
    }

    // Supply a mode input. Let the stock selector and report builder derive the
    // internal mode, the wire code and both ISO bytes. Do not seed the output.
    void modeReport(int input) throws Exception {
        expect("mode report at rest", request(), 0);
        stop = RETURN;
        mem.store8(0x34001, (u8(0x34001) & 0xF0) | input);
        begin(0x9D4C4);
        until(RETURN);
        expect("selected mode", u8(0x34A00), input == 6 ? 6 : 0);
        begin(0xDDE42);
        until(0xDE19E);
        until(RETURN);
        expect("encoded mode", u8(0x34500), input == 6 ? 15 : 2);
        begin(0xD39C6);
        until(READY);
    }

    void checkMode6(int expected) {
        expect("mode after notification", u8(0x34A00), 6);
        expect("mode 6 report byte", u8(0x34A46), expected);
        for (int p = 0x34A4C; p <= 0x34A4F; p++) expect("mode 6 ISO", u8(p), expected);
    }

    private void singleIso(int id, int value) throws Exception {
        int old = u8(0x34A4F);
        until(0xD8654);
        until(id == 2 ? 0xD9582 : 0xD95D6);
        until(0x9B95A);
        expect("single ISO write", u8(id == 2 ? 0x34A4E : 0x34A49), value);
        expect("ISO dirty", u8(0x3462E) & (1 << id), 1 << id);
        if (id == 2) {
            expect("unchanged source", u8(0x34A4F), old);
            until(0x9C9C6);
            until(0x9E090);
            expect("recomputed from source", cpu.getReg(4), old);
            until(0x9D156);
        }
        until(0xDFC10);
        if (id == 2) checkMode6(old);
        else {
            expect("control mode", u8(0x34A00), 0);
            expect("control source", u8(0x34A49), value);
            expect("control result", u8(0x34A48), value);
        }
    }

    private void multipleExposure(int id, int value) throws Exception {
        boolean enable = id == 0x19;
        int pending = enable ? 0x34A1C : 0x34A20;
        int old = u8(pending), bit = enable ? 2 : 4;
        until(enable ? 0xD986A : 0xD9894);
        if (value != 0xFF) {
            until(0x9B95A);
            expect("multiple exposure pending", u8(pending), value);
            expect("multiple exposure dirty", u8(0x34631) & bit, bit);
            until(enable ? 0x9CE12 : 0x9C842);
        }
        until(0xDFC10);
        expect("multiple exposure single field", u8(pending), value == 0xFF ? old : value);
        expect("multiple exposure acknowledged", u8(0x34631) & bit, 0);
    }

    private void axis(int id, int value) throws Exception {
        int index = id - 0x1E;
        int target = 0x3458A + index;
        int flag = index == 2 ? 0x34632 : 0x34631;
        int mask = index == 2 ? 1 : 0x40 << index;
        until(0x9B95A);
        expect("Body axis write", u8(target), value);
        expect("Body axis dirty", u8(flag) & mask, mask);
        until(0xDFC10);
        expect("Body axis after notification", u8(target), value);
        expect("Body axis acknowledged", u8(flag) & mask, 0);
    }

    void subCommand(int pc) {
        expect("Body main link idle", request(), 0);
        stop = RETURN;
        begin(pc);
    }

    void enterSubIrq() throws Exception {
        expect("Body between subcommands", cpu.pc, RETURN);
        expect("FM3 interrupt enabled", u8(0x115) & 0x80, 0x80);
        mem.store8(0x114, 0x80);
        mem.store8(0x0A, u8(0x0A) | 0x80);
        savedPs = cpu.getPS();
        controller.processInterrupt(0x12, cpu.pc, frame);
        expect("Body IRQ 12 via TBR", cpu.pc, 0xC7C2A);
        until(0xE2100);
        until(0xE21EE);
        expect("Body FM3 IRQ command", cpu.getReg(4), 0);
    }

    void leaveSubIrq() throws Exception {
        until(0xC7C90);
        until(RETURN);
        expect("Body FM3 RETI PS", cpu.getPS(), savedPs);
        expect("Body FM3 RETI stack", cpu.getReg(FrCPUState.SP), SP);
    }

    void horizonReport() throws Exception {
        subCommand(0xD40F6);
        until(READY);
    }

    void applyInterval() throws Exception {
        // A main-loop call, separate from the serial receive interrupt.
        subCommand(0xAC3EA);
        until(RETURN);
        expect("interval apply stack", cpu.getReg(FrCPUState.SP), SP);
    }

    void intervalTick() throws Exception {
        expect("timer at rest", cpu.pc, RETURN);
        expect("timer enabled, IRQ on, flag clear", u8(0x51A) & 0x83, 0x82);
        int ps = cpu.getPS();
        mem.store8(0x51A, u8(0x51A) | 1);
        controller.processInterrupt(0x29, cpu.pc, frame);
        until(0xC7CF0);
        until(0x830CA);
        until(0xAC5C4);
        until(0xAC9AE);
        until(0xC7D6A);
        until(RETURN);
        expect("timer acknowledged", u8(0x51A) & 1, 0);
        expect("timer RETI PS", cpu.getPS(), ps);
        expect("timer RETI stack", cpu.getReg(FrCPUState.SP), SP);
    }

    int request() { return (u8(4) >> 1) & 1; }

    private void input(int level) {
        mem.store8(3, (u8(3) & ~2) | level << 1);
    }

    private void receiveInterrupt() throws Exception {
        expect("Body interrupted PC", cpu.pc, stop);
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
        // An intervening FM3 builder can clear part of the main TX buffer at
        // E30DA. Compare an empty frame with the buffer just before this IRQ.
        int[] retained = new int[13];
        for (int i = 0; i < retained.length; i++) retained[i] = u8(0x34404 + i);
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
        if (reply[0] == 0) {
            for (int i = 0; i < retained.length; i++) expect("empty frame retains payload", reply[i + 2], retained[i]);
        }
        until(0xDFC0E);
        expect("Body RX dispatch", cpu.getReg(0), mem.load32(0xEFC04 + main[0] * 4));
        expect("Body received header", u8(0x342CE), main[0]);
        expect("Body received segment", u8(0x342D6), main[1]);
        for (int i = 2; i < 15; i++) expect("Body RX byte", u8(0x34344 + i - 2), main[i]);

        // RX dispatch precedes exchange of byte 15. Neither dispatch nor the trailing
        // comparison is bypassed. The raw comparison result is discarded at A6932.
        switch (main[0]) {
            case 3 -> {
                until(0xD7D48);
                until(0xDFC10);
                expect("camera status pending", u8(0x34629) & 1, 1);
                for (int i = 0; i < 4; i++) expect("camera status byte", u8(0x3456C + i), main[i + 2]);
            }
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
                expect("settings segment", main[1], settings++ % 6);
                until(0xD7DBA);
                until(mem.load32(0xF62AC + main[1] * 4));
                until(0x9B95A);
                if (main[1] == 0) {
                    expect("bulk ISO source", u8(0x34A4F), main[4]);
                } else if (main[1] == 1) {
                    expect("XY dirty", u8(0x34631) & 0xC0, 0xC0);
                    expect("rotation dirty", u8(0x34632) & 1, 1);
                    for (int i = 0; i < 3; i++) expect("composition", u8(0x3458A + i), main[12 + i]);
                }
                until(0xDFC10);
            }
            case 0x1E -> {
                if (main[2] == 0x19 || main[2] == 0x1A) multipleExposure(main[2], main[3]);
                else if (main[2] >= 0x1E && main[2] <= 0x20) axis(main[2], main[3]);
                else if (main[2] == 0x21) {
                    until(0xD9972);
                    until(0x9B95A);
                    expect("interval enable", u8(0x34590), main[3]);
                    expect("interval dirty", u8(0x34632) & 2, 2);
                    until(0xDFC10);
                    expect("interval acknowledged", u8(0x34632) & 2, 0);
                } else if (main[2] == 0x2B) {
                    until(0xD9AB6);
                    until(0x9B95A);
                    expect("capture start setting", u8(0x34A38), main[3]);
                    expect("capture dirty", u8(0x34633) & 4, 4);
                    expect("capture dirty copy", u8(0x34629) & 0x20, 0x20);
                    until(0xDFC10);
                    expect("capture acknowledged", u8(0x34633) & 4, 0);
                } else singleIso(main[2], main[3]);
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

    void verify(int expectedInterrupts, int segments) {
        expect("Body interrupts", interrupts, expectedInterrupts);
        expect("settings", settings, segments);
        if (comparedUnequal == 0) throw new AssertionError("Missing unequal trailer comparison");
    }
}
