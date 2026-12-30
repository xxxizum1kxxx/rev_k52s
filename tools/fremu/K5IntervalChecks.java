import com.nikonhacker.emu.memory.DebuggableMemory;

/** Scheduled FR80 menu -> 05 -> Body timer IRQ 29 -> 42 -> FR80 progress.
 * The clock samples, timer edges, UI entry and report triggers are supplied.
 * Neither advancing wall time nor an actual shutter release is simulated. */
final class K5IntervalChecks {
    private static final int TASK = 46, CLOCK = K5Rtos.CLOCK, DAY = 86400;
    private static final int TARGET = 12 * 3600 + 34 * 60;
    private final K5CpuComChecks rt;
    private final K5BodyLink body;
    private final DebuggableMemory mem;
    private final int camera, control, startupStore, startupOptions, cameraStore;
    private int interrupts, reports, runs;

    K5IntervalChecks(K5CpuComChecks rt, K5BodyLink body, int camera, int control, int store, int options) {
        this.rt = rt;
        this.body = body;
        mem = rt.mem;
        this.camera = camera;
        this.control = control;
        startupStore = store;
        startupOptions = options;
        cameraStore = rt.word(camera + 0x10);
    }

    private static void expect(String field, int got, int want) { K5StillChecks.expect(field, got, want); }
    private int b(int addr) { return body.mem.loadUnsigned8(addr); }
    private int count() { return body.mem.loadUnsigned16(0x340DC); }
    private int steps() { return body.mem.load32(0x340D0); }

    private long clock() {
        return (long) rt.word(CLOCK) << 32 | Integer.toUnsignedLong(rt.word(CLOCK + 4));
    }

    private void clock(long ms) {
        mem.store32(CLOCK, (int) (ms >>> 32));
        mem.store32(CLOCK + 4, (int) ms);
    }

    private static void checkTime(DebuggableMemory m, int p, int seconds) {
        expect("seconds", m.loadUnsigned8(p), seconds % 60);
        expect("minutes", m.loadUnsigned8(p + 1), seconds / 60 % 60);
        expect("hours", m.loadUnsigned8(p + 2), seconds / 3600);
    }

    private void fields(int dest, int enabled, int mode, int period, int n, int wait) {
        expect("enabled", rt.u8(dest + 0x21), enabled);
        expect("start mode", rt.u8(dest + 0x22), mode);
        checkTime(mem, dest + 0x23, period);
        expect("count high", rt.u8(dest + 0x26), n >>> 8);
        expect("count low", rt.u8(dest + 0x27), n & 255);
        checkTime(mem, dest + 0x28, wait);
    }

    private void calendar() throws Exception {
        var frame = rt.new TaskFrame(0x1C0);
        int dest = frame.scratch + 0x24, date = dest + 0x120;
        int calendar = rt.word(rt.call(0x104A8A1E) + 4);
        long saved = clock();
        expect("independent settings", cameraStore == startupStore ? 1 : 0, 0);
        expect("same shared backing", rt.word(cameraStore + 12), rt.word(startupStore + 12));
        rt.call(0x104F8EF8, camera, 23, 58, 59);
        rt.call(0x104F8FE6, camera, 999);
        expect("menu count", rt.call(0x104F9018, camera), 999);
        expect("stale profile", rt.call(0x1048E68A, startupStore, 0x107, 0xFF), 2);
        expect("copies differ", rt.call(0x1048D0B8, startupStore), 1);
        int cases = 0;
        for (int mode : new int[]{0, 1}) {
            rt.call(0x104F8EE4, camera, mode);
            for (int sec : new int[]{0, 37}) {
                rt.call(0x104FBE76, camera, 0x108, sec);
                rt.call(0x104F8F78, camera, 12, 34);
                rt.call(0x1048D0DC, startupStore);
                expect("copies refreshed", rt.call(0x1048D0B8, startupStore), 0);
                // In the boot fixture the calendar at kernel time 0 is 06:00:00.
                long match = (TARGET + sec - 6 * 3600) * 1000L;
                for (long ms : new long[]{0, 1, 999, match - 1, match, match + 999, match + 1000,
                        64_799_999, 64_800_000, 86_400_000, 0x7FFFFFFFL, 0x80000000L, 0xFFFFFFFFL,
                        0x100000000L, 0x100000001L, saved, 600L * DAY * 1000 + match}) {
                    clock(ms);
                    int now = (int) ((ms / 1000 + 6 * 3600) % DAY);
                    rt.call(0x104A810C, calendar, date);
                    expect("clock hours", rt.call(0x10481692, date), now / 3600);
                    expect("clock minutes", rt.call(0x10481698, date), now / 60 % 60);
                    expect("clock seconds", rt.call(0x1048169E, date), now % 60);
                    int wait = Math.floorMod(TARGET + sec - now - 1, DAY) + 1;
                    rt.call(0x104BA894, control, startupStore, startupOptions, 0, dest, 1);
                    fields(dest, 0, mode, 23 * 3600 + 58 * 60 + 59, 999, wait);
                    cases++;
                }
            }
        }
        expect("calendar cases", cases, 68);
        clock(saved);
        rt.call(0x104FBE76, camera, 0x108, 0);
        frame.restore();
    }

    // Commit through the real menu exit handlers. Each stops at its first
    // redraw, except the mode selector which simply returns.
    private void edit(int entry, int redraw, int mode, int period, int n) throws Exception {
        var frame = rt.new TaskFrame(0xE0);
        int menu = frame.scratch;
        mem.store32(menu + 0x54, camera);
        mem.store8(menu + 0xC8, mode);
        mem.store8(menu + 0xCB, period / 3600);
        mem.store8(menu + 0xCC, period / 60 % 60);
        mem.store8(menu + 0xCD, period % 60);
        mem.store16(menu + 0xCE, n % 10);
        mem.store16(menu + 0xD0, n / 10 % 10);
        mem.store16(menu + 0xD2, n / 100);
        mem.store8(menu + 0xD4, mode);
        mem.store8(menu + 0xD5, 12);
        mem.store8(menu + 0xD6, 34);
        frame.enter(entry, menu, 5);
        rt.runTo(redraw, TASK, 100_000);
        frame.restore();
    }

    private K5CpuComChecks.TaskFrame startEvent(int blocked) throws Exception {
        var frame = rt.new TaskFrame(0x140);
        int menu = frame.scratch, view = menu + 0xE0, table = menu + 0x100;
        mem.store32(menu + 0x54, camera);
        mem.store32(menu + 0x64, view);
        mem.store32(view, table);
        mem.store32(table + 0x2C, 0x103911E0); // RET in ROM for the initial view callback.
        mem.store32(menu + 0x90, 0x014E0019);
        mem.store8(menu + 0xD7, blocked);
        frame.enter(0x103905C0, menu, 5);
        return frame;
    }

    private void start(int mode, int wait, int period, int n) throws Exception {
        edit(0x10391A64, K5Rtos.RETURN, mode, period, n);
        edit(0x10391940, 0x103915BC, mode, period, n);
        edit(0x103919CC, 0x10391554, mode, period, n);
        edit(0x10391AA0, 0x10391684, mode, period, n);
        var blocked = startEvent(1);
        rt.runTo(0x10390944, TASK, 10_000);
        expect("blocked event", rt.r(10), 0xAB);
        expect("still disabled", rt.call(0x104F8EB6, camera), 0);
        blocked.restore();

        var frame = startEvent(0);
        long saved = clock();
        clock(1000L * Math.floorMod(TARGET - wait - 6 * 3600, DAY));
        rt.runTo(0x104FA23E, TASK, 100_000);
        expect("profile owner", rt.r(4), camera);
        rt.runTo(0x104BB45E, TASK, 250_000);
        expect("profile controller", rt.r(4), control);
        expect("profile from menu", rt.r(5), cameraStore);
        expect("options from menu", rt.r(6), rt.word(camera + 0x28));
        rt.runTo(0x1049E88C, TASK, 250_000);
        fields(rt.r(6), 1, mode, period, n, wait);
        clock(saved);
        rt.transferSettings(body);
        expect("enabled on Body", b(0x34590), 1);
        expect("mode on Body", b(0x34591), mode);
        checkTime(body.mem, 0x34592, period);
        expect("configured on Body", body.mem.loadUnsigned16(0x34596), n);
        checkTime(body.mem, 0x34598, wait);
        expect("not yet armed", count(), 0);
        body.applyInterval();
        expect("armed count", count(), n);
        expect("scheduled enable bit", b(0x51A) & 0x80, mode == 0 ? 0x80 : 0);
        rt.runTo(0x10390944, TASK, 2_000_000);
        expect("active event", rt.r(10), 0x1E);
        expect("enabled setting", rt.call(0x104F8EB6, camera), 1);
        expect("menu delay elapsed", clock() - saved >= 150 ? 1 : 0, 1);
        frame.restore();
        runs++;
    }

    private void progress(int configured, int left) throws Exception {
        expect("remaining on Body", count(), left);
        expect("remaining on wire", rt.intervalReport(body), left);
        var frame = rt.new TaskFrame();
        mem.store32(frame.scratch + 0x54, camera);
        expect("remaining on FR80", rt.call(0x104F904C, camera), left);
        expect("original count", rt.call(0x104F9018, camera), configured);
        expect("progress", rt.call(0x1038D1A0, frame.scratch), left != configured ? 1 : 0);
        expect("finished", rt.call(0x1038D1CE, frame.scratch), left == 0 ? 1 : 0);
        frame.restore();
        reports++;
    }

    private void cancel() throws Exception {
        rt.cancelInterval(body);
        body.applyInterval();
        expect("stopped", b(0x34590), 0);
        expect("no pending stages", steps(), 0);
        expect("no active count", count(), 0);
        expect("timer stopped", b(0x51A) & 0x83, 0);
    }

    private void tick(int stages, int left, int value) throws Exception {
        body.intervalTick();
        interrupts++;
        expect("stages", steps(), stages);
        expect("remaining", count(), left);
        expect("timer reload", b(0x519), value);
        expect("timer running", b(0x51A) & 0x82, left == 0 ? 0 : 0x82);
    }

    void verify() throws Exception {
        calendar();
        start(0, 1, 5, 999);
        progress(999, 999);
        expect("one second", b(0x519), 2);
        for (int n = 998; n >= 0; n--) {
            tick(n == 0 ? 0 : 1, n, n == 0 ? 0 : 18 + (n & 1));
            if (n == 998 || n == 256 || n == 255 || n == 1 || n == 0) progress(999, n);
        }
        cancel();

        start(0, 72, 13, 4);
        expect("initial stages", steps(), 3);
        tick(2, 4, 1);
        tick(1, 4, 33);
        for (int n = 3; n > 0; n--) {
            tick(2, n, 1);
            tick(1, n, 41 - (n & 1));
            progress(4, n);
        }
        tick(0, 0, 0);
        progress(4, 0);
        cancel();

        start(0, DAY, 1, 1);
        expect("24 hours", steps(), 1441);
        for (int n = 1440; n >= 0; n--) {
            body.intervalTick();
            interrupts++;
            expect("day stages", steps(), n);
            expect("day count", count(), n == 0 ? 0 : 1);
        }
        progress(1, 0);
        cancel();

        start(1, 1, 72, 2);
        expect("uses period for immediate mode", steps(), 3);
        progress(2, 2);
        cancel();
        progress(2, 0);
        body.verify(8 + 7 * runs, 6 + 6 * runs);
        expect("hardware edges", interrupts, 2449);
        expect("reports", reports, 13);
        System.out.println("Interval: 68 clock cases, 4 menu starts, 2449 timer IRQs, 13 count reports [PASS]");
    }
}
