import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;
import java.nio.charset.StandardCharsets;

/**
 * Emulates K-5 IIs 1.07 Body Control CPU (Section C / KB541CPU.BIN, Fujitsu FR
 * MB91Fxxx, base 0x00080000) inside Nikon FrEmulator RAM.
 *
 * Verifies:
 *  1. OIOSMUO header & model code 541 (0x021D) at 0x00080060.
 *  2. TBR vector table at 0x000FFC00 (reset vector 0x0008B55C, 14 non-default ISRs).
 *  3. Early reset startup execution (SP=0x0003FFFC, BSS zero loop, .data init)
 *     stopping cleanly before peripheral IO access (>= 0xFFFFF000).
 *  4. Reading the KB541CPU.ADJ sector header at 0x000F8000.
 *
 * Usage:
 *   K5BodyCpuHarness fw/bodycpu_fr.bin
 *   K5BodyCpuHarness fw/bodycpu_fr.bin --disasm 0x0008B55C 0x0008B600
 */
public class K5BodyCpuHarness {
    static final int BASE = 0x00080000;
    static final int TBR_BASE = 0x000FFC00;
    static final int DEFAULT_ISR = 0x000C7DE8;
    static final int ADJ_BASE = 0x000F8000;
    static final int RAM_BASE = 0x00030000;
    static final int RAM_SIZE = 0x00018000;

    static String readFixedAscii(DebuggableMemory mem, int addr, int len) {
        byte[] buf = new byte[len];
        for (int i = 0; i < len; i++) {
            buf[i] = (byte) mem.loadUnsigned8(addr + i);
        }
        int end = len;
        while (end > 0 && (buf[end - 1] == 0 || buf[end - 1] == ' ')) {
            end--;
        }
        return new String(buf, 0, end, StandardCharsets.US_ASCII);
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5BodyCpuHarness <bodycpu_fr.bin>");
            System.exit(2);
        }
        File image = new File(args[0]);
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, BASE, false);
        mem.map(RAM_BASE, RAM_SIZE, true, true, true);
        mem.setLogMemoryMessages(false);

        if (args.length >= 4 && "--disasm".equals(args[1])) {
            int start = (int) Long.parseUnsignedLong(args[2].replaceFirst("^0[xX]", ""), 16);
            int end = (int) Long.parseUnsignedLong(args[3].replaceFirst("^0[xX]", ""), 16);
            java.util.Set<OutputOption> opts = java.util.EnumSet.noneOf(OutputOption.class);
            com.nikonhacker.disassembly.fr.FrInstructionSet.init(opts);
            com.nikonhacker.disassembly.fr.FrStatement.initFormatChars(opts);
            FrCPUState.initRegisterLabels(opts);
            com.nikonhacker.disassembly.fr.FrStatement st =
                    new com.nikonhacker.disassembly.fr.FrStatement(start);
            com.nikonhacker.disassembly.StatementContext ctx =
                    new com.nikonhacker.disassembly.StatementContext();
            ctx.cpuState = new FrCPUState(start);
            int pc = start;
            while (pc < end) {
                st.reset();
                st.getNextStatement(mem, pc);
                st.fillInstruction();
                if (st.getInstruction() == null) {
                    System.out.printf("%08x  %04x  <unknown>%n", pc, st.data[0]);
                    pc += 2;
                    continue;
                }
                st.decodeOperands(pc, mem);
                ctx.cpuState.pc = pc;
                st.formatOperandsAndComment(ctx, false, opts);
                StringBuilder raw = new StringBuilder();
                for (int i = 0; i < st.numData; i++) {
                    raw.append(String.format("%04x ", st.data[i]));
                }
                System.out.printf("%08x  %-15s %s %s%n", pc, raw,
                        st.getInstruction().getName(), st.getOperandString());
                pc += Math.max(2, st.numData * 2);
            }
            return;
        }

        String magic = readFixedAscii(mem, BASE, 16);
        String modelStr = readFixedAscii(mem, BASE + 0x40, 16);
        int modelCode = mem.load32(BASE + 0x60);
        int scriptId = mem.load32(BASE + 0x64);
        int resetVec = mem.load32(TBR_BASE + 255 * 4);
        int uniqueIsrs = 0;
        java.util.Set<Integer> isrSet = new java.util.HashSet<>();
        for (int i = 0; i < 256; i++) {
            int v = mem.load32(TBR_BASE + i * 4);
            if (v >= BASE && v < BASE + 0x80000 && v != DEFAULT_ISR) {
                isrSet.add(v);
            }
        }
        uniqueIsrs = isrSet.size();

        int adjHdr0 = mem.load32(ADJ_BASE);
        int adjHdr1 = mem.load32(ADJ_BASE + 4);
        System.out.printf("Body-CPU magic=\"%s\" model=\"%s\" code=%d (0x%X) scriptId=%d%n",
                magic, modelStr, modelCode, modelCode, scriptId);
        System.out.printf("TBR=0x%08X reset=0x%08X uniqueNonDefaultISRs=%d%n",
                TBR_BASE, resetVec, uniqueIsrs);
        System.out.printf("ADJ@0x%08X hdr=[0x%08X, 0x%08X]%n", ADJ_BASE, adjHdr0, adjHdr1);

        // Prefill BSS sentinel so we can verify reset zeroing loop runs cleanly
        mem.store32(0x0003FFFC - 0x40, 0xDEADBEEF);

        FrCPUState cpu = new FrCPUState();
        cpu.clear();
        cpu.pc = resetVec;
        cpu.setReg(15, 0x0003FFFC);

        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        int steps = 0;
        int stopPc = cpu.pc;
        // Run early boot slice (stack setup + RAM clear + .data copy) until first IO register access
        while (steps < 200_000) {
            int pc = cpu.pc;
            int w = mem.loadUnsigned16(pc);
            // Stop cleanly before any LDI:32 pointing at 0xFFFFxxxx IO or after jumping into RAM stub
            if (pc == 0x0003E30A) {
                stopPc = pc;
                break;
            }
            if ((w & 0xFFF0) == 0x9F80) {
                int imm = mem.load32(pc + 2);
                if ((imm & 0xFFFFF000) == 0xFFFFF000) {
                    stopPc = pc;
                    break;
                }
            }
            emu.onClockTick();
            steps++;
            stopPc = cpu.pc;
        }
        int spAfter = cpu.getReg(15);
        int sentinelAfter = mem.load32(0x0003FFFC - 0x40);
        System.out.printf("Reset slice steps=%d stopPc=0x%08X sp=0x%08X bss_word=0x%08X%n",
                steps, stopPc, spAfter, sentinelAfter);

        if (!"OIOSMUO".equals(magic) || modelCode != 541 || resetVec != 0x0008B55C
                || uniqueIsrs != 14 || spAfter > 0x0003FFFC || spAfter < 0x0003F000
                || sentinelAfter != 0 || steps < 100) {
            System.err.println("FAIL: unexpected Body-CPU verification state");
            System.exit(1);
        }
        System.out.println("PASS: Body-CPU FR image verified and reset slice executed in FrEmulator.");
    }
}
