import com.nikonhacker.disassembly.StatementContext;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Reset, interrupt frames and stock task switching for the 1.07 FR80 probes. */
abstract class K5Rtos {
    static final int CURRENT = 0x6A0142C8;
    static final int CLOCK = 0x6A014238;
    static final int TASK_ENTRY = 0x10481CFE;
    static final int IDLE = 0x100FBD90;
    static final int IDLE_WAIT = 0x100FBD96;
    private static final int SD = 0x67000000;
    static final int RETURN = 0x10ABFFF0;
    final FrCPUState cpu = new FrCPUState();
    final DebuggableMemory mem;
    private final FrEmulator emu;
    private final FrInterruptController controller;
    private final StatementContext frame = new StatementContext();
    private final Services services;
    private int previous = -1;
    private int target;
    int ticks, sdReset, clockReady;

    static final class Services {
        private final Map<Integer, Integer> targets = new HashMap<>();
        private final Set<Integer> visited = new HashSet<>();

        Services() throws Exception {
            try (BufferedReader in = fixture("uitron.tsv")) {
                in.readLine();
                for (String line; (line = in.readLine()) != null; ) {
                    String[] row = line.split("\t");
                    int entry = hex(row[0]);
                    for (String site : row[2].split(",")) {
                        if (targets.put(hex(site), entry) != null) throw new AssertionError("Duplicate site " + site);
                    }
                }
            }
            expect("INT sites", targets.size(), 110);
            expect("services", new HashSet<>(targets.values()).size(), 50);
        }

        void verify() {
            Set<Integer> missing = new HashSet<>(targets.values());
            missing.removeAll(visited);
            if (!missing.isEmpty()) throw new AssertionError("Unreached services " + missing.stream()
                    .map(Integer::toHexString).toList());
            System.out.println("INT 40: 50/50 kernel entries executed across isolated probes [PASS]");
        }
    }

    K5Rtos(File image, Services services) throws Exception {
        this.services = services;
        mem = K5EmuSupport.loadStandardFirmware(image,
                K5EmuSupport.rw(0, 0x10000),
                K5EmuSupport.rw(0x6A000000, 0x30000),
                K5EmuSupport.rw(0x50000000, 0x10000),
                K5EmuSupport.rw(0xFFFF0000, 0x10000));
        Platform platform = K5EmuSupport.createPlatform(mem, cpu);
        emu = K5EmuSupport.createEmulator(platform);
        controller = (FrInterruptController) platform.getInterruptController();
        frame.cpuState = cpu;
        frame.memory = mem;
        frame.interruptController = controller;
    }

    static BufferedReader fixture(String name) {
        var stream = K5Rtos.class.getResourceAsStream("/" + name);
        if (stream == null) throw new IllegalStateException("Missing fixture " + name);
        return new BufferedReader(new InputStreamReader(stream, StandardCharsets.US_ASCII));
    }

    static int hex(String value) { return Integer.parseUnsignedInt(value, 16); }
    static int tcb(int id) { return 0x6A012758 + id * 0x44; }
    static void expect(String field, int actual, int expected) {
        K5StillChecks.expect(field, actual, expected);
    }
    final int r(int reg) { return cpu.getReg(reg); }
    final int u8(int addr) { return mem.loadUnsigned8(addr); }
    final int u16(int addr) { return mem.loadUnsigned16(addr); }
    final int word(int addr) { return mem.load32(addr); }
    final int current() { return u16(CURRENT); }

    // Supply an external request only at a known instruction boundary. The controller
    // stacks the current PC and PS and reads the actual vector via TBR.
    final void interrupt(int vector) {
        expect("interruptible task PS", cpu.getPS() & 0x001F0030, 0x001F0030);
        controller.processInterrupt(vector, cpu.pc, frame);
        cpu.setILM(vector == 0x3F ? 0x1E : 0x10, false);
    }

    void observe(int pc, int from) {}

    final boolean dispatchRequested() {
        if ((cpu.getPS() & 0x1F0030) != 0x1F0030 || u8(0x44) != 1) return false;
        interrupt(0x3F);
        return true;
    }

    // Only the probes that continue through application startup supply ready
    // bits and timer/dispatch interrupts. Isolated service calls control their own.
    final boolean startupIo(int pc, int from) {
        if ((from == 0x100F94FC || from == 0x100F253A) && dispatchRequested()) return true;
        switch (pc) {
            case IDLE_WAIT -> {
                if (u16(0x6A014234) != 0xFFFF) {
                    ticks++;
                    interrupt(0x18);
                    return true;
                }
            }
            case 0x10685CAC -> {
                if (word(r(4) + 36) == 0xA2) mem.store8(0xA2, u8(0xA2) | 2);
            }
            case 0x104A36CA -> {
                if (word(r(4) + 12) == SD) mem.store32(SD + 0x24, word(SD + 0x24) | 0x20000);
            }
            case 0x104A3C18 -> {
                expect("SD reset base", word(r(4) + 12), SD);
                expect("SD reset requested", u8(SD + 0x2F) & 1, 1);
                mem.store8(SD + 0x2F, u8(SD + 0x2F) & ~1);
                sdReset++;
            }
            case 0x104A3B14 -> {
                expect("SD clock base", word(r(4) + 12), SD);
                expect("internal clock enabled", u16(SD + 0x2C) & 1, 1);
                mem.store16(SD + 0x2C, u16(SD + 0x2C) | 2);
                clockReady++;
            }
            case 0x10682A54 -> {
                if (word(r(4) + 24) == 0x5C005000) mem.store8(0x5C005000, u8(0x5C005000) | 1);
            }
            case 0x1061E588 -> mem.store8(0x101, u8(0x101) | 1);
        }
        return false;
    }

    final void runTo(int end, int budget) throws Exception {
        runTo(end, -1, budget);
    }

    final void runTo(int end, int task, int budget) throws Exception {
        int start = cpu.pc;
        for (int cycle = 0; cycle < budget; cycle++) {
            int pc = cpu.pc;
            if (pc == end && (task < 0 || current() == task)) return;
            // onClockTick can spend multiple cycles at one instruction.
            if (pc != previous) {
                if (pc == 0x100F9442) {
                    int site = word(r(FrCPUState.SSP)) - 2;
                    target = services.targets.getOrDefault(site, 0);
                    if (target == 0) throw new AssertionError("Unknown INT 40 site " + Integer.toHexString(site));
                    expect("service pointer", r(12), target);
                }
                if (previous == 0x100F94A8) {
                    expect("INT 40 CALL @R12", pc, target);
                    services.visited.add(pc);
                }
                observe(pc, previous);
                previous = cpu.pc;
            }
            emu.onClockTick();
        }
        throw new AssertionError(String.format("RTOS %08X to %08X stopped at %08X, task %d",
                start, end, cpu.pc, current()));
    }

    final void boot() throws Exception {
        cpu.clear();
        cpu.pc = K5BootProbeHarness.RESET_PC;
        mem.store8(0x5A3, 0x40); // Normal start, no recovery request.
        mem.store16(0x4007000A, 0x2000);
        mem.store16(0x400E000A, 0x2000);
        runTo(0x100F242A, 2000);
        expect("CRT stack", r(15), K5BootProbeHarness.SP_EXPECTED);
        expect("CRT TBR", r(FrCPUState.TBR), K5BootProbeHarness.TBR_EXPECTED);
        runTo(IDLE, 1_500_000);
        expect("idle", current(), 0);
        expect("initial task", word(tcb(1) + 12), TASK_ENTRY);
        expect("first dispatch request", u8(0x44), 1);
        interrupt(0x3F);
        runTo(TASK_ENTRY, 4000);
        expect("application", current(), 1);
        expect("initial priority", u16(tcb(1) + 0x18), 1);
        expect("application USP", r(FrCPUState.USP), 0x6A015720);
        expect("unused task", u16(tcb(2)), 0xFFFE);
    }

    // Invoke an ordinary subroutine at a quiescent point in task 1. Preserve the
    // task's return site, SP and PS mode. Extra arguments live on its user stack.
    final int invoke(int pc, int end, int... args) throws Exception {
        int resume = cpu.pc;
        int rp = r(FrCPUState.RP);
        int sp = r(15);
        int frameSp = sp - 4 * Math.max(0, args.length - 4);
        cpu.setReg(15, frameSp);
        for (int i = 0; i < args.length; i++) {
            if (i < 4) cpu.setReg(i + 4, args[i]);
            else mem.store32(frameSp + 4 * (i - 4), args[i]);
        }
        cpu.setReg(FrCPUState.RP, RETURN);
        cpu.pc = pc;
        // On-demand subsystem construction creates several tasks and many objects.
        runTo(end, 1_000_000);
        expect("balanced user stack", r(15), frameSp);
        cpu.setReg(15, sp);
        cpu.setReg(FrCPUState.RP, rp);
        cpu.pc = resume;
        previous = -1;
        return r(4);
    }

    final int call(int pc, int... args) throws Exception {
        return invoke(pc, RETURN, args);
    }
}
