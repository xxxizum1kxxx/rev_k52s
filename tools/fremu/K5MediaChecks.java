import com.nikonhacker.emu.memory.DebuggableMemory;

import java.util.ArrayDeque;

/** Task 30, task 5 and task 62. The only storage backend is a simulated
 * empty drive. No host path, file, card or replacement firmware is used. */
final class K5MediaChecks {
    enum Mode {
        MANAGER_ONLY(2, false), SERVICE_ONLY(2, true), NO_DRIVE(1, false),
        PEF_PAIR(2, false), DNG_PAIR(2, true), FAIL_JPG(2, false), FAIL_DNG(1, true),
        STOP_TIMEOUT(0, false), STOP_EVENT(0, false), STOP_PEF(2, false), STOP_DNG(2, true);

        final int format;
        final boolean dng;
        Mode(int format, boolean dng) { this.format = format; this.dng = dng; }
    }

    private static final int RET = 0x103911E0;
    private static final int OPEN = 0x10000, CLOSE = 0x10002, SPACE = 0x10010;
    private static final int NOTICE = 0x1003C, WRITE = 0x42000;
    private static final String DIRECTORY = "C:\\DCIM\\100_0101";
    private static final int[] LENGTHS = {0x4031, 0x203B, 0x1011, 0x302B};
    private final K5CpuComChecks rt;
    private final DebuggableMemory mem;
    private final Mode mode;
    private final int image, manager, service, drive, files;
    private final boolean bind, ready, mounted;
    private record Reply(int code, int status) {}
    private final ArrayDeque<Reply> responses = new ArrayDeque<>();
    private int device, handle, opens, closes, requests, writes, seeks, offset;
    private int bindings, scans, directories, queries, reports, completions, jobs;
    private int gates, createCalls, openCalls, volumeCalls, modeTags;
    private boolean jpg, opened;
    private K5MediaHeader header;

    K5MediaChecks(K5CpuComChecks rt, Mode mode, int image, int format, boolean dng) {
        this.rt = rt;
        this.mode = mode;
        this.image = image;
        mem = rt.mem;
        manager = word(rt.tcb(30) + 64) - 8;
        service = word(rt.tcb(5) + 64) - 4;
        drive = word(word(service + 0x5C) + 0x14);
        bind = mode != Mode.SERVICE_ONLY;
        ready = mode != Mode.MANAGER_ONLY;
        mounted = bind && ready && mode != Mode.NO_DRIVE;
        expect("media format", format, mode.format);
        expect("media DNG", dng ? 1 : 0, mode.dng ? 1 : 0);
        files = !bind ? 0 : format == 2 ? 2 : 1;
        for (int i = 0; i < files; i++) {
            responses.add(new Reply(OPEN, mounted ? 0 : 1));
            if (mounted) {
                boolean error = fail(i);
                responses.add(new Reply(WRITE, error ? 1 : 0));
                if (error) responses.add(new Reply(NOTICE, 0));
            }
            responses.add(new Reply(CLOSE, mounted ? 0 : 1));
        }
        responses.add(new Reply(SPACE, mounted ? 0 : 1));
    }

    private static void expect(String name, int actual, int wanted) { K5StillChecks.expect(name, actual, wanted); }
    private int word(int addr) { return rt.word(addr); }
    private boolean fail(int index) { return index == 0 && (mode == Mode.FAIL_JPG || mode == Mode.FAIL_DNG); }
    static int size(int slot) { return LENGTHS[slot]; }

    // Distinct patterns at the four synthetic JPEG completions.
    // These are not encoded data. The writer only needs their addresses and lengths.
    private static int marker(int slot, int i) {
        return (slot * 67 + 17 * i + (i >>> 8) * 23 + 11) & 255;
    }

    static void mark(K5CpuComChecks rt, int slot, int dst, int length) {
        expect("test output length", length, size(slot));
        if (dst == 0) throw new AssertionError("no JPEG output");
        for (int i = 0; i < length; i++) rt.mem.store8(dst + i, marker(slot, i));
    }

    static void checkBytes(K5CpuComChecks rt, int slot, int src, int length) {
        expect("written slot length", length, size(slot));
        for (int i = 0; i < length; i++) expect("written slot byte", rt.u8(src + i), marker(slot, i));
    }

    void prepare(int scratch) throws Exception {
        expect("unmounted C drive", word(drive), 0);
        expect("initial writer stack", word(rt.tcb(62) + 16), 0);
        expect("initial manager flags", word(manager + 0x40), 0);
        expect("initial service flags", word(service + 0x4C), 0);
        if (bind) {
            mem.store32(scratch, 0x01010001);
            mem.store32(scratch + 4, 0);
            rt.call(0x104D1212, manager + 0x40);
            rt.call(0x104D1194, manager + 0x40, scratch);
            expect("manager accepts slot", rt.call(0x104D124A, manager + 0x40), 0);
        }
        if (ready) {
            mem.store32(service + 0x4C, 0x01010001);
            mem.store16(service + 0x50, 0);
            mem.store8(service + 0x52, 0);
        }
        if (!mounted) return;
        // Use the stock heap. A distinct this adjustment for each virtual call
        // identifies the slot at the common ROM RET without changing code.
        device = rt.call(0x101F55AE, 0x1C0);
        if (device == 0) throw new AssertionError("drive allocation");
        int table = device + 0xC0;
        handle = device + 0x190;
        mem.store32(device, table);
        for (int k = 0; k < 0xC0; k += 8) {
            mem.store32(table + k, k << 16);
            mem.store32(table + k + 4, RET);
        }
        mem.store32(drive, device);
    }

    void release() throws Exception {
        if (!mounted) return;
        expect("simulated volume", word(drive), device);
        mem.store32(drive, 0);
        rt.call(0x101F55CE, device);
    }

    private void text(int address, String wanted) {
        for (int i = 0; i < wanted.length(); i++) expect(wanted, rt.u8(address + i), wanted.charAt(i));
        expect("string terminator", rt.u8(address + wanted.length()), 0);
    }

    private void open(int path) {
        if (opened || opens >= files) throw new AssertionError("unexpected file open");
        jpg = mode.format != 1 && opens == 0;
        String suffix = jpg ? "JPG" : mode.dng ? "DNG" : "PEF";
        text(path, DIRECTORY + "\\IMGP0001." + suffix);
        expect("create mode", rt.r(6), 0);
        mem.store32(rt.r(7), handle);
        offset = writes = seeks = 0;
        header = new K5MediaHeader(rt, image, jpg, mode.dng && !jpg);
        opens++;
        opened = true;
    }

    private int write(int src, int n) {
        expect("write follows seek", ++writes, seeks);
        if (writes == 1) {
            header.check(src, n);
        } else if (!jpg && writes == 2) {
            header.strip(src, n);
        } else {
            int slot = jpg ? 0 : 3;
            expect("JPEG segment index", writes, jpg ? 2 : 3);
            expect("selected JPEG source", src, word(image + 0xDA8 + 28 * slot));
            if (!jpg) expect("RAW preview offset", offset, header.preview());
            checkBytes(rt, slot, src, n);
        }
        if (writes == 2 && fail(closes)) return 0;
        offset += n;
        return 1;
    }

    private int backend(int slot, int from) {
        int arg = rt.r(5);
        if (slot == 0xB8) return 0; // last error, no additional device information
        expect("file service", rt.current(), slot == 0x38 || slot == 0x40 ? 62 : 5);
        if (slot == 0x28 || slot == 0x38 || slot == 0x40 || slot == 0x80) {
            if (!opened) throw new AssertionError("no open file");
            expect("drive handle", arg, handle);
        }
        switch (slot) {
            case 0x50 -> {
                text(arg, DIRECTORY);
                directories++;
            }
            case 0x90 -> {
                text(arg, DIRECTORY);
                text(rt.r(6), "????????.???");
                scans++;
                return 0; // empty directory
            }
            case 0xA0 -> {} // end search
            case 0x20 -> open(arg);
            case 0x40 -> {
                expect("seek wrapper", from, 0x106C1A4E);
                expect("seek origin", rt.r(7), 0);
                expect("segment start", rt.r(6), offset);
                expect("no skipped write", seeks++, writes);
            }
            case 0x38 -> {
                expect("write wrapper", from, 0x106C19D2);
                return write(rt.r(6), rt.r(7));
            }
            case 0x80 -> {} // handle information, use the initialized empty record
            case 0x28 -> {
                expect("segments before close", writes, jpg || fail(closes) ? 2 : 3);
                expect("seek/write pairs", seeks, writes);
                closes++;
                opened = false;
            }
            case 0x88 -> {
                expect("C volume", rt.u8(arg), 'C');
                mem.store32(rt.r(6), 0x10000);
                mem.store32(rt.r(7), 0x20000);
                mem.store32(word(rt.r(15)), 0x8000);
                queries++;
            }
            default -> throw new AssertionError("unknown drive operation " + Integer.toHexString(slot));
        }
        return 1;
    }

    private void reply() {
        expect("output listener", rt.r(4), manager);
        Reply wanted = responses.remove();
        expect("media response", rt.r(5), wanted.code());
        expect("media responder", rt.current(), wanted.code() == WRITE ? 62 : 5);
        if (wanted.code() == NOTICE) {
            expect("notification has no body", rt.r(6), 0);
            return;
        }
        if (wanted.code() == WRITE) {
            expect("writer result header", word(rt.r(6)), -1);
            rt.checkTagCallbacks(jpg ? 99 : 101);
        } else {
            expect("service reply record", rt.r(6), service + 0x34);
        }
        expect("media status", word(rt.r(6) + 4), wanted.status());
    }

    void observe(int pc, int from) {
        switch (pc) {
            case RET -> {
                int k = rt.r(4) - device;
                if (mounted && k >= 0 && k < 0xC0) rt.cpu.setReg(4, backend(k, from));
            }
            case 0x104D2D00, 0x104D2F8A -> {
                expect("group binding task", rt.current(), 30);
                expect("group binding order", pc, bindings == 0 && mode.format != 1 ? 0x104D2D00 : 0x104D2F8A);
                expect("group admitted", rt.r(4), bind ? 1 : 0);
                bindings++;
            }
            case 0x105879D6 -> {
                expect("writer task", rt.current(), 62);
                expect("writer stack guard", word(word(rt.tcb(62) + 16)), 0x5AA55AA5);
                jobs++;
            }
            case 0x1058B834 -> {
                expect("mode report handler", rt.current(), 62);
                expect("mode report tag", rt.u16(rt.r(5)), 0x0205);
                expect("mode report object", word(rt.r(4) + 0x14), image + 0x2A8);
            }
            case 0x1058B850 -> {
                expect("mode payload", rt.r(4), image + 0x2A8 + 4);
                rt.checkExposureReport(rt.r(4));
                modeTags++;
            }
            case 0x104D2436 -> {
                expect("manager", rt.r(4), manager);
                boolean firstJpeg = requests == 0 && mode.format != 1;
                expect("group", rt.r(5), image + 0x1970 + (firstJpeg ? 0x0C : 0x12C));
                requests++;
            }
            case 0x105917AC, 0x1059190E -> {
                expect("service write permission", rt.r(4), ready ? 1 : 0);
                expect("open before close", pc, (gates++ & 1) == 0 ? 0x105917AC : 0x1059190E);
            }
            case 0x106C1B3A -> {
                text(rt.r(5), DIRECTORY);
                createCalls++;
            }
            case 0x106C17D2 -> openCalls++;
            case 0x106C1E64 -> volumeCalls++;
            case 0x105924F4 -> {
                expect("service base flags", rt.r(4), ready ? 1 : 0);
                reports++;
            }
            case 0x104D16C8 -> reply();
            case 0x10513EFC -> {
                if (rt.r(5) == 0x00800001) {
                    expect("all file replies before completion", responses.size(), 0);
                    completions++;
                }
            }
        }
    }

    void verify() {
        expect("bindings", bindings, mode.format == 2 ? 2 : 1);
        expect("group requests", requests, files);
        expect("open/close gates", gates, 2 * files);
        expect("directory lookup", createCalls, bind && ready ? 1 : 0);
        expect("open attempt after lookup", openCalls, opens);
        expect("volume lookup", volumeCalls, ready ? 1 : 0);
        expect("directory creation", directories, mounted ? 1 : 0);
        expect("directory scans", scans, directories);
        expect("opened files", opens, mounted ? files : 0);
        expect("writer jobs", jobs, opens);
        expect("mode reports", modeTags, opens);
        int stack = word(rt.tcb(62) + 16);
        if (mounted) expect("final writer guard", word(stack), 0x5AA55AA5);
        else expect("no writer created", stack, 0);
        expect("closed files", closes, opens);
        expect("drive space query", queries, mounted ? 1 : 0);
        expect("status request", reports, 1);
        expect("output complete", completions, 1);
        for (int p = 0xB1C; p <= 0xB24; p += 4) expect("released budget", word(image + p), 0);
    }
}
