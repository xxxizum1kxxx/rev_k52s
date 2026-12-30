import com.nikonhacker.emu.memory.DebuggableMemory;

/** Stock file managers, all MakerNote callbacks and a bounded in-memory TIFF stream. */
final class K5CaptureTags {
    private static final int WRITER = 0xC0C00000, STREAM = WRITER + 0x500;
    private static final int INPUT = WRITER + 0x800, READ_TAG = WRITER + 0x1000;
    private static final int READER = WRITER + 0x30000, RESTORED = READER + 0x1000;
    private static final int FILE = 0xC0D00000, CAPACITY = 0x20000;
    private static final int COLUMNS = 72, ROWS = 24, CELLS = COLUMNS * ROWS;
    private static final int PLANE = 0xC1000000, STRIDE = 0x10000;
    private static final int TRAILER = 0x12345678;
    private static final int GRID_BYTES = 8 + 14 * CELLS;
    private final K5ImageRtos rt;
    private final DebuggableMemory mem;
    private final int meta, colour, stats;

    K5CaptureTags(K5ImageRtos rt, int meta) {
        this.rt = rt;
        mem = rt.mem;
        this.meta = meta;
        colour = word(meta + 0x684);
        stats = word(meta + 0x688);
        expect("colour block", colour, K5StillChecks.ISP + 0x2730);
        expect("statistics block", stats, K5StillChecks.ISP + 0x2240);
        expect("codec block", word(meta + 0x68C), K5StillChecks.ISP + 0x1394);
        expect("boot dimensions", word(0xC0005DB4), COLUMNS << 16 | ROWS);
        expect("registered 0404 size", word(0xC005E404), 0x826);
        expect("registered 0405 size", word(0xC005E408), GRID_BYTES);
        expect("registered 0406 size", word(0xC005E40C), 0x1014);
        expect("initial parameter", word(colour + 0x1A4C), 0x1000);

        // No sensor samples. Give the six arrays and the three embedded
        // tables different values so a swap, truncation or repeat is visible.
        mem.store32(stats, COLUMNS << 16 | ROWS);
        mem.store32(stats + 28, TRAILER);
        for (int i = 0; i < 6; i++) {
            int src = PLANE + i * STRIDE;
            mem.store32(stats + 4 + 4 * i, src);
            for (int j = 0; j < CELLS; j++) {
                if (i < 5) mem.store16(src + 2 * j, (i + 1) * 0x2000 + j);
                else mem.store32(src + 4 * j, 0x1A2B3000 + j);
            }
        }
        mark(0xD8, 32);
        mark(0x158, 0x1800);
        mem.store32(colour + 0x1A4C, 0x3456); // Distinguish a copied level from the initial value.
    }

    private int u8(int p) { return rt.u8(p); }
    private int u16(int p) { return rt.u16(p); }
    private int word(int p) { return rt.word(p); }
    private static void expect(String name, int got, int want) { K5StillChecks.expect(name, got, want); }

    private void mark(int start, int count) {
        for (int i = start; i < start + count; i++) mem.store8(colour + i, (i * 17 + 13 * (i >>> 8)) & 255);
    }

    private void same(int a, int b, int count) {
        for (int j = 0; j < count; j++) expect("buffer byte", u8(a + j), u8(b + j));
    }

    private int block(int manager, int slot, int field, int length) {
        int p = word(manager + slot);
        if (p == 0) throw new AssertionError("missing task 30 work area");
        expect("manager buffer", word(meta + field), p);
        expect("manager length", word(meta + field + 4), length);
        return p;
    }

    void checkBuffers(int manager, int codec) {
        int table = block(manager, 0x378, 0x6DC, 57);
        same(table, word(meta + 0x68C), 12);
        for (int i = 0; i < 15; i++) {
            expect("code value", u16(table + 12 + 2 * i) << 4, u16(codec + 0x1A + 2 * i));
            expect("code length", u8(table + 42 + i), u16(codec + 0x38 + 2 * i));
        }

        int a = block(manager, 0x380, 0x6E4, 0x826);
        expect("0404 version and first length", word(a), 0x00020410);
        expect("0404 second length", u16(a + 4), 0x410);
        for (int i = 0; i < 2; i++) {
            int p = a + 6 + i * 0x410;
            same(p, colour + 0xD8, 16);
            same(p + 16, colour + 0x1158 + i * 0x400, 0x400);
        }
        int b = block(manager, 0x37C, 0x6EC, GRID_BYTES);
        expect("0405 dimensions", word(b), word(stats));
        expect("0405 trailer", word(b + GRID_BYTES - 4), TRAILER);
        for (int i = 0; i < 6; i++) same(b + 4 + i * 2 * CELLS, PLANE + STRIDE * i, (i < 5 ? 2 : 4) * CELLS);
        int c = block(manager, 0x384, 0x730, 0x1014);
        expect("0406 header", word(c), 0x00011010);
        same(c + 4, colour + 0xE8, 16);
        same(c + 20, colour + 0x158, 0x1000);
    }

    // Parse the emitted bytes independently of the in-memory tag lookup.
    private int entry(int directory, int id) {
        int count = u16(directory);
        if (count > 101) throw new AssertionError("unexpected directory size");
        for (int i = 0; i < count; i++) {
            int e = directory + 2 + 12 * i;
            if (u16(e) == id) return e;
        }
        throw new AssertionError("missing TIFF tag " + Integer.toHexString(id));
    }

    private int value(int directory, int id) { return word(entry(directory, id) + 8); }

    private void checkMaker(boolean dng, int carrier, int mode, int[] lens, byte[] horizon) throws Exception {
        int blob = FILE + word(carrier + 8);
        int origin = dng ? blob : FILE;
        int prefix = dng ? 10 : 6;
        int dir = blob + prefix;
        expect("outer count", word(carrier + 4), 0x19000);
        expect("outer type", u16(carrier + 2), dng ? 1 : 7);
        expect("embedded block offset", blob - FILE, dng ? 0x382 : 0x32A);
        expect("maker prefix", word(blob), dng ? 0x50454E54 : 0x414F4300);
        if (dng) expect("maker suffix", word(blob + 4), 0x41582000);
        expect("maker endian", u16(dir - 2), 0x4D4D);
        expect("serialized tags", u16(dir), 101);
        expect("end of directories", word(dir + 2 + 12 * 101), 0);
        K5TiffInput input = new K5TiffInput(mem, rt::call, INPUT, READ_TAG, GRID_BYTES, FILE,
                blob - FILE + word(carrier + 4), origin);
        int list = word(WRITER + 0x170);
        int next = dir + 2 + 12 * 101 + 4;
        for (int i = 0; i < 101; i++) {
            int obj = word(list + 4 * i);
            int e = dir + 2 + 12 * i;
            expect("serialized ID and type", word(e), word(obj));
            expect("serialized count", word(e + 4), word(obj + 4));
            int n = rt.call(0x1056D350, obj);
            if (n < 1 || n > GRID_BYTES) throw new AssertionError("MakerNote byte count " + n);
            int tag = input.read(e, n);
            if (u16(e) == 0x007E) {
                mem.store32(READER + 0x10, RESTORED);
                rt.call(0x106666B0, READER, tag);
            }
            if (n <= 4) same(e + 8, obj + 8, n);
            else {
                expect("payload offset", word(e + 8), next - origin);
                same(next, word(obj + 12), n);
                next += (n + 3) & ~3;
            }
        }
        expect("aligned directory length", next - blob, dng ? 0x87D8 : 0x87D4);
        expect("unused carrier tail", word(next), 0xA5A5A5A5);
        expect("firmware length", rt.call(0x1056D92E, WRITER + 0x15C), next - blob);
        expect("MakerNote level", value(dir, 0x007E), 0x3456);
        expect("restored MakerNote level", word(RESTORED + 0x1A4C), 0x3456);
        expect("correction bytes", u16(entry(dir, 0x007D) + 8), (mode & 1) << 8 | (mode >> 1));
        int record = origin + value(dir, 0x0207);
        for (int b : lens) expect("file lens", u8(record++), b);
        record = origin + value(dir, 0x022B);
        for (byte b : horizon) expect("file horizon", u8(record++), b & 255);
        int table = origin + value(dir, 0x0220);
        expect("14-bit marker", u16(table), 3);
        same(table + 2, word(meta + 0x6DC), 57);
        int[] fields = {0x6E4, 0x6EC, 0x730};
        for (int i = 0; i < fields.length; i++) {
            int source = meta + fields[i];
            same(origin + value(dir, 0x0404 + i), word(source), word(source + 4));
        }
        checkStatsReader(origin + value(dir, 0x0405));
    }

    private void checkStatsReader(int serialized) throws Exception {
        int out = PLANE + STRIDE * 7;
        for (int i = 0; i < 6; i++) mem.store32(out + 4 + i * 4, out + STRIDE * (i + 1));
        rt.call(0x104CE4FE, 0, serialized, out);
        expect("readback dimensions", word(out), word(stats));
        expect("readback trailer", word(out + 28), TRAILER);
        for (int i = 0; i < 6; i++) same(word(out + 4 + i * 4), PLANE + i * STRIDE, (i < 5 ? 2 : 4) * CELLS);
    }

    private int readDirectory(K5TiffInput input, int dir, int count) throws Exception {
        if (dir < FILE + 8 || dir > FILE + CAPACITY - 6 - 12 * count)
            throw new AssertionError("directory outside TIFF stream");
        expect("outer directory count", u16(dir), count);
        int prev = -1;
        for (int i = 0; i < count; i++) {
            int e = dir + 2 + 12 * i;
            if (u16(e) <= prev) throw new AssertionError("unsorted TIFF keys");
            prev = u16(e);
            // The first eight bytes of a wire entry match a ROM tag object's
            // ID/type/count. 0x1056D350 uses only the type and count.
            input.read(e, rt.call(0x1056D350, e));
        }
        return word(dir + 2 + 12 * count);
    }

    void serialize(int root, boolean dng, boolean compressed, int height, int mode,
                   int[] lens, byte[] horizon) throws Exception {
        expect("file constructor", rt.call(dng ? 0x1057A770 : 0x105823CC, WRITER), WRITER);
        rt.call(dng ? 0x1057A964 : 0x105825BC, WRITER);
        int maker = WRITER + (dng ? 0x260 : 0x24C);
        expect("factory tags", word(WRITER + 0x174) - word(WRITER + 0x170), 4 * 101);
        expect("maker callback", word(word(maker + 4) + 0x2C), 0x10588A38);
        rt.call(0x1058E5FA, STREAM);
        mem.store32(STREAM + 4, FILE);
        mem.store32(STREAM + 8, CAPACITY);
        for (int p = FILE - 4; p <= FILE + CAPACITY; p += 4) mem.store32(p, 0xA5A5A5A5);
        expect("TIFF writer", rt.call(dng ? 0x1057AA9A : 0x105826DE, WRITER, STREAM, root), 1);
        rt.checkTagCallbacks(101);
        expect("maker metadata", word(maker + 0x64), meta);
        expect("leading guard", word(FILE - 4), 0xA5A5A5A5);
        expect("trailing guard", word(FILE + CAPACITY), 0xA5A5A5A5);
        expect("big-endian TIFF", word(FILE), 0x4D4D002A);
        expect("first directory", word(FILE + 4), 8);
        int primary = FILE + 8;
        K5TiffInput input = new K5TiffInput(mem, rt::call, INPUT, READ_TAG, 0x19000, FILE, CAPACITY, FILE);
        int next = readDirectory(input, primary, dng ? 38 : 22);
        int exif = FILE + value(primary, 0x8769);
        int gps = FILE + value(primary, 0x8825);
        expect("Exif end", readDirectory(input, exif, dng ? 20 : 22), 0);
        expect("GPS end", readDirectory(input, gps, 1), 0);
        int raw = primary;
        int thumb, preview;
        if (dng) {
            expect("DNG primary end", next, 0);
            int sub = entry(primary, 0x014A);
            expect("SubIFD count", word(sub + 4), 2);
            raw = FILE + word(FILE + word(sub + 8));
            thumb = primary;
            preview = FILE + word(FILE + word(sub + 8) + 4);
            expect("RAW end", readDirectory(input, raw, 25), 0);
            expect("preview end", readDirectory(input, preview, 19), 0);
            expect("thumbnail photo interpretation", value(thumb, 0x0106) >>> 16, 2);
            expect("thumbnail bytes", value(thumb, 0x0117), 160 * 120 * 3);
            expect("thumbnail start", value(thumb, 0x0111), 0x19800);
            expect("DNG strip start", value(raw, 0x0111), 0x19800 + 160 * 120 * 3);
            expect("BGGR pattern", value(raw, 0x828E), 0x02010100);
            expect("DNG WhiteLevel", value(raw, 0xC61D), 0x3456);
            int crop = FILE + value(raw, 0xC61F);
            expect("crop x", word(crop), 22);
            expect("crop y", word(crop + 4), 10);
            int size = FILE + value(raw, 0xC620);
            expect("crop width", word(size), 4928);
            expect("crop height", word(size + 4), 3264);
        } else {
            thumb = FILE + next;
            preview = FILE + readDirectory(input, thumb, 8);
            expect("preview end", readDirectory(input, preview, 8), 0);
            expect("no thumbnail JPEG supplied", value(thumb, 0x0202), 0);
            expect("PEF strip start", value(raw, 0x0111), 0x19480);
            int cfa = FILE + value(exif, 0xA302);
            expect("PEF repeat", word(cfa), 0x00020002);
            expect("PEF BGGR pattern", word(cfa + 4), 0x02010100);
        }
        expect("thumbnail width", value(thumb, 0x0100), 160);
        expect("thumbnail height", value(thumb, 0x0101), 120);
        expect("preview width", value(preview, 0x0100), 4928);
        expect("preview height", value(preview, 0x0101), 3264);
        expect("no preview JPEG supplied", value(preview, dng ? 0x0117 : 0x0202), 0);
        expect("TIFF width", value(raw, 0x0100), 4992);
        expect("TIFF height", value(raw, 0x0101), height);
        expect("sample bits", value(raw, 0x0102) >>> 16, dng && !compressed ? 16 : 14);
        expect("compression", value(raw, 0x0103) >>> 16, compressed ? dng ? 7 : 0xFFFF : 1);
        expect("strip bytes", value(raw, 0x0117), compressed ? dng ? 106 : 32 : 4992 * height * 2);
        expect("RAW descriptor strip offset", value(raw, 0x0111), word(word(root + 20) + 0x30));
        int carrier = dng ? entry(primary, 0xC634) : entry(exif, 0x927C);
        checkMaker(dng, carrier, mode, lens, horizon);
    }
}
