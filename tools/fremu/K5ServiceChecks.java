import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.BufferedReader;
import java.io.File;
import java.util.ArrayList;
import java.util.List;

/** Instantiate the boot service slots in a separate run without USB traffic or media. */
final class K5ServiceChecks extends K5Rtos {
    private static final int FIRST = 62;
    private static final int LAST = 71;
    private static final int SD = 0x67000000;
    private record Allocation(int rp, int bytes, int address) {}
    private record Task(int createRp, int startRp, int priority, int size, int vtable, int delta,
                        int entry, int flag, int mask) {}
    private final List<Allocation> allocations = new ArrayList<>();
    private final Task[] tasks = new Task[LAST + 1];
    private final int[] objects = new int[tasks.length];
    private final int[] started = new int[tasks.length];
    private final int[] entered = new int[tasks.length];
    private int created = 1, requests, bytes, usbInits, sdReset, clockReady;
    private Allocation pending;

    K5ServiceChecks(File image) throws Exception {
        super(image, new Services());
        try (BufferedReader in = fixture("usb-pool.tsv")) {
            in.readLine();
            for (String line; (line = in.readLine()) != null; ) {
                String[] row = line.split("\t");
                allocations.add(new Allocation(hex(row[0]), Integer.parseInt(row[1]), hex(row[2])));
            }
        }
        expect("pool 8 fixture", allocations.size(), 45);
        try (BufferedReader in = fixture("service-tasks.tsv")) {
            in.readLine();
            int id = FIRST;
            for (String line; (line = in.readLine()) != null; ) {
                String[] v = line.split("\t");
                expect("late task ID", Integer.parseInt(v[0]), id);
                tasks[id++] = new Task(hex(v[1]), hex(v[2]), Integer.parseInt(v[3]), Integer.parseInt(v[4]),
                        hex(v[5]), Integer.parseInt(v[6]), hex(v[7]), Integer.parseInt(v[8]), hex(v[9]));
            }
            expect("late task fixture", id, LAST + 1);
        }
    }

    void verify(boolean reserved) throws Exception {
        boot();
        runTo(0x10481D52, 8_000_000);
        expect("normal boot tasks", created, 61);
        expect("normal boot pool requests", requests, 1);
        expect("application still running", current(), 1);
        int boot = word(tcb(61) + 64) - 20;
        int env = word(boot + 0xB8);
        int hub = word(env + 0xCC);
        expect("service manager", word(hub), 0x1079ADA4);
        expect("back pointer", word(hub + 0x28), boot);
        expect("USB initially inactive", u8(hub + 0x3D), 0);
        int existing = word(hub + 8);
        if (existing == 0) throw new AssertionError("Missing preloaded slot 1");
        // Use the existing manager and its one-time guard. R6=0 is the nonwaiting
        // form used at 0x105E3B98. No cable, filesystem or external input.
        for (int i : new int[]{0, 0, 1, 2, 3, 0, 2}) {
            int object = call(0x105E3A78, hub, i, 0);
            if (i < 3 && object == 0) throw new AssertionError("Missing service slot " + i);
            expect("cached service", object, word(hub + 4 + i * 4));
            if (i == 1) expect("preloaded service retained", object, existing);
            if (i == 3) expect("slot 3", object, 0);
        }
        expect("one-time startup", usbInits, 1);
        expect("USB initialized", u8(hub + 0x3D), 1);
        expect("all tasks created", created, LAST);
        int transfer = word(0xC006AC40);
        expect("transfer buffer", word(transfer), 0x6A01CF00);
        expect("transfer owner", word(0xC006AC44), word(transfer));
        expect("transfer capacity", word(transfer + 4), 65536);
        int manager = call(0x101F5282);
        int free = call(0x1055FE88, manager + 7 * 20 + 12);
        expect("unallocated payload", free, reserved ? 0x5700 : 0x5900);

        runTo(0x104A3C18, 8_000_000);
        expect("SD worker", current(), 5);
        expect("lowest priority worker still ready", entered[FIRST], 0);
        runTo(0x100FBD96, 4_000_000);
        expect("idle", current(), 0);
        expect("SD reset", sdReset, 1);
        expect("SD clock ready", clockReady, 1);
        expect("card worker parked on mailbox", u16(tcb(5) + 30), 0x0406);
        expect("card mailbox", u16(tcb(5) + 32), 3);
        int flags = 0, boxes = 0, delays = 0;
        for (int id = 2; id <= LAST; id++) {
            int t = tcb(id);
            expect("task started", started[id], 1);
            expect("task entered", entered[id], 1);
            expect("guard", word(word(t + 16)), 0x5AA55AA5);
            switch (u16(t + 30)) {
                case 0x0403 -> flags++;
                case 0x0406 -> boxes++;
                case 0x0401 -> delays++;
                default -> throw new AssertionError("Unexpected wait type on task " + id);
            }
            if (id < FIRST) continue;
            Task task = tasks[id];
            expect("stack bytes", word(t + 20), task.size);
            expect("task argument", word(t + 64), objects[id]);
            expect("event flag", u16(t + 32), task.flag);
            expect("mask", word(t + 36), task.mask);
        }
        expect("flag waiters", flags, 33);
        expect("mailbox waiters", boxes, 36);
        expect("delayed", delays, 1);
        expect("allocation count", requests, allocations.size());
        expect("bytes requested", bytes, 68328);
        if (pending != null) throw new AssertionError("Pool request did not return");
        System.out.printf("USB startup: 45 pool requests, 65536-byte transfer, %d bytes free [PASS]%n", free);
        System.out.println("Services: 70 task entries, 33 flags, 36 mailboxes, 1 delay at idle [PASS]");
    }

    @Override
    void observe(int pc, int from) {
        if (startupIo(pc, from)) return;
        if (pending != null && pc == pending.rp) {
            expect("allocated address", r(4), pending.address);
            pending = null;
        }
        switch (pc) {
            case 0x101F52B4 -> {
                if (r(6) != 7) return;
                if (pending != null) throw new AssertionError("Nested pool 8 request");
                pending = allocations.get(requests++);
                expect("allocator caller", r(FrCPUState.RP), pending.rp);
                expect("request size", r(5), pending.bytes);
                bytes += r(5);
            }
            case 0x1060898A -> usbInits++;
            case 0x101F57E8 -> {
                objects[++created] = r(4);
                if (created < FIRST) return;
                Task task = tasks[created];
                expect("create caller", r(FrCPUState.RP), task.createRp);
                expect("priority", r(5), task.priority);
                expect("stack bytes", r(6), task.size);
                expect("stack pool index", r(7), 5);
            }
            case 0x101F5844 -> {
                int id = word(r(4));
                expect("started object", r(4), objects[id]);
                started[id]++;
                if (id >= FIRST) expect("start caller", r(FrCPUState.RP), tasks[id].startRp);
            }
            case 0x101F5944 -> entered[current()]++;
            case 0x101F5958 -> {
                int id = current();
                if (id < FIRST) return;
                Task task = tasks[id];
                expect("task vtable", word(objects[id] + 16), task.vtable);
                expect("entry this", r(0), objects[id] + task.delta);
                expect("virtual task entry", r(12), task.entry);
            }
            case 0x104A3C18 -> {
                expect("SD reset base", word(r(4) + 12), SD);
                expect("SD reset requested", u8(SD + 0x2F) & 1, 1);
                mem.store8(SD + 0x2F, u8(SD + 0x2F) & ~1);
                sdReset++;
            }
            case 0x104A3B14 -> {
                expect("SD clock base", word(r(4) + 12), SD);
                expect("internal clock enabled", u16(SD + 0x2C) & 1, 1);
                mem.store16(SD + 0x2C, u16(SD + 0x2C) | 2);
                clockReady++;
            }
        }
    }
}
