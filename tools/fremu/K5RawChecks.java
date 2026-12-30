import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** Native still RAW stores, codec tables, descriptor handoff and file headers. */
final class K5RawChecks extends K5StillChecks {
    private final K5FileTags tags;

    K5RawChecks(DebuggableMemory mem, FrCPUState cpu, FrEmulator emu, K5FileTags tags) {
        super(mem, cpu, emu);
        this.tags = tags;
        // Ordinary RAM stands in for codec registers. No device starts or transfers data.
        mem.map(CODEC, 0x1000, true, true, false);
    }

    private static final int BULB = 0xC0A20000;
    private static final int DIM = BULB + 0x1000;
    private static final int INPUT = BULB + 0x2000;
    private static final int OUTPUT = BULB + 0x3000;

    private void checkStore(int[] pixels, int width, int bits) throws Exception {
        int end = OUTPUT + pixels.length * (bits == 12 ? 3 : 4) / 2;
        mem.store16(DIM + 0x60, width);
        mem.store16(DIM + 0x62, pixels.length / width);
        for (int i = 0; i < pixels.length; i++) mem.store32(INPUT + i * 4, pixels[i]);
        for (int p = OUTPUT - 4; p < end + 4; p++) mem.store8(p, 0xA5);
        call(bits == 12 ? 0x10530804 : 0x10530880, BULB, INPUT, OUTPUT);
        expect("source cursor", cpu.getReg(5), INPUT + pixels.length * 4);
        expect("destination cursor", cpu.getReg(6), end);
        expect("leading guard", mem.load32(OUTPUT - 4), 0xA5A5A5A5);
        expect("trailing guard", mem.load32(end), 0xA5A5A5A5);
        int dst = OUTPUT;
        for (int i = 0; i < pixels.length; i += 2) {
            expect("first input", mem.load32(INPUT + 4 * i), pixels[i]);
            expect("second input", mem.load32(INPUT + 4 * i + 4), pixels[i + 1]);
            int a = (int) Math.min(Integer.toUnsignedLong(pixels[i]), (1 << bits) - 1);
            int b = (int) Math.min(Integer.toUnsignedLong(pixels[i + 1]), (1 << bits) - 1);
            if (bits == 12) {
                int packed = (mem.loadUnsigned8(dst) << 16) | (mem.loadUnsigned8(dst + 1) << 8)
                        | mem.loadUnsigned8(dst + 2);
                expect("12-bit pair", packed, (a << 12) | b);
                dst += 3;
            } else {
                expect("14-bit pair in two BE16 words", mem.load32(dst), (a << 16) | b);
                dst += 4;
            }
        }
    }

    void verifyStores() throws Exception {
        mem.store32(BULB + 0x68, DIM);
        // Both lanes see the full 14-bit range. Widths are multiples of four for both paths.
        int[] sweep = new int[64];
        for (int base = 0; base < 0x4000; base += 32) {
            for (int i = 0; i < 32; i++) {
                sweep[2 * i] = base + i;
                sweep[2 * i + 1] = 0x3FFF - base - i;
            }
            checkStore(sweep, 32, 12);
            checkStore(sweep, 32, 14);
        }
        int[] boundary = { 0xABC, 0xDEF, 0x3FFF, 0x4000, 0x4001, 0, -1, Integer.MIN_VALUE };
        checkStore(boundary, 4, 12);
        checkStore(boundary, 4, 14);
        System.out.println("Slice Bulb stores: 12-bit packed, 14-bit BE16, both lanes and saturation [PASS]");
    }

    private static final int CODEC = 0x40090000;
    private static final int DESC = 0xC0A30000;
    private static final int CODES = DESC + 0x100;
    private static final int LENGTHS = DESC + 0x200;

    void verifyHuffman() throws Exception {
        int[] codes = { 0xF00, 0xC00, 0x800, 0, 0x400, 0xA00, 0xE00, 0xF80, 0xFC0, 0xFE0,
                        0xFF0, 0xFF8, 0xFFC, 0xFFE, 0xFFF };
        int[] lengths = { 5, 3, 3, 2, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 12 };
        for (int mask : new int[] { 0, 1, 2, 3, 7 }) {
            boolean custom = (mask & 4) != 0;
            mem.store8(DESC + 0x20, custom ? 1 : 0);
            mem.store32(DESC + 0x28, (mask & 1) != 0 ? CODES : 0);
            mem.store32(DESC + 0x2C, (mask & 2) != 0 ? LENGTHS : 0);
            for (int i = 0; i < 15; i++) {
                mem.store16(CODES + 2 * i, custom ? codes[14 - i] : 0xCCCC);
                mem.store16(LENGTHS + 2 * i, custom ? lengths[14 - i] : 0xCCCC);
            }
            for (int i = 0x18; i <= 0x56; i += 2) mem.store16(CODEC + i, 0xAAAA);
            start(0x10524808);
            cpu.setReg(8, DESC + 0x300);
            cpu.setReg(9, DESC);
            cpu.setReg(14, STACK + 0x100);
            until(0x105249CA); // After the table setter, before the next optional transfer.
            boolean written = (mask & 3) == 3;
            call(0x10695754, 0, CODES + 0x40, LENGTHS + 0x40);
            for (int i = 0; i < 15; i++) {
                int j = custom ? 14 - i : i;
                expect("descriptor code", mem.loadUnsigned16(CODES + 2 * i), written ? codes[j] : 0xCCCC);
                expect("descriptor length", mem.loadUnsigned16(LENGTHS + 2 * i), written ? lengths[j] : 0xCCCC);
                expect("MMIO code", mem.loadUnsigned16(CODEC + 0x1A + 2 * i), written ? codes[j] << 4 : 0xAAAA);
                expect("MMIO length", mem.loadUnsigned16(CODEC + 0x38 + 2 * i), written ? lengths[j] : 0xAAAA);
                expect("code readback", mem.loadUnsigned16(CODES + 0x40 + 2 * i), written ? codes[j] << 4 : 0xAAA8);
                expect("length readback", mem.loadUnsigned16(LENGTHS + 0x40 + 2 * i), written ? lengths[j] : 0xA);
            }
            expect("register before codes", mem.loadUnsigned16(CODEC + 0x18), 0xAAAA);
            expect("register after lengths", mem.loadUnsigned16(CODEC + 0x56), 0xAAAA);
        }
        System.out.println("PRIME II: 15 code/length pairs, default, supplied and absent tables [PASS]");
    }

    private static final int JOB = ISP + 0x1374;
    private static final int META = ISP + 0x2A8;
    private static final int WORKER = ISP + 0x6000;
    private static final int GROUP = 0xC0A40000;
    private static final int RAW = GROUP + 0xD0;
    private static final int WRITER = GROUP + 0x1000;
    private static final int MANAGER = GROUP + 0x2000;
    private static final int ROOT = MANAGER + 0x304;
    private static final int PARAMS = GROUP + 0x3000;
    private static final int TABLE = GROUP + 0x5000;
    private static final int FRAME = GROUP + 0x6000;
    private static final int ENCODED = GROUP + 0x7100;
    private static final int PLAIN = GROUP + 0x8000;
    private static final int CAPTURE = 0xC0A50000;
    private static final int WIDTH = 4992;
    private static final int PAYLOAD = 32;

    private void loadFrame(int slot, int bits) throws Exception {
        start(0x1052D4C2, CAPTURE);
        until(0x1052D6BA); // Slots 0 and 1 complete, before importing unrelated LV descriptors.
        int source = call(0x1052D8F4, CAPTURE, slot);
        expect("capture slot", source, CAPTURE + (slot == 0 ? 0x70 : 0x218));
        expect("stock stride selector", mem.load32(source + 0x6C), 7);
        expect("stock precision selector", mem.load32(source + 0x70), 5);
        expect("stock CFA selector", mem.load32(source + 0x68), 3);
        if (bits == 12) {
            // Counterfactual control only. Neither stock still slot requests this layout.
            mem.store32(source + 0x6C, 4);
            mem.store32(source + 0x70, 4);
        }
        call(0x1052B458, CAPTURE, slot, FRAME, FRAME + 0x100);
        int height = slot == 0 ? 3284 : 3344;
        int stride = bits == 14 ? WIDTH * 2 : WIDTH * 3 / 2;
        expect("frame dimensions", mem.load32(FRAME + 0x10), (WIDTH << 16) | height);
        expect("active area", mem.load32(FRAME + 0x18), (4928 << 16) | 3264);
        expect("row stride", mem.load32(FRAME + 0x14), stride);
        expect("frame size", call(0x10512FEE, FRAME), stride * height);
        expect("stock parameter pair", mem.load32(FRAME + 0x24), 0x01000100);
        start(0x1050933C, ISP, FRAME, FRAME + 0x100);
        until(0x10509502); // Includes the CFA handoff. Stop before the filesystem singleton.
        expect("frame CFA", mem.load32(FRAME + 4), 3);
        expect("metadata CFA", mem.load32(META + 0x708), 3);
        expect("imported precision", mem.loadUnsigned8(ISP + 0x1B0), bits == 14 ? 1 : 0);
        expect("imported size", mem.load32(ISP + 0x1C4), stride * height);
    }

    private void setupFormat(int bits, boolean dng, int format) throws Exception {
        mem.store8(SETTINGS + 0xEA + 0x4E, format);
        mem.store8(SETTINGS + 0xEA + 0x8A, dng ? 1 : 0);
        call(0x10510186, ISP);
        expect("JPEG requested", mem.loadUnsigned8(ISP + 0x40), format == 2 ? 1 : 0);
        expect("RAW requested", mem.loadUnsigned8(ISP + 0x41), 1);
        expect("compression requested", mem.loadUnsigned8(ISP + 0x45), 1);
        call(0x1050931E, ISP, PLAIN);
        call(0x10509330, ISP, ENCODED);
        call(0x1050D38E, ISP);
        expect("codec predictor seed", mem.loadUnsigned16(JOB + 0x20), dng ? 1 << (bits - 1) : 0);
    }

    private void runCodecWorker(int status) throws Exception {
        // Execute descriptor creation and register setup. Skip only RTOS synchronization,
        // the hardware start/wait and teardown. Supply the two result registers explicitly.
        mem.store32(WORKER + 0x24, WORKER + 0x400);
        start(0x104CDB6A, WORKER, JOB);
        until(0x104CDC0A);
        cpu.pc = 0x104CDC14;
        until(0x10524686);
        cpu.pc = 0x10524690;
        until(0x10524A0C);
        expect("codec width", mem.loadUnsigned16(CODEC + 8), WIDTH);
        expect("codec height", mem.loadUnsigned16(CODEC + 10), mem.loadUnsigned16(FRAME + 0x12));
        expect("codec seed register", mem.loadUnsigned16(CODEC + 0x18), mem.loadUnsigned16(JOB + 0x20));
        mem.store16(CODEC + 6, 0xFFF8 | status);
        mem.store32(CODEC + 0x5C, 0xF8000000 | PAYLOAD);
        cpu.pc = 0x10524A2E;
        until(0x104CDC26);
        cpu.pc = 0x104CDC4A;
        until(0x104CDC82);
        cpu.pc = 0x104CDC8E;
        until(RETURN);
        expect("codec result", mem.load32(JOB + 0x1C), Math.min(status, 3));
        expect("masked byte count", mem.load32(JOB + 0x14), PAYLOAD);
        call(0x1050D414, ISP);
        expect("compression retained", mem.loadUnsigned8(ISP + 0x45), status == 1 ? 0 : 1);
    }

    private void exportTable(int bits, boolean dng) throws Exception {
        // The encoder uses halfword lengths. The shared metadata record stores byte lengths.
        call(0x104CE0A2, WORKER, TABLE, JOB + 0x20);
        int size = call(0x104CE09E, WORKER);
        expect("serialized table size", size, 57);
        mem.store32(META + 0x6DC, TABLE);
        mem.store32(META + 0x6E0, size);
        for (int i = 0; i < 15; i++) {
            expect("exported code", mem.loadUnsigned16(TABLE + 12 + 2 * i) << 4,
                    mem.loadUnsigned16(CODEC + 0x1A + 2 * i));
            expect("exported length", mem.loadUnsigned8(TABLE + 42 + i),
                    mem.loadUnsigned16(CODEC + 0x38 + 2 * i));
        }
        mem.store32(MAKER + 0x10, RAW);
        mem.store32(MAKER + 0x64, META);
        int tag = tags.maker(dng, 0x0220);
        int value = mem.load32(tag + 12);
        for (int i = 0; i < size + 3; i++) mem.store8(value + i, 0xDD);
        expect("MakerNote 0220 dispatch", call(0x10588A38, MAKER, tag), 1);
        expect("MakerNote 0220 prefix", mem.loadUnsigned16(value), bits == 12 ? 1 : 3);
        for (int i = 0; i < size; i++) {
            expect("MakerNote 0220 payload", mem.loadUnsigned8(value + 2 + i), mem.loadUnsigned8(TABLE + i));
        }
        expect("MakerNote 0220 guard", mem.loadUnsigned8(value + size + 2), 0xDD);
    }

    private void checkDngStrip(int bits, boolean compressed) throws Exception {
        int prefix = bits == 12 ? 64 : 72;
        int begin = ENCODED - prefix;
        for (int p = ENCODED - 76; p < ENCODED + PAYLOAD + 4; p++) mem.store8(p, 0xA5);
        start(0x1057CAE6, WRITER, ROOT);
        until(0x1057CB78); // Stop before the preview and thumbnail processing.
        if (!compressed) {
            expect("uncompressed strip", mem.load32(RAW + 0x2C), PLAIN);
            expect("uncompressed size", mem.load32(RAW + 0x18), mem.load32(ISP + 0x1C4));
            return;
        }
        expect("DNG strip", mem.load32(RAW + 0x2C), begin);
        expect("DNG strip size", mem.load32(RAW + 0x18), prefix + PAYLOAD + 2);
        expect("prefix guard", mem.load32(begin - 4), 0xA5A5A5A5);
        expect("SOI and SOF3", mem.load32(begin), 0xFFD8FFC3);
        expect("precision", mem.loadUnsigned8(begin + 6), bits);
        expect("height", mem.loadUnsigned8(begin + 7) * 256 + mem.loadUnsigned8(begin + 8),
                mem.loadUnsigned16(FRAME + 0x12));
        expect("width", mem.loadUnsigned8(begin + 9) * 256 + mem.loadUnsigned8(begin + 10), WIDTH / 2);
        expect("components", mem.loadUnsigned8(begin + 11), 2);
        expect("DHT", mem.loadUnsigned16(begin + 18), 0xFFC4);
        int dhtSize = mem.loadUnsigned16(begin + 20);
        expect("DHT symbol slots", dhtSize - 19, bits + 1);
        int n = 0;
        int code = 0;
        for (int length = 1; length <= 16; length++) {
            int count = mem.loadUnsigned8(begin + 22 + length);
            for (int j = 0; j < count; j++, n++) {
                // The forced 12-bit branch has room for 13 symbols despite counts totaling 15.
                if (n < dhtSize - 19) {
                    int symbol = mem.loadUnsigned8(begin + 39 + n);
                    if (symbol >= 15 || length > 12) throw new AssertionError("Invalid DHT entry");
                    expect("DHT length", mem.loadUnsigned8(TABLE + 42 + symbol), length);
                    expect("canonical DHT code", mem.loadUnsigned16(TABLE + 12 + 2 * symbol), code);
                    code += 1 << (12 - length);
                }
            }
        }
        expect("DHT count sum", n, 15);
        if (bits == 14) {
            expect("DHT code space", code, 4096);
            expect("APP0 after DHT", mem.loadUnsigned16(begin + 20 + dhtSize), 0xFFE0);
        }
        expect("SOS", mem.loadUnsigned16(ENCODED - 12), 0xFFDA);
        expect("predictor and point transform", mem.load32(ENCODED - 4), 0x00010000);
        for (int i = 0; i < PAYLOAD; i++) expect("opaque payload", mem.loadUnsigned8(ENCODED + i), 0xA5);
        expect("EOI and guard", mem.load32(ENCODED + PAYLOAD), 0xFFD9A5A5);
    }

    private int checkTag(boolean dng, int id, int type, int count, int expected) throws Exception {
        int ifd = dng && id != 0xC612 ? 1 : 0;
        int tag = tags.image(dng, ifd, id, type, count);
        mem.store32(tag + 8, 0xDDDDDDDD);
        int rc = call(dng ? 0x1057CD3A : 0x105842BC, WRITER, tag, 0, ifd);
        expect("TIFF tag dispatch", rc, 1);
        expect("TIFF tag " + Integer.toHexString(id), mem.load32(tag + 8),
                type == 3 && count == 1 ? (expected << 16) | 0xDDDD : expected);
        return tag;
    }

    private void checkLongs(int id, int... values) throws Exception {
        int tag = tags.image(true, 1, id, 4, values.length);
        int p = mem.load32(tag + 12);
        for (int i = 0; i < values.length; i++) mem.store32(p + 4 * i, ~values[i]);
        expect("DNG tag dispatch", call(0x1057CD3A, WRITER, tag, 0, 1), 1);
        for (int i = 0; i < values.length; i++) {
            expect("DNG tag " + Integer.toHexString(id), mem.load32(p + 4 * i), values[i]);
        }
    }

    private void checkCfa(boolean dng) throws Exception {
        int[] patterns = { 0x00010102, 0x01000201, 0x01020001, 0x02010100 };
        int stock = mem.load32(META + 0x708);
        for (int i = 0; i < 4; i++) {
            mem.store32(META + 0x708, i);
            if (dng) {
                checkTag(true, 0x828E, 1, 4, patterns[i]);
            } else {
                int tag = tags.pefCfa();
                int value = mem.load32(tag + 12);
                mem.store32(value, -1);
                mem.store32(value + 4, -1);
                expect("PEF Exif dispatch", call(0x105844F6, WRITER, tag), 1);
                expect("PEF repeat pair", mem.load32(value), 0x00020002);
                expect("PEF pattern", mem.load32(value + 4), patterns[i]);
            }
        }
        mem.store32(META + 0x708, stock);
    }

    // Unavailable media still gets slot pointers, so check the return value too.
    // Enumerate the seven Boolean fields decoded by 0x104D1194. This tests
    // only the programmer-visible state, not the SD protocol.
    private void checkMediaGate() throws Exception {
        int input = MANAGER + 0x400;
        mem.store32(GROUP, 1);
        for (int slot = 1; slot >= 0; slot--) {
            mem.store32(MANAGER + 0x8C, slot);
            int flags = MANAGER + 0x40 + 0x34 * slot;
            call(0x104D1212, flags);
            for (int mask = 0; mask < 128; mask++) {
                for (int j = 0; j < 7; j++) mem.store8(input + j, (mask >>> j) & 1);
                call(0x104D1194, flags, input);
                int ready = mask == 0x0B ? 1 : 0;
                expect("media write gate", call(0x104D124A, flags), 1 - ready);
                expect("file slot acceptance", call(0x104D272A, MANAGER, GROUP), ready);
                expect("RAW slot even on rejection", mem.load32(ROOT + 0x14), RAW);
            }
        }
        mem.store32(input, 0x01010001);
        mem.store32(input + 4, 0);
        call(0x104D1194, MANAGER + 0x40, input);
        System.out.println("Media gate: 128 flag combinations on each of two slots [PASS]");
    }

    private void checkFile(int bits, boolean dng, boolean compressed) throws Exception {
        int storedBits = dng && !compressed ? 16 : bits;
        int size = compressed ? PAYLOAD : mem.load32(ISP + 0x1C4);
        call(0x105117F6, ISP, GROUP);
        expect("group mode", mem.load32(GROUP), (compressed ? 1 : 5) + (dng ? 1 : 0));
        expect("internal compression", mem.load32(RAW + 0x1C), compressed ? 3 : 0);
        expect("samples per pixel", mem.load32(RAW + 0x28), 1);
        expect("buffer", mem.load32(RAW + 0x2C), compressed ? ENCODED : PLAIN);
        expect("buffer size", mem.load32(RAW + 0x18), size);
        expect("descriptor metadata", mem.load32(GROUP + 0x114), META);
        expect("file slots accepted", call(0x104D272A, MANAGER, GROUP), 1);
        expect("file class", mem.load32(MANAGER + 0x90), dng ? 2 : 1);
        expect("RAW slot", mem.load32(ROOT + 0x14), RAW);
        mem.store32(ROOT + 4, META);
        mem.store32(META + 0x684, PARAMS);
        int white = bits == 12 ? 0x0BCD : 0x3456;
        mem.store32(PARAMS + 0x1A4C, white);
        if (compressed) exportTable(bits, dng);
        call(dng ? 0x1057CC24 : 0x10584242, WRITER);
        mem.store32(WRITER, ROOT);
        call(0x10585CFE, WRITER);
        call(dng ? 0x1057CE16 : 0x1058439A, WRITER);
        expect("writer RAW slot", mem.load32(WRITER + (dng ? 0x64 : 0x60)), RAW);
        if (dng) {
            checkDngStrip(bits, compressed);
            if (compressed) size += bits == 12 ? 66 : 74;
            checkTag(true, 0xC612, 1, 4, 0x01010000);
            checkTag(true, 0xC61D, 4, 1, white);
            checkTag(true, 0x828D, 3, 2, 0x00020002);
            checkTag(true, 0xC619, 3, 2, 0x00020002);
            checkLongs(0xC61F, 22, 10);
            checkLongs(0xC620, 4928, 3264);
            int[] black = { 0x0101, 0x0202, 0x0303, 0x0404 };
            for (int i = 0; i < 4; i++) mem.store16(META + 0x6B8 + 8 * i, black[i]);
            checkLongs(0xC61A, black);
        }
        checkCfa(dng);
        int height = mem.loadUnsigned16(FRAME + 0x12);
        checkTag(dng, 0x0100, 4, 1, WIDTH);
        checkTag(dng, 0x0101, 4, 1, height);
        checkTag(dng, 0x0116, 4, 1, height);
        checkTag(dng, 0x0102, 3, 1, storedBits);
        int compression = checkTag(dng, 0x0103, 3, 1, compressed ? (dng ? 7 : 0xFFFF) : 1);
        // The reader treats lossless DNG's 7 as its general JPEG enum, despite writer enum 3.
        int decoded = GROUP + 0x400;
        mem.store32(decoded + 0x1C, -1);
        expect("TIFF compression read", call(0x10574E80, 0, decoded, compression), 1);
        expect("reader compression", mem.load32(decoded + 0x1C), compressed ? (dng ? 1 : 3) : 0);
        checkTag(dng, 0x0117, 4, 1, size);
    }

    void verifyFiles() throws Exception {
        mem.store32(0xC005D984, 1); // Already constructed, bypass process-exit registration.
        mem.store32(0xC006C70C, 1);
        checkMediaGate();
        for (int slot = 0; slot <= 1; slot++) {
            for (int bits : new int[] { 12, 14 }) {
                loadFrame(slot, bits);
                for (boolean dng : new boolean[] { false, true }) {
                    for (int format = 1; format <= 2; format++) {
                        for (int status = 0; status < 8; status++) {
                            setupFormat(bits, dng, format);
                            runCodecWorker(status);
                            checkFile(bits, dng, status != 1);
                        }
                    }
                }
            }
        }
        // The stock copy duplicates +0x26. Only unequal synthetic inputs expose it.
        mem.store32(FRAME + 0x24, 0x01230234);
        call(0x104BBE36, FRAME + 0x200, FRAME);
        expect("asymmetric frame copy", mem.load32(FRAME + 0x224), 0x02340234);
        System.out.println("RAW: 128 cases, PEF/DNG tags, MakerNote 0220 and SOF3 framing [PASS]");
        System.out.println("DNG crop: 4928x3264 at (22,10), stock PEF/DNG CFA BGGR [PASS]");
        System.out.println("Stock slots 0/1: 4992x3284/3344, 14-bit. Forced 12-bit DHT declares 15 symbols in 13 slots.");
    }
}
