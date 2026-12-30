import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.memory.DebuggableMemory;

import java.io.File;

/** Body FR half of the optional two-CPU still probe. It has its own RAM and registers. */
final class K5BodyStillChecks extends K5StillChecks {
    private static final int B = 0x34100;
    private static final int PROFILE = B + 0x60;
    private static final int CODE = 0x342D4;
    private static final int SEGMENT = 0x342D5;
    private static final int TX = 0x34404;

    K5BodyStillChecks(File image) throws Exception {
        this(K5EmuSupport.loadFirmware(image, K5BodyCpuHarness.BASE,
                K5EmuSupport.rwx(K5BodyCpuHarness.RAM_BASE, K5BodyCpuHarness.RAM_SIZE)), new FrCPUState());
    }

    private K5BodyStillChecks(DebuggableMemory mem, FrCPUState cpu) {
        super(mem, cpu);
    }

    private void begin(int pc, int... args) {
        start(pc, args);
        cpu.setReg(FrCPUState.SP, 0x3FFF0);
    }

    private void execute(int pc, int... args) throws Exception {
        begin(pc, args);
        until(RETURN);
    }

    // Execute the send wrapper and the actual indirect TX builder. Replace only the
    // transaction between them and the transport/ACK with successful RAM handoff.
    private int[] send(int wrapper, int code, int count) throws Exception {
        int[] packet = new int[13 * count];
        mem.store8(0x34090, 1);
        begin(wrapper);
        for (int i = 0; i < count; i++) {
            until(0xA6744);
            int resume = cpu.getReg(FrCPUState.RP);
            expect("TX command", cpu.getReg(4), code);
            if (code == 0x46) expect("TX segment", mem.loadUnsigned8(SEGMENT), i);
            mem.store8(CODE, code);
            for (int j = 0; j < 13; j++) mem.store8(TX + j, 0xA5);
            cpu.pc = 0xDFAE4;
            until(0xDFAF4);
            for (int j = 0; j < 13; j++) packet[13 * i + j] = mem.loadUnsigned8(TX + j);
            cpu.setReg(4, 0);
            cpu.pc = resume;
        }
        until(RETURN);
        return packet;
    }

    private void copy(int[] dest, int offset, int source, int length) {
        for (int i = 0; i < length; i++) dest[offset + i] = mem.loadUnsigned8(source + i);
    }

    private int[] lensPacket(boolean full) throws Exception {
        int[] actual = send(full ? 0xA706C : 0xA709C, 0x46, full ? 7 : 2);
        int[] expected = new int[actual.length];
        expected[0] = full ? 1 : 0;
        copy(expected, 1, 0x3451C, 4);
        expected[5] = mem.loadUnsigned8(B + 0x29);
        if (full) {
            copy(expected, 13, B, 12);
            copy(expected, 26, B + 12, 12);
            copy(expected, 39, B + 24, 8);
            copy(expected, 47, B + 0x40, 4);
            copy(expected, 52, B + 0x44, 10);
            copy(expected, 65, PROFILE, 12);
            copy(expected, 78, PROFILE + 12, 4);
        } else {
            int[] src = { 2, 8, 9, 11, 12, 13, 14, 17, 24, 30, 0x44, 0x4A };
            for (int i = 0; i < src.length; i++) expected[13 + i] = mem.loadUnsigned8(B + src[i]);
        }
        for (int i = 0; i < actual.length; i++) expect("TX 46 including padding", actual[i], expected[i]);
        return actual;
    }

    private static final int AXES = 0x3458A;

    private void receive(int code, int segment, int[] payload) {
        mem.store8(0x342CE, code);
        mem.store8(0x342D6, segment);
        int offset = segment * 13;
        for (int i = 0; i < 13; i++) {
            mem.store8(0x34344 + i, offset + i < payload.length ? payload[offset + i] : 0);
        }
        begin(0xDFC00); // Actual indirect RX dispatch after a successful segment.
    }

    // Starting bit in the bitmap based at 342EC. Header 88 has no bit in this dispatcher.
    private static final int[] FIRST_BIT = { 2, 10, 14, 24, 48, 56, -1, 80, 96, 104, 105, 112, 128 };

    void command(int group, int header, int[] payload) throws Exception {
        int sub = payload[0];
        for (int i = 0; i < 18; i++) mem.store8(0x342EC + i, 0);
        for (int i = 0; i < payload.length; i += 13) {
            receive(header, i / 13, payload);
            until(0xDFC10, 500_000);
        }
        begin(0xD54B8);
        until(RETURN, 500_000); // 83/01 calls 9400A in both stages.
        int bit = FIRST_BIT[group] + sub;
        if (header == 0x94 && sub == 8) bit = 127;
        if (header == 0x88) {
            expect("88 TX return stub", mem.load32(0xEF804 + 4 * header), 0xD54B6);
            expect("88 RX return stub", mem.load32(0xEFC04 + 4 * header), 0xD7C7C);
            expect("88 group return stub", mem.load32(0xF0044 + 4 * 8), 0xD5F52);
            bit = -1;
        }
        for (int i = 0; i < 18; i++) {
            expect("Body pending bit", mem.loadUnsigned8(0x342EC + i), i == (bit >> 3) ? 1 << (bit & 7) : 0);
        }
        if (header == 0x82 && sub == 4) {
            // Two 12-byte chunks and the first byte after the third selector.
            for (int i = 0; i < 25; i++) expect("82/04 reassembly", mem.loadUnsigned8(0x34A73 + i),
                    payload[i + 1 + i / 12]);
        }
    }

    int[] focus(int mode, int correction) throws Exception {
        expect("AF mode", mem.loadUnsigned8(0x34608), mode);
        expect("AF correction", (short) mem.loadUnsigned16(0x3460A), correction);
        // Isolate the signed correction term in the actual defocus accumulator.
        mem.store8(0x34B3F, 8);
        mem.store16(0x350BA, 256);
        mem.store16(0x350B6, 256);
        for (int inhibit = 0; inhibit <= 1; inhibit++) {
            mem.store8(0x350B4, 0x34 | (inhibit << 3));
            mem.store16(0x34F14, 200);
            execute(0xE6238);
            int delta = inhibit == 0 ? correction >> 2 : 0;
            expect("AF contribution", (short) mem.loadUnsigned16(0x34F62), delta);
            expect("AF defocus", (short) mem.loadUnsigned16(0x34F14), 200 + delta);
        }
        mem.store16(0x3511A, -79);
        int[] out = send(0xD40BE, 0x57, 1);
        for (int i = 5; i < 13; i++) expect("AF padding", out[i], 0);
        return out;
    }

    private void accept(int code, int segment, int[] payload) throws Exception {
        mem.store8(0x34631, 0);
        mem.store8(0x34632, 0);
        receive(code, segment, payload);
        until(0x9B95A); // Stop before notifying other tasks.
    }

    void acceptBulk(int[] payload, byte[] command) throws Exception {
        for (int i = 0; i < 3; i++) mem.store8(AXES + i, ~command[3 + i]);
        accept(5, 1, payload); // Only segment 1 contains the axes.
        expect("bulk settings dirty", mem.loadUnsigned8(0x34631) & 0xC0, 0xC0);
        expect("bulk rotation dirty", mem.loadUnsigned8(0x34632) & 1, 1);
        checkAxes(command);
    }

    void acceptSingle(int[] payload, int axis) throws Exception {
        mem.store8(AXES + axis, ~payload[1]);
        accept(0x1E, 0, payload);
        expect("single setting dirty", mem.loadUnsigned8(0x34631), axis < 2 ? 0x40 << axis : 0);
        expect("single rotation dirty", mem.loadUnsigned8(0x34632), axis == 2 ? 1 : 0);
    }

    void checkAxes(byte[] command) {
        for (int i = 0; i < 3; i++) expect("composition byte", mem.loadUnsigned8(AXES + i), command[3 + i] & 255);
    }

    private void checkRequest(int mode, boolean request) throws Exception {
        mem.store8(0x34561, mode);
        mem.store8(0x34958, request ? 0x41 : 0x61);
        mem.store8(0x34957, 0);
        begin(0xC82F8);
        until(0xC8334);
        expect("composition flag", mem.loadUnsigned8(0x34958), request ? 0x61 : 0x41);
        begin(0xE49AE);
        until(request ? 0xE21EE : RETURN);
        expect("axis mask", mem.loadUnsigned8(0x34957), request ? 7 : 0);
        if (request) expect("composition command", cpu.getReg(4), 5);
    }

    int[] horizon(byte[] command, byte[] report) throws Exception {
        checkRequest(0, (command[3] | command[4] | command[5]) != 0);
        checkRequest(0x19, true);
        // These are two separate points in time. Replay the independently tested FM3
        // status at the RX boundary and check the Body CPU's TX against command 05.
        mem.store8(0x34795, 0);
        begin(0xE2288, cpu.getReg(4));
        until(0xE235C);
        cpu.pc = 0xE2380; // Handshake and timer already satisfied.
        for (int i = 0; i < 16; i++) {
            until(0xE2D7C);
            expect("Body to FM3 byte", cpu.getReg(4), command[i] & 255);
            cpu.setReg(4, report[i] & 255);
            cpu.pc = cpu.getReg(FrCPUState.RP);
        }
        until(0xE23BC); // RX table dispatch has run. Do not simulate the electrical ACK.
        for (int i = 0; i < 8; i++) expect("FM3 to Body byte", mem.loadUnsigned8(0x34958 + i), report[i + 2] & 255);
        int[] out = send(0xD40F6, 0x5B, 1);
        for (int i = 0; i < 13; i++) {
            expect("TX 5B including padding", out[i], i < 8 ? report[i + 2] & 255 : 0);
        }
        return out;
    }

    private void seed(int kind, int type, int selector) {
        // Synthetic state. The first family uses +0x13 for lookup and +0x42 for reporting.
        mem.store16(B + 0x26, kind == 7 ? 0x1018 : 0x0010);
        mem.store8(B + 0x13, type);
        mem.store8(B + 0x42, type);
        mem.store8(B + 0x43, 0);
        mem.store8(B + 0x41, 0xFF);
        mem.store8(B + 2, selector);
    }

    int[] profile(int kind, int type, int selector) throws Exception {
        seed(kind, type, selector);
        execute(0x9E876);
        int[] packet = lensPacket(true);
        expect("body lens kind", packet[1], kind);
        expect("body lens number", packet[3] * 256 + packet[4], type);
        expect("body lens selector", packet[15], selector);
        return packet;
    }

    void verifyFixedBranch() throws Exception {
        int differing = 0;
        for (int i = 0; i < 16; i++) {
            if (mem.loadUnsigned8(0xF3494 + i) != mem.loadUnsigned8(0xF34A4 + i)) differing++;
        }
        if (differing == 0) throw new AssertionError("FD table rows indistinguishable");
        for (int i = 0; i < 256; i++) {
            seed(4, 0xFD, i);
            execute(0x9E876);
            for (int j = 0; j < 16; j++) {
                expect("FD selects second row", mem.loadUnsigned8(PROFILE + j), mem.loadUnsigned8(0xF34A4 + j));
            }
        }
    }

    int[] serial(int[] data) throws Exception {
        for (int i = 0; i < 32; i++) mem.store8(B + i, i + 1);
        for (int i = 0; i < 14; i++) mem.store8(B + 0x40 + i, 0x40 + i);
        seed(7, 0xF4, 3);
        mem.store8(B + 0x43, 8);
        begin(0x9E876);
        until(0xA1062);
        // Execute the native 16-byte loop, supplying each byte at the serial read boundary.
        begin(0xA10CC);
        for (int i = 0; i < 16; i++) {
            until(0x9EF14);
            expect("serial dummy byte", cpu.getReg(4), 0xFF);
            expect("serial index", cpu.getReg(9), i);
            cpu.setReg(4, data[i]);
            cpu.pc = cpu.getReg(FrCPUState.RP);
        }
        until(0xA10EA);
        return lensPacket(true);
    }

    int[] compact() throws Exception {
        mem.store8(B + 2, 7);
        mem.store8(B + 8, 0x91);
        mem.store8(B + 0x4A, 0x92);
        return lensPacket(false);
    }
}
