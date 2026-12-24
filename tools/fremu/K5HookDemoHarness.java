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
 * In-memory-only FR80 trampoline hook PoC for K-5 IIs 1.07 running purely inside
 * Nikon FrEmulator RAM. NEVER modifies any firmware file on disk.
 *
 * Demonstrates:
 *  1. Saving the original 8 bytes at a target function prologue (0x1047E176 = fwhdr_get_model_code).
 *  2. Writing an in-memory trampoline (LDI:32 #cave, R12 ; JMP @R12) into emulated RAM.
 *  3. Executing custom FR80 code placed inside the unused 0xFF ROM cave (0x107CD000) that:
 *     - saves RP + R8..R11 (STM1)
 *     - calls the firmware's own sprintf (0x106EEA1A) to format "K5IIS-HOOK:%d" into SDRAM
 *     - restores registers and executes the displaced original instructions
 *     - returns cleanly to the caller with the original return value (541 / 0x21D) intact!
 *
 * Usage:
 *   K5HookDemoHarness fw/fwdc218b_dec.bin
 */
public class K5HookDemoHarness {
    // Target: fwhdr_get_model_code(this) @ 0x1047E176
    static final int TARGET_FN = 0x1047E176;
    // Verified 204 KiB 0xFF padding cave: 0x107CCF7E..0x107FFFF7
    static final int CAVE_CODE = 0x107CD000;
    static final int CAVE_FMT = 0x107CD100;
    // Firmware sprintf(dst, fmt, ...)
    static final int FW_SPRINTF = 0x106EEA1A;

    // Emulated SDRAM scratch
    static final int OUT_BUF = 0xC0F00000;
    static final int HDR_OBJ = 0xC0F00200;
    static final int STK = 0xC0F80000;
    static final int RET_TRAP = 0x10ABFFF0;

    static void emit16(DebuggableMemory mem, int addr, int hw) {
        mem.store16(addr, hw);
    }

    static void emit32(DebuggableMemory mem, int addr, int w) {
        mem.store32(addr, w);
    }

    static String readCStr(DebuggableMemory mem, int addr) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 128; i++) {
            int b = mem.loadUnsigned8(addr + i);
            if (b == 0) break;
            sb.append((char) b);
        }
        return sb.toString();
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5HookDemoHarness <fw_dec.bin>");
            System.exit(2);
        }
        File image = new File(args[0]);
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.setLogMemoryMessages(false);

        // Verify cave is pristine 0xFF before patching in memory
        for (int i = 0; i < 0x140; i++) {
            if (mem.loadUnsigned8(CAVE_CODE + i) != 0xFF) {
                throw new IllegalStateException(String.format("cave not 0xFF at 0x%08X", CAVE_CODE + i));
            }
        }

        // Write format string "ML-POC:%d\0" into cave data area
        byte[] fmt = "ML-POC:%d\0".getBytes(StandardCharsets.US_ASCII);
        for (int i = 0; i < fmt.length; i++) {
            mem.store8(CAVE_FMT + i, fmt[i] & 0xFF);
        }

        // Read original target function bytes (expect fwhdr_get_model_code = 10 bytes)
        int orig0 = mem.loadUnsigned16(TARGET_FN);
        int orig1 = mem.loadUnsigned16(TARGET_FN + 2);
        int orig2 = mem.loadUnsigned16(TARGET_FN + 4);
        int orig3 = mem.loadUnsigned16(TARGET_FN + 6);
        int orig4 = mem.loadUnsigned16(TARGET_FN + 8);
        System.out.printf("Original @ 0x%08X: %04X %04X %04X %04X %04X%n",
                TARGET_FN, orig0, orig1, orig2, orig3, orig4);

        // Build clean FR80 hook stub in CAVE_CODE:
        //   ST RP, @-R15
        //   STM1 (R8, R9)
        //   MOV R4, R8                    (save original arg)
        //   LDI:32 #TARGET_FN_BODY, R12   -- simpler: read model_code directly via LDI:32 #0x10000010; LD @R12, R6
        //   LDI:32 #OUT_BUF, R4
        //   LDI:32 #CAVE_FMT, R5
        //   LDI:32 #FW_SPRINTF, R12
        //   CALL @R12
        //   MOV R8, R4                    (restore original arg)
        //   LDM1 (R8, R9)
        //   LD @R15+, RP
        //   <execute original 10 bytes of fwhdr_get_model_code in-place!>
        int p = CAVE_CODE;
        emit16(mem, p, 0x1781); p += 2; // ST RP, @-R15
        emit16(mem, p, 0x8FC0); p += 2; // STM1 (R8, R9)
        emit16(mem, p, 0x8B48); p += 2; // MOV R4, R8
        emit16(mem, p, 0x9F8C); p += 2; emit32(mem, p, 0x10000010); p += 4; // LDI:32 #0x10000010, R12
        emit16(mem, p, 0x04C6); p += 2; // LD @R12, R6
        emit16(mem, p, 0x9F84); p += 2; emit32(mem, p, OUT_BUF); p += 4;    // LDI:32 #OUT_BUF, R4
        emit16(mem, p, 0x9F85); p += 2; emit32(mem, p, CAVE_FMT); p += 4;   // LDI:32 #CAVE_FMT, R5
        emit16(mem, p, 0x9F8C); p += 2; emit32(mem, p, FW_SPRINTF); p += 4; // LDI:32 #FW_SPRINTF, R12
        emit16(mem, p, 0x971C); p += 2; // CALL @R12
        emit16(mem, p, 0x8B84); p += 2; // MOV R8, R4
        emit16(mem, p, 0x8D03); p += 2; // LDM1 (R8, R9)
        emit16(mem, p, 0x0781); p += 2; // LD @R15+, RP
        // Replay original fwhdr_get_model_code instructions verbatim (self-contained RET)
        emit16(mem, p, orig0); p += 2;
        emit16(mem, p, orig1); p += 2;
        emit16(mem, p, orig2); p += 2;
        emit16(mem, p, orig3); p += 2;
        emit16(mem, p, orig4); p += 2;
        // Safety JMP back just in case orig instructions didn't end in RET
        emit16(mem, p, 0x9F8C); p += 2; emit32(mem, p, TARGET_FN + 10); p += 4;
        emit16(mem, p, 0x970C); p += 2; // JMP @R12

        // Install 8-byte trampoline at TARGET_FN (IN MEMORY ONLY):
        //   LDI:32 #CAVE_CODE, R12 ; JMP @R12
        emit16(mem, TARGET_FN, 0x9F8C);
        emit32(mem, TARGET_FN + 2, CAVE_CODE);
        emit16(mem, TARGET_FN + 6, 0x970C);

        // Execute hooked fwhdr_get_model_code(HDR_OBJ)
        FrCPUState cpu = new FrCPUState();
        cpu.clear();
        cpu.pc = TARGET_FN;
        cpu.setReg(15, STK);
        cpu.setReg(14, STK);
        cpu.setReg(17, RET_TRAP); // RP
        cpu.setReg(4, HDR_OBJ);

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
        while (cpu.pc != RET_TRAP && steps < 50_000) {
            emu.onClockTick();
            steps++;
        }

        int retVal = cpu.getReg(4);
        String formatted = readCStr(mem, OUT_BUF);
        System.out.printf("Hook steps=%d pc=0x%08X ret=%d (0x%X) buf=\"%s\"%n",
                steps, cpu.pc, retVal, retVal, formatted);
        if (cpu.pc != RET_TRAP || retVal != 541 || !"ML-POC:541".equals(formatted)) {
            System.err.println("FAIL: unexpected hook result");
            System.exit(1);
        }
        System.out.println("PASS: in-memory FR80 trampoline hook called firmware sprintf and returned cleanly.");
    }
}
