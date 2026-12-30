import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Isolated Body FR interval timer, with plain RAM in place of the peripheral.
 * No timer advances on its own, and no shutter is connected. */
final class K5IntervalTimerChecks {
    private static final int STATE = 0x34092, AUX = 0x342E8, INPUT = 0x34590;
    private static final int MODE = 0x340BB, STEPS = 0x340D0, COUNT = 0x340DC;
    private static final int RELOAD = 0x519, CONTROL = 0x51A;
    private final K5StillChecks body;
    private final DebuggableMemory mem;

    K5IntervalTimerChecks(K5StillChecks body) {
        this.body = body;
        mem = body.mem;
    }

    private int u8(int p) { return mem.loadUnsigned8(p); }
    private int u16(int p) { return mem.loadUnsigned16(p); }
    private static void expect(String field, int got, int want) { K5StillChecks.expect(field, got, want); }

    private int run(int pc) throws Exception {
        body.start(pc);
        body.cpu.setReg(FrCPUState.SP, 0x3FFF0);
        body.until(K5StillChecks.RETURN);
        return body.cpu.getReg(4);
    }

    private void hms(int addr, int seconds) {
        mem.store8(addr, seconds % 60);
        mem.store8(addr + 1, seconds / 60 % 60);
        mem.store8(addr + 2, seconds / 3600);
    }

    private void inputs(int mode, int t) {
        mem.store8(INPUT, 1);
        mem.store8(INPUT + 1, mode);
        hms(INPUT + 2, mode == 1 ? t : 12345);
        hms(INPUT + 8, mode == 0 ? t : 54321);
        mem.store16(STATE, 0);
        mem.store16(AUX, 0);
    }

    // Independently express the decomposition in elapsed seconds. Firmware
    // subtracts only in the seconds byte, borrowing a minute where necessary.
    private record Plan(int steps, int value, int residual, int flags) {
        static Plan of(int t, boolean active) {
            int left = Math.max(0, t - (active ? 12 : 11));
            if (left == 0) return new Plan(1, Math.max(1, t), 0, t == 0 ? 4 : 0);
            if (left < 60) return new Plan(2, left, left, 0x10);
            return new Plan(1 + (left + 59) / 60, 60, left % 60, left % 60 == 0 ? 0 : 2);
        }

        boolean fast() { return steps == 1 && value <= 12; }
        int reload() { return fast() ? 4 * value - 2 : value; }
        int selector() { return fast() ? 1 : 3; }
    }

    private void decompose() throws Exception {
        int cases = 0;
        for (int active = 0; active <= 1; active++) {
            for (int t = 0; t <= 86400; t++) {
                // Alternate the two time sources. Bit 0 exercises the extra
                // short-delay flag without changing the arithmetic.
                int mode = t & 1, bit = (t >>> 1) & 1;
                inputs(mode, t);
                int initial = (active << 2) | bit;
                mem.store8(STATE, initial);
                mem.store8(MODE, mode);
                mem.store8(MODE + 1, 0xA5);
                Plan plan = Plan.of(t, active == 1);
                int result = run(0xACBEC);
                expect("initial value", result, plan.value);
                expect("stages", mem.load32(STEPS), plan.steps);
                expect("stage scratch", u16(0x3F028), plan.steps);
                expect("residual seconds", u8(0x3F02A), plan.residual);
                expect("reset", u8(MODE + 1), 0);
                expect("state", u8(STATE), initial | (plan.fast() ? 0x92 | (bit << 6) : 0));
                expect("phase", u8(STATE + 1), plan.flags);
                expect("auxiliary", u16(AUX), plan.fast() ? (bit << 8) | 0x10 : 0);
                cases++;
            }
        }
        expect("interval plans", cases, 172802);
    }

    private void arm() throws Exception {
        int cases = 0;
        for (int mode : new int[]{0, 1}) {
            for (int t : new int[]{0, 1, 2, 10, 11, 12, 13, 59, 60, 61, 70, 71, 72, 130, 131, 132, 3599, 3600, 86399, 86400}) {
                Plan plan = Plan.of(t, false);
                // The menu restricts the count. The Body copy itself is a halfword.
                for (int n : new int[]{0, 1, 2, 255, 256, 999, 1000, 65535}) {
                    inputs(mode, t);
                    mem.store16(INPUT + 6, n);
                    mem.store8(CONTROL, 1);
                    run(0xAC3EA);
                    expect("active mode", u8(MODE), mode);
                    expect("stages at arm", mem.load32(STEPS), plan.steps);
                    expect("active count", u16(COUNT), n);
                    expect("armed flags", u8(STATE), (plan.fast() ? 0x90 : 0) | (mode == 1 ? 6 : 12));
                    expect("phase", u8(STATE + 1), plan.flags);
                    expect("reload", u8(RELOAD), plan.reload());
                    int selector = plan.selector() << 2;
                    expect("timer control", u8(CONTROL), selector | 2 | (mode == 1 ? 0 : 0x80));
                    mem.store16(INPUT + 6, n ^ 0xFFFF);
                    run(0xAC3EA);
                    expect("no duplicate start", u16(COUNT), n);
                    mem.store8(INPUT, 0);
                    run(0xAC3EA);
                    expect("cancel count", u16(COUNT), 0);
                    expect("cancel stages", mem.load32(STEPS), 0);
                    expect("cancel flags", u16(STATE), 0);
                    expect("cancel reload", u8(RELOAD), 0);
                    expect("selector retained", u8(CONTROL), selector);
                    cases++;
                }
            }
        }
        expect("interval starts", cases, 320);
    }

    void verify() throws Exception {
        decompose();
        arm();
        System.out.println("Body interval: 172802 timer plans, 320 start/repeat/cancel cycles [PASS]");
    }
}
