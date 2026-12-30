import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Stock 1.07 still-capture checks. All objects and input buffers are in emulated RAM. */
class K5StillChecks {
    static final int RETURN = 0x10ABFFF0;
    static final int STACK = 0xC0F80000;
    final DebuggableMemory mem;
    final FrCPUState cpu;
    final FrEmulator emu;

    K5StillChecks(DebuggableMemory mem, FrCPUState cpu, FrEmulator emu) {
        this.mem = mem;
        this.cpu = cpu;
        this.emu = emu;
    }

    K5StillChecks(DebuggableMemory mem, FrCPUState cpu) {
        this(mem, cpu, K5EmuSupport.createEmulator(mem, cpu));
    }

    final void start(int pc, int... args) {
        cpu.clear();
        cpu.pc = pc;
        cpu.setReg(FrCPUState.SP, STACK);
        cpu.setReg(FrCPUState.RP, RETURN);
        for (int i = 0; i < args.length; i++) cpu.setReg(4 + i, args[i]);
    }

    final void until(int end) throws Exception {
        until(end, 50_000);
    }

    final void until(int end, int budget) throws Exception {
        int entry = cpu.pc;
        for (int i = 0; i < budget; i++) {
            if (cpu.pc == end) return;
            emu.onClockTick();
        }
        throw new AssertionError(String.format("FR80 %08X did not reach %08X (PC=%08X)", entry, end, cpu.pc));
    }

    final int call(int pc, int... args) throws Exception {
        start(pc, args);
        until(RETURN);
        return cpu.getReg(4);
    }

    // Emulate a successful call at a named service boundary (e.g. an RTOS semaphore).
    final void bypass(int service) throws Exception {
        until(service);
        cpu.setReg(4, 1);
        cpu.pc = cpu.getReg(FrCPUState.RP);
    }

    static void expect(String field, int actual, int expected) {
        if (actual != expected) {
            throw new AssertionError(String.format("%s: got %08X, expected %08X", field, actual, expected));
        }
    }

    static final int RX = 0xC0A00000;
    static final int ISP = 0xC0A10000;
    static final int SETTINGS = ISP + 0x2A8 + 0x3B4;
    static final int MAKER = RX + 0x2000;
}
