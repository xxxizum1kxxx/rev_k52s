import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.BufferedReader;
import java.io.File;
import java.util.ArrayList;
import java.util.List;

/** Trace the native boot tasks, then enqueue one synthetic still job before task 1 exits. */
final class K5ScheduledLensChecks extends K5Rtos {
    private static final int APP_EXIT = 0x10481D52;
    private static final int FIRST_SD_RESET_POLL = 0x104A3C18;
    private static final int ENGINE = 11, WORKER = 19, CONTROL = 36;
    private static final int ISP = K5StillChecks.ISP;
    private static final int WIDTH = 4992, HEIGHT = 3284;
    private static final int TRANSFER = 0x40020000, FILTER = 0x40060000, LENS = 0x40160000;
    private static final int DISPATCH_RETI = 0x100F924A;
    private static final int IRQ26_RETI = 0x106A0256, IRQ28_RETI = 0x106A02A6;
    private final Task[] tasks = new Task[62];
    private final int[] objects = new int[tasks.length];
    private final int[] starts = new int[tasks.length];
    private final int[] entries = new int[tasks.length];
    private final List<Integer> masks = new ArrayList<>();
    private final List<Integer> callbacks = new ArrayList<>();
    private int creates, alarms, cycles, ticks, commands, replies, sramAllocations;
    private int controller, worker, engine;
    private int imageDispatches, engineDispatches, gridIrqs;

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
        controller = objects[CONTROL] + tasks[CONTROL].delta;
        worker = objects[WORKER] + tasks[WORKER].dispatchDelta;
        engine = objects[ENGINE] + tasks[ENGINE].dispatchDelta;
        expect("registered grid worker", word(controller + 0x58), worker);
        expect("registered engine", word(worker + 0x34), engine);
        expect("engine event flag", word(engine + 0x28), 24);
        expect("worker event flag", word(worker + 0x38), 31);
        seedImage();
        expect("submitted job", call(0x105157E6, controller, ISP), 1);
        // Resume task 1's actual ext_tsk. The scheduler selects all subsequent tasks.
        runTo(FIRST_SD_RESET_POLL, 8_000_000);
        expect("exited application", u8(tcb(1) + 0x1E), 0x10);
        expect("late SD poll", current(), 5);
        expect("pool 8 requests through first SD poll", sramAllocations, 1);
        for (int i = 2; i < tasks.length; i++) {
            expect("trampoline count", entries[i], 1);
            expect("stack guard", word(word(tcb(i) + 16)), 0x5AA55AA5);
        }
        expect("grid dispatch", imageDispatches, 1);
        expect("engine dispatch", engineDispatches, 1);
        expect("grid completion", gridIrqs, 1);
        expect("controller replies", replies, 2);
        List<Integer> expected = List.of(1, 4, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 1, 1, 1);
        if (!masks.equals(expected) || !callbacks.equals(expected)) {
            throw new AssertionError("Event mask trace " + masks + " callbacks " + callbacks);
        }
        for (int id : new int[]{ENGINE, WORKER}) {
            expect("blocked on mailbox", u16(tcb(id) + 0x1E), 0x406);
            expect("mailbox ID", u16(tcb(id) + 0x20), tasks[id].box);
            expect("wait forever", word(tcb(id) + 0x34), -1);
        }
        expect("driver stopped", u16(LENS + 2), 0x60);
        expect("IRQ disabled", u16(LENS + 4), 0);
        expect("observer released", word(word(engine + 0x24) + 0x14), 0);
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
        // Only interrupt immediately after RETI or at a known idle loop boundary.
        if (from == IRQ28_RETI) {
            mem.store32(0x580, 0);
            mem.store16(TRANSFER + 12, 0);
        }
        if (from == IRQ26_RETI) mem.store16(FILTER + 0x12, 0);
        if (from == 0x100F94FC || from == 0x100F253A || from == IRQ26_RETI || from == IRQ28_RETI) {
            if ((cpu.getPS() & 0x1F0030) == 0x1F0030 && u8(0x44) == 1) {
                interrupt(0x3F);
                return;
            }
        }
        if (from == DISPATCH_RETI && worker != 0 && supplyDeviceCompletion()) return;
        switch (pc) {
            case 0x100FBD96 -> {
                if (u16(0x6A014234) != 0xFFFF) {
                    ticks++;
                    interrupt(0x18);
                }
            }
            // Model only the polled ready bits. No peripheral data is provided.
            case 0x10685CAC -> {
                if (word(r(4) + 36) == 0xA2) mem.store8(0xA2, u8(0xA2) | 2);
            }
            case 0x104A36CA -> {
                if (word(r(4) + 12) == 0x67000000) mem.store32(0x67000024, word(0x67000024) | 0x20000);
            }
            case 0x10682A54 -> {
                if (word(r(4) + 24) == 0x5C005000) mem.store8(0x5C005000, u8(0x5C005000) | 1);
            }
            case 0x1061E588 -> mem.store8(0x101, u8(0x101) | 1);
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
            case 0x104C8F90 -> {
                expect("worker", current(), WORKER);
                expect("worker this", r(4), worker);
                expect("worker message", r(5), ISP + 8);
                expect("worker job", word(r(5) + 4), ISP + 0x18A4);
                expect("worker opcode", word(r(5) + 8), 0x00708001);
                imageDispatches++;
            }
            case 0x104CACAA -> {
                expect("command count", r(4), 780);
                commands = word(worker + 0xE88);
                K5LensModel.Profile profile = K5LensModel.unpack(K5LensChecks.fixture(3));
                K5LensModel model = new K5LensModel(profile, 3, WIDTH, HEIGHT, 0, 0);
                K5LensChecks.checkCommands(mem, model, WIDTH, HEIGHT, worker + 0x40, commands, 0);
            }
            case 0x104BC2D4 -> {
                expect("engine", current(), ENGINE);
                expect("engine this", r(4), engine);
                expect("engine opcode", word(r(5) + 8), 0x00708001);
                expect("engine observer", word(r(5)), worker + 4);
                expect("command list", word(word(r(5) + 4) + 0x34), commands);
                engineDispatches++;
            }
            case 0x104BC2B2 -> {
                expect("lens IRQ event", r(5), 0x02020001);
                expect("ISR stack", cpu.getPS() & 0x20, 0);
                gridIrqs++;
            }
            case 0x104C8F32 -> {
                expect("worker observer", r(4), worker);
                callbacks.add(switch (r(5)) {
                    case 0x00300001 -> 1;
                    case 0x020A0002 -> 2;
                    case 0x020B0001 -> 4;
                    default -> throw new AssertionError("Unexpected worker event " + Integer.toHexString(r(5)));
                });
            }
            case 0x10513EFC -> {
                expect("controller context", current(), WORKER);
                expect("controller this", r(4), controller);
                expect("controller event", r(5), 0x020F0001 + replies++);
                expect("controller image", r(6), ISP);
            }
        }
    }

    private boolean waitsFor(int id, int flag) {
        return u16(tcb(id) + 0x1E) == 0x0403 && u16(tcb(id) + 0x20) == flag;
    }

    // The scheduler has actually parked the task on a flag. Supply the corresponding
    // device status, using the real vector, listener table and callback fan-out.
    private boolean supplyDeviceCompletion() {
        if (!waitsFor(WORKER, 31)) return false;
        int mask = word(tcb(WORKER) + 0x24);
        if (mask == 4 && !waitsFor(ENGINE, 24)) return false;
        masks.add(mask);
        switch (mask) {
            case 1 -> {
                expect("transfer IRQ enabled", u16(TRANSFER + 10), 0x8000);
                mem.store16(TRANSFER + 12, 0x8000);
                mem.store32(0x580, 1 << 11);
                interrupt(0x28);
            }
            case 2 -> {
                expect("filter IRQ enabled", u16(FILTER + 0x10), 0x20);
                mem.store16(FILTER + 0x12, 0x20);
                interrupt(0x26);
            }
            case 4 -> {
                expect("engine waits on bit 1", word(tcb(ENGINE) + 0x24), 1);
                expect("lens start", u16(LENS + 2), 0x4060);
                expect("lens IRQ enabled", u16(LENS + 4), 0x8000);
                expect("lens command count", u16(LENS + 0x42), 780);
                expect("lens list DMA", word(LENS + 0x44), commands & 0x3FFFFFF0);
                mem.store16(LENS + 4, 0x8080);
                mem.store32(0x580, 1 << 19);
                interrupt(0x28);
            }
            default -> throw new AssertionError("Unknown worker mask " + mask);
        }
        return true;
    }
}
