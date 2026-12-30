import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.File;
import java.util.Arrays;

/** CPUCOM protocol 1 on the stock scheduler. The main CPU always starts at reset. */
final class K5CpuComChecks extends K5ImageRtos {
    private static final int PINS = 0x5A7, REQUEST = 4, ACK = 0x40;
    private static final int STATUS = 0x82, DATA = 0x84;
    private static final int WAIT = 0x104911D6, RESULT = 0x10491D4E, DONE = 0x10491F7E;
    private static final int REQUEST_RETI = 0x1069FF36, SERIAL_RETI = 0x106A00EE;
    private static final int IRQ_REQUEST = 0x12, IRQ_SERIAL = 0x1D;
    private static final int COMM = 10, RECEIVE = 9, STARTUP = 61;
    private final int[] tx = new int[16], message = new int[91];
    private final StringBuilder log = new StringBuilder();
    private int[] rx, settings, lens;
    private int link, serial, txBytes, rxBytes, frames, dispatched, notices, bulk, updates;
    private int requestIrqs, serialIrqs, waitCalls, decoded, firstTick, alert, registered;
    private int expectedLength, expectedHeader, expectedFlags, expectedResult;
    private int control, store, options, receiver, camera, stateOwner;
    private TaskFrame submitter;
    private K5MultiImageChecks multiple;
    private int[] exposureReport;

    K5CpuComChecks(File image) throws Exception {
        super(image, new Services());
    }

    static void verify(File image) throws Exception {
        for (int code : new int[]{5, 6, 7}) new K5CpuComChecks(image).failure(code);
        System.out.println("CPUCOM: serial error 5, timeout 6 after 51 ticks, bad sum 7 [PASS]");
        File body = new File(image.getParentFile(), "bodycpu_fr.bin");
        if (!body.isFile()) {
            System.out.println("CPUCOM: missing bodycpu_fr.bin [SKIP]");
            return;
        }
        new K5CpuComChecks(image).session(new K5BodyLink(body));
        new K5CpuComChecks(image).intervalSession(new K5BodyLink(body));
        K5MultiExposureChecks.verify(image, body);
        // This session needs no FM3. The three-CPU tests additionally feed
        // live 5B records to the same second snapshot.
        K5CpuComChecks rt = new K5CpuComChecks(image);
        K5BodyLink peer = new K5BodyLink(body);
        rt.startup(peer);
        rt.finishStill(peer, rt.beginStill(0, true, 3), new byte[8], 7);
        System.out.println("Still: RAW IRQ, 780 lens commands, 17 device IRQs, 101 DNG MakerNote tags [PASS]");
    }

    private void start() throws Exception {
        boot();
        runTo(0x10481D52, 8_000_000);
        runTo(0x104A3C18, 8_000_000);
        runTo(IDLE_WAIT, 4_000_000);
        expect("SD reset", sdReset, 1);
        expect("SD clock", clockReady, 1);
        firstTick = ticks;
        runTo(WAIT, 4_000_000);
        expect("initial delay", ticks - firstTick, 1002);
        expect("main version notice", notices, 1);
    }

    private void checkFrame(int[] frame, int header, int segment) {
        expect("frame header", frame[0], header);
        expect("frame segment", frame[1], segment);
        int sum = 0;
        for (int i = 0; i < 15; i++) sum += frame[i];
        expect("frame sum", frame[15], sum & 255);
    }

    private void waitForPeer(int header, int segment) throws Exception {
        runTo(WAIT, 300_000);
        expect("communication task", current(), COMM);
        expect("active link", r(4), link);
        expect("protocol", word(link + 0x90), 1);
        expect("protocol 1 frame size", u8(0x1077BF0D), tx.length);
        expect("RX target", word(serial + 0x50), link + 0x60);
        expect("RX FIFO count", u16(0x8E) >>> 8, 16);
        expect("TX count", txBytes, 16);
        checkFrame(tx, header, segment);
        for (int i = 0; i < 16; i++) expect("TX FIFO byte", tx[i], u8(link + 0x30 + i));
        if (header == 4) {
            expect("FR80 version", u16(link + 0x32), 0x0107);
            expect("FR80 version tail", u16(link + 0x34), 0x1810);
            expect("FR80 version end", u16(link + 0x36), 0x0600);
            for (int i = 8; i < 15; i++) expect("version padding", tx[i], 0);
        } else if (header == 5) {
            for (int i = 0; i < 13; i++) expect("settings or padding", tx[i + 2], settings[13 * segment + i]);
        }
        if (submitter != null) {
            // Task 10 blocks before the asynchronous submitter returns to task 46.
            submitter.finish(1);
            submitter.restore();
            submitter = null;
        }
        runTo(IDLE_WAIT, 300_000);
        expect("task waiting for IRQ", u16(tcb(COMM) + 30), 0x403);
        expect("event flag 20", u16(tcb(COMM) + 32), 20);
        expect("event mask", word(tcb(COMM) + 36), 3);
        expect("main ready", u8(PINS) & ACK, ACK);
        expect("serial status before IRQ", u8(STATUS) & 12, 0);
    }

    private void complete(int[] reply, int status) throws Exception {
        rx = reply;
        expectedFlags = status == 4 ? 8 : 2;
        if (status != 0) {
            mem.store8(STATUS, u8(STATUS) | status);
            interrupt(IRQ_SERIAL);
        }
        runTo(RESULT, 600_000);
        expect("transport result", r(4), expectedResult);
        expect("transport status", word(link + 0x1C), expectedResult);
        expect("bytes drained", rxBytes, status == 4 ? 16 : 0);
        for (int i = 0; i < rxBytes; i++) {
            expect("RX FIFO mirror", u8(serial + 0x54 + i), rx[i]);
            expect("RX buffer", u8(link + 0x60 + i), rx[i]);
        }
        frames++;
    }

    private void failure(int code) throws Exception {
        expectedResult = code;
        start();
        waitForPeer(4, 0);
        int[] badSum = new int[16];
        badSum[0] = 0x58;
        complete(badSum, code == 5 ? 8 : code == 6 ? 0 : 4);
        runTo(DONE, 400_000);
        expect("timeout tick", ticks - firstTick, code == 6 ? 1053 : 1002);
        expect("IRQ count", serialIrqs, code == 6 ? 0 : 1);
        expect("wait count", waitCalls, 1);
        expect("no RX decode", decoded, 0);
        expect("no failed dispatch", dispatched, 0);
        expect("error event", alert, 1);
        expect("ready released", u8(PINS) & ACK, 0);
        for (String text : new String[]{"Out = Code:0000000" + code + ", Cmd:04, Size:14",
                "In = Cmd:00, Size:0", "Current Protocol = 1"}) {
            if (log.indexOf("CPUCOM ERROR " + text) < 0) throw new AssertionError("CPUCOM log " + log);
        }
    }

    private void requestFromBody(K5BodyLink body) throws Exception {
        runTo(IDLE_WAIT, 300_000);
        expect("Body request high", body.request(), 1);
        expect("ready low", u8(PINS) & ACK, 0);
        expect("request flag", u16(tcb(RECEIVE) + 32), 21);
        expect("request mask", word(tcb(RECEIVE) + 36), 1);
        expect("communication mailbox", u16(tcb(COMM) + 32), 6);
        mem.store8(PINS, u8(PINS) | REQUEST);
        interrupt(IRQ_REQUEST);
    }

    // Each main frame is generated by the normal scheduled tasks. Header 00 is
    // a valid empty message. Its unused payload need not have been zeroed.
    private void transfer(K5BodyLink body, int main, int segment, int peer, int index, int length,
                          boolean moreReports) throws Exception {
        waitForPeer(main, segment);
        int[] reply = body.exchange(tx);
        checkFrame(reply, peer, index);
        mem.store8(PINS, u8(PINS) & ~REQUEST);
        expectedHeader = peer;
        expectedLength = (index + 1) * 13 >= length ? length : -1;
        if (index == 0) Arrays.fill(message, 0);
        System.arraycopy(reply, 2, message, index * 13, 13);
        int before = dispatched;
        complete(reply, 4);
        runTo(DONE, 500_000);
        expect("dispatch only after final segment", dispatched - before, expectedLength < 0 ? 0 : 1);
        expect("FR80 ready low", u8(PINS) & ACK, 0);
        body.release(moreReports);
    }

    void startup(K5BodyLink body) throws Exception {
        start();
        body.prepare();
        int[] headers = {0x58, 0x4E, 0x45, 0x42, 0x43, 0x56, 0x57, 0x41, 0x46};
        int[] lengths = {2, 12, 26, 22, 25, 4, 5, 11, 91};
        for (int i = 0; i < headers.length; i++) {
            for (int j = 0; 13 * j < lengths[i]; j++) {
                // Align the first report with the FR80's initial version send.
                if (frames != 0) requestFromBody(body);
                boolean more = i + 1 < headers.length || 13 * (j + 1) < lengths[i];
                transfer(body, frames == 0 ? 4 : frames == 1 ? 1 : 0, 0, headers[i], j, lengths[i], more);
            }
        }
        expect("power-on with full lens", frames, 18);
        // FR80 queues 01, six segments of 05, then 01. The Body FR now responds via IRQ 11.
        for (int i = 0; i < 8; i++) {
            boolean state = i == 0 || i == 7;
            transfer(body, state ? 1 : 5, state ? 0 : i - 1, 0, 0, 0, false);
        }
        body.verify(8, 6);
        expect("settings submissions", bulk, 1);
        expect("FR80 version + state + settings notices", notices, 5);
        expect("startup transactions", frames, 26);
        expect("startup request IRQs", requestIrqs, 17);
    }

    private void compact(K5BodyLink body, int selector, int marker) throws Exception {
        body.compact(selector, marker);
        for (int j = 0; j < 2; j++) {
            requestFromBody(body);
            transfer(body, 0, 0, 0x46, j, 26, j == 0);
        }
    }

    K5CaptureChecks beginStill(int slot, boolean dng, int mode) throws Exception {
        return new K5CaptureChecks(this, store, lens, slot, dng, mode);
    }

    void finishStill(K5BodyLink body, K5CaptureChecks shot, byte[] horizon, int status) throws Exception {
        int before = frames;
        compact(body, 4, 0x91);
        shot.finish(lens, horizon, status);
        expect("one full plus one short lens report", updates, 2);
        expect("communication errors", alert, 0);
        expect("all serial IRQs", serialIrqs, frames);
        expect("all frames decoded", decoded, frames);
        verifyComposition(before + 2);
    }

    private void intervalSession(K5BodyLink body) throws Exception {
        startup(body);
        new K5IntervalChecks(this, body, camera, control, store, options).verify();
        verifyTraffic();
    }

    void verifyTraffic() throws Exception {
        runTo(IDLE_WAIT, 300_000);
        expect("serial IRQ count", serialIrqs, frames);
        expect("decoded frame count", decoded, frames);
        expect("serial wait count", waitCalls, frames);
        expect("serial errors", alert, 0);
        expect("serial diagnostics", log.length(), 0);
    }

    K5MultiExposureChecks multipleExposureSession(K5BodyLink body) throws Exception {
        startup(body);
        multiple = new K5MultiImageChecks(this);
        return new K5MultiExposureChecks(this, body, multiple, camera, store);
    }

    void transferSettings(K5BodyLink body) throws Exception {
        for (int i = 0; i < 6; i++) transfer(body, 5, i, 0, 0, 0, false);
    }

    void applyCameraProfile(K5BodyLink body, int count) throws Exception {
        submitter = new TaskFrame();
        submitter.enter(0x104FA23E, camera);
        transferSettings(body);
        expect("multiple exposure enable in 05", settings[19], count == 0 ? 0 : 1);
        expect("multiple exposure count in 05", settings[20], count);
    }

    void openCapture(K5BodyLink body, int owner, int formats) throws Exception {
        submitter = new TaskFrame();
        submitter.enter(0x10533168, owner);
        transferField(body, 0x2B, formats);
        transfer(body, 3, 0, 0, 0, 0, false);
        for (int i = 2; i < 6; i++) expect("capture status", tx[i], 0);
        transferField(body, 0x2B, formats);
    }

    int multipleExposureReport(K5BodyLink body, int enabled, boolean afterImage) throws Exception {
        report(body, 0, afterImage);
        expect("multiple exposure mode on wire", message[7] >>> 7, enabled);
        exposureReport = Arrays.copyOf(message, 22);
        return message[10] & 15;
    }

    void checkExposureReport(int address) {
        if (exposureReport == null) throw new AssertionError("missing Body report");
        for (int i = 0; i < exposureReport.length; i++) {
            expect("preserved 42 report", u8(address + i), exposureReport[i]);
        }
    }

    int intervalReport(K5BodyLink body) throws Exception {
        report(body, 0);
        return message[11] << 8 | message[12];
    }

    void cancelInterval(K5BodyLink body) throws Exception {
        TaskFrame frame = new TaskFrame();
        single(body, frame, 0x21, 0, 0x104F8E28, camera, 0, 0);
        expect("interval disabled", call(0x104F8EB6, camera), 0);
        frame.restore();
    }

    private void session(K5BodyLink body) throws Exception {
        startup(body);
        System.out.println("CPUCOM: 26 paired frames, 17 request IRQs, 8 Body IRQs, 6 settings segments [PASS]");
        compact(body, 4, 0x91);
        compact(body, 7, 0x92);
        runTo(IDLE_WAIT, 300_000);
        expect("full plus two short records", updates, 3);
        expect("frame count", frames, 30);
        expect("serial IRQs", serialIrqs, frames);
        expect("wait calls", waitCalls, frames);
        expect("frames decoded", decoded, frames);
        expect("request IRQs", requestIrqs, 21);
        expect("dispatch count including 8 empty", dispatched, 19);
        expect("main report callbacks", registered, 10);
        expect("error notifications", alert, 0);
        expect("diagnostic bytes", log.length(), 0);
        for (int id : new int[]{RECEIVE, COMM, STARTUP}) expect("guard", word(word(tcb(id) + 16)), 0x5AA55AA5);
        System.out.println("CPUCOM: 30 serial IRQs, 91/26/26-byte lens records and both live buffers [PASS]");
        isoSession(body);
        checkStateTable();
    }

    // Borrow the live stack before a delay in task 46. This provides a task
    // context for the injected calls, without inferring their normal caller.
    final class TaskFrame {
        private static final int DELAY = 0x101F5780;
        private final int[] regs = new int[16];
        private final int ps, rp, hi, lo;
        final int scratch;

        TaskFrame() throws Exception {
            this(0x60);
        }

        TaskFrame(int bytes) throws Exception {
            runTo(IDLE_WAIT, 300_000);
            runTo(DELAY, 46, 200_000); // Task 54 also calls the same delay service.
            expect("calling task", current(), 46);
            for (int i = 0; i < regs.length; i++) regs[i] = r(i);
            ps = cpu.getPS();
            rp = r(FrCPUState.RP);
            hi = r(FrCPUState.MDH);
            lo = r(FrCPUState.MDL);
            scratch = regs[15] - bytes;
            cpu.setReg(15, scratch);
            for (int p = scratch; p < regs[15]; p += 4) mem.store32(p, 0);
        }

        void enter(int entry, int... args) {
            cpu.pc = entry;
            cpu.setReg(FrCPUState.RP, RETURN);
            for (int i = 0; i < args.length; i++) cpu.setReg(i + 4, args[i]);
        }

        void finish(int result) throws Exception {
            runTo(RETURN, 150_000);
            expect("calling task resumed", current(), 46);
            expect("sender return", r(4), result);
            expect("caller stack", r(15), scratch);
        }

        void restore() {
            expect("caller guard", word(word(tcb(46) + 16)), 0x5AA55AA5);
            cpu.setPS(ps, false);
            for (int i = 0; i < regs.length; i++) cpu.setReg(i, regs[i]);
            cpu.setReg(FrCPUState.RP, rp);
            cpu.setReg(FrCPUState.MDH, hi);
            cpu.setReg(FrCPUState.MDL, lo);
            cpu.pc = DELAY;
        }
    }

    private void report(K5BodyLink body, int mode) throws Exception {
        report(body, mode, false);
    }

    private void report(K5BodyLink body, int mode, boolean afterImage) throws Exception {
        body.modeReport(mode);
        for (int j = 0; j < 2; j++) {
            requestFromBody(body);
            // After an image the first 42 fragment travels with a state update.
            int header = afterImage && j == 0 ? 1 : 0;
            transfer(body, header, 0, 0x42, j, 22, j == 0);
            if (header == 1) {
                expect("state byte 3", tx[5], 1);
                expect("state byte 4", tx[6], 0x20);
            }
        }
        expect("mode on wire", message[0], mode == 6 ? 15 : 2);
    }

    private void readMode6(int dest, int iso) throws Exception {
        expect("report ISO", message[6], iso);
        expect("report ISO copy", message[17], iso);
        call(0x10496436, dest);
        call(0x1049468A, receiver, dest);
        expect("report field 0", call(0x104964BA, dest, 0), 15);
        expect("report field 24", call(0x104964BA, dest, 24), iso);
        expect("report field 54", call(0x104964BA, dest, 54), iso);
        call(0x10496486, dest, 2);
        expect("profile 0 still requests ISO 3200", call(0x1048E68A, store, 0x47, 0), 0x48);
    }

    private void single(K5BodyLink body, TaskFrame frame, int field, int code,
                        int entry, int... args) throws Exception {
        frame.enter(entry, args);
        transferField(body, field, code);
        frame.finish(entry == 0x105E06E4 ? 0 : 1);
    }

    void transferField(K5BodyLink body, int field, int code) throws Exception {
        transfer(body, 0x1E, 0, 0, 0, 0, false);
        expect("setting field", tx[2], field);
        expect("setting code", tx[3], code);
        for (int i = 4; i < 15; i++) expect("setting padding", tx[i], 0);
    }

    void setAxes(K5BodyLink body, byte[] axes) throws Exception {
        TaskFrame frame = new TaskFrame();
        expect("camera vtable", word(camera), 0x1078AB74);
        expect("camera receiver", word(camera + 12), receiver);
        expect("camera transport", word(camera + 0x50), word(control + 0x18));
        for (int i = 0; i < 3; i++) {
            single(body, frame, 0x1E + i, axes[i] & 255, 0x104FA5AE + 0x84 * i, camera, axes[i], 0);
        }
        frame.restore();
        body.verify(11, 6);
    }

    void resetAxes(K5BodyLink body) throws Exception {
        TaskFrame frame = new TaskFrame(0xE0);
        // Minimal menu receiver. Argument 0 skips the six display notifications.
        mem.store32(frame.scratch + 0x54, camera);
        frame.enter(0x1041083E, frame.scratch, 0);
        for (int i = 0; i < 3; i++) {
            transfer(body, 0x1E, 0, 0, 0, 0, false);
            expect("reset axis", tx[2], 0x1E + i);
            expect("reset value", tx[3], 0);
            expect("menu center", u8(frame.scratch + 0xDA + i), i == 2 ? 8 : 24);
        }
        frame.finish(1);
        frame.restore();
        body.verify(14, 6);
    }

    void enterComposition(K5BodyLink body) throws Exception {
        submitter = new TaskFrame();
        int menu = submitter.scratch;
        mem.store32(menu + 0x54, camera);
        expect("initial state index", call(0x104F46EC, camera), 0);
        // Only the menu block selecting index 26. Reuse the actual state
        // publisher captured at startup to send the new value separately.
        cpu.setReg(8, menu);
        submitter.enter(0x1040E4F4);
        runTo(0x1040E502, 50_000);
        expect("state setter result", r(4), 1);
        expect("composition state index", call(0x104F46EC, camera), 26);
        expect("state owner vtable", word(stateOwner), 0x1079BBEC);
        expect("shared state", word(stateOwner + 0x28), word(camera + 0x14));
        submitter.enter(0x105EC0EA, stateOwner);
        transfer(body, 1, 0, 0, 0, 0, false);
        expect("composition state", tx[3], 0x19);
        body.verify(15, 6);
    }

    private void checkStateTable() throws Exception {
        // Exercise the mapping separately, after all transfers in the ISO session.
        TaskFrame frame = new TaskFrame();
        int original = call(0x104F46EC, camera);
        int[] codes = {
            0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
            0x40, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 35, 36, 37, 38, 24
        };
        for (int i = 0; i < codes.length; i++) {
            expect("camera state code", word(camera + 0xD0 + 4 * i), codes[i]);
            expect("camera state write", call(0x104F46CC, camera, i), 1);
            expect("state field 1", call(0x1049E2F8, word(camera + 0x14), 1), codes[i]);
            expect("first matching state index", call(0x104F46EC, camera), i == 37 ? 25 : i);
        }
        expect("restore camera state", call(0x104F46CC, camera, original), 1);
        frame.restore();
        System.out.println("CPUCOM: 38 state indices, 37 distinct codes, 25 and 37 both map to 0x18 [PASS]");
    }

    byte[] readHorizon(K5BodyLink body) throws Exception {
        body.horizonReport();
        requestFromBody(body);
        transfer(body, 0, 0, 0x5B, 0, 8, false);
        TaskFrame frame = new TaskFrame();
        byte[] data = new byte[8];
        for (int i = 0; i < data.length; i++) {
            expect("forwarded horizon", message[i], body.mem.loadUnsigned8(0x34958 + i));
            data[i] = (byte) message[i];
        }
        for (int i = 0; i < 3; i++) {
            frame.enter(0x104FA788 + 0x5E * i, camera, 0);
            frame.finish(message[5 + i]);
        }
        frame.restore();
        expect("all serial IRQs", serialIrqs, frames);
        expect("all frames decoded", decoded, frames);
        expect("communication errors", alert, 0);
        return data;
    }

    void verifyComposition(int expectedFrames) {
        expect("composition frame count", frames, expectedFrames);
        expect("communication waits", waitCalls, frames);
        expect("diagnostic bytes", log.length(), 0);
        expect("all frames submitted", submitter == null ? 1 : 0, 1);
    }

    private void sendIso(K5BodyLink body, int mode) throws Exception {
        report(body, mode);
        TaskFrame frame = new TaskFrame();
        int field = mode == 6 ? 2 : 4;
        // Numeric input, a report-driven choice of field, and a profile-backed index.
        single(body, frame, field, 0x48, mode == 6 ? 0x104B9EF4 : 0x104B9BF4, control, 3200, 0);
        // The two higher-level caller objects below are synthetic. Their members
        // reference the real service instances captured during startup.
        int p = frame.scratch;
        mem.store32(p + 8, receiver);
        mem.store32(p + 12, control);
        mem.store32(p + 20, store);
        single(body, frame, field, 0x40, 0x105E06E4, p, 0x40);
        mem.store32(p + 16, store);
        mem.store32(p + 0x24, control);
        mem.store32(p + 0x4C, call(0x1047E394));
        single(body, frame, field, 0x48, 0x104F4A7C, p, 25, mode == 6 ? 1 : 0);
        expect("profile-backed ISO", call(0x1048E68A, store, mode == 6 ? 0x47 : 0x7B, 0), 0x48);
        frame.restore();
    }

    private void isoSession(K5BodyLink body) throws Exception {
        expect("receiver on control", word(control + 0x1C), receiver);
        sendIso(body, 6);
        body.checkMode6(0x20);
        report(body, 6);
        submitter = new TaskFrame();
        readMode6(submitter.scratch, 0x20);
        // Reuse the settings object without another settings_set. Argument 5
        // selects a full profile including ISO, matching task 61 at startup.
        mem.store32(submitter.scratch, 1);
        submitter.enter(0x104BB45E, control, store, options, 0);
        transferSettings(body);
        expect("ISO in packed profile", settings[2], 0x48);
        body.checkMode6(0x48);
        report(body, 6);
        TaskFrame after = new TaskFrame();
        readMode6(after.scratch, 0x48);
        after.restore();
        sendIso(body, 0);
        runTo(IDLE_WAIT, 300_000);
        body.verify(20, 12);
        expect("ISO frames included", frames, 50);
        expect("ISO request IRQs included", requestIrqs, 29);
        expect("serial IRQs", serialIrqs, frames);
        expect("decoded frames", decoded, frames);
        expect("wait calls", waitCalls, frames);
        expect("dispatches", dispatched, 35);
        expect("profile submissions", bulk, 2);
        expect("error notifications", alert, 0);
        expect("diagnostic bytes", log.length(), 0);
        System.out.println("CPUCOM: 50 frames, ISO 3200 requested, mode 6 returned 100 via 1E and 3200 via 05 [PASS]");
    }

    private void received(int table, int descriptor) {
        expect("reassembled header", u8(descriptor), expectedHeader);
        expect("reassembled length", word(descriptor + 8), expectedLength);
        for (int i = 0; i < expectedLength; i++) {
            expect("reassembled payload", u8(word(descriptor + 4) + i), message[i]);
        }
        if (expectedHeader == 0) expect("empty header has no recipient", word(table), 0);
        if (expectedHeader == 0x58) {
            expect("power state byte 0", message[0], 1);
            expect("power state byte 1", message[1], 2);
        }
        if (expectedHeader == 0x46) {
            if (updates == 0) {
                expect("full", message[0], 1);
                expect("kind", message[1], 4);
                expect("number", message[3] * 256 + message[4], 0xFD);
                expect("initial selector", message[15], 3);
                lens = message.clone();
            } else {
                expect("compact", message[0], 0);
                expect("selector", message[13], updates == 1 ? 4 : 7);
                expect("marker", message[14], 0x90 + updates);
                System.arraycopy(message, 0, lens, 0, 13);
                int[] map = {15, 21, 22, 24, 26, 27, 28, 31, 39, 45, 52, 58};
                for (int j = 0; j < map.length; j++) lens[map[j]] = message[13 + j];
            }
        }
        dispatched++;
    }

    private void checkLens(int object) {
        int slot = word(object + 0x134);
        expect("alternating slot", slot, (updates + 1) & 1);
        int p = word(object + 0x74 + 4 * slot);
        expect("live lens vtable", word(p), 0x1077E1F4);
        for (int i = 0; i < lens.length; i++) expect("live lens byte", u8(p + 4 + i), lens[i]);
        updates++;
    }

    @Override
    void observe(int pc, int from) {
        if (multiple != null) multiple.observe(pc, from);
        if (from == SERIAL_RETI) mem.store8(STATUS, u8(STATUS) & ~12);
        if ((from == REQUEST_RETI || from == SERIAL_RETI) && dispatchRequested()) return;
        if (imageIo(pc, from) || startupIo(pc, from)) return;
        if (from == 0x10685A94 && r(0) == DATA && link != 0) tx[txBytes++] = u16(DATA);
        switch (pc) {
            case 0x104FBE8A -> {
                if (camera == 0 && word(r(4)) == 0x1078AB74) camera = r(4);
            }
            case 0x1049E4C8 -> {
                if (current() == STARTUP) stateOwner = r(5) - 4;
            }
            case 0x1049F3D4 -> {
                if (u8(r(5)) == 4) {
                    expect("version task", current(), STARTUP);
                    expect("version descriptor", word(r(5) + 8), 6);
                }
                notices++;
            }
            case 0x1049E88C -> {
                expect("settings task", current(), bulk == 0 ? STARTUP : 46);
                expect("settings owner", r(5), control + 4);
                expect("settings transport", r(4), word(control + 0x18));
                settings = new int[6 * 13];
                for (int i = 0; i < 117; i++) {
                    int field = 0x1077FA84 + 8 * i;
                    settings[word(field)] |= (u8(r(6) + i) << u8(field + 5)) & u8(field + 4);
                }
                bulk++;
            }
            case 0x104BB45E -> {
                if (bulk == 0) {
                    control = r(4);
                    store = r(5);
                    options = r(6);
                }
                expect("settings profile", r(7), 0);
                expect("include ISO", u8(r(15) + 3), 1);
            }
            case 0x104907D0 -> {
                link = r(4);
                serial = word(link + 12);
                expect("serial address", word(serial + 0x2C), DATA);
                expect("serial IRQ listener", word(0xC000A0EC + 13 * 4), serial + 8);
                expect("external IRQ listener", word(0xC000A0EC + 2 * 4), word(link + 20) + 8);
                txBytes = rxBytes = 0;
            }
            case 0x101F4E50 -> {
                if (link != 0 && r(4) == link + 0x28) {
                    expect("CPUCOM wait mask", r(5), 3);
                    expect("CPUCOM wait argument", r(7), 50);
                    waitCalls++;
                }
            }
            case 0x10685A96 -> {
                if (link != 0 && r(4) == serial) mem.store16(DATA, rx[rxBytes++]);
            }
            case 0x10490508 -> {
                expect("link callback", r(4), link);
                if (r(5) == 2) requestIrqs++;
                else {
                    expect("serial IRQ index", r(5), 13);
                    expect("serial IRQ code", r(6), expectedFlags);
                    serialIrqs++;
                }
            }
            case 0x10491332 -> decoded++;
            case 0x1049F4FA -> received(r(4), r(5));
            case 0x1049513A -> {
                expect("registered header", r(5), expectedHeader);
                if (receiver == 0) receiver = r(4);
                expect("report receiver", r(4), receiver);
                registered++;
            }
            case 0x10495884 -> checkLens(r(8));
            case 0x10491F8E -> {
                if (r(5) == 0x10001) alert++;
            }
            case 0x101F5A82 -> mem.store16(0x6C, u16(0x6C) | 0x400);
            case 0x101F5A5C -> {
                if (log.length() >= 1024) throw new AssertionError("Unbounded serial diagnostics");
                log.append((char) (r(4) & 255));
            }
        }
    }
}
