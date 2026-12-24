import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.StatementContext;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.disassembly.fr.FrInstructionSet;
import com.nikonhacker.disassembly.fr.FrStatement;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Disassembles and emulates K-5 IIs SysParam_load (0x104A5ED2) on nikon-firmware-tools'
 * FrEmulator, stubbing only filesystem/heap/mutex calls so SYSPARAM.TXT parsing runs the
 * firmware's own FR80 instructions.
 *
 *   K5SysParamHarness fw/fwdc218b_dec.bin --disasm <startHex> <endHex>
 *   K5SysParamHarness fw/fwdc218b_dec.bin --run <SYSPARAM.TXT | inline-text>
 *   K5SysParamHarness fw/fwdc218b_dec.bin --probe-all
 *   K5SysParamHarness fw/fwdc218b_dec.bin --get <index>
 */
public class K5SysParamHarness {
    static final int SYSPARAM_LOAD = 0x104A5ED2;
    static final int SYSPARAM_GET = 0x104A5ACE;

    // Heap / object / stack addresses inside the mapped 16 MiB RAM window.
    // Constructor at 0x104A7BBA allocates exactly 0x198 bytes.
    static final int OBJ = 0xC0F00000;
    static final int OBJ_SIZE = 0x198;
    static final int FS_WRAP = 0xC0F01000;
    static final int FS_OBJ = 0xC0F01100;
    static final int FS_VTABLE = 0xC0F01200;
    static final int HEAP_BASE = 0xC0F10000;
    static final int STK = 0xC0F80000;
    static final int RET = 0x10ABFFF0;
    static final int MAX_FILE = 0x400;
    static final long MAX_STEPS = 1_000_000;

    // Stubbed firmware helper addresses (resolved from disassembly of 0x104A5ED2).
    static final int STUB_FS_INSTANCE = 0x1058EFB4;
    static final int STUB_FILEINFO_CTOR = 0x106C11B4;
    static final int STUB_FILEINFO_DTOR = 0x106C121E;
    static final int STUB_FS_STAT = 0x106C1D86;
    static final int STUB_OP_NEW_ARRAY = 0x101F55F0;
    static final int STUB_OP_DELETE_ARRAY = 0x101F5610;
    static final int OBS_ATOI = 0x106EDBEA;
    // argv[0] sits at R14 - 0xB28 where R14 = STK - 0x400 = 0xC0F7FC00 (after ENTER #0x3FC + ST RP).
    // Computed dynamically on first atoi call so stack depth assumptions never drift.
    static final int STUB_FS_OPEN = 0x10ABFE00;
    static final int STUB_FS_CLOSE = 0x10ABFE10;
    static final int STUB_FS_READ = 0x10ABFE20;

    static class StubEnv {
        int heapPtr = HEAP_BASE;
        byte[] fileData = new byte[0];
        boolean logStubs = false;
        int argv0 = 0;
        List<Integer> atoiArgs = new ArrayList<>();
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println("usage: K5SysParamHarness <fw_dec.bin> --disasm S E | --run ARG | --probe-all | --keys");
            System.exit(2);
        }
        File image = new File(args[0]);
        String mode = args[1];

        if ("--disasm".equals(mode)) {
            int start = (int) Long.parseUnsignedLong(args[2].replaceFirst("^0[xX]", ""), 16);
            int end = (int) Long.parseUnsignedLong(args[3].replaceFirst("^0[xX]", ""), 16);
            disasm(image, start, end);
            return;
        }
        if ("--run".equals(mode)) {
            Path p = Path.of(args[2]);
            byte[] data = Files.exists(p) ? Files.readAllBytes(p) : args[2].getBytes(StandardCharsets.US_ASCII);
            RunResult res = runLoad(image, data, false, false);
            printRunResult(res);
            return;
        }
        if ("--run-trace".equals(mode)) {
            Path p = Path.of(args[2]);
            byte[] data = Files.exists(p) ? Files.readAllBytes(p) : args[2].getBytes(StandardCharsets.US_ASCII);
            RunResult res = runLoad(image, data, true, false);
            printRunResult(res);
            return;
        }
        if ("--probe-all".equals(mode)) {
            probeAll(image);
            return;
        }
        if ("--probe-getters".equals(mode)) {
            probeGetters(image);
            return;
        }
        throw new IllegalArgumentException("unknown mode: " + mode);
    }

    static DebuggableMemory createMemory(File image) throws Exception {
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.setLogMemoryMessages(false);
        return mem;
    }

    static void disasm(File image, int start, int end) throws Exception {
        DebuggableMemory mem = createMemory(image);
        Set<OutputOption> opts = EnumSet.noneOf(OutputOption.class);
        FrInstructionSet.init(opts);
        FrStatement.initFormatChars(opts);
        FrCPUState.initRegisterLabels(opts);
        FrStatement st = new FrStatement(start);
        StatementContext ctx = new StatementContext();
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
            System.out.printf("%08x  %-15s %s %s%n", pc, raw.toString().trim(),
                    st.getInstruction().getName(), st.getOperandString());
            pc += st.numData << 1;
        }
    }

    static class RunResult {
        int ret;
        int pc;
        long steps;
        String err = "";
        Map<Integer, Integer> changedBytes = new TreeMap<>();
        List<Integer> atoiArgIdx = new ArrayList<>();
        byte[] objAfter;
    }

    static void writeBytes(DebuggableMemory mem, int addr, byte[] data) {
        for (int i = 0; i < data.length; i++) {
            mem.store8(addr + i, data[i] & 0xFF);
        }
    }

    static boolean handleStub(int pc, FrCPUState cpu, DebuggableMemory mem, StubEnv env) {
        if (pc == STUB_FS_INSTANCE) {
            if (env.logStubs) System.err.println("  stub fs_instance()");
            cpu.setReg(4, FS_WRAP);
            return true;
        }
        if (pc == STUB_FILEINFO_CTOR) {
            if (env.logStubs) System.err.printf("  stub FileInfo_ctor(0x%x)%n", cpu.getReg(4));
            return true;
        }
        if (pc == STUB_FILEINFO_DTOR) {
            if (env.logStubs) System.err.printf("  stub FileInfo_dtor(0x%x)%n", cpu.getReg(4));
            return true;
        }
        if (pc == STUB_FS_STAT) {
            int info = cpu.getReg(6);
            if (env.logStubs) System.err.printf("  stub fs_stat(info=0x%x) -> size=%d%n", info, env.fileData.length);
            // SysParam_load reads file size from info + 0x10 (R14 - 0x18).
            mem.store32(info + 0x10, env.fileData.length);
            cpu.setReg(4, 1);
            return true;
        }
        if (pc == STUB_OP_NEW_ARRAY) {
            int sz = cpu.getReg(4);
            int p = env.heapPtr;
            env.heapPtr += (sz + 15) & ~15;
            if (env.logStubs) System.err.printf("  stub new[](%d) -> 0x%x%n", sz, p);
            cpu.setReg(4, p);
            return true;
        }
        if (pc == STUB_OP_DELETE_ARRAY) {
            if (env.logStubs) System.err.printf("  stub delete[](0x%x)%n", cpu.getReg(4));
            return true;
        }
        if (pc == STUB_FS_OPEN) {
            int handlePtr = cpu.getReg(7);
            if (env.logStubs) System.err.printf("  stub fs_open(handlePtr=0x%x)%n", handlePtr);
            mem.store32(handlePtr, 1);
            cpu.setReg(4, 1);
            return true;
        }
        if (pc == STUB_FS_READ) {
            int buf = cpu.getReg(6);
            int count = cpu.getReg(7);
            int n = Math.min(env.fileData.length, count);
            for (int i = 0; i < n; i++) mem.store8(buf + i, env.fileData[i] & 0xFF);
            if (env.logStubs) System.err.printf("  stub fs_read(buf=0x%x, count=%d) -> %d%n", buf, count, n);
            cpu.setReg(4, n);
            return true;
        }
        if (pc == STUB_FS_CLOSE) {
            if (env.logStubs) System.err.println("  stub fs_close()");
            cpu.setReg(4, 0);
            return true;
        }
        return false;
    }

    static RunResult runLoad(File image, byte[] fileData, boolean trace, boolean fillAA) throws Exception {
        DebuggableMemory mem = createMemory(image);
        byte[] objInit = new byte[OBJ_SIZE];
        for (int i = 0; i < OBJ_SIZE; i++) {
            objInit[i] = fillAA ? (byte) 0xAA : 0;
            mem.store8(OBJ + i, objInit[i] & 0xFF);
        }
        // Wire fake FileSystem wrapper -> FS_OBJ -> FS_VTABLE ({int16 adj=0, int16 0, fnptr}).
        mem.store32(FS_WRAP + 0x10, FS_OBJ);
        mem.store32(FS_OBJ, FS_VTABLE);
        mem.store32(FS_VTABLE + 0x28 + 4, STUB_FS_OPEN);
        mem.store32(FS_VTABLE + 0x30 + 4, STUB_FS_CLOSE);
        mem.store32(FS_VTABLE + 0x38 + 4, STUB_FS_READ);

        if (fileData.length > MAX_FILE) {
            byte[] trunc = new byte[MAX_FILE];
            System.arraycopy(fileData, 0, trunc, 0, MAX_FILE);
            fileData = trunc;
        }
        StubEnv env = new StubEnv();
        env.fileData = fileData;
        env.logStubs = trace;

        FrCPUState cpu = new FrCPUState(SYSPARAM_LOAD);
        cpu.setReg(4, OBJ);
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, RET);
        cpu.pc = SYSPARAM_LOAD;

        Platform platform = new Platform(new MasterClock());
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);

        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        RunResult res = new RunResult();
        try {
            while (cpu.pc != RET && res.steps < MAX_STEPS) {
                if (cpu.pc == OBS_ATOI) {
                    int argPtr = cpu.getReg(4);
                    // R14 (frame pointer) - 0xB28 is argv[0] (slot size 0x80).
                    int base = cpu.getReg(14) + 0xFFFFF4D8;
                    int idx = (argPtr - base) / 0x80;
                    env.atoiArgs.add(idx);
                }
                if (handleStub(cpu.pc, cpu, mem, env)) {
                    cpu.pc = cpu.getReg(FrCPUState.RP);
                    continue;
                }
                emu.onClockTick();
                res.steps++;
            }
            if (cpu.pc != RET) res.err = "step limit at pc=0x" + Integer.toHexString(cpu.pc);
        } catch (Exception e) {
            res.err = "at pc=0x" + Integer.toHexString(cpu.pc) + ": "
                    + (e.getCause() != null ? e.getCause() : e);
        }
        res.pc = cpu.pc;
        res.ret = cpu.getReg(4);
        res.atoiArgIdx = env.atoiArgs;
        res.objAfter = new byte[OBJ_SIZE];
        for (int i = 0; i < OBJ_SIZE; i++) {
            int v = mem.loadUnsigned8(OBJ + i);
            res.objAfter[i] = (byte) v;
            if ((objInit[i] & 0xFF) != v) {
                res.changedBytes.put(i, v);
            }
        }
        return res;
    }

    static void printRunResult(RunResult res) {
        System.out.printf("%s ret=%d pc=%08x steps=%d %s%n",
                res.pc == RET && res.err.isEmpty() ? "OK " : "ERR",
                res.ret, res.pc, res.steps, res.err);
        List<Integer> offsets = new ArrayList<>(res.changedBytes.keySet());
        if (offsets.isEmpty()) {
            System.out.println("  changed: -");
            return;
        }
        StringBuilder sb = new StringBuilder();
        for (int off : offsets) {
            sb.append(String.format("%03X=%02X ", off, res.changedBytes.get(off)));
        }
        System.out.println("  changed bytes: " + sb.toString().trim());
    }

    static List<String> scanRomKeys(File image) throws Exception {
        byte[] d = Files.readAllBytes(image.toPath());
        int base = 0x10000000;
        List<String> keys = new ArrayList<>();
        // Scan exact strcmp key references (LDI:32 #addr, R5) in SysParam_load and its tail helper.
        int o = 0x4A61C0;
        while (o < 0x4A7BB2) {
            int w = ((d[o] & 0xFF) << 8) | (d[o + 1] & 0xFF);
            if (w == 0x9F85 && o + 6 <= d.length) {
                int imm = ((d[o + 2] & 0xFF) << 24) | ((d[o + 3] & 0xFF) << 16)
                        | ((d[o + 4] & 0xFF) << 8) | (d[o + 5] & 0xFF);
                if (imm >= 0x10780700 && imm < 0x10780F00) {
                    int so = imm - base;
                    int end = so;
                    while (end < d.length && d[end] != 0) end++;
                    keys.add(new String(d, so, end - so, StandardCharsets.US_ASCII));
                }
                o += 6;
            } else {
                o += 2;
            }
        }
        return keys;
    }

    static List<int[]> groupChangedRanges(Set<Integer> offsets) {
        List<int[]> ranges = new ArrayList<>();
        for (int off : offsets) {
            if (!ranges.isEmpty() && ranges.get(ranges.size() - 1)[1] + 1 == off) {
                ranges.get(ranges.size() - 1)[1] = off;
            } else {
                ranges.add(new int[]{off, off});
            }
        }
        return ranges;
    }

    static int readBE(byte[] buf, int start, int len) {
        int val = 0;
        for (int i = 0; i < len; i++) {
            val = (val << 8) | (buf[start + i] & 0xFF);
        }
        return val;
    }

    static String probeSingleKey(File image, int index, String key) throws Exception {
        // First run with 19 distinct non-zero args (PM_PARAM uses 19 atoi calls: arg0..arg18).
        // Each argv[i] slot is 0x80 bytes, so keep total payload < 0x400.
        int maxArgs = "PM_PARAM".equals(key) ? 19 : 10;
        StringBuilder csv = new StringBuilder();
        int[] vals = new int[maxArgs];
        for (int i = 0; i < maxArgs; i++) {
            vals[i] = 10 + i;
            if (i > 0) csv.append(',');
            csv.append(vals[i]);
        }
        byte[] payload = ("[" + key + "]" + csv + "@#").getBytes(StandardCharsets.US_ASCII);
        RunResult r1 = runLoad(image, payload, false, false);
        if (r1.pc != RET || !r1.err.isEmpty()) {
            return String.format("ERR %02d %-32s %s", index, key, r1.err);
        }
        // Run with all zeros to distinguish unconditional 1-stores from bool/int parameters.
        StringBuilder zcsv = new StringBuilder();
        for (int i = 0; i < maxArgs; i++) {
            if (i > 0) zcsv.append(',');
            zcsv.append('0');
        }
        byte[] payloadZero = ("[" + key + "]" + zcsv + "@#").getBytes(StandardCharsets.US_ASCII);
        RunResult rz = runLoad(image, payloadZero, false, true);
        RunResult r1AA = runLoad(image, payload, false, true);

        int argc = r1.atoiArgIdx.size();
        // Record exact byte offsets that differ from initial fill in any run.
        Set<Integer> allChanged = new LinkedHashSet<>();
        allChanged.addAll(new TreeMap<>(r1.changedBytes).keySet());
        allChanged.addAll(new TreeMap<>(r1AA.changedBytes).keySet());
        allChanged.addAll(new TreeMap<>(rz.changedBytes).keySet());
        List<Integer> sorted = new ArrayList<>(allChanged);
        sorted.sort(Integer::compareTo);
        List<int[]> ranges = groupChangedRanges(new LinkedHashSet<>(sorted));

        // Classify single-arg vs multi-arg offsets cleanly.
        List<String> offDesc = new ArrayList<>();
        for (int[] rg : ranges) {
            int start = rg[0], len = rg[1] - rg[0] + 1;
            int v = readBE(r1.objAfter, start, Math.min(len, 4));
            int z = readBE(rz.objAfter, start, Math.min(len, 4));
            String tag = "";
            if (len == 1 && v == 1 && z == 1) tag = "const1";
            else if (len == 1 && v == 1 && z == 0) tag = "bool";
            else if (len == 1 && v == 0 && z == 0) tag = "const0";
            else tag = String.format("v=%d", v);
            offDesc.add(String.format("+0x%03X:%dB(%s)", start, len, tag));
        }
        return String.format("OK  %02d %-32s argc=%-2d atoi=%-20s %s",
                index, key, argc, r1.atoiArgIdx.toString(), String.join(" ", offDesc));
    }

    static void probeAll(File image) throws Exception {
        List<String> keys = scanRomKeys(image);
        System.out.printf("# K-5 IIs 1.07 SysParam_load (0x104A5ED2) FrEmulator probe: %d keys%n", keys.size());
        for (int i = 0; i < keys.size(); i++) {
            System.out.println(probeSingleKey(image, i, keys.get(i)));
        }
    }

    static void probeGetters(File image) throws Exception {
        DebuggableMemory mem = createMemory(image);
        Platform platform = new Platform(new MasterClock());
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        for (int idx = 0; idx < 0x80; idx++) {
            for (int i = 0; i < OBJ_SIZE; i++) mem.store8(OBJ + i, 0x00);
            // Put unique byte per word index inside OBJ.
            for (int off = 0; off < OBJ_SIZE; off += 4) mem.store32(OBJ + off, 0xF0000000 | off);
            FrCPUState cpu = new FrCPUState(SYSPARAM_GET);
            cpu.setReg(4, OBJ);
            cpu.setReg(5, idx);
            cpu.setReg(FrCPUState.SP, STK);
            cpu.setReg(FrCPUState.RP, RET);
            cpu.pc = SYSPARAM_GET;
            platform.setCpuState(cpu);
            emu.setContext(mem, cpu, ic);
            long steps = 0;
            while (cpu.pc != RET && steps < 200) {
                emu.onClockTick();
                steps++;
            }
            int r4 = cpu.getReg(4);
            if ((r4 & 0xFFFF0000) == 0xF0000000) {
                System.out.printf("idx=0x%02X (%3d) -> +0x%03X%n", idx, idx, r4 & 0xFFF);
            } else {
                System.out.printf("idx=0x%02X (%3d) -> val=0x%08X (pc=%08x)%n", idx, idx, r4, cpu.pc);
            }
        }
    }
}
