/** Body FR channel to the FM3. The peer supplies GPIO levels and serial data only. */
final class K5BodySubLink extends K5StillChecks {
    private static final int PINS = 0x0A, REQUEST = 0x40, READY = 0x80;
    private static final int PORT = 0xD0, STATUS = PORT + 2, DATA = PORT + 4;

    K5BodySubLink(K5StillChecks body) {
        super(body.mem, body.cpu, body.emu);
    }

    private int u8(int a) { return mem.loadUnsigned8(a); }

    void request() throws Exception {
        until(0xE2DF2);
        expect("FM3 request asserted", u8(PINS) & REQUEST, REQUEST);
        expect("FM3 timer reload", mem.loadUnsigned16(0x178), 0xB71A);
    }

    // The MFS4 peer has already queued the whole reply when its ready line rises.
    byte[] exchange(byte[] reply) throws Exception {
        expect("FM3 reply length", reply.length, 16);
        expect("Body waiting for ready", cpu.pc, 0xE2DF2);
        mem.store8(PINS, u8(PINS) | READY);
        byte[] tx = new byte[16];
        int sum = 0;
        for (int i = 0; i < tx.length; i++) {
            until(0x853E6);
            expect("Body write port", cpu.getReg(4), PORT);
            until(0x853EA);
            int value = mem.loadUnsigned16(DATA);
            expect("Body high byte", value >>> 8, 0);
            tx[i] = (byte) value;
            if (i == 15) expect("Body frame sum", value, sum & 255);
            sum += value;
            mem.store16(DATA, reply[i] & 255);
            mem.store8(STATUS, u8(STATUS) | 4);
            until(0x853EC);
            expect("Body read port", cpu.getReg(4), PORT);
            until(0xE2DAA);
            expect("Body serial read", cpu.getReg(4), reply[i] & 255);
            mem.store8(STATUS, u8(STATUS) & ~4);
        }
        until(0xE23BC);
        expect("FM3 reply header", u8(0x3478E), reply[0] & 255);
        expect("FM3 reply trailer", u8(0x34798), reply[15] & 255);
        if (reply[0] == 0x5B) {
            for (int i = 0; i < 8; i++) expect("raw FM3 status", u8(0x34958 + i), reply[2 + i] & 255);
        }
        until(0xE2E26);
        expect("FM3 request released", u8(PINS) & (READY | REQUEST), READY);
        return tx;
    }

    void release() throws Exception {
        expect("Body waiting for release", cpu.pc, 0xE2E26);
        mem.store8(PINS, u8(PINS) & ~READY);
        until(0xE241A);
        expect("FM3 link status", cpu.getReg(4), 0);
        expect("FM3 link idle", u8(0x3478C), 0);
        expect("FM3 segment reset", u8(0x34795), 0);
    }

    // After 5B dispatch, E2F20 calls C82F8. Only six bits of the first
    // status byte come directly from the FM3.
    void checkStatus(byte[] report) {
        boolean request = u8(0x34561) == 0x19 || (u8(0x3458A) | u8(0x3458B) | u8(0x3458C)) != 0;
        int first = (report[2] & 0x5F) | (request ? 0x20 : 0) | (u8(0x34588) == 0 ? 0x80 : 0);
        expect("Body status flags", u8(0x34958), first);
        for (int i = 1; i < 8; i++) expect("preserved FM3 status", u8(0x34958 + i), report[2 + i] & 255);
    }
}
