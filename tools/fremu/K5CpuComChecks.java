import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.File;
import java.util.Arrays;

/** CPUCOM protocol 1 on the stock scheduler. The main CPU always starts at reset. */
final class K5CpuComChecks extends K5Rtos {
    private static final int PINS = 0x5A7, REQUEST = 4, ACK = 0x40;
    private static final int STATUS = 0x82, DATA = 0x84;
    private static final int WAIT = 0x104911D6, RESULT = 0x10491D4E, DONE = 0x10491F7E;
    private static final int REQUEST_RETI = 0x1069FF36, SERIAL_RETI = 0x106A00EE;
    private static final int IRQ_REQUEST = 0x12, IRQ_SERIAL = 0x1D;
    private static final int COMM = 10, RECEIVE = 9, STARTUP = 61;
    private final int[] tx = new int[16], message = new int[91];
    private final StringBuilder log = new StringBuilder();
    private int[] rx, settings, lens, lastReport;
    private int link, serial, txBytes, rxBytes, frames, dispatched, notices, bulk, updates;
    private int requestIrqs, serialIrqs, waitCalls, decoded, firstTick, alert, registered;
    private int expectedLength, expectedHeader, expectedFlags, expectedResult;

    private K5CpuComChecks(File image) throws Exception {
        super(image, new Services());
    }

    static void verify(File image) throws Exception {
        for (int code : new int[]{5, 6, 7}) new K5CpuComChecks(image).failure(code);
        System.out.println("CPUCOM: serial error 5, timeout 6 after 51 ticks, bad sum 7 [PASS]");
        File body = new File(image.getParentFile(), "bodycpu_fr.bin");
        if (body.isFile()) new K5CpuComChecks(image).session(new K5BodyLink(body));
        else System.out.println("CPUCOM: missing bodycpu_fr.bin [SKIP]");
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
        if (peer == 0) {
            for (int i = 2; i < 15; i++) expect("empty frame retains payload", reply[i], lastReport[i]);
        } else lastReport = reply;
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

    private void session(K5BodyLink body) throws Exception {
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
        body.verify();
        expect("settings submissions", bulk, 1);
        expect("FR80 version + state + settings notices", notices, 5);
        expect("startup transactions", frames, 26);
        expect("startup request IRQs", requestIrqs, 17);
        System.out.println("CPUCOM: 26 paired frames, 17 request IRQs, 8 Body IRQs, 6 settings segments [PASS]");
        for (int i = 0; i < 2; i++) {
            body.compact(i == 0 ? 4 : 7, 0x91 + i);
            for (int j = 0; j < 2; j++) {
                requestFromBody(body);
                transfer(body, 0, 0, 0x46, j, 26, j == 0);
            }
        }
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
        if (from == SERIAL_RETI) mem.store8(STATUS, u8(STATUS) & ~12);
        if ((from == REQUEST_RETI || from == SERIAL_RETI) && dispatchRequested()) return;
        if (startupIo(pc, from)) return;
        if (from == 0x10685A94 && r(0) == DATA && link != 0) tx[txBytes++] = u16(DATA);
        switch (pc) {
            case 0x1049F3D4 -> {
                if (u8(r(5)) == 4) {
                    expect("version task", current(), STARTUP);
                    expect("version descriptor", word(r(5) + 8), 6);
                }
                notices++;
            }
            case 0x1049E88C -> {
                expect("settings task", current(), STARTUP);
                settings = new int[6 * 13];
                for (int i = 0; i < 117; i++) {
                    int field = 0x1077FA84 + 8 * i;
                    settings[word(field)] |= (u8(r(6) + i) << u8(field + 5)) & u8(field + 4);
                }
                bulk++;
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
