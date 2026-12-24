import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;

/**
 * Early-boot FR80 reset probe for K-5 IIs 1.07 using minimal memory-mapped
 * peripheral RAM stubs (bus controller 0xFFFFFE00..0xFFFFFEFF and external
 * SDRAM/bus config @ 0x50000000). Runs straight from hardware reset 0x100F04AE.
 *
 * Usage:
 *   K5BootProbeHarness fw/fwdc218b_dec.bin
 */
public class K5BootProbeHarness {
    static final int RESET_PC = 0x100F04AE;
    static final int TBR_EXPECTED = 0x10001C00;
    static final int SP_EXPECTED = 0x6A017000;

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5BootProbeHarness <fw_dec.bin>");
            System.exit(2);
        }
        File image = new File(args[0]);
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0x6A000000, 0x00020000, true, true, false); // Early SRAM stack + uITRON objects
        mem.map(0x50000000, 0x00001000, true, true, false); // SDRAM/DDR controller stub
        mem.map(0xC0000000, 0x00100000, true, true, false); // SDRAM work
        mem.map(0xFFFF0000, 0x00010000, true, true, false); // IO_HI stub (positive via map)
        mem.setLogMemoryMessages(false);

        FrCPUState cpu = new FrCPUState();
        cpu.clear();
        cpu.pc = RESET_PC;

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
        int samePcCount = 0;
        // Stop cleanly at 0x100F0CA4 (recovery updater check) or after 500 steps
        while (steps < 500 && cpu.pc != 0x100F0CA4) {
            int pc = cpu.pc;
            stopPc = pc;
            emu.onClockTick();
            steps++;
            if (cpu.pc == pc) {
                samePcCount++;
                if (samePcCount >= 4) {
                    break;
                }
            } else {
                samePcCount = 0;
            }
        }
        int sp = cpu.getReg(15);
        int tbr = cpu.getReg(FrCPUState.TBR);
        int cs0 = mem.load32(0x00000600);
        int cs1 = mem.load32(0x00000604);
        int sdram0 = mem.load32(0x50000000);
        System.out.printf("Boot probe steps=%d stopPc=0x%08X sp=0x%08X tbr=0x%08X%n",
                steps, stopPc, sp, tbr);
        System.out.printf("  CS0@0x00000600=0x%08X  CS1@0x00000604=0x%08X  SDRAM@0x50000000=0x%08X%n",
                cs0, cs1, sdram0);
        if (sp != SP_EXPECTED || tbr != TBR_EXPECTED || cs0 != 0x10000165 || steps < 20) {
            System.err.println("FAIL: unexpected FR80 reset state");
            System.exit(1);
        }
        System.out.println("PASS: FR80 reset 0x100F04AE executed with minimal IO stubs.");
    }
}
