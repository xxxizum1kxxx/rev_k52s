import com.nikonhacker.emu.memory.DebuggableMemory;

import java.io.File;

/** Paired FR80/Body sequences. Supply UI events, one Body countdown entry
 * and one capture submission per exposure, plus the device edges in K5MultiImageChecks. */
final class K5MultiExposureChecks {
    private static final int TASK = 46, MENU = K5StillChecks.ISP;
    private static final int EDIT = 0x014D0006, START = 0x014D000D;
    private static final int REDRAW = 0x10383918;
    private static final int MODE = 0x34A93, LEFT = 0x34A1D;
    private final K5CpuComChecks rt;
    private final K5BodyLink body;
    private final K5MultiImageChecks image;
    private final DebuggableMemory mem;
    private final int camera, store, owner, pool, ui;
    private K5MediaChecks.Mode medium;

    K5MultiExposureChecks(K5CpuComChecks rt, K5BodyLink body, K5MultiImageChecks image, int camera, int store) {
        this.rt = rt;
        this.body = body;
        this.image = image;
        this.camera = camera;
        this.store = store;
        mem = rt.mem;
        owner = word(rt.tcb(45) + 64) - 4;
        pool = word(owner + 0x30);
        ui = word(owner + 0x38) - 0x54;
        expect("capture settings", word(owner + 0x3C), camera);
        expect("capture presets", word(owner + 0x28), word(rt.tcb(44) + 64) - 20);
        expect("controller", word(owner + 0x2C), rt.imageController());
        expect("shared pool", pool, word(rt.imageController() + 0x34));
        expect("UI owner", word(ui + 0x350), owner);
        expect("UI camera", word(ui + 0x374), camera);
    }

    private static void expect(String field, int actual, int wanted) { K5StillChecks.expect(field, actual, wanted); }
    private int word(int a) { return rt.word(a); }
    private int b(int a) { return body.mem.loadUnsigned8(a); }
    private int get(int key) throws Exception { return rt.call(0x104FBE8A, camera, key); }

    private void bodyCall(int pc) throws Exception {
        body.subCommand(pc);
        body.until(K5StillChecks.RETURN);
    }

    // Execute all byte inputs, including values the UI cannot reach.
    private void boundaries() throws Exception {
        var frame = rt.new TaskFrame();
        int isp = MENU + 0x200;
        rt.call(0x105063D6, isp);
        rt.call(0x104D0E54, isp + 0x2A8);
        mem.store32(MENU + 0x54, camera);
        for (int n = 0; n < 256; n++) {
            for (int event : new int[]{9, 10}) {
                mem.store8(MENU + 0xAA, n);
                frame.enter(0x103838D6, MENU, event);
                rt.runTo(REDRAW, TASK, 500);
                int next = (n + (event == 9 ? -1 : 1)) & 255;
                if (event == 9 && next < 2) next = 9;
                if (event == 10 && next > 9) next = 2;
                expect("edited count", rt.u8(MENU + 0xAA), next);
                expect("redraw count", rt.r(5), next);
                rt.cpu.setReg(15, frame.scratch);
            }
            mem.store8(isp + 0x65C + 0xEA + 0x62, n);
            rt.call(0x10510B86, isp);
            expect("gate", rt.u8(isp + 0x4B), n == 0 ? 0 : 1);
            if (n != 0) {
                expect("byte count", rt.u16(isp + 0xBC0), n);
                expect("integer gain", rt.u16(isp + 0xBC2), 128 / n);
            }
            for (int block : new int[]{0, 0x10}) {
                body.mem.store8(0x34A9F, block);
                body.mem.store8(0x34A1C, n);
                bodyCall(0x9CE12);
                expect("enable condition", b(MODE) & 8, n == 1 && block == 0 ? 8 : 0);
                expect("enable copy", b(0x34A19), n == 1 && block != 0 ? 0 : n);
            }
            for (int enabled : new int[]{0, 8}) {
                body.mem.store8(MODE, enabled);
                body.mem.store8(LEFT, n);
                body.mem.store8(0x34508, 0xAB);
                bodyCall(0xDEA80);
                expect("encoded nibble", b(0x34508), enabled == 0 ? 0xAB : 0xA0 | (n & 15));
                bodyCall(0xAE5E0);
                expect("saturating countdown", b(LEFT), enabled == 0 ? n : Math.max(n - 1, 0));
                expect("completion flag", b(0x34054) & 0x20, enabled != 0 && n <= 1 ? 0x20 : 0);
                expect("exposure latch", b(0x34058) & 1, enabled >>> 3);
            }
        }
        for (int event = -1; event <= 55; event++) {
            boolean save = switch (event) {
                case 0, 1, 4, 5, 7, 8, 11, 23, 27 -> true;
                default -> false;
            };
            rt.call(0x104FBE76, camera, 0x64, 3);
            mem.store8(MENU + 0xA8, 3);
            mem.store8(MENU + 0xAA, 7);
            frame.enter(0x1038319E, MENU, EDIT, event);
            rt.runTo(REDRAW, TASK, 100_000);
            expect("staged or restored", rt.u8(MENU + 0xAA), save ? 7 : 3);
            rt.cpu.setReg(15, frame.scratch);
            expect("menu selection", get(0x64), save ? 7 : 3);
            expect("inactive", get(0x62), 0);
        }
        frame.restore();
    }

    private void menu(int n, boolean auto, int format, boolean dng) throws Exception {
        var frame = rt.new TaskFrame();
        expect("default count", get(0x64), 2);
        expect("default mode", get(0x62), 0);
        rt.call(0x104FBE76, camera, 0x4E, format);
        rt.call(0x104FBE76, camera, 0x8A, dng ? 1 : 0);
        int view = MENU + 0xE0, table = MENU + 0x100;
        mem.store32(MENU + 0x54, camera);
        mem.store32(MENU + 0x64, view);
        mem.store32(view, table);
        mem.store32(table + 0x2C, 0x103911E0); // RET for the initial view callback.
        frame.enter(0x10382850);
        rt.cpu.setReg(8, MENU);
        rt.runTo(REDRAW, TASK, 50_000);
        expect("saved count", rt.u8(MENU + 0xA8), 2);
        expect("staged count", rt.u8(MENU + 0xAA), 2);
        expect("default auto", rt.u8(MENU + 0xA9), 0);

        int widget = auto ? 0x014D001F : 0x014D0020;
        rt.cpu.setReg(15, frame.scratch);
        frame.enter(0x1038363A, MENU, widget, 0);
        rt.runTo(0x1038397A, TASK, 500);
        expect("selected auto", rt.u8(MENU + 0xA9), auto ? 1 : 0);
        rt.cpu.setReg(15, frame.scratch);
        rt.call(0x10383176, MENU, widget, 5);
        expect("stored auto", get(0x63), auto ? 1 : 0);
        mem.store32(MENU + 0x90, EDIT);
        for (int i = 2; i < n; i++) {
            frame.enter(0x103831B4, MENU, 10);
            rt.runTo(REDRAW, TASK, 500);
            expect("dial staging", rt.r(5), i + 1);
            rt.cpu.setReg(15, frame.scratch);
        }
        mem.store32(MENU + 0x90, START);
        frame.enter(0x103831B4, MENU, 5);
        rt.transferField(body, 0x1A, n);
        rt.runTo(REDRAW, TASK, 150_000);
        expect("committed count", rt.r(5), n);
        frame.restore();
        expect("Body received count", b(LEFT), n);
        expect("enable still off", b(MODE) & 8, 0);
    }

    private void progress(int n, int active, int left, int enabled, boolean afterImage) throws Exception {
        expect("Body enable", b(MODE) & 8, enabled << 3);
        expect("Body report", rt.multipleExposureReport(body, enabled, afterImage), left);
        var frame = rt.new TaskFrame();
        expect("menu retained", get(0x64), n);
        expect("active setting", rt.call(0x104F7BAA, camera), active);
        expect("remaining readback", rt.call(0x104F7BBA, camera), left);
        frame.restore();
    }

    private void countOnly(int n, boolean transientValue) throws Exception {
        var frame = rt.new TaskFrame();
        frame.enter(0x104F7B62, camera, n, transientValue ? 1 : 0);
        rt.transferField(body, 0x1A, n);
        frame.finish(1);
        frame.restore();
    }

    // Keep out-of-menu values on a separate simulated camera. A single FF
    // skips the field. Bulk 05 tests the preceding byte (enable) instead.
    private void nonMenu() throws Exception {
        countOnly(3, false);
        rt.applyCameraProfile(body, 3);
        for (int n : new int[]{1, 10, 15, 16, 17, 128, 129, 254}) {
            countOnly(n, true);
            expect("single byte on Body", b(LEFT), n);
            progress(2, 3, n & 15, 1, false);
        }
        countOnly(255, false);
        expect("FF single kept previous", b(LEFT), 254);
        progress(2, 255, 14, 1, false);
        rt.applyCameraProfile(body, 255);
        expect("FF bulk accepted", b(LEFT), 255);
        progress(2, 255, 15, 1, false);
        rt.verifyTraffic();
        body.verify(8 + 10 + 12, 18);
    }

    private void start(int n, boolean auto, int format, boolean dng) throws Exception {
        menu(n, auto, format, dng);
        progress(n, n, 0, 0, false);
        var frame = rt.new TaskFrame();
        rt.call(0x1048D0DC, store);
        int probe = MENU + 0x200;
        rt.call(0x105063D6, probe);
        rt.call(0x10509C18, probe, 0);
        expect("gated off without 42 mode", rt.u8(probe + 0x4B), 0);
        expect("masked count", rt.u8(probe + 0x65C + 0xEA + 0x62), 0);
        frame.restore();

        rt.applyCameraProfile(body, n);
        progress(n, n, n, 1, false);
        frame = rt.new TaskFrame();
        expect("uninitialized plan", rt.u8(0xC0006474), 1);
        rt.call(0x102B144C, ui, 1);
        expect("initialized plan", rt.u8(0xC0006474), 0);
        expect("task 36 wait mask", word(rt.tcb(36) + 36), 3);
        frame.restore();
        int formats = (format == 1 ? 0 : 1) | (format == 0 ? 0 : dng ? 8 : 4);
        rt.openCapture(body, owner, formats);
        frame = rt.new TaskFrame();
        expect("opening flag", word(rt.tcb(45) + 30), 0x0403003E);
        expect("opening mask", word(rt.tcb(45) + 36), 4);
        rt.call(0x1053318A, owner);
        frame.restore();
    }

    private void expose(int n, int i, boolean auto, int format, boolean dng) throws Exception {
        bodyCall(0xAE5E0);
        expect("remaining", b(LEFT), n - i);
        expect("last exposure", b(0x34054) & 0x20, i == n ? 0x20 : 0);
        progress(n, n, n - i, 1, i > 1);

        var frame = rt.new TaskFrame();
        int isp = rt.call(0x10512A6E, pool, owner + 24);
        if (isp == 0) throw new AssertionError("no frame available");
        int preceding = i == 1 ? 0 : word(owner + 0x165C);
        mem.store32(owner + 0x408, isp);
        rt.call(0x10509C18, isp, 0);
        int meta = isp + 0x2A8;
        expect("42 mode in snapshot", rt.call(0x104964BA, meta, 0x1D), 1);
        rt.checkExposureReport(meta + 4);
        expect("snapshot remaining", rt.u8(meta + 4 + 10) & 15, n - i);
        expect("snapshot count", rt.u8(meta + 0x3B4 + 0xEA + 0x62), n);
        expect("active gate", rt.u8(isp + 0x4B), 1);
        expect("raw capture", rt.u8(isp + 0x41), format == 0 ? 0 : 1);
        if (i == n) {
            if (medium != null) image.prepareMedia(medium, isp, format, dng, frame.scratch);
            frame.enter(0x1053D5E4, owner);
            rt.transferField(body, 0x1A, 0);
            frame.finish(1);
        } else rt.call(0x1053D5E4, owner);
        expect("series latch", rt.u8(owner + 0x1654), 1);
        expect("series length", rt.u16(owner + 0x1656), n);
        expect("series index", rt.u16(owner + 0x1658), i);
        expect("preceding object", word(isp + 0xBC8), preceding);
        expect("current object", word(owner + 0x165C), isp);
        expect("script", word(isp + 0x34), owner + (i == n ? 0x17E2 : 0x1660));
        expect("script start", word(isp + 0x38), 0);
        expect("exposure index", rt.u16(isp + 0xBBE), i);
        image.queue(frame, isp, n, i, auto);
        image.develop(format != 0, dng);
        if (i < n) image.park();
        else image.output(format, false);
    }

    private void finish(int n) throws Exception {
        progress(n, 0, 0, 1, true);
        var frame = rt.new TaskFrame();
        rt.call(0x1053628C, owner, 0);
        expect("completion bit", word(owner + 0x418) & 0x4000, 0x4000);
        expect("latch cleared", rt.u8(owner + 0x1654), 0);
        expect("final index retained", rt.u16(owner + 0x1658), n);
        expect("pending jobs", rt.call(0x10512C04, pool), 0);
        image.releaseMedia();
        frame.restore();
        rt.applyCameraProfile(body, 0);
        progress(n, 0, 0, 0, false);
        body.verify(8 + 1 + 6 + 3 + 1 + 6, 18);
    }

    private void cancel(int n, int format, boolean dng, boolean event) throws Exception {
        var frame = rt.new TaskFrame();
        expect("capture waiting", word(rt.tcb(45) + 30), 0x0403003E);
        expect("capture event 20", word(rt.tcb(45) + 36), 0x20);
        frame.enter(0x102B1B82, ui);
        rt.transferField(body, 0x1A, 0);
        rt.transferField(body, 0x19, 0);
        frame.finish(1);
        expect("cancel requested", rt.u8(owner + 0x1C68), 1);
        expect("Body stopped", b(MODE) & 8, 0);
        if (medium != null) image.prepareMedia(medium, word(owner + 0x165C), format, dng, frame.scratch);
        if (event) {
            expect("default UI route", rt.u8(ui + 0x58), 0);
            mem.store8(ui + 0x58, 1);
            rt.call(0x102B1976, ui);
            mem.store8(ui + 0x58, 0);
        }
        frame.restore();
        if (!event) {
            rt.runTo(0x1053D730, 45, 15_000_000);
            expect("partial stop", rt.r(5), 1);
        }
        image.develop(format != 0, dng);
        image.output(format, true);
        rt.runTo(0x1053D8D8, 45, 2_800_000);
        rt.transferField(body, 0x1A, 0);
        rt.runTo(K5Rtos.IDLE_WAIT, 750_000);
        expect("latch cleared", rt.u8(owner + 0x1654), 0);
        expect("index reset", rt.u16(owner + 0x1658), 0);
        if (medium != null) {
            var cleanup = rt.new TaskFrame();
            image.releaseMedia();
            cleanup.restore();
        }
        progress(n, 0, 0, 0, true);
        body.verify(8 + 1 + 6 + 3 + 3, 12);
    }

    private void run(int n, int shots, boolean auto, int format, boolean dng, boolean event) throws Exception {
        start(n, auto, format, dng);
        for (int i = 1; i <= shots; i++) expose(n, i, auto, format, dng);
        if (shots < n) cancel(n, format, dng, event);
        else finish(n);
        rt.verifyTraffic();
        image.verify(shots, event, shots < n && !event);
    }

    private static K5MultiExposureChecks session(File main, File peer) throws Exception {
        return new K5CpuComChecks(main).multipleExposureSession(new K5BodyLink(peer));
    }

    static void verify(File main, File peer) throws Exception {
        session(main, peer).boundaries();
        session(main, peer).nonMenu();
        session(main, peer).run(2, 2, false, 0, false, false);
        session(main, peer).run(3, 3, true, 1, false, false);
        session(main, peer).run(4, 4, true, 1, true, false);
        session(main, peer).run(5, 5, false, 2, false, false);
        session(main, peer).run(6, 6, true, 0, false, false);
        session(main, peer).run(7, 7, true, 2, false, false);
        session(main, peer).run(8, 8, false, 1, true, false);
        session(main, peer).run(9, 9, true, 2, true, false);
        session(main, peer).run(3, 1, true, 0, false, false);
        session(main, peer).run(3, 2, true, 0, false, true);
        System.out.println("Multiple exposure: 256 counts, 57 events, 8 complete plans, 2 partial stops [PASS]");
        for (var feedback : new K5JpegOutputChecks.Feedback[]{
                K5JpegOutputChecks.Feedback.CAPACITY, K5JpegOutputChecks.Feedback.BELOW,
                K5JpegOutputChecks.Feedback.ABOVE, K5JpegOutputChecks.Feedback.ERRORS}) {
            K5MultiExposureChecks test = session(main, peer);
            test.image.setFeedback(feedback);
            boolean dng = feedback == K5JpegOutputChecks.Feedback.BELOW || feedback == K5JpegOutputChecks.Feedback.ABOVE;
            int format = feedback == K5JpegOutputChecks.Feedback.ERRORS ? 0 : 2;
            test.run(2, 2, true, format, dng, false);
        }
        System.out.println("JPEG worker: capacity, sample cutoffs, quality wrap and 49 error IRQs [PASS]");
        for (var mode : K5MediaChecks.Mode.values()) {
            K5MultiExposureChecks test = session(main, peer);
            test.medium = mode;
            switch (mode) {
                case STOP_TIMEOUT -> test.run(3, 1, true, 0, false, false);
                case STOP_EVENT -> test.run(3, 2, true, 0, false, true);
                case STOP_PEF -> test.run(4, 2, true, 2, false, true);
                case STOP_DNG -> test.run(3, 2, true, 2, true, true);
                default -> test.run(2, 2, true, mode.format, mode.dng, false);
            }
        }
        System.out.println("Media: independent gates, JPG/PEF/DNG headers and two failed writes [PASS]");
        System.out.println("Partial output: 4 early stops, 6 files preserve the last 22-byte Body report [PASS]");
    }
}
