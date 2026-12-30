import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.BufferedReader;
import java.io.File;

/** Trace the native boot tasks, then enqueue one synthetic still job before task 1 exits. */
final class K5ScheduledLensChecks extends K5ImageRtos {
    private static final int APP_EXIT = 0x10481D52;
    private static final int FIRST_SD_RESET_POLL = 0x104A3C18;
    private final Task[] tasks = new Task[62];
    private final int[] objects = new int[tasks.length];
    private final int[] starts = new int[tasks.length];
    private final int[] entries = new int[tasks.length];
    private int creates, alarms, cycles, sramAllocations;

    private record Task(int createRp, int startRp, int priority, int size, int table, int delta,
                        int entry, int box, int dispatchDelta, int handler) {
        static Task from(String[] v) {
            boolean mailbox = v[7].equals("101f523e");
            return new Task(hex(v[1]), hex(v[2]), Integer.parseInt(v[3]), Integer.parseInt(v[4]),
                    hex(v[5]), Integer.parseInt(v[6]), hex(v[7]), mailbox ? Integer.parseInt(v[8]) : 0,
                    mailbox ? Integer.parseInt(v[9]) : 0, mailbox ? hex(v[10]) : 0);
        }
    }

    K5ScheduledLensChecks(File image, Services services) throws Exception {
        super(image, services);
        try (BufferedReader in = fixture("tasks.tsv")) {
            in.readLine();
            int id = 2;
            for (String line; (line = in.readLine()) != null; ) {
                String[] row = line.split("\t");
                expect("task fixture ID", Integer.parseInt(row[0]), id);
                tasks[id++] = Task.from(row);
            }
            expect("task fixture length", id, tasks.length);
        }
    }

    void verify() throws Exception {
        boot();
        runTo(0x10481D1C, 2_500_000);
        expect("constructed tasks", creates, 60);
        expect("initial alarms", alarms, 23);
        expect("initial cyclic handlers", cycles, 9);
        checkTasks(0x10);
        runTo(APP_EXIT, 5_000_000);
        expect("application still current", current(), 1);
        expect("configured alarms", alarms, 24);
        expect("boot delays", ticks, 6);
        checkTasks(2);
        System.out.println("Boot: task 1 created and started 60 tasks, 36 common mailbox loops [PASS]");

        // No real shutter, lens or DMA. Resolve the live C++ objects from their task subobjects.
        watchLens(K5LensChecks.fixture(3), 0, 3, Layout.SYNTHETIC);
        expect("controller adjustment", imageController(), objects[CONTROL] + tasks[CONTROL].delta);
        expect("worker adjustment", word(imageController() + 0x58), objects[WORKER] + tasks[WORKER].dispatchDelta);
        expect("engine adjustment", word(word(imageController() + 0x58) + 0x34),
                objects[ENGINE] + tasks[ENGINE].dispatchDelta);
        seedImage();
        expect("submitted job", call(0x105157E6, imageController(), ISP), 1);
        // Resume task 1's actual ext_tsk. The scheduler selects all subsequent tasks.
        runTo(FIRST_SD_RESET_POLL, 8_000_000);
        expect("exited application", u8(tcb(1) + 0x1E), 0x10);
        expect("late SD poll", current(), 5);
        expect("pool 8 requests through first SD poll", sramAllocations, 1);
        for (int i = 2; i < tasks.length; i++) {
            expect("trampoline count", entries[i], 1);
            expect("stack guard", word(word(tcb(i) + 16)), 0x5AA55AA5);
        }
        checkLensJob();
        System.out.println("Scheduler: 60 task entries, 24 alarms, 9 periodic handlers [PASS]");
        System.out.println("Lens: mailboxes 15/7, 780 commands, 15 injected device IRQs, 2 controller replies [PASS]");
    }

    private void checkTasks(int state) {
        int bytes = 0, boxes = 0;
        for (int id = 2; id < tasks.length; id++) {
            Task t = tasks[id];
            int obj = objects[id], base = tcb(id);
            expect("object task ID", word(obj), id);
            expect("TCB entry", word(base + 12), 0x101F5944);
            expect("TCB argument", word(base + 64), obj);
            expect("initial priority", u16(base + 0x1A), t.priority);
            expect("stack base", word(base + 16), word(obj + 8));
            expect("stack size", word(base + 20), t.size);
            expect("stack guard", word(word(base + 16)), 0x5AA55AA5);
            expect("state", u8(base + 0x1E), state);
            expect("start count", starts[id], state == 2 ? 1 : 0);
            expect("task vtable", word(obj + 16), t.table);
            expect("task this adjustment", (short) u16(t.table + 16), t.delta);
            expect("task entry", word(t.table + 20), t.entry);
            if (t.box != 0) {
                expect("mailbox", word(obj + 20), t.box);
                expect("dispatch adjustment", (short) u16(t.table + 24), t.dispatchDelta);
                expect("handler", word(t.table + 28), t.handler);
                boxes++;
            }
            bytes += t.size;
        }
        expect("total stack bytes", bytes, 271360);
        expect("mailbox loops", boxes, 36);
    }

    private void seedImage() throws Exception {
        int lens = ISP + 0x2E4;
        mem.store32(ISP + 0x42C0, 0x1078C554);
        call(0x10496886, lens);
        call(0x10498154, ISP + 0x598);
        int[] payload = K5LensChecks.fixture(3);
        for (int i = 0; i < payload.length; i++) mem.store8(lens + 4 + i, payload[i]);
        int source = ISP + 0xD54;
        for (int i = 0; i < 3; i++) mem.store32(source + 4 + i * 4, 0xC2000000 + i * 0x02000000);
        for (int base : new int[]{source, ISP + 0xCAC, ISP + 0xD00}) {
            mem.store16(base + 0x10, WIDTH);
            mem.store16(base + 0x12, HEIGHT);
            mem.store16(base + 0x14, WIDTH);
        }
        for (int field : new int[]{0x55, 0x57, 0x58}) mem.store8(ISP + field, 1);
        call(0x1051080C, ISP);
    }

    @Override
    void observe(int pc, int from) {
        if (imageIo(pc, from) || startupIo(pc, from)) return;
        switch (pc) {
            case 0x101F4B40 -> alarms++;
            case 0x101F4C5C -> cycles++;
            case 0x101F52B4 -> {
                if (r(6) == 7) {
                    expect("pool 8 caller", r(FrCPUState.RP), 0x1049FD10);
                    expect("pool 8 request", r(5), 512);
                    sramAllocations++;
                }
            }
            case 0x1049FD10 -> expect("pool 8 high block", r(4), 0x6A02F700);
            case 0x101F57E8 -> {
                int id = ++creates + 1;
                Task t = tasks[id];
                objects[id] = r(4);
                expect("task create caller", r(FrCPUState.RP), t.createRp);
                expect("priority", r(5), t.priority);
                expect("requested bytes", r(6), t.size);
                expect("stack allocator", r(7), id == 10 ? 6 : 5);
            }
            case 0x101F5844 -> {
                int id = word(r(4));
                expect("task start caller", r(FrCPUState.RP), tasks[id].startRp);
                expect("task object", r(4), objects[id]);
                starts[id]++;
            }
            case 0x101F5944 -> {
                expect("task entry argument", r(4), objects[current()]);
                entries[current()]++;
            }
            case 0x101F5958 -> {
                Task t = tasks[current()];
                expect("indirect entry", r(12), t.entry);
                expect("adjusted this", r(0), objects[current()] + t.delta);
            }
        }
    }
}
