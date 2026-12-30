import com.nikonhacker.emu.memory.DebuggableMemory;

/** Device edges for task 36's stock multiple-exposure plans. No pixel DMA.
 * The firmware chooses the buffers, coefficients, commands and recipients. */
final class K5MultiImageChecks {
    private static final int FILTER = 0x40060000, DMA = 0x40020000, CODEC = 0x40090000;
    private static final int PENDING = 0x580, IDLE = K5Rtos.IDLE_WAIT;
    private static final int W = 4992, H = 3284, ROW = W * 2;
    // Register/value pairs in order, including repeated addresses. Stock slot 0.
    private static final int[] SENSOR = {
        0x3E33, 0x4532, 0x463E, 0x4F28, 0x5132, 0x5200, 0x5305, 0x5430,
        0x6F48, 0x702A, 0x7199, 0x72A0, 0x764C, 0x7B30, 0x987E, 0xA5E1,
        0xA665, 0xA7A0, 0xA881, 0xAB40, 0xAC9C, 0xAE16, 0xAF42, 0xB040,
        0xB19C, 0xB870, 0xB970, 0xC041, 0xC355, 0x1F00, 0x2002, 0x0004, 0x0005
    };
    private final K5CpuComChecks rt;
    private final DebuggableMemory mem;
    private final int controller, worker;
    private int spi, tx, blends, ended, ack, timeout;
    private K5JpegOutputChecks jpeg;
    private K5MediaChecks media;
    private K5JpegOutputChecks.Feedback feedback = K5JpegOutputChecks.Feedback.FIXED;
    private int image, input, prior;
    private final int[] buffers = new int[2];

    K5MultiImageChecks(K5CpuComChecks rt) {
        this.rt = rt;
        mem = rt.mem;
        controller = rt.imageController();
        worker = word(controller + 0x48);
        expect("paired filter worker", worker, word(rt.tcb(14) + 64) - 8);
        int device = word(worker + 0x2C);
        for (int i = 0; i < 2; i++) {
            int port = word(device + 12 + i * 4);
            expect("filter base", word(port + 16), bank(i));
        }
    }

    private static void expect(String field, int actual, int wanted) { K5StillChecks.expect(field, actual, wanted); }
    private int word(int a) { return rt.word(a); }
    private int half(int a) { return rt.u16(a); }
    private static int bank(int i) { return FILTER + 0x1000 + 0x4000 * i; }

    void observe(int pc, int from) {
        if (jpeg != null) {
            jpeg.observe(pc);
            if (media != null) media.observe(pc, from);
        }
        if (from == 0x10685A94 && rt.r(0) == 0x94) {
            expect("sensor sender", rt.current(), 44);
            int reg = SENSOR[tx / 3];
            int data = switch (tx % 3) {
                case 0 -> 2;
                case 1 -> reg >>> 8;
                default -> reg & 255;
            };
            expect("sensor transmitted byte", half(0x94), data);
            tx++;
            // Receive-ready after a word. The read side sees the transmitted byte.
            mem.store8(0x92, rt.u8(0x92) | 4);
        }
        switch (pc) {
            case 0x106988E2 -> {
                expect("sensor task", rt.current(), 44);
                expect("sensor length", rt.r(6), 3);
                expect("preceding TX", tx, 3 * spi);
                int p = rt.r(5);
                expect("write opcode", rt.u8(p), 2);
                expect("sensor pair", rt.u8(p + 1) << 8 | rt.u8(p + 2), SENSOR[spi++]);
            }
            case 0x1053B51C -> {
                expect("capture event wait", rt.current(), 45);
                if (rt.r(4) == 0) timeout++;
                else {
                    expect("event received", rt.r(4), 1);
                    ack++;
                }
            }
            case 0x10514C3A -> {
                expect("script end task", rt.current(), 36);
                int i = rt.r(8);
                if (i != image) expect("release preceding image", word(i + 0x38), 36);
                ended++;
            }
        }
    }

    private void waitFor(int task, int flag, int mask) {
        expect("blocked on flag", word(rt.tcb(task) + 30), 0x04030000 | flag);
        expect("worker mask", word(rt.tcb(task) + 36), mask);
    }

    // IRQ 26 reads the filter register directly. IRQ 28 shares a pending bitmap.
    // Deliver only while the kernel is idle and the recipient is asleep.
    void complete(int source, int status, int bits, int clear) throws Exception {
        expect("interrupt boundary", rt.cpu.pc, IDLE);
        if (source >= 0) mem.store32(PENDING, 1 << source);
        mem.store16(status, bits);
        rt.interrupt(source < 0 ? 0x26 : 0x28);
        rt.runTo(IDLE, 300_000);
        if (source >= 0) mem.store32(PENDING, 0);
        mem.store16(status, clear);
        expect("device requested dispatch", rt.dispatchRequested() ? 1 : 0, 1);
        rt.runTo(IDLE, 1_200_000);
    }

    private void pair(int row, int height, int other, int first, int second, int descriptor) throws Exception {
        for (int i = 0; i < 2; i++) {
            int base = bank(i), offset = i * height / 2 * ROW;
            waitFor(14, 27, 1 << i);
            expect("both enabled", half(FILTER + 16), 3);
            expect("filter control", half(base), 0x4021);
            expect("filter width", half(base + 4), W);
            expect("filter lines", half(base + 6), height / 2);
            for (int p : new int[]{8, 10, 14}) expect("filter row bytes", half(base + p), ROW);
            int current = input + ROW * row + offset;
            expect("filter input", word(base + 16), current & 0x3FFFFFFF);
            expect("filter second input", word(base + 20), (other + offset) & 0x3FFFFFFF);
            expect("in place", word(base + 28), current & 0x3FFFFFFF);
            for (int k = 0; k < 8; k++) {
                int gain = k < 4 ? first : second;
                if (descriptor != 0) {
                    int lane = half(descriptor + 0x24 + 2 * k);
                    if (first >= 0) expect("blend coefficient", lane, gain);
                    gain = lane;
                }
                expect("programmed coefficient", half(base + 0x22 + 2 * k), gain);
            }
            complete(-1, FILTER + 18, 1 << i, 0);
        }
    }

    void queue(K5CpuComChecks.TaskFrame frame, int isp, int n, int index, boolean auto) throws Exception {
        image = isp;
        prior = input;
        frame.enter(0x10514DEC, controller, image);
        frame.finish(1);
        frame.restore();
        rt.runTo(0x10515A46, 36, 4_000_000);
        expect("handoff frame", rt.r(5), image);
        expect("handoff index", word(image + 0x38), 10);
        rt.runTo(0x105155E4, 36, 1_000_000);
        expect("scheduled filter job", rt.r(5), image);
        expect("filter index", word(image + 0x38), 12);
        input = word(image + 0x104);
        expect("RAW allocated", input == 0 ? 0 : 1, 1);
        if (index <= 2) buffers[index - 1] = input;
        expect("alternate RAW buffers", input, buffers[(index - 1) % 2]);
        if (index > 1) {
            expect("distinct buffers", input == prior ? 1 : 0, 0);
            expect("inherited RAW", word(image + 0xBC4), prior);
        }
        expect("series coefficient", half(image + 0xBC2), 128 / n);
        // The first job fills 0x9E080 halfwords of neutral data on the CPU.
        rt.runTo(IDLE, 15_000_000);
        int cmd = image + 0x109C;
        expect("first frame bypass", rt.u8(cmd + 0x1AD), index == 1 ? 0 : 1);
        expect("one gain pass", rt.u8(cmd + 0x1AA), 0);
        int neutral = word(worker + 0x34);
        for (int row = 0; row < H; row += 128) {
            pair(row, Math.min(H - row, 128), neutral, 128, 0, 0);
        }
        pair(0, H, input, -1, -1, cmd + 0x78);
        if (index > 1) {
            int blend = cmd + 0x130;
            expect("two-input job", word(blend), 3);
            expect("blend dimensions", word(blend + 12), W << 16 | H);
            expect("current RAW", word(blend + 24), input);
            expect("previous RAW", word(blend + 28), prior);
            expect("output RAW", word(blend + 32), input);
            pair(0, H, prior, auto ? 128 / n : 128, auto && index == 2 ? 128 / n : 128, blend);
            blends++;
        }
        expect("filter mailbox", word(rt.tcb(14) + 30), 0x0406000A);
    }

    void develop(boolean raw, boolean dng) throws Exception {
        rt.runTo(0x101F4EA6, 16, 2_500_000);
        rt.runTo(IDLE, 2_500_000);
        waitFor(16, 29, 3);
        expect("task 16 interrupts", half(0x40128002), 0xF00);
        complete(8, 0x40128004, 0x500, 0);
        if (raw) {
            waitFor(16, 29, 4);
            waitFor(15, 28, 1);
            expect("codec control", half(CODEC + 2), dng ? 0x4030 : 0x4000);
            expect("codec enabled", half(CODEC + 4), 0x8000);
            expect("codec lines", half(CODEC + 10), H);
            if (media != null) {
                int payload = word(image + 0x17C);
                expect("RAW job destination", word(image + 0x1380), payload);
                if (payload == 0) throw new AssertionError("missing RAW buffer");
                for (int i = 0; i < 32; i++) mem.store8(payload + i, 0x80 + i);
            }
            mem.store32(CODEC + 0x5C, 0xF8000020);
            complete(13, CODEC + 6, 0x8000, 0);
        }
        rt.runTo(0x104C8F90, 19, 2_000_000);
        rt.runTo(IDLE, 2_500_000);
        for (int i = 0; i < (dng ? 13 : 12); i++) {
            if (i >= 3 && i < 9) {
                waitFor(19, 31, 2);
                expect("preview filter enabled", half(FILTER + 16), 0x20);
                complete(-1, FILTER + 18, 0x20, 0);
            } else {
                waitFor(19, 31, 1);
                int width = i < 3 ? 640 : 160, height = i < 3 ? 424 : 120;
                if (i % 3 != 0) width /= 2;
                expect("preview geometry", word(DMA + 24), width << 16 | height);
                expect("preview DMA enabled", half(DMA + 10), 0x8000);
                complete(11, DMA + 12, 0x8000, 0);
            }
        }
        expect("preview mailbox", word(rt.tcb(19) + 30), 0x0406000F);
    }

    void park() throws Exception {
        rt.runTo(0x10515986, 36, 2_000_000);
        expect("retained image", rt.r(5), image);
        rt.runTo(IDLE, 1_000_000);
        expect("held by controller", word(controller + 0x2BC), image);
        expect("held flag", rt.u8(controller + 0x2C1), 1);
        expect("parked position", word(image + 0x38), 30);
        expect("parked state", word(image + 0x30), 4);
    }

    void setFeedback(K5JpegOutputChecks.Feedback value) { feedback = value; }

    void prepareMedia(K5MediaChecks.Mode mode, int isp, int format, boolean dng, int scratch) throws Exception {
        feedback = K5JpegOutputChecks.Feedback.MEDIA;
        media = new K5MediaChecks(rt, mode, isp, format, dng);
        media.prepare(scratch);
    }

    void releaseMedia() throws Exception {
        if (media != null) media.release();
    }

    void output(int format, boolean partial) throws Exception {
        jpeg = new K5JpegOutputChecks(rt, image, format, feedback);
        jpeg.drive(this);
        // The stock writer clears 0x43000 bytes and serializes each header on task 62.
        rt.runTo(0x10514C3A, 36, media == null ? 2_000_000 : 18_000_000);
        jpeg.verify();
        if (media != null) media.verify();
        jpeg = null;
        expect("last image", rt.r(8), image);
        expect("output position", word(image + 0x38), partial ? 22 : 44);
        rt.runTo(IDLE, 700_000);
        expect("completed image", word(image + 0x30), 4);
    }

    void verify(int frames, boolean event, boolean timedOut) {
        expect("sensor frames", spi, SENSOR.length);
        expect("serial words", tx, 3 * SENSOR.length);
        expect("blends", blends, frames - 1);
        expect("finished plans", ended, frames);
        expect("capture event", ack, event ? 1 : 0);
        expect("capture timeout", timeout, timedOut ? 1 : 0);
        for (int id : new int[]{5, 12, 14, 15, 16, 17, 19, 21, 25, 27, 28, 29, 30, 36, 44, 45, 46}) {
            expect("stack guard", word(word(rt.tcb(id) + 16)), 0x5AA55AA5);
        }
    }
}
