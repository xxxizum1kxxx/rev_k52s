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
import java.util.List;
import java.util.Set;

/**
 * Emulates K-5 IIs 1.07 AUTORUN.541 BASIC-like interpreter inside nikon-firmware-tools'
 * FrEmulator, bypassing only SD card I/O, GUI rendering, RTOS waits, and timer peripherals.
 *
 *   K5AutorunHarness fw/fwdc218b_dec.bin --dump-tables
 *   K5AutorunHarness fw/fwdc218b_dec.bin --run <AUTORUN.541 | inline-script>
 *   K5AutorunHarness fw/fwdc218b_dec.bin --probe-all
 */
public class K5AutorunHarness {
    static final int AUTOTEST_CTOR = 0x1060900A;
    static final int AUTOTEST_STEP = 0x106094C8;
    static final int AUTORUN_SET_BUF = 0x1060A3E2;
    static final int AUTORUN_PREPROC1 = 0x1060A3EC;
    static final int AUTORUN_PREPROC2 = 0x1060A48C;
    static final int AUTORUN_START = 0x1060A75A;
    static final int AUTORUN_PARSE_NEXT = 0x1060A65E;

    // Known table addresses in fwdc218b_dec.bin (base 0x10000000).
    static final int KW_TABLE = 0x1079F068;
    static final int KW_JUMP_TABLE = 0x1079EFD4;
    static final int KW_COUNT = 25;
    static final int KW_STRIDE = 9;
    static final int ERR_JUMP_TABLE = 0x1079F21C;
    static final int ERR_COUNT = 18;
    static final int MAX_SCRIPT = 0x4E20; // 20000 bytes

    // Memory layout in mapped 16 MiB RAM window (0xC0000000..0xC0FFFFFF).
    static final int AUTOTEST_OBJ = 0xC0F00000;
    static final int AUTORUN_OBJ = 0xC0F01000;
    static final int CHKDAT_OBJ = 0xC0F03000;
    static final int KEYWATCH_OBJ = 0xC0F03400;
    static final int SCRIPT_BUF = 0xC0F10000;
    static final int STK = 0xC0F80000;
    static final int RET = 0x10ABFFF0;
    static final long MAX_STEPS = 2_000_000;

    // Stubbed firmware helper addresses.
    static final int STUB_DISPLAY_LINE = 0x10609A98; // (obj, row, flag, textPtr)
    static final int STUB_CLEAR_ALL = 0x10609A74; // (obj)
    static final int STUB_APPEND_CHKDAT = 0x10609DA4; // (chkObj, textPtr)
    static final int STUB_CLEAR_CHKDAT = 0x10609D56; // (chkObj)
    static final int STUB_SLEEP_MS = 0x101F5780; // (ms)
    static final int STUB_WAIT_KEY = 0x1060930E; // (autoTest, flag) / timer?
    static final int STUB_TIMER_STOP = 0x10609336;
    static final int STUB_SHOW_ERR = 0x10609C18; // (autorun, errCode)
    static final int STUB_KEY_CHECK = 0x1060BA10;
    static final int STUB_CLEAR_SCREEN = 0x1060934A;
    static final int STUB_UI_CLEAR = 0x1060935E;
    static final int STUB_TIMER_START = 0x1060930E;
    static final int STUB_EVT_WAIT = 0x101F4E50;
    static final int STUB_EVT_ACK = 0x101F4E30;
    static final int STUB_EVT_SEND = 0x101F4E18;
    static final int STUB_KEY_READ = 0x1060BB08;
    static final int STUB_KEY_VAL = 0x1060BB02;
    static final int STUB_KEY_CLR = 0x1060BB0E;
    static final int STUB_KEY_SET1 = 0x1060BB1C;
    static final int STUB_KEY_SET0 = 0x1060BB28;
    static final int STUB_PAUSE_WAIT = 0x106095D8;
    static final int STUB_AUTORUN_WAIT_FN = 0x1060A7A6;
    static final int STUB_DISPLAY_INIT = 0x10609D18;
    static final int STUB_SHOW_TIME = 0x1060934A;
    static final int STUB_FSEARCH = 0x1060982E;

    static class StubEnv {
        List<String> prints = new ArrayList<>();
        StringBuilder chkdat = new StringBuilder();
        List<String> events = new ArrayList<>();
        List<Integer> errors = new ArrayList<>();
        int lineSteps = 0;
        boolean finished = false;
        boolean trace = false;
        int waitCalls = 0;
    }

    static String readCString(DebuggableMemory mem, int addr) {
        if (addr == 0) return "";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 256; i++) {
            int b = mem.loadUnsigned8(addr + i);
            if (b == 0) break;
            sb.append((char) b);
        }
        return sb.toString();
    }

    static DebuggableMemory createMemory(File image) throws Exception {
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, 0x10000000, false);
        mem.map(0xC0000000, 0x01000000, true, true, false);
        mem.setLogMemoryMessages(false);
        return mem;
    }

    static void dumpTables(File image) throws Exception {
        byte[] d = Files.readAllBytes(image.toPath());
        int base = 0x10000000;
        System.out.printf("# K-5 IIs 1.07 AUTORUN.541 built-in keyword table @ 0x%08X (jump table @ 0x%08X)%n",
                KW_TABLE, KW_JUMP_TABLE);
        System.out.printf("# Note: no external camera-command table exists; unrecognized lines return id=0x1A and are skipped.%n");
        for (int i = 0; i < KW_COUNT; i++) {
            int ko = (KW_TABLE - base) + i * KW_STRIDE;
            int end = ko;
            while (end < ko + KW_STRIDE && d[end] != 0) end++;
            String kw = new String(d, ko, end - ko, StandardCharsets.US_ASCII);
            int jo = (KW_JUMP_TABLE - base) + i * 4;
            int target = ((d[jo] & 0xFF) << 24) | ((d[jo + 1] & 0xFF) << 16)
                    | ((d[jo + 2] & 0xFF) << 8) | (d[jo + 3] & 0xFF);
            System.out.printf("KW  %02d (0x%02X)  %-10s -> 0x%08X%n", i, i, kw, target);
        }
        System.out.printf("# Error table @ 0x%08X (base error code 0x80)%n", ERR_JUMP_TABLE);
        String[] errNames = {
                "Command Error", "Command Not Support", "Command is Rejected", "Illegal Parameter",
                "Unknown Error", "Unknown Error", "Unknown Error", "Unknown Error",
                "Unknown Error", "Unknown Error", "Unknown Error", "Unknown Error",
                "Unknown Error", "Unknown Error", "Unknown Error", "Unknown Error",
                "Syntax Error", "Data Over Flow"
        };
        for (int i = 0; i < ERR_COUNT; i++) {
            int jo = (ERR_JUMP_TABLE - base) + i * 4;
            int target = ((d[jo] & 0xFF) << 24) | ((d[jo + 1] & 0xFF) << 16)
                    | ((d[jo + 2] & 0xFF) << 8) | (d[jo + 3] & 0xFF);
            if (i <= 3 || i >= 16) {
                System.out.printf("ERR 0x%02X  %-22s -> 0x%08X%n", 0x80 + i, errNames[i], target);
            }
        }
    }

    static boolean handleStub(int pc, FrCPUState cpu, DebuggableMemory mem, StubEnv env) {
        if (pc == STUB_DISPLAY_LINE) {
            int row = cpu.getReg(5);
            String txt = readCString(mem, cpu.getReg(7));
            env.prints.add(String.format("row%d:%s", row, txt));
            if (env.trace) System.err.printf("  PRINT row=%d %s%n", row, txt);
            return true;
        }
        if (pc == STUB_APPEND_CHKDAT) {
            String txt = readCString(mem, cpu.getReg(5));
            env.chkdat.append(txt);
            if (env.trace) System.err.printf("  FILEOUT %s", txt);
            cpu.setReg(4, 1);
            return true;
        }
        if (pc == STUB_CLEAR_CHKDAT) {
            env.chkdat.setLength(0);
            env.events.add("CLEAR_CHKDAT");
            return true;
        }
        if (pc == STUB_SLEEP_MS) {
            int ms = cpu.getReg(4);
            env.events.add("SLEEP(" + ms + ")");
            return true;
        }
        if (pc == STUB_WAIT_KEY) {
            env.waitCalls++;
            env.events.add("TIMERON(" + cpu.getReg(5) + ")");
            return true;
        }
        if (pc == STUB_TIMER_STOP) {
            env.events.add("TIMEROFF");
            return true;
        }
        if (pc == STUB_SHOW_ERR) {
            int code = cpu.getReg(5);
            env.errors.add(code);
            env.events.add(String.format("ERR(0x%02X)", code));
            if (env.trace) System.err.printf("  ERROR 0x%02X%n", code);
            return true;
        }
        if (pc == STUB_PAUSE_WAIT) {
            env.events.add("PAUSE");
            cpu.setReg(4, 1);
            return true;
        }
        if (pc == STUB_FSEARCH) {
            env.events.add("FSEARCH");
            cpu.setReg(4, 1);
            return true;
        }
        if (pc == STUB_AUTORUN_WAIT_FN) {
            env.events.add("WAIT(" + cpu.getReg(5) + ")");
            return true;
        }
        if (pc == STUB_CLEAR_ALL || pc == STUB_CLEAR_SCREEN || pc == STUB_UI_CLEAR) {
            env.events.add("ALLCLR");
            return true;
        }
        if (pc == STUB_KEY_CHECK) {
            return true;
        }
        return false;
    }

    static long callFn(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, StubEnv env,
                       int fn, int r4, int r5, int r6, long budget) throws Exception {
        cpu.setReg(4, r4);
        cpu.setReg(5, r5);
        cpu.setReg(6, r6);
        cpu.setReg(FrCPUState.SP, STK);
        cpu.setReg(FrCPUState.RP, RET);
        cpu.pc = fn;
        long steps = 0;
        while (cpu.pc != RET && steps < budget) {
            if (handleStub(cpu.pc, cpu, mem, env)) {
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != RET) {
            throw new RuntimeException(String.format("step limit in 0x%08X at pc=0x%08X", fn, cpu.pc));
        }
        return steps;
    }

    static class RunResult {
        boolean ok;
        String err = "";
        int lineSteps;
        long insnSteps;
        List<String> prints = new ArrayList<>();
        String chkdat = "";
        List<String> events = new ArrayList<>();
        List<Integer> errors = new ArrayList<>();
    }

    static RunResult runScript(File image, byte[] scriptBytes, boolean trace) throws Exception {
        DebuggableMemory mem = createMemory(image);
        for (int i = 0; i < 0x100; i++) mem.store8(AUTOTEST_OBJ + i, 0);
        for (int i = 0; i < 0x1000; i++) mem.store8(AUTORUN_OBJ + i, 0);
        for (int i = 0; i < 0x200; i++) mem.store8(CHKDAT_OBJ + i, 0);
        for (int i = 0; i < 0x200; i++) mem.store8(KEYWATCH_OBJ + i, 0);

        // Wire AutoTest fields used by 0x106094C8 and built-in keyword handlers.
        mem.store32(AUTOTEST_OBJ + 0x5C, KEYWATCH_OBJ);
        mem.store32(AUTOTEST_OBJ + 0x60, AUTORUN_OBJ);
        mem.store32(AUTOTEST_OBJ + 0x64, CHKDAT_OBJ);
        mem.store32(AUTOTEST_OBJ + 0x70, SCRIPT_BUF);
        // Autorun object holds back-pointer to AutoTest at +0x04 (used by PRINT/ERROR).
        mem.store32(AUTORUN_OBJ + 0x04, AUTOTEST_OBJ);
        // Label table at AUTORUN_OBJ + 0xA0 is terminated by -1 (set by Autorun_ctor).
        mem.store32(AUTORUN_OBJ + 0xA0, -1);

        int len = Math.min(scriptBytes.length, MAX_SCRIPT);
        for (int i = 0; i < len; i++) {
            mem.store8(SCRIPT_BUF + i, scriptBytes[i] & 0xFF);
        }
        mem.store8(SCRIPT_BUF + len, 0);

        FrCPUState cpu = new FrCPUState(AUTORUN_SET_BUF);
        Platform platform = new Platform(new MasterClock());
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);

        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        StubEnv env = new StubEnv();
        env.trace = trace;
        RunResult res = new RunResult();
        try {
            long total = 0;
            total += callFn(emu, cpu, mem, env, AUTORUN_SET_BUF, AUTORUN_OBJ, SCRIPT_BUF, len, 50_000);
            total += callFn(emu, cpu, mem, env, AUTORUN_PREPROC1, AUTORUN_OBJ, 0, 0, 500_000);
            total += callFn(emu, cpu, mem, env, AUTORUN_PREPROC2, AUTORUN_OBJ, 0, 0, 500_000);
            total += callFn(emu, cpu, mem, env, AUTORUN_START, AUTORUN_OBJ, 0, 0, 50_000);

            int maxLines = 500;
            while (res.lineSteps < maxLines && total < MAX_STEPS) {
                long s = callFn(emu, cpu, mem, env, AUTOTEST_STEP, AUTOTEST_OBJ, 0, 0, 200_000);
                total += s;
                res.lineSteps++;
                int cont = cpu.getReg(4);
                if (trace) System.err.printf("  step %d -> cont=%d (steps=%d)%n", res.lineSteps, cont, s);
                if (cont == 0) {
                    env.finished = true;
                    break;
                }
            }
            res.insnSteps = total;
            res.ok = env.finished && env.errors.isEmpty();
            if (!env.finished && res.err.isEmpty()) res.err = "max line steps reached";
        } catch (Exception e) {
            res.err = String.format("at pc=0x%08X: %s", cpu.pc, e.getCause() != null ? e.getCause() : e);
        }
        res.prints = env.prints;
        res.chkdat = env.chkdat.toString();
        res.events = env.events;
        res.errors = env.errors;
        return res;
    }

    static void printResult(RunResult res) {
        System.out.printf("%s lines=%d insns=%d errors=%s %s%n",
                res.ok ? "OK " : "ERR", res.lineSteps, res.insnSteps, res.errors, res.err);
        if (!res.prints.isEmpty()) {
            System.out.println("  prints: " + String.join(" | ", res.prints));
        }
        if (!res.chkdat.isEmpty()) {
            System.out.println("  chkdat: " + res.chkdat.replace("\r\n", "\\r\\n"));
        }
        if (!res.events.isEmpty()) {
            System.out.println("  events: " + String.join(", ", res.events));
        }
    }

    static void probeAll(File image) throws Exception {
        String[][] cases = {
                {"hello", "ALLCLR\r\nPRINT \"K-5 IIs AUTORUN OK\"\r\nFILEOUT \"K-5 IIs AUTORUN OK\"\r\nEND\r\n"},
                {"comment_case", "// comment line\r\nprint \"LOWER OK\"\r\nEND\r\n"},
                {"cls_missing", "CLS\r\nEND\r\n"},
                {"vars_arith", "A=10\r\nA+=5\r\nPRINT \"%d\",A\r\nFILEOUT \"%d\",A\r\nEND\r\n"},
                {"if_goto", "A=1\r\nIFGOTO A==1 DONE\r\nPRINT \"BAD\"\r\nDONE:\r\nPRINT \"BRANCH OK\"\r\nEND\r\n"},
                {"gosub", "GOSUB SUB1\r\nEND\r\nSUB1:\r\nPRINT \"SUB OK\"\r\nRETURN\r\n"},
                {"unknown_cmd", "NO_SUCH_CMD\r\nPRINT \"AFTER UNKNOWN\"\r\nEND\r\n"},
                {"exit_kw", "PRINT \"EXIT TEST\"\r\nEXIT\r\nPRINT \"UNREACHABLE\"\r\n"},
                {"wait_timer", "TIMERON 1\r\nWAIT 100\r\nTIMEROFF\r\nEND\r\n"},
        };
        System.out.println("# K-5 IIs 1.07 AUTORUN.541 FrEmulator probe");
        for (String[] tc : cases) {
            RunResult r = runScript(image, tc[1].getBytes(StandardCharsets.US_ASCII), false);
            System.out.printf("CASE %-14s %s lines=%d errors=%s prints=%s chkdat=%s events=%s%n",
                    tc[0], r.ok ? "OK " : "ERR", r.lineSteps, r.errors,
                    r.prints, r.chkdat.replace("\r\n", "\\r\\n"), r.events);
        }
    }

    static int runHandshakeCase(File image, int mode2, int mode0) throws Exception {
        final int SLOT20_DISPATCH = 0x105E101C;
        final int STATE_GET = 0x1049E2F8;
        final int SETTINGS_TX_BEGIN = 0x1048D0B8;
        final int SETTINGS_TX_COMMIT = 0x1048D0DC;
        final int SETTINGS_SET = 0x1048E586;
        final int HANDLER_OBJ = 0xC0F04000;
        final int REQ_OBJ = 0xC0F04200;
        final int BUF_OBJ = 0xC0F05000;
        final int MGR_OBJ = 0xC0F06000;
        final int SETTINGS_OBJ = 0xC0F07000;

        DebuggableMemory mem = createMemory(image);
        mem.store32(HANDLER_OBJ + 0x08, SETTINGS_OBJ);
        mem.store32(HANDLER_OBJ + 0x10, MGR_OBJ);
        // Packet header bytes read by 0x105E101C / 0x105E1590 / 0x105CD3CA:
        //   buf+0x858 = group (0x20), buf+0x859 = cmd (0x08)
        //   buf+0x08 + 0*4 = param_id (0x191), buf+0x08 + 1*4 = value (0)
        mem.store8(BUF_OBJ + 0x858, 0x20);
        mem.store8(BUF_OBJ + 0x859, 0x08);
        mem.store32(BUF_OBJ + 0x08, 0x0191);
        mem.store32(BUF_OBJ + 0x0C, 0x0000);

        FrCPUState cpu = new FrCPUState();
        cpu.clear();
        cpu.pc = SLOT20_DISPATCH;
        cpu.setReg(15, STK);
        cpu.setReg(14, STK);
        cpu.setReg(FrCPUState.RP, RET);
        cpu.setReg(4, HANDLER_OBJ);
        cpu.setReg(5, REQ_OBJ);
        cpu.setReg(6, BUF_OBJ);

        MasterClock clock = new MasterClock();
        Platform platform = new Platform(clock);
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        FrInterruptController ic = new FrInterruptController(platform);
        platform.setInterruptController(ic);

        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContext(mem, cpu, ic);

        int writtenParam = -1;
        int writtenVal = -1;
        long steps = 0;
        while (cpu.pc != RET && steps < 50_000) {
            int pc = cpu.pc;
            if (pc == STATE_GET) {
                int sel = cpu.getReg(5);
                cpu.setReg(4, sel == 2 ? mode2 : (sel == 0 ? mode0 : 0));
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == SETTINGS_TX_BEGIN || pc == SETTINGS_TX_COMMIT) {
                cpu.setReg(4, 0);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            if (pc == SETTINGS_SET) {
                writtenParam = cpu.getReg(5);
                writtenVal = cpu.getReg(6);
                cpu.setReg(4, 1);
                cpu.pc = cpu.getReg(FrCPUState.RP);
                continue;
            }
            emu.onClockTick();
            steps++;
        }
        int rc = cpu.getReg(4);
        String msg = switch (rc) {
            case 0x00 -> "OK";
            case 0x81 -> "Command Not Support";
            case 0x82 -> "Command is Rejected";
            case 0x83 -> "Illegal Parameter";
            case 0x84 -> "State Not Allowed (outer gate)";
            default -> "other";
        };
        System.out.printf("HANDSHAKE mode2=%d mode0=%d -> rc=0x%02X (%s) written=(0x%X,%d) steps=%d%n",
                mode2, mode0, rc, msg, writtenParam < 0 ? 0 : writtenParam, writtenVal, steps);
        return rc;
    }

    static void probeHandshake(File image) throws Exception {
        System.out.println("# K-5 IIs 1.07 AUTORUN.541 pre-script handshake (0x105E101C -> 0x105E3206) probe");
        int[][] cases = {
                {0, 0}, // outer gate fails -> 0x84
                {2, 0}, // outer gate passes, inner gate fails -> 0x82 (Command is Rejected!)
                {2, 2}, // outer gate passes, inner gate fails -> 0x82
                {2, 1}, // both gates pass -> 0x00 (writes param 0x191 = 0)
                {3, 1}, // both gates pass -> 0x00 (writes param 0x191 = 0)
        };
        int[] expected = {0x84, 0x82, 0x82, 0x00, 0x00};
        for (int i = 0; i < cases.length; i++) {
            int rc = runHandshakeCase(image, cases[i][0], cases[i][1]);
            if (rc != expected[i]) {
                throw new IllegalStateException(String.format(
                        "unexpected rc=0x%02X for mode2=%d mode0=%d (expected 0x%02X)",
                        rc, cases[i][0], cases[i][1], expected[i]));
            }
        }
        System.out.println("PASS: handshake gate matrix verified in FrEmulator.");
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println("usage: K5AutorunHarness <fw_dec.bin> --dump-tables | --probe-all | --probe-handshake | --run ARG");
            System.exit(2);
        }
        File image = new File(args[0]);
        String mode = args[1];
        if ("--dump-tables".equals(mode)) {
            dumpTables(image);
            return;
        }
        if ("--probe-all".equals(mode)) {
            probeAll(image);
            return;
        }
        if ("--probe-handshake".equals(mode)) {
            probeHandshake(image);
            return;
        }
        if ("--run".equals(mode) || "--run-trace".equals(mode)) {
            Path p = Path.of(args[2]);
            byte[] data = Files.exists(p) ? Files.readAllBytes(p) : args[2].getBytes(StandardCharsets.US_ASCII);
            RunResult res = runScript(image, data, "--run-trace".equals(mode));
            printResult(res);
            if (!res.ok) System.exit(1);
            return;
        }
        throw new IllegalArgumentException("unknown mode: " + mode);
    }
}
