import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

/** FR80 side of the two independent request formats. Stop before the physical transport. */
final class K5BodyIpcChecks extends K5StillChecks {
    private static final int OBJ = 0xC0D00000;
    private static final int DESC = OBJ + 0x100;
    private static final int TX = OBJ + 0x200;
    private static final int REPLY = OBJ + 0x300;
    private static final int DATA = OBJ + 0x400;
    private static final int CONTROL = OBJ + 0x800;
    private static final int MENU = OBJ + 0xC00;
    private static final int STORE = OBJ + 0x1000;
    private static final int LOCAL = STORE + 0x14;
    private static final int SHARED = OBJ + 0x3000;

    K5BodyIpcChecks(DebuggableMemory mem, FrCPUState cpu, FrEmulator emu) {
        super(mem, cpu, emu);
        mem.store32(OBJ + 0x10, REPLY);
        mem.store32(OBJ + 0x14, TX);
        mem.store32(OBJ + 0x18, DESC);
        mem.store32(CONTROL + 0x50, OBJ);
        mem.store32(CONTROL + 0x0C, RX);
        mem.store32(CONTROL + 0x10, STORE);
        mem.store32(MENU + 0x54, CONTROL);
        mem.store32(STORE + 0x0C, SHARED);
    }

    private void prepare(int vtable) {
        mem.store32(OBJ, vtable);
        for (int i = -1; i <= 76; i++) mem.store8(TX + i, 0xA5);
        for (int i = 0; i < 12; i++) mem.store8(DESC + i, 0xCC);
    }

    private void descriptor(int header, int n) {
        expect("command", mem.loadUnsigned8(DESC), header);
        expect("TX pointer", mem.load32(DESC + 4), TX);
        expect("TX length", mem.load32(DESC + 8), n);
        expect("leading TX guard", mem.loadUnsigned8(TX - 1), 0xA5);
        expect("trailing TX guard", mem.loadUnsigned8(TX + n), 0xA5);
    }

    // One row per R6 value, starting at 2. Each address is a function entry, not an LDI site.
    private static final int[][] WRAPPERS = {
        { 0x1049C11A, 0x1049C14C, 0x1049C17A, 0x1049C1A8, 0x1049C1D6, 0x1049C1FE,
                0x1049C232, 0x1049C258 }, // 82
        { 0x1049C286, 0x1049C2B4, 0x1049C2DA, 0x1049C30E }, // 83
        { 0x1049C334, 0x1049C362, 0x1049C390, 0x1049C3BE, 0x1049C3F0, 0x1049C432 }, // 84
        { 0x1049C45A, 0x1049C480, 0x1049C4A6, 0x1049C4D8, 0x1049C50A, 0x1049C538,
                0x1049C566, 0x1049C598, 0x1049C5C6, 0x1049C5EC, 0x1049C612, 0x1049C638,
                0x1049C65E, 0x1049C684, 0x1049C6AA, 0x1049C6D0, 0x1049C6FC, 0x1049C72E,
                0x1049C760, 0x1049C792, 0x1049C7C0, 0x1049C7F2 }, // 85
        { 0x1049C824, 0x1049C852, 0x1049C880 }, // 86
        { 0x1049C8A6, 0x1049C8CC, 0x1049C90C, 0x1049C932, 0x1049C966, 0x1049C98C,
                0x1049C9B2, 0x1049C9D8, 0x1049C9FE, 0x1049CA30, 0x1049CA6A, 0x1049CAAC,
                0x1049CAD2, 0x1049CAF8, 0x1049CB1E, 0x1049CB58 }, // 87
        { 0x1049CB86, 0x1049CBAE, 0x1049CBD6, 0x1049CBF8, 0x1049CC1A, 0x1049CC3A,
                0x1049CC5A, 0x1049CC7A }, // 88
        { 0x1049CC9A, 0x1049CCD6, 0x1049CCFC, 0x1049CD1E, 0x1049CD40, 0x1049CD62,
                0x1049CD86, 0x1049CDEE, 0x1049CE14 }, // 90
        { 0x1049CE3A, 0x1049CE80 }, // 91
        { 0x1049CEA2 }, // 92
        { 0x1049CEDE, 0x1049CF2C }, // 93
        { 0x1049CF68, 0x1049CF8A, 0x1049CFAC, 0x1049CFEC, 0x1049D00C, 0x1049D02C,
                0x1049D04C, 0x1049D072, 0x1049D098 }, // 94
        { 0x1049D0B8, 0x1049D0DA, 0x1049D0FC, 0x1049D11E, 0x1049D140, 0x1049D160,
                0x1049D180, 0x1049D1A0, 0x1049D1C0, 0x1049D1E2, 0x1049D204 }, // 95
    };

    private void checkReply(int sub, int n) throws Exception {
        if (n < 1 || n > 182) throw new AssertionError("Invalid reply size " + n);
        mem.store8(REPLY, sub);
        for (int i = 1; i < n; i++) mem.store8(REPLY + i, i ^ 0x55);
        int dst = DATA + 0x100;
        for (int i = -1; i <= n; i++) mem.store8(dst + i, 0xCC);
        call(0x1049D744, OBJ, dst - 1, dst + 1, n);
        expect("reply selector", mem.loadUnsigned8(dst - 1), sub);
        expect("reply gap", mem.loadUnsigned8(dst), 0xCC);
        for (int i = 1; i < n; i++) expect("reply body", mem.loadUnsigned8(dst + i), i ^ 0x55);
        expect("reply guard", mem.loadUnsigned8(dst + n), 0xCC);
    }

    private void forward(K5BodyStillChecks body, int group) throws Exception {
        int[] payload = new int[mem.load32(DESC + 8)];
        for (int i = 0; i < payload.length; i++) payload[i] = mem.loadUnsigned8(TX + i);
        int header = mem.loadUnsigned8(DESC);
        try {
            body.command(group, header, payload);
        } catch (AssertionError error) {
            throw new AssertionError(String.format("Body command %02X/%02X", header, payload[0]), error);
        }
    }

    private void checkCommands(K5BodyStillChecks body) throws Exception {
        for (int i = 0; i < 256; i++) mem.store8(DATA + i, i + 1);
        mem.store32(DATA, 0x1077E1F4);
        int index = 0;
        int wrappers = 0;
        for (int group = 0; group < WRAPPERS.length; group++) {
            int sub = 0;
            for (int entry : WRAPPERS[group]) {
                int header = group < 7 ? 0x82 + group : 0x90 + group - 7;
                prepare(0x1077F630);
                start(entry, OBJ, DATA, DATA + 0x100, DATA + 0x200);
                until(0x1049D3EA);
                expect("group index", cpu.getReg(6), group + 2);
                expect("subcommand index", cpu.getReg(7), index);
                int src = mem.load32(cpu.getReg(FrCPUState.SP));
                bypass(0x101F39CC); // Lock acquired.
                until(0x101F4E30);
                int tx = 0x1077F43A + 2 * index;
                int rx = 0x1077F524 + 2 * index;
                expect("TX selector", mem.loadUnsigned8(tx), sub);
                expect("RX selector", mem.loadUnsigned8(rx), sub);
                int n = mem.loadUnsigned8(tx + 1);
                if (n < 1 || n > 52) throw new AssertionError("Invalid request size " + n);
                descriptor(header, n);
                for (int i = 0; i < n; i++) {
                    int b = i % 13 == 0 ? sub : mem.loadUnsigned8(src++);
                    expect("segmented request", mem.loadUnsigned8(TX + i), b);
                }
                if (body != null) forward(body, group);
                checkReply(sub, mem.loadUnsigned8(rx + 1));
                wrappers++;
                // 84/04 has two callers, with and without a reply destination.
                if (entry != 0x1049C3F0) {
                    index++;
                    sub++;
                }
            }
        }
        expect("wrapper count", wrappers, 101);
        expect("subcommand count", index, 100);
        int[] bare = { 0x1049C0D2, 0x1049C0F6, 0x1049D226, 0x1049D244 };
        int[] codes = { 0x80, 0x81, 0x99, 0x9F };
        for (int i = 0; i < bare.length; i++) {
            prepare(0x1077F630);
            start(bare[i], OBJ, 0x37, DATA);
            until(0x1049D2AC);
            expect("direct group", cpu.getReg(6), i < 2 ? i : i + 13);
            bypass(0x101F39CC);
            until(0x101F4E30);
            descriptor(codes[i], i == 3 ? 1 : 0);
            if (i == 3) expect("direct payload", mem.loadUnsigned8(TX), 0x37);
        }
        for (int b = 0; b <= 255; b++) {
            int i = b >= 0x80 && b <= 0x88 ? b - 0x80 : b >= 0x90 && b <= 0x95 ? b - 0x90 + 9
                    : b == 0x99 ? 15 : b == 0x9F ? 16 : 17;
            start(0x1049D266, OBJ, b);
            bypass(0x101F4E18);
            until(RETURN);
            expect("reply group lookup", cpu.getReg(4), i);
        }
        System.out.println("Body IPC: 101 wrappers, 100 subcommands, 4 direct, 17 headers [PASS]");
    }

    private void checkFocus(K5BodyStillChecks body) throws Exception {
        int hub = 0xC005C2F4;
        int init = mem.load32(0xC005C42C);
        int old = mem.load32(hub + 0x28);
        int log = OBJ + 0x6000;
        int result = OBJ + 0x7100;
        mem.store32(0xC005C42C, 1);
        mem.store32(hub + 0x28, OBJ);
        mem.store32(CONTROL + 0x28, log);
        mem.store32(log + 8, log + 0x100);
        mem.store32(RX + 0x10, REPLY);
        for (int i = 0; i < 2; i++) {
            int slot = result + 0x40 + 16 * i;
            call(0x10497BFC, slot);
            mem.store32(RX + 0x44 + 4 * i, slot);
        }
        call(0x10497BFC, result);
        for (int mode = 0; mode < 4; mode++) {
            for (int value : new int[] { -32768, -101, -4, -3, -1, 0, 1, 3, 4, 101, 32767 }) {
                // The OK handler adds the UI delta to the previous cached value.
                mem.store32(log + 0x100 + 12, 13);
                mem.store8(MENU + 0xA0, mode);
                mem.store32(MENU + 0xA4, value - 13);
                mem.store8(MENU + 0xA8, 1);
                start(0x1022ADFC, MENU);
                for (int cmd = 0; cmd < 2; cmd++) {
                    prepare(0x1077F630);
                    until(0x1049D3EA);
                    expect("AF command", cpu.getReg(7), 0x24 + cmd);
                    bypass(0x101F39CC);
                    bypass(0x101F4E30);
                    descriptor(0x85, 2 + cmd);
                    expect("AF selector", mem.loadUnsigned8(TX), 0x13 + cmd);
                    forward(body, 3);
                    bypass(0x1049F3D4);
                    bypass(0x101F3A6E);
                }
                until(0x1022FF60);
                expect("AF change accepted", mem.loadUnsigned8(MENU + 0xA8), 0);
                expect("AF local value", mem.load32(log + 12 + 12), value);
                expect("AF shared value", mem.load32(log + 0x100 + 12), value);
                int[] reply = body.focus(mode, value);
                for (int i = 0; i < reply.length; i++) mem.store8(REPLY + i, reply[i]);
                start(0x1049513A, RX, 0x57);
                until(0x104954A6);
                expect("AF RX slot", cpu.getReg(10), 2);
                call(0x10494C9E, RX, result);
                expect("AF reader released", mem.load32(RX + 0x1A8), 0);
                expect("signed correction", call(0x10497C7A, result, 0), value);
                expect("AF area", call(0x104F83A8, CONTROL), mode);
                expect("second signed field", call(0x10497C7A, result, 2), -79);
            }
        }
        mem.store32(0xC005C42C, init);
        mem.store32(hub + 0x28, old);
        System.out.println("Body dispatch: 92 pending bits, 8 group 88 stubs, 44 AF round trips [PASS]");
    }

    int[] bulk(int[] fields) throws Exception {
        prepare(0x1077FE70);
        int[] packed = new int[76];
        int[] used = new int[76];
        for (int i = 0; i < 117; i++) {
            int row = 0x1077FA84 + i * 8;
            int offset = mem.load32(row);
            int mask = mem.loadUnsigned8(row + 4);
            int shift = mem.loadUnsigned8(row + 5);
            expect("disjoint settings", used[offset] & mask, 0);
            used[offset] |= mask;
            packed[offset] |= (fields[i] << shift) & mask;
            mem.store8(DATA + i, fields[i]);
        }
        start(0x1049E88C, OBJ, CONTROL, DATA);
        bypass(0x101F39CC);
        until(0x1049F3D4);
        descriptor(5, 76);
        int[] actual = new int[76];
        for (int i = 0; i < actual.length; i++) {
            expect("fully defined settings", used[i], 255);
            actual[i] = mem.loadUnsigned8(TX + i);
            expect("packed setting", actual[i], packed[i]);
        }
        for (int i = 0; i < 3; i++) expect("bulk axis", actual[23 + i], fields[30 + i] & 255);
        return actual;
    }

    // Explicit calls with synthetic field values. The ordinary API wrappers
    // below test which values are actually emitted by the camera menu.
    int[] setting(int field, int value) throws Exception {
        prepare(0x1077FE70);
        start(0x1049E8B4, OBJ, CONTROL, field, value);
        bypass(0x101F39CC);
        until(0x1049F3D4);
        descriptor(0x1E, 2);
        expect("setting id", mem.loadUnsigned8(TX), field);
        expect("setting value", mem.loadUnsigned8(TX + 1), value);
        return new int[]{mem.loadUnsigned8(TX), mem.loadUnsigned8(TX + 1)};
    }

    int[] shortSettings(int[] fields) throws Exception {
        prepare(0x1077FE70);
        for (int i = 0; i < fields.length; i++) mem.store8(DATA + i, fields[i]);
        start(0x1049E8A0, OBJ, CONTROL, DATA);
        bypass(0x101F39CC);
        until(0x1049F3D4);
        descriptor(6, 10);
        int[] actual = new int[10];
        for (int i = 0; i < actual.length; i++) {
            actual[i] = mem.loadUnsigned8(TX + i);
            expect("short setting", actual[i], fields[i]);
        }
        return actual;
    }

    private int[] emitSingle(int axis, int value) throws Exception {
        prepare(0x1077FE70);
        bypass(0x101F39CC);
        bypass(0x101F4E30);
        until(0x1049E8B4);
        bypass(0x101F39CC);
        until(0x1049F3D4);
        descriptor(0x1E, 2);
        expect("axis offset", mem.loadUnsigned8(TX), 30 + axis);
        expect("axis value", mem.loadUnsigned8(TX + 1), value & 255);
        return new int[] { mem.loadUnsigned8(TX), mem.loadUnsigned8(TX + 1) };
    }

    int readAxis(int axis) throws Exception {
        return call(0x104FA788 + 0x5E * axis, CONTROL, 0);
    }

    private static int bank(int key, int profile) {
        if (key <= 5 || key == 8 || key == 0x94) return profile == 1 ? 0 : profile;
        if (key >= 0x62 && key <= 0x68) return profile == 1 ? 1 : 0;
        if (key == 0x39 || key == 0x3A || key == 0x3B || key == 0x3D || key == 0x3F || key == 0x56
                || (key >= 0x8B && key <= 0x90) || (key >= 0x95 && key <= 0x9B)
                || (key >= 0xBA && key <= 0xC0)) return 0;
        return profile;
    }

    private void checkStore() throws Exception {
        for (int profile = 0; profile < 7; profile++) {
            mem.store8(STORE + 0x19A8, profile);
            for (int key = 0; key < 0x1B0; key++) {
                if (key >= 0x100 && profile != 0) continue;
                int offset = key < 0x100 ? 0x420 + bank(key, profile) * 0x368 + key : 0x108 + key - 0x100;
                int value = (key + 37 * profile) & 255;
                mem.store8(LOCAL + offset, value ^ 0xAA);
                mem.store8(SHARED + offset, value ^ 0x55);
                expect("local settings read", call(0x1048E68A, STORE, key, 0xFF), value ^ 0xAA);
                call(0x1048E586, STORE, key, value, 0xFF);
                expect("local setting write", mem.loadUnsigned8(LOCAL + offset), value);
                expect("shared setting write", mem.loadUnsigned8(SHARED + offset), value);
                expect("explicit settings read", call(0x1048E68A, STORE, key, profile), value);
            }
        }
        expect("identical copies", call(0x1048D0B8, STORE), 0);
        for (int i : new int[] { 0, 0x1993 }) {
            mem.store8(SHARED + i, 0x77);
            mem.store8(LOCAL + i, 0x99);
            expect("different copies", call(0x1048D0B8, STORE), 1);
            call(0x1048D0DC, STORE);
            expect("refresh from shared", mem.loadUnsigned8(LOCAL + i), 0x77);
            expect("restored copies", call(0x1048D0B8, STORE), 0);
        }
        System.out.println("Settings: 1792 banked and 176 flat reads/writes, two-copy refresh [PASS]");
    }

    private void checkMenu() throws Exception {
        int allowed = 0;
        for (int x = -24; x <= 24; x++) {
            mem.store8(MENU + 0xDA, x + 24);
            for (int y = -24; y <= 24; y++) {
                mem.store8(MENU + 0xDB, y + 24);
                int turn = Math.max(Math.abs(x), Math.abs(y)) <= 16 ? 8 : 0;
                expect("turn max index", call(0x1041094C, MENU), 8 + turn);
                expect("turn min index", call(0x10410966, MENU), 8 - turn);
                allowed += 2 * turn + 1;
            }
        }
        expect("menu envelope", allowed, 19825);
        for (int angle = -8; angle <= 8; angle++) {
            mem.store8(MENU + 0xDC, angle + 8);
            int move = angle == 0 ? 24 : 16;
            expect("move max index", call(0x10410924, MENU), 24 + move);
            expect("move min index", call(0x10410938, MENU), 24 - move);
        }
        for (int b = 0; b <= 255; b++) {
            for (int width : new int[] { 24, 8 }) {
                int idx = Math.abs((byte) b) <= width ? (byte) b + width : 0;
                expect("reverse lookup", call(width == 24 ? 0x1041098A : 0x104109B6, MENU, b), idx);
                expect("forward lookup", call(width == 24 ? 0x10410980 : 0x104109AC, MENU, idx),
                        (idx - width) & 255);
            }
        }
        System.out.println("Composition menu: 19825 in-range triples, 512 reverse lookups [PASS]");
    }

    void verify(K5BodyStillChecks body) throws Exception {
        checkCommands(body);
        if (body != null) checkFocus(body);
        checkStore();
        checkMenu();
        new K5IntervalMenuChecks(this, MENU, CONTROL).verify();
        int[] fields = new int[117];
        for (int bit = 0; bit < 8; bit++) {
            for (int i = 0; i < fields.length; i++) fields[i] = 1 << ((i + bit) & 7);
            bulk(fields);
        }
        for (int i = 0; i < 256; i++) {
            for (int axis = 0; axis < 3; axis++) {
                fields[30 + axis] = (byte) (i + axis);
                start(0x104FA5AE + 0x84 * axis, CONTROL, fields[30 + axis], 0);
                emitSingle(axis, fields[30 + axis]);
                start(0x104FA5AE + 0x84 * axis, CONTROL, fields[30 + axis], 1);
                until(0x1048E586);
                expect("stored axis key", cpu.getReg(5), 0x65 + axis);
                expect("stored axis value", cpu.getReg(6), fields[30 + axis]);
                until(RETURN);
                start(0x104FA788 + 0x5E * axis, CONTROL, 1);
                until(0x1048E68A);
                expect("stored read key", cpu.getReg(5), 0x65 + axis);
                until(RETURN);
                expect("stored axis read", cpu.getReg(4), fields[30 + axis] & 255);
            }
            bulk(fields);
        }
        System.out.println("Body settings: 117 fields, 76 bytes, 768 axis values [PASS]");
    }

    void composition(K5BodyStillChecks body, byte[] command) throws Exception {
        int[] fields = new int[117];
        for (int i = 0; i < 3; i++) fields[30 + i] = command[3 + i];
        // Nonzero bulk values are synthetic. The stock initializer clears these three fields.
        body.acceptBulk(bulk(fields), command);
        boolean inRange = Math.abs(command[5]) <= 8
                && Math.max(Math.abs(command[3]), Math.abs(command[4])) <= (command[5] == 0 ? 24 : 16);
        if (inRange) {
            // Save the real menu indices, discard the UI state and restore all three axes.
            for (int i = 0; i < 3; i++) mem.store8(MENU + 0xDA + i, command[3 + i] + (i == 2 ? 8 : 24));
            call(0x10410526, MENU);
            for (int i = 0; i < 3; i++) mem.store8(MENU + 0xDA + i, 0xA5);
            call(0x1048E586, STORE, 0x68, 1, 0xFF);
            start(0x10410580, MENU);
        }
        for (int i = 0; i < 3; i++) {
            int setter = 0x104FA5AE + 0x84 * i;
            if (inRange) {
                until(setter);
                expect("restored menu value", cpu.getReg(5), command[3 + i] & 255);
            } else {
                // Stress cases bypass the UI limits.
                start(setter, CONTROL, fields[30 + i], 0);
            }
            body.acceptSingle(emitSingle(i, fields[30 + i]), i);
            if (inRange) {
                bypass(0x1049F3D4); // RAM handoff succeeded.
                bypass(0x101F3A6E);
                bypass(0x101F4EA6);
                bypass(0x101F3A6E);
            }
        }
        if (inRange) until(RETURN);
        body.checkAxes(command);
    }
}
