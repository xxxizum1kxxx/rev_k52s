import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Native directory builders, shared by the RAW and lens checks. */
final class K5FileTags extends K5StillChecks {
    private static final int PEF = 0xC0C00000;
    private static final int DNG = PEF + 0x1000;
    private static final int HEAP = PEF + 0x10000;
    private static final int OUTPUT = PEF + 0x60000;
    private static final int INPUT = OUTPUT + 0x100;
    private static final int READ_TAG = OUTPUT + 0x200;
    private static final int BUFFER = OUTPUT + 0x10000;
    private int next = HEAP;

    K5FileTags(DebuggableMemory mem, FrCPUState cpu, FrEmulator emu) throws Exception {
        super(mem, cpu, emu);
        // Construct the tag factories, omitting process-exit registration.
        call(0x1056E48E, 0xC005E400);
        mem.store32(0xC005E410, 1);
        call(0x1056F522, 0xC005E448);
        mem.store32(0xC005E458, 1);
        call(0x1056C2F8, 0xC005E3DC);
        mem.store32(0xC005E3E4, 1);
        call(0x1056BAA4, 0xC005E3DC);
        call(0x1056CC96, 0xC005E3E8);
        mem.store32(0xC005E3F0, 1);
        // The marker builder allocates an eight-byte manufacturer field on this image.
        start(0x1056DB26);
        until(0x101F55F0);
        expect("marker allocation", cpu.getReg(4), 8);
        cpu.setReg(4, allocate(8));
        cpu.pc = cpu.getReg(FrCPUState.RP);
        until(RETURN);
        call(0x1056D860, PEF + 0x15C, 0);
        call(0x1056D860, DNG + 0x15C, 1);
        // A short stand-in model name for the unrelated UniqueCameraModel field.
        mem.store32(DNG + 0x1B4 + 0x78, DNG + 0x800);
        mem.store32(DNG + 0x800, 0x4B355300);
        build(0x1058280A, PEF, 0x0C, 22);
        build(0x1057ABC4, DNG, 0x0C, 38);
        build(0x1057B112, DNG, 0x44, 25);
        build(0x10582B1E, PEF, 0x44, 22);
        build(0x1057B728, DNG, 0xB4, 20);
        build(0x10583390, PEF, 0x16C, 101);
        build(0x1057BCCE, DNG, 0x16C, 101);
        // These two growable fields reserve capacity. They do not yet hold file data.
        checkCarrier(PEF, 0x44, 0x927C, 7, 0x1A8);
        checkCarrier(DNG, 0x0C, 0xC634, 1, 0x1B0);
        expect("DNG Exif has no 927C", call(0x1056CE18, DNG + 0xB4, 0x927C), 0);
        for (boolean dng : new boolean[] { false, true }) {
            int dir = (dng ? DNG : PEF) + 0x16C;
            int flags = check(dir, 0x007D, 1, 3);
            expect("three initial correction bytes and pad", mem.load32(flags + 8), 0);
            check(dir, 0x0207, 7, 91);
            check(dir, 0x0220, 7, 59);
            check(dir, 0x022B, 7, 8);
            check((dng ? DNG : PEF) + 0x0C, 0x0112, 3, 1);
        }
        expect("DNG version outside RAW IFD", call(0x1056CE18, DNG + 0x44, 0xC612), 0);
        expect("DNG white level outside primary IFD", call(0x1056CE18, DNG + 0x0C, 0xC61D), 0);
        System.out.println("IFDs: PEF 22, DNG 38 + 25, both MakerNote directories 101 tags [PASS]");
    }

    private void checkCarrier(int base, int offset, int id, int type, int field) throws Exception {
        int tag = call(0x1056CE18, base + offset, id);
        expect("metadata container field", mem.load32(base + field), tag);
        expect("container type", mem.loadUnsigned16(tag + 2), type);
        expect("capacity", mem.load32(tag + 0x14), 0x19000);
        expect("container payload pending", mem.load32(tag + 12), 0);
        expect("MakerNote directory", mem.load32(base + 0x160), base + 0x16C);
    }

    private int allocate(int size) {
        if (size <= 0 || size > 0x20000 || next - HEAP + size > 0x40000) {
            throw new AssertionError("unexpected tag allocation: " + size);
        }
        // Separate records so that even a one-byte guard never aliases another tag.
        int result = next + 8;
        next = (result + size + 15) & ~7;
        for (int i = 0; i < size; i++) mem.store8(result + i, 0xCC);
        return result;
    }

    private void build(int entry, int base, int offset, int count) throws Exception {
        int dir = base + offset;
        int list = allocate(128 * 4);
        // Supply an empty vector with spare capacity. The firmware appends every entry.
        mem.store32(dir + 4, list);
        mem.store32(dir + 8, list);
        mem.store32(dir + 12, list + 128 * 4);
        start(entry, base);
        for (int i = 0; i < 1_000_000 && cpu.pc != RETURN; i++) {
            if (cpu.pc == 0x101F52B4 || cpu.pc == 0x101F55F0) {
                int size = cpu.getReg(cpu.pc == 0x101F52B4 ? 5 : 4);
                cpu.setReg(4, allocate(size));
                cpu.pc = cpu.getReg(FrCPUState.RP);
            } else {
                emu.onClockTick();
            }
        }
        expect("directory return", cpu.pc, RETURN);
        expect("directory size", mem.load32(dir + 8) - list, count * 4);
        int previous = -1;
        for (int i = 0; i < count; i++) {
            int tag = mem.load32(list + 4 * i);
            if (tag - HEAP < 0 || tag - HEAP >= next - HEAP) throw new AssertionError("missing tag object");
            int id = mem.loadUnsigned16(tag);
            if (id <= previous) throw new AssertionError("unsorted or duplicate tag " + id);
            expect("native lookup", call(0x1056CE18, dir, id), tag);
            previous = id;
        }
    }

    private int check(int dir, int id, int type, int count) throws Exception {
        int tag = call(0x1056CE18, dir, id);
        if (tag == 0) throw new AssertionError("missing tag " + Integer.toHexString(id));
        expect("tag type", mem.loadUnsigned16(tag + 2), type);
        expect("tag count", mem.load32(tag + 4), count);
        int bytes = count * call(0x10579F52, 0, type);
        int ptr = mem.load32(tag + 12);
        if ((bytes > 4) != (ptr != 0)) throw new AssertionError("unexpected tag storage");
        return tag;
    }

    int maker(boolean dng, int id) throws Exception {
        return call(0x1056CE18, (dng ? DNG : PEF) + 0x16C, id);
    }

    int pefCfa() throws Exception {
        return check(PEF + 0x44, 0xA302, 7, 8);
    }

    int image(boolean dng, int ifd, int id, int type, int count) throws Exception {
        return check((dng ? DNG : PEF) + 0x0C + 0x38 * ifd, id, type, count);
    }

    void verifyMakerNotes() throws Exception {
        for (boolean dng : new boolean[] { false, true }) {
            // 0220 was populated by the RAW test. Use the current lens and motion
            // state for these three writers. Other tags retain factory defaults.
            for (int id : new int[] { 0x007D, 0x0207, 0x022B }) {
                int tag = maker(dng, id);
                if (id == 0x007D) mem.store32(tag + 8, 0);
                expect("refresh MakerNote", call(0x10588A38, MAKER, tag), 1);
            }
            expect("retained codec prefix", mem.loadUnsigned16(mem.load32(maker(dng, 0x0220) + 12)), 3);
            for (int at : new int[] { 0x80, 0x240 }) roundTrip(dng, at);
        }
        System.out.println("MakerNote: 404 serialized entries read back, PEF TIFF-relative and DNG block-relative [PASS]");
    }

    private void roundTrip(boolean dng, int at) throws Exception {
        int wrapper = (dng ? DNG : PEF) + 0x15C;
        int dir = wrapper + 0x10;
        int origin = dng ? at : 0;
        int prefix = dng ? 10 : 6;
        int start = BUFFER + at;
        call(0x1056D8FA, wrapper, at);
        expect("directory offset", mem.load32(dir + 0x28), at + prefix - origin);
        int length = call(0x1056D92E, wrapper);
        expect("MakerNote length with default counts", length, dng ? 4372 : 4368);
        for (int i = -4; i <= length; i += 4) mem.store32(start + i, 0xA5A5A5A5);
        call(0x1058E5FA, OUTPUT);
        mem.store32(OUTPUT + 4, BUFFER);
        mem.store32(OUTPUT + 8, at + length + 4);
        // Pass a null callback to write the already populated tag objects as-is.
        start(0x1056D8D8, wrapper, OUTPUT, 0);
        until(RETURN, 500_000);
        expect("serialized MakerNote", cpu.getReg(4), 1);
        expect("leading guard", mem.load32(start - 4), 0xA5A5A5A5);
        expect("trailing guard", mem.load32(start + length), 0xA5A5A5A5);
        expect("maker prefix", mem.load32(start), dng ? 0x50454E54 : 0x414F4300);
        if (dng) expect("maker suffix", mem.load32(start + 4), 0x41582000);
        expect("big-endian marker", mem.loadUnsigned16(start + prefix - 2), 0x4D4D);
        expect("serialized count", mem.loadUnsigned16(start + prefix), 101);

        // A separate firmware reader sees a fully populated in-memory cache.
        call(0x10579730, INPUT);
        call(0x10579B28, INPUT, BUFFER, at + length);
        mem.store32(INPUT + 0x10, at + length);
        call(0x10579AE2, INPUT, origin);
        int list = mem.load32(dir + 4);
        int nextValue = prefix + 2 + 101 * 12 + 4;
        expect("no next directory", mem.load32(start + nextValue - 4), 0);
        for (int i = 0; i < 101; i++) {
            int obj = mem.load32(list + 4 * i);
            int entry = start + prefix + 2 + 12 * i;
            expect("serialized number and type", mem.load32(entry), mem.load32(obj));
            expect("serialized count", mem.load32(entry + 4), mem.load32(obj + 4));
            int bytes = call(0x1056D350, obj);
            int id = mem.loadUnsigned16(obj);
            // 0404..0406 have empty default values in these two directory factories.
            if (bytes < 0 || bytes > 0x8000 || (bytes == 0) != (id >= 0x0404 && id <= 0x0406)) {
                throw new AssertionError("unexpected tag size " + bytes + " for " + Integer.toHexString(id));
            }
            int source = bytes <= 4 ? obj + 8 : mem.load32(obj + 12);
            int stored = entry + 8;
            if (bytes > 4) {
                expect("serialized offset", mem.load32(entry + 8), at + nextValue - origin);
                int relative = switch (id) {
                    case 0x0207 -> dng ? 0x510 : 0x50C;
                    case 0x0220 -> dng ? 0xC6C : 0xC68;
                    case 0x022B -> dng ? 0xEBC : 0xEB8;
                    default -> -1;
                };
                if (relative >= 0) expect("lens/codec/status placement", nextValue, relative);
                stored = start + nextValue;
                nextValue += (bytes + 3) & ~3;
            }
            int value = bytes <= 4 ? READ_TAG + 8 : READ_TAG + 0x40;
            mem.store32(READ_TAG, -1);
            mem.store32(READ_TAG + 4, -1);
            mem.store32(READ_TAG + 12, bytes <= 4 ? 0 : value);
            for (int j = 0; j < bytes; j++) mem.store8(value + j, mem.loadUnsigned8(source + j) ^ 255);
            expect("native readback", call(0x1056D45E, READ_TAG, INPUT, entry - BUFFER - origin), 1);
            expect("read number and type", mem.load32(READ_TAG), mem.load32(obj));
            expect("read count", mem.load32(READ_TAG + 4), mem.load32(obj + 4));
            for (int j = 0; j < bytes; j++) {
                expect("stored value", mem.loadUnsigned8(stored + j), mem.loadUnsigned8(source + j));
                expect("read value", mem.loadUnsigned8(value + j), mem.loadUnsigned8(source + j));
            }
        }
        expect("independent aligned size", nextValue, length);
    }
}
