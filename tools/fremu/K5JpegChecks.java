import java.io.File;

/** JPEG tables and quality calculations on an isolated, booted FR80.
 * The ROM routines write to emulated device memory. No encoded image is needed. */
final class K5JpegChecks extends K5Rtos {
    private static final int DEVICE = 0xC0A41000, VALUE = DEVICE + 0x100;
    private static final int INITIAL = 0x104CB228, FALLBACK = 0x104CB4CE, ADJUST = 0x104CB5BA;
    private static final int CURVE = 0xC0005A88, SECOND = 0xC0005C1C;
    private static final int TABLES = 0x1078E2B8, STILL_TABLES = 0x1078E551;
    private static final int Q0 = 0x40030100, Q1 = 0x40150100;

    K5JpegChecks(File image) throws Exception { super(image, new Services()); }

    private static int clamp(int x, int lo, int hi) { return Math.max(lo, Math.min(hi, x)); }

    static int quantized(int value, int q) {
        int scale = q > 5000 ? (10000 - q) / 50 : 500000 / q;
        return clamp((value * scale + 50) / 100, 1, 255);
    }

    private void tables() throws Exception {
        mem.store32(DEVICE + 12, DEVICE + 0x200);
        mem.store32(DEVICE + 20, DEVICE + 0x300);
        for (int i = 0; i < 128; i++) expect("equal base tables", u8(STILL_TABLES + i), u8(TABLES + i));
        for (int index = 0; index <= 12; index++) {
            int address = index < 4 ? Q0 + 64 * index
                    : index < 12 ? Q0 + (index / 4) * 256 + 16 * (index % 4) : 0;
            expect("first selector", call(0x10691124, DEVICE, index), address);
            expect("still selector", call(0x10691AAC, DEVICE, index), index < 4 ? Q1 + 64 * index : 0);
        }
        for (int q = 1; q <= 10000; q++) {
            // Poison both active banks so identical consecutive results still have to be written.
            for (int i = 0; i < 128; i += 4) {
                mem.store32(Q0 + i, 0);
                mem.store32(Q1 + i, 0);
            }
            call(0x10521328, DEVICE, q);
            call(0x1052241A, DEVICE, q);
            for (int i = 0; i < 128; i++) {
                int v = quantized(u8(TABLES + i), q);
                if (u8(Q0 + i) != v || u8(Q1 + i) != v) {
                    throw new AssertionError("DQT q=" + q + " byte " + i + " expected " + v
                            + " got " + u8(Q0 + i) + "/" + u8(Q1 + i));
                }
            }
        }
        // The first unit also gets both DC/AC code counts and symbol lists.
        for (int c = 0; c < 2; c++) {
            int rom = 0x1078E338 + 208 * c, bank = 0x40030200 + 256 * c;
            expect("DC selector", u8(rom), c);
            expect("AC selector", u8(rom + 29), 16 + c);
            for (int i = 0; i < 28; i++) expect("DC table", u8(bank + i), u8(rom + 1 + i));
            for (int i = 0; i < 178; i++) expect("AC table", u8(bank + 32 + i), u8(rom + 30 + i));
        }
    }

    private int apply(int pc, int q, int target, int measured) throws Exception {
        mem.store32(VALUE, q);
        call(pc, DEVICE, target, measured, VALUE);
        return word(VALUE);
    }

    // Follow the firmware's last midpoint, including its stop when the two bounds meet.
    // The second curve is not sorted at index 6. Do not use library binary search.
    private int lookup(int curve, int scaled) {
        int lo = 0, hi = 100, mid;
        do {
            mid = (lo + hi) / 2;
            if (mid == 0) return 100;
            int threshold = word(curve + 4 * mid);
            if (scaled == threshold) break;
            if (scaled > threshold) lo = mid + 1;
            else hi = mid - 1;
        } while (lo < hi);
        return mid * 100;
    }

    private int initial(int target, int measured) {
        double x = (double) target / measured;
        int p = (int) (x * 100);
        if (p >= 90 && p <= 110) return 9500;
        if (x <= 2 && (p <= 46 || target / 2 >= measured)) return lookup(CURVE, (int) (x * 1000));
        if (p > 193) return 10000;
        double y = (((((-27.893 * x + 220.75) * x - 719.19) * x + 1238.6) * x - 1198) * x + 630.06) * x - 49.384;
        return clamp((int) (y * 100), 100, 10000);
    }

    static int adjusted(int q, int p) {
        int delta;
        if (p > 110) delta = q >= 9500 ? 50 : p > 140 ? 200 : 100;
        else if (p < 90) delta = q < 8000 ? -200 : q < 9000 ? -50 : q < 9500 ? -30 : -100;
        else if (p > 105) delta = q < 8000 ? 70 : q < 9000 ? 50 : 5;
        else if (p < 95) delta = q < 8000 ? -70 : q < 9000 ? -50 : -5;
        else delta = 0;
        // The FR80 compares the subtraction result as an unsigned word.
        return q + delta < 0 ? 10000 : clamp(q + delta, 100, 10000);
    }

    private static int reuse(int q, int p) {
        if (p > 101) {
            int step = p > 120 ? 1000 : p > 110 ? 500 : p > 105 ? 300 : 100;
            return Math.max(1, q - step);
        }
        if (p >= 99) return q;
        int step = p < 60 ? 1500 : p < 70 ? 1200 : p < 80 ? 600 : p < 90 ? 300 : 100;
        return Math.min(9500, q + step);
    }

    private void ratios() throws Exception {
        for (int i = 0; i <= 100; i++) {
            expect("first boot curve", word(CURVE + 4 * i), word(0x1000C100 + 4 * i));
            expect("second boot curve", word(SECOND + 4 * i), word(0x1000C294 + 4 * i));
        }
        expect("second curve before", word(SECOND + 20), 80);
        expect("second curve peak", word(SECOND + 24), 850);
        expect("second curve after", word(SECOND + 28), 89);
        // Offset from exact integer boundaries to isolate the curve logic from
        // rounding in double conversion. Test exact 2:1 separately.
        for (int i = 0; i <= 2200; i++) {
            int target = 4 * i + 1;
            expect("initial quality", apply(INITIAL, 9500, target, 4000), initial(target, 4000));
            expect("fallback quality", apply(FALLBACK, 9500, target, 4000), lookup(SECOND, i));
        }
        // Index 6 is the last midpoint whenever the lookup reaches it.
        // Vary only the RAM copy, then restore it before testing the other paths.
        try {
            mem.store32(SECOND + 24, 85);
            for (int i = 0; i <= 2200; i++) {
                expect("last midpoint", apply(FALLBACK, 9500, 4 * i + 1, 4000), lookup(0x1000C294, i));
            }
        } finally {
            mem.store32(SECOND + 24, 850);
        }
        expect("exact double", apply(INITIAL, 9500, 200, 100), 9900);
        expect("empty first measurement", apply(INITIAL, 9500, 100, 0), 10000);
        expect("empty fallback measurement", apply(FALLBACK, 9500, 100, 0), 9900);
        int[] steps = {100, 101, 199, 200, 201, 299, 300, 301, 499, 500, 501, 999, 1000, 1001, 7999, 8000,
                8300, 8900, 8999, 9000, 9200, 9400, 9499, 9500, 9501, 9999, 10000};
        for (int p = 0; p <= 255; p++) {
            for (int q : steps) {
                expect("second adjustment", apply(ADJUST, q, p * 4 + 1, 400), adjusted(q, p));
                expect("reuse quality", call(0x104CD606, DEVICE, q, p), reuse(q, p));
            }
        }
        for (int q = 100; q <= 300; q++) {
            expect("unsigned subtraction", apply(ADJUST, q, 89, 100), q < 200 ? 10000 : 100);
        }
    }

    // Large RAW preview, slot 3. Inputs are entropy-coded scan lengths, excluding headers.
    private void preview(int first, int second, int next, int full) throws Exception {
        int target = 1376256;
        int q = apply(INITIAL, 9500, target, first * 64);
        expect("preview second sample at " + first, q, next);
        // All vectors use the adjustment branch. The worker's comparison uses the low word.
        if (Integer.compareUnsigned(second * 64 * 100, target * 70 / 100) < 0) {
            throw new AssertionError("preview would use the fallback table");
        }
        q = apply(ADJUST, q, target, second * 64);
        expect("preview full quality at " + first + "/" + second, q, full);
        for (int i = 0; i < 128; i += 4) mem.store32(Q1 + i, 0);
        call(0x1052241A, DEVICE, q);
        for (int i = 0; i < 128; i++) {
            expect("preview DQT", u8(Q1 + i), quantized(u8(STILL_TABLES + i), full));
        }
    }

    private void previewBoundaries() throws Exception {
        // Change one returned byte at either threshold, keeping the other measurement fixed.
        preview(341333, 23893, 200, 130);
        preview(341333, 23894, 200, 100);
        preview(341334, 23893, 100, 100);
        preview(341334, 23894, 100, 10000);
        // Two encodes of the same synthetic RGB input per row. See notes/jpeg-feedback.md.
        preview(341835, 33018, 100, 10000);  // 4:2:0, 18/237
        preview(340468, 32479, 200, 100);    // 4:2:0, 19/236
        preview(421060, 24608, 100, 10000);  // 4:2:2, 38/217
        preview(419466, 23790, 100, 100);    // 4:2:2, 39/216
        System.out.println("JPEG preview: 4 threshold pairs and 4 paired reference encodes [PASS]");
    }

    void verify() throws Exception {
        boot();
        ratios();
        tables();
        previewBoundaries();
        System.out.println("JPEG: 2 engines x 10000 qualities, 2 boot curves, 256 feedback bins [PASS]");
    }
}
