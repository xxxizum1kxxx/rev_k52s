import com.nikonhacker.emu.memory.DebuggableMemory;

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
 *     and hardware initialization up to the unresolved call to 0x80080.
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
        if (args.length < 1 || (args.length > 1 && "--disasm".equals(args[1]) && args.length < 4)) {
            System.err.println("usage: K5BodyCpuHarness <bodycpu_fr.bin> [--disasm S E]");
            System.exit(2);
        }
        File image = new File(args[0]);
        DebuggableMemory mem = K5EmuSupport.loadFirmware(
                image, BASE, K5EmuSupport.rwx(RAM_BASE, RAM_SIZE), K5EmuSupport.rw(0, 0x10000));

        if (args.length >= 4 && "--disasm".equals(args[1])) {
            int start = Integer.parseUnsignedInt(args[2].replaceFirst("^0[xX]", ""), 16);
            int end = Integer.parseUnsignedInt(args[3].replaceFirst("^0[xX]", ""), 16);
            K5EmuSupport.disassemble(mem, start, end, true, false);
            return;
        }

        String magic = readFixedAscii(mem, BASE, 16);
        String modelStr = readFixedAscii(mem, BASE + 0x40, 16);
        int modelCode = mem.load32(BASE + 0x60);
        int scriptId = mem.load32(BASE + 0x64);
        int resetVec = mem.load32(TBR_BASE + 255 * 4);
        java.util.Set<Integer> isrSet = new java.util.HashSet<>();
        for (int i = 0; i < 256; i++) {
            int v = mem.load32(TBR_BASE + i * 4);
            if (v >= BASE && v < BASE + 0x80000 && v != DEFAULT_ISR) {
                isrSet.add(v);
            }
        }
        int uniqueIsrs = isrSet.size();

        int adjHdr0 = mem.load32(ADJ_BASE);
        int adjHdr1 = mem.load32(ADJ_BASE + 4);
        System.out.printf("Body-CPU magic=\"%s\" model=\"%s\" code=%d (0x%X) scriptId=%d%n",
                magic, modelStr, modelCode, modelCode, scriptId);
        System.out.printf("TBR=0x%08X reset=0x%08X uniqueNonDefaultISRs=%d%n",
                TBR_BASE, resetVec, uniqueIsrs);
        System.out.printf("ADJ@0x%08X hdr=[0x%08X, 0x%08X]%n", ADJ_BASE, adjHdr0, adjHdr1);

        if (!"OIOSMUO".equals(magic) || modelCode != 541 || resetVec != 0x0008B55C
                || uniqueIsrs != 14 || scriptId != 77681 || adjHdr0 != 6 || adjHdr1 != 0x002F0000) {
            throw new AssertionError("Unexpected Body-CPU image or vector table");
        }
        new K5BodyBootChecks(mem).verify(resetVec);
        System.out.println("PASS: Body-CPU FR image verified and reset slice executed in FrEmulator.");
    }
}
