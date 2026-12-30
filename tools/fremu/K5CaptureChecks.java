import com.nikonhacker.emu.memory.DebuggableMemory;

/** One still in a running 1.07 system. No host output file or pixel DMA. */
final class K5CaptureChecks {
    private static final int ISP = K5StillChecks.ISP, META = ISP + 0x2A8;
    private static final int SETTINGS = META + 0x3B4, WIDTH = 4992, BYTES = 32;
    private static final int FRAME = 0xC0A46000, ENCODED = 0xC1401000, PLAIN = 0xC2000000;
    private static final int GROUP = 0xC0A40000, RAW = GROUP + 0xD0, CODEC = 0x40090000;
    private final K5CpuComChecks rt;
    private final DebuggableMemory mem;
    private final int[] firstLens;
    private final int store, height, mode;
    private final boolean dng;

    K5CaptureChecks(K5CpuComChecks rt, int store, int[] lens, int slot, boolean dng, int mode)
            throws Exception {
        if (slot < 0 || slot > 1 || mode < 1 || mode > 3)
            throw new IllegalArgumentException("expected preset 0/1 and enabled lens mode 1..3");
        this.rt = rt;
        mem = rt.mem;
        this.store = store;
        this.dng = dng;
        this.mode = mode;
        firstLens = lens.clone();
        height = slot == 0 ? 3284 : 3344;
        K5CpuComChecks.TaskFrame frame = rt.new TaskFrame();
        int capture = word(rt.tcb(44) + 64) - 20;
        for (int p = ISP; p < ISP + 0x42C4; p += 4) expect("unused test area", word(p), 0);
        expect("still constructor", rt.call(0x105063D6, ISP), ISP);
        expect("still vtable", word(ISP + 0x42C0), 0x1078C554);
        expect("stock capture preset", rt.call(0x1052D8F4, capture, slot), capture + (slot == 0 ? 0x70 : 0x218));
        rt.call(0x1052B458, capture, slot, FRAME, FRAME + 0x100);
        expect("frame dimensions", word(FRAME + 16), WIDTH << 16 | height);
        rt.call(0x1050933C, ISP, FRAME, FRAME + 0x100);
        expect("imported size", word(ISP + 0x1C4), WIDTH * height * 2);
        expect("BGGR", word(META + 0x708), 3);

        // Change the current profile through the store. Revert it before the
        // second snapshot to distinguish cached fields from refreshed reports.
        int[] keys = {0x4E, 0x8A, 0x52, 0x53};
        int[] values = {1, dng ? 1 : 0, mode & 1, mode >> 1};
        int[] saved = new int[keys.length];
        for (int i = 0; i < keys.length; i++) {
            saved[i] = rt.call(0x1048E68A, store, keys[i], 0xFF);
            rt.call(0x1048E586, store, keys[i], values[i], 0xFF);
        }
        rt.call(0x104D0E54, META);
        for (int i = 0; i < keys.length; i++) {
            expect("cached setting", u8(SETTINGS + 0xEA + keys[i]), values[i]);
            rt.call(0x1048E586, store, keys[i], saved[i], 0xFF);
            expect("restored profile", rt.call(0x1048E68A, store, keys[i], 0xFF), saved[i]);
        }
        record(META + 0x40, firstLens);
        frame.restore();
    }

    private int u8(int p) { return rt.u8(p); }
    private int u16(int p) { return rt.u16(p); }
    private int word(int p) { return rt.word(p); }
    private static void expect(String text, int got, int want) { K5StillChecks.expect(text, got, want); }

    private void record(int address, int[] expected) {
        for (int b : expected) expect("snapshot byte", u8(address++), b);
    }

    void finish(int[] lens, byte[] horizon, int status) throws Exception {
        if (horizon.length != 8 || status < 0 || status > 7)
            throw new IllegalArgumentException("expected eight status bytes and a three-bit codec result");
        K5CpuComChecks.TaskFrame frame = rt.new TaskFrame();
        expect("lens change", lens[15], 4);
        expect("first lens", firstLens[15], 3);
        record(META + 0x40, firstLens);
        for (int i = 0; i < 8; i++) expect("no horizon at first snapshot", u8(META + 0x2F4 + i), 0);
        rt.call(0x1050A1D0, ISP);
        record(META + 0x40, lens);
        K5LensModel.Profile profile = K5LensModel.unpack(lens);
        expect("refreshed lens profile", profile.index(), 2);
        expect("refreshed lens scale", profile.factor(), 0x37A0);
        expect("fixture correction capabilities", profile.active(), 3);
        int axes = 0;
        for (int i = 0; i < 8; i++) {
            expect("second horizon", u8(META + 0x2F4 + i), horizon[i] & 255);
            if (i >= 5 && horizon[i] != 0) axes |= 1 << (i - 5);
        }
        for (int i = 0; i < 2; i++) {
            expect("live correction off", rt.call(0x1048E68A, store, 0x52 + i, 0xFF), 0);
            expect("snapshot correction", u8(SETTINGS + 0xEA + 0x52 + i), (mode >>> i) & 1);
        }
        rt.call(0x10510186, ISP);
        expect("RAW requested", u8(ISP + 0x41), 1);
        expect("compression requested", u8(ISP + 0x45), 1);
        expect("file format", u8(ISP + 0x2A4), dng ? 1 : 0);
        rt.call(0x1050931E, ISP, PLAIN);
        rt.call(0x10509330, ISP, ENCODED);
        for (int i = -76; i < BYTES + 4; i++) mem.store8(ENCODED + i, 0xA5);
        rt.watchEncoder(status, BYTES);
        frame.enter(0x10515712, rt.imageController(), ISP);
        frame.finish(1);
        frame.restore();
        rt.runTo(K5Rtos.IDLE_WAIT, 1_000_000);
        rt.checkEncoder();
        processLens(lens, axes);
        writeMetadata(status, lens, horizon);
    }

    private void processLens(int[] lens, int axes) throws Exception {
        K5CpuComChecks.TaskFrame frame = rt.new TaskFrame();
        frame.enter(0x10509FA2);
        rt.cpu.setReg(8, ISP);
        rt.runTo(0x1050A01A, 100_000);
        expect("distortion gate", u8(ISP + 0x57), mode & 1);
        expect("lateral CA gate", u8(ISP + 0x58), mode >> 1);
        expect("fine gate", u8(ISP + 0x48), 1);
        // Give the stock placement routines three base addresses. The devices
        // never transfer pixels, but every descriptor and stride is produced by ROM.
        mem.store32(ISP + 0x80, 0xC4000000);
        mem.store32(ISP + 0x84, 0xC8000000);
        mem.store32(ISP + 0x9C, 0xCC000000);
        rt.call(0x10511D64, ISP);
        rt.call(0x1051200C, ISP);
        rt.call(0x10512156, ISP);
        expect("lens source", word(ISP + 0xD64), 4928 << 16 | 3264);
        expect("lens source stride", u16(ISP + 0xD68), WIDTH);
        expect("thumbnail", word(ISP + 0xD2C), 160 << 16 | 120);
        expect("thumbnail stride", u16(ISP + 0xD30), 160);
        expect("thumbnail size", word(ISP + 0xBF0), 160 * 120 * 3);
        rt.watchLens(lens, axes, mode, dng ? K5ImageRtos.Layout.DNG : K5ImageRtos.Layout.PEF);
        frame.enter(0x105157E6, rt.imageController(), ISP);
        rt.runTo(K5Rtos.RETURN, 12_000_000);
        frame.finish(1);
        frame.restore();
        rt.runTo(K5Rtos.IDLE_WAIT, 1_000_000);
        rt.checkLensJob();
    }

    private void writeMetadata(int status, int[] lens, byte[] horizon) throws Exception {
        boolean compressed = status != 1;
        K5CpuComChecks.TaskFrame frame = rt.new TaskFrame(0x220);
        int manager = word(rt.tcb(30) + 64) - 8;
        int root = manager + 0x304;
        rt.call(0x105117F6, ISP, GROUP);
        expect("group mode", word(GROUP), (compressed ? 1 : 5) + (dng ? 1 : 0));
        expect("descriptor pointer", word(RAW + 0x2C), compressed ? ENCODED : PLAIN);
        expect("descriptor size", word(RAW + 0x18), compressed ? BYTES : WIDTH * height * 2);
        expect("descriptor metadata", word(GROUP + 0x114), META);
        K5CaptureTags tags = new K5CaptureTags(rt, META);
        int flags = manager + 0x40;
        expect("unavailable media", rt.call(0x104D124A, flags), 1);
        // Supply the seven input flags used by the ROM's media-status decoder.
        // No card is mounted and neither the file system nor SD controller runs.
        mem.store32(frame.scratch, 0x01010001);
        rt.call(0x104D1212, flags);
        rt.call(0x104D1194, flags, frame.scratch);
        expect("available media", rt.call(0x104D124A, flags), 0);
        // Task 30 already owns the four work buffers. Run the grouping and
        // packing blocks in a borrowed context, leaving card I/O out of scope.
        frame.enter(0x104D2CF2);
        rt.cpu.setReg(8, GROUP);
        rt.cpu.setReg(9, manager);
        rt.cpu.setReg(14, frame.scratch + 0x1E0);
        rt.runTo(0x104D2D00, 2_000);
        expect("file slots accepted", rt.r(4), 1);
        expect("file class", word(manager + 0x90), dng ? 2 : 1);
        rt.runTo(0x104D2E36, 750_000);
        frame.enter(0x104D2E76);
        rt.runTo(0x104D2E86, 20);
        expect("root metadata", word(root + 4), META);
        expect("root RAW slot", word(root + 20), RAW);
        tags.checkBuffers(manager, CODEC);
        tags.serialize(root, dng, compressed, height, mode, lens, horizon);
        if (compressed && dng) {
            expect("SOI", u16(ENCODED - 72), 0xFFD8);
            expect("EOI", u16(ENCODED + BYTES), 0xFFD9);
        }
        for (int i = 0; i < BYTES; i++) expect("opaque payload", u8(ENCODED + i), 0xA5);
        frame.restore();
        rt.runTo(K5Rtos.IDLE_WAIT, 500_000);
        expect("file worker guard", word(word(rt.tcb(30) + 16)), 0x5AA55AA5);
    }
}
