/** Independent, bounded inspection of the bytes offered to the drive.
 * JPEG TIFF offsets are relative to Exif, DNG MakerNote offsets to PENTAX. */
final class K5MediaHeader {
    private final K5CpuComChecks rt;
    private final boolean jpg, dng;
    private final int meta;
    private int base, length, preview, rawBytes;

    K5MediaHeader(K5CpuComChecks rt, int image, boolean jpg, boolean dng) {
        this.rt = rt;
        meta = image + 0x2A8;
        this.jpg = jpg;
        this.dng = dng;
    }

    private static void expect(String name, int actual, int wanted) { K5StillChecks.expect(name, actual, wanted); }
    private int address(int offset, int bytes) {
        if (offset < 0 || bytes < 0 || offset > length - bytes) throw new AssertionError("outside file header");
        return base + offset;
    }
    private int half(int off) { return rt.u16(address(off, 2)); }
    private int word(int off) { return rt.word(address(off, 4)); }

    private int directory(int off, int count) {
        expect("directory size", half(off), count);
        int prev = -1;
        for (int i = 0; i < count; i++) {
            int id = half(off + 2 + 12 * i);
            if (id <= prev) throw new AssertionError("unordered TIFF keys");
            prev = id;
        }
        return word(off + 2 + 12 * count);
    }

    private int entry(int dir, int id) {
        for (int i = 0; i < half(dir); i++) {
            int e = dir + 2 + 12 * i;
            if (half(e) == id) return e;
        }
        return -1;
    }

    private int tag(int dir, int id) {
        int e = entry(dir, id);
        if (e < 0) throw new AssertionError("missing TIFF key " + Integer.toHexString(id));
        return word(e + 8);
    }

    private void checkMaker(int blob) {
        expect("MakerNote start", blob, jpg ? 0x478 : dng ? 0x382 : 0x32A);
        expect("prefix", word(blob), dng ? 0x50454E54 : 0x414F4300);
        if (dng) expect("PENTAX suffix", word(blob + 4), 0x41582000);
        int dir = blob + (dng ? 10 : 6);
        expect("MakerNote endian", half(dir - 2), 0x4D4D);
        expect("last MakerNote directory", directory(dir, jpg ? 99 : 101), 0);
        int origin = dng ? blob : 0;
        int report = tag(dir, 0x0205);
        expect("mode report length", word(entry(dir, 0x0205) + 4), 22);
        rt.checkExposureReport(address(origin + report, 22));
        int bytes = tag(dir, 3);
        K5MediaChecks.checkBytes(rt, 1, address(origin + tag(dir, 4), bytes), bytes);
        int[] ids = {0x0220, 0x0404, 0x0405, 0x0406};
        int[] sizes = {59, 0x826, 0x5E88, 0x1014};
        int[] fields = {0x6DC, 0x6E4, 0x6EC, 0x730};
        for (int i = 0; i < ids.length; i++) {
            int e = entry(dir, ids[i]);
            if (jpg && (i == 0 || i == 2)) {
                expect("RAW-only MakerNote tag", e, -1);
                continue;
            }
            if (e < 0) throw new AssertionError("missing image metadata");
            expect("MakerNote block size", word(e + 4), sizes[i]);
            int output = address(origin + word(e + 8), sizes[i]);
            int skip = i == 0 ? 2 : 0;
            if (i == 0) expect("14-bit table prefix", rt.u16(output), 3);
            int source = rt.word(meta + fields[i]);
            if (source == 0) throw new AssertionError("empty metadata source");
            expect("packed length", rt.word(meta + fields[i] + 4), sizes[i] - skip);
            for (int j = 0; j < sizes[i] - skip; j++) {
                expect("serialized metadata", rt.u8(output + skip + j), rt.u8(source + j));
            }
        }
    }

    void check(int src, int n) {
        expect("first segment size", n, jpg ? 0xE580 : dng ? 0x27900 : 0x1A4A0);
        if (jpg) {
            expect("SOI APP1", rt.word(src), 0xFFD8FFE1);
            expect("APP1 length", rt.u16(src + 4), n - 2);
            expect("Exif", rt.word(src + 6), 0x45786966);
            expect("Exif zeros", rt.u16(src + 10), 0);
        }
        base = src + (jpg ? 12 : 0);
        length = n - (base - src);
        expect("TIFF header", word(0), 0x4D4D002A);
        expect("first IFD", word(4), 8);
        int next = directory(8, jpg ? 14 : dng ? 38 : 22);
        int exif = tag(8, 0x8769);
        expect("end of Exif", directory(exif, jpg ? 30 : dng ? 20 : 22), 0);
        expect("end of GPS", directory(tag(8, 0x8825), 1), 0);
        checkMaker(dng ? tag(8, 0xC634) : tag(exif, 0x927C));
        int raw = 8, full;
        if (dng) {
            expect("DNG next IFD", next, 0);
            expect("RGB thumbnail", tag(8, 0x0117), 160 * 120 * 3);
            expect("thumbnail end", tag(8, 0x0111) + tag(8, 0x0117), n);
            int sub = tag(8, 0x014A);
            raw = word(sub);
            full = word(sub + 4);
            expect("DNG raw directory end", directory(raw, 25), 0);
            expect("DNG preview directory end", directory(full, 19), 0);
        } else {
            full = directory(next, jpg ? 6 : 8);
            int bytes = tag(next, 0x0202);
            K5MediaChecks.checkBytes(rt, 2, address(tag(next, 0x0201), bytes), bytes);
            if (jpg) {
                expect("JPEG last IFD", full, 0);
                expect("JPEG width", tag(exif, 0xA002), 4928);
                expect("JPEG height", tag(exif, 0xA003), 3264);
                return;
            }
            expect("PEF preview directory end", directory(full, 8), 0);
        }
        expect("RAW width", tag(raw, 0x0100), 4992);
        expect("RAW height", tag(raw, 0x0101), 3284);
        expect("RAW precision", tag(raw, 0x0102) >>> 16, 14);
        expect("RAW compression", tag(raw, 0x0103) >>> 16, dng ? 7 : 0xFFFF);
        expect("RAW start", tag(raw, 0x0111), n);
        rawBytes = tag(raw, 0x0117);
        expect("declared RAW strip", rawBytes, dng ? 72 + 32 + 2 : 32);
        expect("preview width", tag(full, 0x0100), 4928);
        expect("preview height", tag(full, 0x0101), 3264);
        expect("preview length", tag(full, dng ? 0x0117 : 0x0202), K5MediaChecks.size(3));
        preview = tag(full, dng ? 0x0111 : 0x0201);
        expect("aligned preview", preview, n + ((rawBytes + 31) & ~31));
    }

    int preview() { return preview; }

    void strip(int src, int n) {
        expect("transfer size", n, dng ? 128 : 32);
        if (dng) {
            expect("lossless JPEG marker", rt.word(src), 0xFFD8FFC3);
            expect("sample precision", rt.u8(src + 6), 14);
            expect("scan height", rt.u16(src + 7), 3284);
            expect("scan width", rt.u16(src + 9), 2496);
            expect("components", rt.u8(src + 11), 2);
            expect("EOI", rt.u16(src + rawBytes - 2), 0xFFD9);
        }
        int payload = src + (dng ? 72 : 0);
        for (int j = 0; j < 32; j++) expect("RAW fixture", rt.u8(payload + j), 0x80 + j);
    }
}
