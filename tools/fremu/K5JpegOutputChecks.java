import java.util.Arrays;

/** Task 21 still JPEG requests, task 36 replies and the media gate on task 5.
 * Lengths are deliberately synthetic. Only the device completion is supplied. */
final class K5JpegOutputChecks {
    enum Feedback { FIXED, CAPACITY, BELOW, ABOVE, ERRORS, MEDIA }

    // Slots in the image object, ordered as stored. The worker visits 0, 3, 1, 2.
    private static final int[] ORDER = {0, 3, 1, 2}, EVENT = {3, 5, 4, 2};
    private static final int[] SOURCE = {0xCC8, 0xD00, 0xD1C, 0xD38};
    private static final int[] TARGET = {7148896, 38912, 7168, 1376256};
    private static final int[] CAPACITY = {9293568, 40960, 8192, 1507328};
    private static final int[] FIRST = {120000, 9700, 7168, 400000};
    private static final int[] FACTOR = {8, 2, 0, 8};
    private static final int[] WIDTH = {4928, 640, 160, 4928};
    private static final int[] HEIGHT = {3264, 480, 120, 3264};
    private static final int JPEG = 0x40150400, ERROR = -1;

    private final K5CpuComChecks rt;
    private final int image, flags;
    private final Feedback feedback;
    private final int[] sizes = new int[4];
    private int slot, source, destination, worker, job, pending;
    private int attempts, requests, starts, issued, replies, irqs, callbacks, collected, media, finished;
    private int initial, adjusted, summaries, fileReplies, lastQuality;
    private Trial trial;

    K5JpegOutputChecks(K5CpuComChecks rt, int image, int format, Feedback feedback) {
        this.rt = rt;
        this.image = image;
        this.feedback = feedback;
        flags = (format == 1 ? 0 : 0x01000000) | 0x00010100 | (format == 0 ? 0 : 1);
    }

    private static void expect(String what, int actual, int wanted) { K5StillChecks.expect(what, actual, wanted); }
    private int word(int addr) { return rt.word(addr); }
    private int half(int addr) { return rt.u16(addr); }
    private int size() { return Math.max(0, pending); }
    private boolean enabled(int index) { return (flags & (0x01000000 >>> (8 * index))) != 0; }

    private record Trial(int[] lengths, int... qualities) {}

    private Trial plan() {
        int cap = CAPACITY[slot], a = FIRST[slot], q = slot == 3 ? 100 : 9500;
        if (feedback == Feedback.FIXED || feedback == Feedback.MEDIA) {
            int[] lengths = {0x1020, 0x1020, feedback == Feedback.MEDIA ? K5MediaChecks.size(slot) : 0x1020};
            return slot == 2 ? new Trial(lengths, 9500, 9921, 9971) : new Trial(lengths, 9500, 10000, 10000);
        }
        if (feedback == Feedback.CAPACITY) {
            // An equal length is accepted at first, but rejected inside the retry loop.
            return switch (slot) {
                case 0 -> new Trial(new int[]{a, a, cap + 1, cap, cap - 1}, 9500, 9500, 9495, 8995, 8495);
                case 1 -> new Trial(new int[]{a, 9800, 0, cap, TARGET[slot]}, 9500, 9500, 9500, 8500, 7500);
                case 2 -> new Trial(new int[]{a, a, cap + 1, 0, cap - 1}, 9500, 9500, 9500, 8500, 7500);
                case 3 -> new Trial(new int[]{a, 24000, cap}, 9500, 100, 10000);
                default -> throw new AssertionError(slot);
            };
        }
        if (feedback == Feedback.ERRORS) {
            int step = slot == 0 ? 500 : 1000;
            int[] qualities = new int[3 + (9800 + step - 1) / step];
            qualities[0] = 9500;
            qualities[1] = 10000;
            qualities[2] = 9900;
            for (int i = 3; i < qualities.length; i++) qualities[i] = Math.max(100, qualities[i - 1] - step);
            int[] lengths = new int[qualities.length];
            Arrays.fill(lengths, ERROR);
            return new Trial(lengths, qualities);
        }
        int factor = Math.max(1, FACTOR[slot]);
        int scale = 100 * factor * factor;
        int cutoff = (70 * TARGET[slot] / 100 + scale - 1) / scale;
        if (feedback == Feedback.BELOW) {
            return new Trial(new int[]{a, cutoff - 1, cap}, 9500, q, slot == 2 ? 9900 : q);
        }
        int full = slot == 3 ? 300 : 9550;
        int retry = slot == 0 ? 9050 : slot == 3 ? 100 : 8550;
        return new Trial(new int[]{a, cutoff, ERROR, TARGET[slot]}, 9500, q, full, retry);
    }

    private void begin() {
        expect("JPEG task", rt.current(), 21);
        worker = rt.r(4);
        int message = rt.r(5);
        job = word(message + 4);
        expect("JPEG opcode", word(message + 8), 0x00C00002);
        expect("JPEG image", word(message + 12), image);
        expect("JPEG job", job, image + 0x1940);
        expect("JPEG flags", word(job + 32), flags);
        for (int i = 0; i < 4; i++) {
            expect("input slot", word(job + 4 * i), image + SOURCE[i]);
            expect("output slot", word(job + 16 + 4 * i), image + 0xDA8 + 28 * i);
        }
    }

    private void open() {
        slot = ORDER[callbacks];
        expect("slot active", enabled(slot) ? 1 : 0, 1);
        expect("JPEG owner", rt.r(4), worker);
        source = rt.r(5);
        destination = rt.r(6);
        expect("JPEG input", source, word(job + 4 * slot));
        expect("JPEG output", destination, word(job + 16 + 4 * slot));
        expect("JPEG target", word(destination + 4), TARGET[slot]);
        expect("JPEG capacity", word(destination + 8), CAPACITY[slot]);
        expect("retry selector", rt.r(7), slot == 0 || slot == 3 ? 0 : 1);
        trial = plan();
        attempts = 0;
    }

    private void request() {
        int desc = rt.r(6);
        expect("request after callback", replies, requests);
        expect("JPEG device", rt.r(4), word(worker + 0x38));
        for (int k = 0; k < 3; k++) expect("input plane", word(desc + 4 * k), word(source + 4 + 4 * k));
        expect("output address", word(desc + 12), word(destination));
        expect("input row", half(desc + 16), WIDTH[slot] == 4928 ? 4992 : WIDTH[slot]);
        expect("image width", half(desc + 18), WIDTH[slot]);
        expect("image height", half(desc + 20), HEIGHT[slot]);
        expect("JPEG limit", word(desc + 24), CAPACITY[slot]);
        expect("quality", word(desc + 32), trial.qualities[attempts]);
        expect("sample mode", half(desc + 36), attempts < 2 ? 0x100 | FACTOR[slot] : 0);
        pending = trial.lengths[attempts++];
        requests++;
    }

    private void measure(int pc) {
        int f = Math.max(1, FACTOR[slot]);
        int index = 0;
        if (pc == 0x104CB228) initial++;
        else {
            boolean fallback = feedback == Feedback.BELOW || feedback == Feedback.ERRORS;
            expect("second lookup", pc, fallback ? 0x104CB4CE : 0x104CB5BA);
            // For narrow images the second sample replaces the saved first measurement.
            if (!fallback || slot == 2) index = 1;
            adjusted++;
        }
        expect("feedback target", rt.r(5), TARGET[slot]);
        expect("sample estimate", rt.r(6), Math.max(0, trial.lengths[index]) * f * f);
    }

    private void callback() {
        if (rt.r(5) == 0x00800001) {
            expect("output task reply", rt.current(), 30);
            expect("returned image", rt.r(6), image);
            fileReplies++;
            return;
        }
        if ((rt.r(5) >>> 16) != 0x300) return;
        expect("notification task", rt.current(), 21);
        expect("JPEG stage", rt.r(5), 0x03000000 | EVENT[callbacks]);
        expect("notification image", rt.r(6), image);
        if (enabled(ORDER[callbacks])) {
            expect("completed slot", slot, ORDER[callbacks]);
            expect("slot attempts", attempts, trial.lengths.length);
            expect("slot bytes", word(destination + 12), size());
            sizes[slot] = size();
        }
        callbacks++;
    }

    private void summary() {
        expect("last JPEG notification", callbacks, 4);
        for (int k = 0; k < 4; k++) expect("collected length", word(image + 0x290 + 4 * k), sizes[k]);
        // The media stage clears the intermediate sizes in this setup.
        expect("first JPEG header", rt.u8(image + 0xB18), 1);
        expect("JPEG header reservation", word(image + 0xBF4), 0xDFFF);
        int jpeg = word(image + 0xBF4) + sizes[0] + sizes[2];
        expect("JPEG budget", word(image + 0xB20), jpeg);
        int raw = 0;
        if (enabled(3)) {
            boolean dng = rt.u8(image + 0x2A4) != 0;
            expect("sensor frame bytes", word(image + 0x1C4), 4992 * 3284 * 2);
            expect("codec length", word(image + 0x2A0), 32);
            if (!dng) {
                expect("PEF mode", rt.u8(image + 0x2A5), 1);
                expect("PEF compression", rt.u8(image + 0x45), 1);
            }
            raw = dng ? word(image + 0x1C4) + word(image + 0xBF0) + word(image + 0xC00) + sizes[3]
                    : word(image + 0x2A0) + word(image + 0xBFC) + sizes[2] + sizes[3];
            expect("RAW budget", word(image + 0xB24), raw);
        }
        expect("combined budget", word(image + 0xB1C), (enabled(0) ? jpeg : 0) + raw);
        summaries++;
    }

    void observe(int pc) {
        switch (pc) {
            case 0x104CC93C -> begin();
            case 0x104CCFEE -> open();
            case 0x104CB228, 0x104CB4CE, 0x104CB5BA -> measure(pc);
            case 0x10521ED0 -> request();
            case 0x10691260 -> {
                expect("JPEG poll task", rt.current(), 21);
                if ((half(JPEG) & 0xC000) == 0x4000) {
                    rt.mem.store16(JPEG, half(JPEG) | 0x8000);
                    starts++;
                }
            }
            case 0x10521E0A -> {
                expect("JPEG interrupt type", rt.r(5), pending == ERROR ? 0x80000024 : 0x80000023);
                expect("JPEG status", rt.r(6), pending == ERROR ? 0x2000 : 0x80);
                irqs++;
            }
            case 0x104CC8F2 -> {
                expect("JPEG event", rt.r(5), pending == ERROR ? 0x02060002 : 0x02060001);
                expect("JPEG length readback", rt.r(6), size());
                replies++;
            }
            case 0x104CD12E -> {
                int q = word(rt.r(14) - 0x48);
                expect("returned quality", q, trial.qualities[trial.qualities.length - 1]);
                if (slot == 0) lastQuality = q;
                finished++;
            }
            case 0x104CCBC6 -> {
                expect("last quality", word(worker + 48), enabled(0) ? lastQuality : 9500);
                expect("last percent", word(worker + 52), enabled(0) ? sizes[0] * 100 / TARGET[0] : 100);
            }
            case 0x10513EFC -> callback();
            case 0x1050E554 -> {
                expect("collection input", rt.r(4), image);
                expect("collect after fourth event", callbacks, 4);
                collected++;
            }
            case 0x1050E6B4 -> summary();
            case 0x105924F4 -> {
                expect("media task", rt.current(), 5);
                // The media cases check both independent gates and the final reply.
                if (feedback != Feedback.MEDIA) expect("no medium", rt.r(4), 0);
                media++;
            }
        }
    }

    void drive(K5MultiImageChecks device) throws Exception {
        rt.runTo(0x104CC93C, 21, 2_000_000);
        rt.runTo(K5Rtos.IDLE_WAIT, 1_000_000);
        while (word(rt.tcb(21) + 30) == 0x04030021) {
            expect("JPEG wait mask", word(rt.tcb(21) + 36), 1);
            expect("JPEG controller", half(JPEG), 0xC000);
            expect("JPEG completion enabled", half(JPEG + 2), 0x8000);
            expect("JPEG error enabled", half(0x40150FF4), 0x2000);
            issued++;
            expect("new request", requests, issued);
            expect("JPEG start", starts, issued);
            int quality = trial.qualities[attempts - 1];
            for (int k = 0; k < 128; k++) {
                int q = K5JpegChecks.quantized(rt.u8(0x1078E551 + k), quality);
                expect("live quantization table", rt.u8(0x40150100 + k), q);
            }
            if (pending == ERROR) {
                device.complete(10, 0x40150FF6, 0x2000, 0);
            } else {
                if (feedback == Feedback.MEDIA && attempts == 3) {
                    K5MediaChecks.mark(rt, slot, word(destination), pending);
                }
                rt.mem.store8(0x4015000B, pending >>> 16);
                rt.mem.store16(0x4015000C, pending);
                device.complete(10, JPEG + 2, 0x8080, 0x8000);
            }
            expect("JPEG IRQ", irqs, issued);
            expect("JPEG length", replies, issued);
        }
    }

    void verify() {
        int outputs = flags == 0x01010101 ? 4 : 3;
        int count = switch (feedback) {
            case FIXED, MEDIA, BELOW -> outputs * 3;
            case CAPACITY -> 18;
            case ABOVE -> 16;
            case ERRORS -> 49;
        };
        expect("JPEG starts", starts, count);
        expect("JPEG initial lookups", initial, outputs);
        expect("JPEG second lookups", adjusted, outputs);
        expect("JPEG slots", finished, outputs);
        expect("JPEG collector", collected, 1);
        expect("byte totals", summaries, 1);
        expect("media gate", media, 1);
        expect("output reply", fileReplies, 1);
    }
}
