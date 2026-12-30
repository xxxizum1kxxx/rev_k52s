import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Run the queue consumer and the completion handler on separate stacks in the same emulated RAM. */
final class K5LensDriverChecks extends K5StillChecks {
    static final int ENGINE = 0xC0A80000;
    private static final int DRIVER = ENGINE + 0x80;
    private static final int MANAGER = ENGINE + 0x100;
    private static final int REG = 0x40160000;
    private final K5StillChecks irq;

    K5LensDriverChecks(DebuggableMemory mem) {
        super(mem, new FrCPUState());
        irq = new K5StillChecks(mem, new FrCPUState());
        mem.map(REG, 0x1000, true, true, false);
        mem.map(0x40080000, 0x1000, true, true, false);
        mem.store32(ENGINE + 4, 0x10781F94);
        mem.store32(ENGINE + 0x24, DRIVER);
        mem.store32(DRIVER + 4, 0x1078D314);
        mem.store32(DRIVER + 0x10, MANAGER);
        // Register the driver in a single slot of the interrupt fan-out table.
        mem.store32(MANAGER + 8, DRIVER + 4);
        mem.store32(MANAGER + 0xC8, 0x80000007);
    }

    private void interrupt(int status) throws Exception {
        mem.store16(REG + 4, status);
        irq.start(0x1051F6F0, MANAGER);
        irq.cpu.setReg(FrCPUState.SP, STACK - 0x20000);
        if (status == 0x8080) {
            irq.until(0x10518C62);
            expect("IRQ source", irq.cpu.getReg(5), 0x80000007);
            expect("IRQ bits", irq.cpu.getReg(6), 1);
            irq.until(0x104BC2B2);
            expect("driver completion", irq.cpu.getReg(5), 0x02020001);
            irq.until(0x101F4E18);
            expect("engine event", irq.cpu.getReg(4), ENGINE + 0x28);
            expect("engine completion bit", irq.cpu.getReg(5), 1);
            irq.bypass(0x101F4E18);
        }
        // With either bit missing the handler returns without reaching the RTOS.
        irq.until(RETURN);
    }

    void consume(int message, int worker, int commands, int count, int w, int h, int src, int dst)
            throws Exception {
        expect("second queue message", mem.load32(message + 8), 0x00708001);
        expect("return listener", mem.load32(message), worker + 4);
        int job = mem.load32(message + 4);
        expect("mode", mem.load32(job), 1);
        expect("command count", mem.loadUnsigned16(job + 0x32), count);
        expect("command buffer", mem.load32(job + 0x34), commands);
        // Skip task timing instrumentation, keep the message dispatch and both callbacks.
        start(0x104BC304);
        cpu.setReg(FrCPUState.SP, STACK - 0x10000);
        cpu.setReg(8, message);
        cpu.setReg(9, ENGINE);
        bypass(0x101F4E30);
        bypass(0x101F56A0);
        bypass(0x101F5510);
        bypass(0x101F5510);
        bypass(0x101F5524);
        until(0x101F4E50);
        expect("registered observer", mem.load32(DRIVER + 0x14), ENGINE + 4);
        expect("start and mode", mem.loadUnsigned16(REG + 2), 0x4060);
        expect("IRQ enable", mem.loadUnsigned16(REG + 4), 0x8000);
        expect("source DMA", mem.load32(REG + 0x10), src & 0x3FFFFFFF);
        expect("source stride", mem.loadUnsigned16(REG + 0x14), w & 0x7FF0);
        expect("width", mem.loadUnsigned16(REG + 0x16), w);
        expect("height", mem.loadUnsigned16(REG + 0x18), h);
        expect("destination DMA", mem.load32(REG + 0x20), dst & 0x3FFFFFF0);
        expect("destination stride", mem.loadUnsigned16(REG + 0x24), (w + 255) & ~255);
        expect("list control", mem.loadUnsigned16(REG + 0x40), 0x80FF);
        expect("list length excludes end", mem.loadUnsigned16(REG + 0x42), count);
        expect("list DMA", mem.load32(REG + 0x44), commands & 0x3FFFFFF0);
        expect("list mode", mem.loadUnsigned16(REG + 0x50), 0x40);
        // RAM has no device side effects. Inject the pending bit explicitly.
        interrupt(0x8000);
        interrupt(0x0080);
        interrupt(0x8080);
        bypass(0x101F4E50);
        bypass(0x101F4E30);
        bypass(0x101F5510);
        bypass(0x101F5524);
        bypass(0x101F5524);
        bypass(0x101F5688);
        until(0x104C8F32);
        expect("worker completion", cpu.getReg(5), 0x020B0001);
        until(0x101F4E18);
        expect("worker event", cpu.getReg(4), worker + 0x38);
        expect("worker completion bit", cpu.getReg(5), 4);
        bypass(0x101F4E18);
        until(0x104BC38C);
        expect("cleared start", mem.loadUnsigned16(REG + 2), 0x60);
        expect("cleared IRQ", mem.loadUnsigned16(REG + 4), 0);
        expect("released observer", mem.load32(DRIVER + 0x14), 0);
    }
}
