import java.io.File;
import java.util.ArrayList;
import java.util.List;

/** Exercise the native 1.07 services on a private copy of the booted kernel. */
final class K5RtosChecks extends K5Rtos {
    private static final int OBJ = 0xC0A40000;
    private static final int OUT = OBJ + 0x100;
    private static final int CALLBACK = 0x10482250; // A single stock RET, used as a passive listener.
    private final List<Integer> alarms = new ArrayList<>();
    private final List<Integer> cycles = new ArrayList<>();
    private int tick;

    private K5RtosChecks(File image, Services services) throws Exception {
        super(image, services);
    }

    static void verify(File image) throws Exception {
        Services services = new Services();
        new K5RtosChecks(image, services).exercise();
        new K5ScheduledLensChecks(image, services).verify();
        services.verify();
    }

    private void exercise() throws Exception {
        boot();
        expect("task context", call(0x101F5750), 1);
        expect("self ID", call(0x101F5764), 1);
        trap(0x101F58D0, OUT);
        int[] config = {31, 0x7FFF, 100, 100, 140, 0, 60, 100, 0, 10, 10, 20, 40};
        for (int i = 0; i < config.length; i++) expect("ref_cfg", u16(OUT + i * 2), config[i]);
        trap(0x1048326A);
        expect("loc_cpu", cpu.getPS() & 0x10, 0);
        trap(0x104832B4);
        expect("unl_cpu", cpu.getPS() & 0x10, 0x10);
        checkTimers();
        checkSync();
        checkMemory();
        checkMessages();
        checkTasks();
        System.out.println("Kernel objects: flags, semaphores, mutexes, pools, mailboxes and priorities [PASS]");
    }

    // Enter at a stock LDI:32 #entry,R12 followed immediately by INT #0x40.
    private void trap(int site, int... args) throws Exception {
        expect("LDI:32 R12", u16(site - 6), 0x9F8C);
        expect("INT 40", u16(site), 0x1F40);
        expect("service result", invoke(site - 6, site + 2, args), 0);
    }

    @Override
    void observe(int pc, int from) {
        if (pc == CALLBACK) {
            expect("timer ISR context", cpu.getPS() & 0x20, 0);
            if (r(4) == OBJ) alarms.add(tick);
            else {
                expect("cyclic callback object", r(4), OBJ + 0x20);
                cycles.add(tick);
            }
        }
    }

    private void checkTimers() throws Exception {
        final int alarm = 0x6A010838, cyclic = 0x6A010BF8;
        int period = OBJ + 0x20;
        mem.store32(OBJ + 4, OUT);
        mem.store32(period + 8, OUT);
        mem.store32(OUT + 0x14, CALLBACK);
        expect("alarm create", call(0x101F4B40, OBJ), 1);
        expect("cyclic create", call(0x101F4C5C, period, 3), 1);
        expect("alarm trampoline", word(alarm + 16), 0x101F4BBC);
        expect("cyclic trampoline", word(cyclic + 20), 0x101F4D7C);
        expect("alarm start", call(0x101F4B78, OBJ, 1), 1);
        expect("alarm stop", call(0x101F4B9C, OBJ), 1);
        expect("unlinked", word(alarm), alarm);
        expect("alarm restart", call(0x101F4B78, OBJ, 2), 1);
        expect("cyclic start", call(0x101F4CBE, period, 0), 1);
        expect("timer queue", word(0x6A01422C), alarm);
        expect("second timer", word(alarm), cyclic);
        mem.store32(OUT + 0x40, 0x12);
        mem.store32(OUT + 0x44, -3);
        trap(0x104A896C, OUT + 0x40);
        for (tick = 1; tick <= 10; tick++) {
            interrupt(0x18);
            runTo(TASK_ENTRY, 10_000);
            expect("low clock word", word(CLOCK + 4), tick - 3);
            expect("high clock word", word(CLOCK), tick < 3 ? 0x12 : 0x13);
        }
        if (!alarms.equals(List.of(3)) || !cycles.equals(List.of(4, 7, 10))) {
            throw new AssertionError("Unexpected timer ticks " + alarms + " " + cycles);
        }
        trap(0x104A8992, OUT);
        expect("get_tim high", word(OUT), 0x13);
        expect("get_tim low", word(OUT + 4), 7);
        expect("cyclic stop", call(0x101F4D5C, period), 1);
        expect("change period", call(0x101F4CBE, period, 5), 1);
        expect("new period", word(cyclic + 16), 5);
        expect("cyclic stop", call(0x101F4D5C, period), 1);
        expect("no task created", u16(tcb(2)), 0xFFFE);
        System.out.println("INT 18: alarm [3], periodic [4, 7, 10], 64-bit clock rollover [PASS]");
    }

    private void checkSync() throws Exception {
        final int flag = OBJ + 0x30, sem = flag + 8, mutex = sem + 8;
        expect("flag create", call(0x101F4DDE, flag, 5), 1);
        expect("explicit flag", call(0x101F4EFC, flag + 4, 140, 3), 0);
        expect("flag set", call(0x101F4E18, flag, 0x12), 1);
        expect("flag clear", call(0x101F4E30, flag, 1), 1);
        expect("flag query", call(0x101F4DEA, flag, OUT), 1);
        expect("flag value", word(OUT), 0x16);
        expect("flag table", word(0x6A0119B8 + 8), 0x16);
        expect("explicit flag table", word(0x6A0119B8 + 139 * 12 + 8), 3);
        expect("wait any", call(0x101F4E50, flag, 0x82, OUT + 4, 0), 1);
        expect("wait all poll", call(0x101F4EA6, flag, 0x82, 0, 0), 0);
        expect("wait all", call(0x101F4EA6, flag, 0x14, OUT + 8, 0), 1);
        for (int i : new int[]{4, 8}) expect("reported bits", word(OUT + i), 0x16);

        expect("sem create", call(0x101F5678, sem, 1, 2), 1);
        expect("explicit sem", call(0x101F56F2, sem + 4, 100, 0, 1), 0);
        expect("sem take", call(0x101F56A0, sem, 0), 1);
        expect("empty sem", call(0x101F56A0, sem, 0), 0);
        expect("sem give", call(0x101F5688, sem), 1);
        expect("sem give", call(0x101F5688, sem), 1);
        expect("sem limit", call(0x101F5688, sem), 0);
        expect("sem count", call(0x101F56CE, sem), 2);
        expect("sem table", u16(0x6A012048 + 6), 2);
        expect("explicit sem limit", u16(0x6A012048 + 99 * 10 + 8), 1);

        expect("mutex create", call(0x101F5500, mutex, 1, 31), 1);
        expect("explicit mutex", call(0x101F553C, mutex + 4, 100, 1, 31), 0);
        expect("mutex lock", call(0x101F5510, mutex), 0);
        expect("owner", u16(0x6A011080 + 12), current());
        expect("nonrecursive lock", call(0x101F5510, mutex), -28);
        expect("mutex unlock", call(0x101F5524, mutex), 1);
        expect("unowned", u16(0x6A011080 + 12), 0);
    }

    private void checkMemory() throws Exception {
        // Eight descriptors are already instantiated during static initialization.
        final int pool = OBJ + 0x48, storage = OBJ + 0x4000;
        int table = 0x6A010E28 + 8 * 32;
        expect("unallocated pool", u16(table), 0xFFFE);
        mem.store32(pool, -1);
        expect("new pool", call(0x1055FDC2, pool, storage, 4096, 32), 1);
        expect("ninth pool", word(pool), 9);
        expect("unit size", word(table + 20), 32);
        expect("region", word(table + 24), storage);
        int available = call(0x1055FE88, pool);
        expect("available", available, 3616);
        int block = call(0x1055FE4E, pool, 33);
        expect("block", block, storage + available - 64);
        expect("rounded allocation", call(0x1055FE88, pool), available - 64);
        expect("oversize allocation", call(0x1055FE4E, pool, 4096), 0);
        expect("release", call(0x1055FE6C, pool, block), 1);
        expect("coalesced", call(0x1055FE88, pool), available);
        expect("delete", call(0x1055FE22, pool), 1);
        expect("released pool", u16(table), 0xFFFE);
    }

    private void checkMessages() throws Exception {
        int box = OBJ + 0x50;
        expect("mailbox create", call(0x101F5122, box, 0, 0, 0), 1);
        expect("explicit mailbox", call(0x101F5122, box + 4, 60, 0, 0), 0);
        expect("empty", call(0x101F50F2, box), 0);
        expect("send", call(0x101F4FB0, box, 0x01234567, 2), 1);
        int message = word(0x6A0115F8 + 8);
        expect("message priority", u16(message + 4), 2);
        expect("message bytes", word(message + 8), 0x67452301);
        expect("nonempty", call(0x101F50F2, box), 1);
        expect("poll", call(0x101F5092, box, OUT), 1);
        expect("payload", word(OUT), 0x01234567);
        expect("poll empty", call(0x101F5092, box, OUT), 0);
        expect("timed receive (poll)", call(0x101F5030, box, OUT, 0), 0);
        expect("cleared output", word(OUT), 0);
    }

    private void checkTasks() throws Exception {
        int task = OBJ + 0x60, stack = OBJ + 0x6000;
        expect("reject misaligned stack size", call(0x101F596A, task, 0, 15, stack, 99), -2);
        expect("auto task", call(0x101F596A, task, 0, 15, stack, 512), 2);
        expect("explicit task", call(0x101F596A, task + 20, 99, 15, stack + 512, 512), 0);
        expect("task trampoline", word(tcb(2) + 12), 0x101F5944);
        expect("task object", word(tcb(2) + 64), task);
        expect("explicit task stack", word(tcb(99) + 16), stack + 512);
        expect("guard", word(stack), 0x5AA55AA5);
        trap(0x101F5904, 2, OUT);
        expect("dormant", u16(OUT), 0x10);
        expect("stack base", word(OUT + 32), stack);
        trap(0x104C2572, 0, OUT);
        expect("self priority", u16(OUT), 1);
        trap(0x104C2588, 0, 9);
        expect("changed priority", u16(tcb(1) + 0x18), 9);
        trap(0x104C2572, 0, OUT);
        expect("read changed priority", u16(OUT), 9);
        trap(0x104C2588, 0, 1);
        expect("restored priority", u16(tcb(1) + 0x18), 1);
        expect("start task", call(0x101F5844, task), 1);
        expect("start explicit", call(0x101F5844, task + 20), 1);
        expect("priority 15 ready queue", word(0x6A014240 + 14 * 4), 0x00020063);
        trap(0x10514DCE, 15);
        expect("ready queue rotated", word(0x6A014240 + 14 * 4), 0x00630002);
    }
}
