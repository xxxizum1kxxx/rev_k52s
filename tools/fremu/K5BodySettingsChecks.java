import com.nikonhacker.disassembly.fr.FrCPUState;

import java.io.File;
import java.util.Arrays;

/** Paired FR settings checks. Compare writes before the common Body notification,
 * then separately follow the ISO calculation through the notification. */
final class K5BodySettingsChecks extends K5StillChecks {
    private static final int TABLE = 0x1077FA84, HANDLERS = 0xF60D4, NOTIFY = 0x9B95A;
    private static final int PAYLOAD = 0x34344, BASE = 0x34560, FLAGS = 0x34629;
    private static final int END = 0x34AA4, SP = 0x3FFF0;
    private static final int[] LOWER = {0x20, 0x28, 0x1D, 0x25};
    private static final int[] SEGMENTS = {0xD7DFA, 0xD7EEA, 0xD8022, 0xD80E2, 0xD8284, 0xD83EC};
    private final int[] expected = new int[END - BASE];

    private K5BodySettingsChecks(File image) throws Exception {
        super(K5EmuSupport.loadFirmware(image, K5BodyCpuHarness.BASE,
                K5EmuSupport.rw(0, 0x10000),
                K5EmuSupport.rwx(K5BodyCpuHarness.RAM_BASE, K5BodyCpuHarness.RAM_SIZE)), new FrCPUState());
    }

    private record Flag(int addr, int bits) {}
    private record Effect(int[] bytes, Flag[] flags) {
        static Effect parse(String data, String dirty) {
            int[] bytes = data.equals("-") ? new int[0]
                    : Arrays.stream(data.split(",")).mapToInt(K5Rtos::hex).toArray();
            Flag[] flags = dirty.equals("-") ? new Flag[0] : Arrays.stream(dirty.split(",")).map(pair -> {
                String[] parts = pair.split(":");
                return new Flag(K5Rtos.hex(parts[0]), K5Rtos.hex(parts[1]));
            }).toArray(Flag[]::new);
            return new Effect(bytes, flags);
        }
    }

    private record Field(int id, int offset, int mask, int handler, Effect single, Effect bulk) {
        static Field[] load(K5BodyIpcChecks main) throws Exception {
            Field[] rows = new Field[117];
            try (var in = K5Rtos.fixture("body-settings.tsv")) {
                in.readLine();
                int i = 0;
                for (String line; (line = in.readLine()) != null; i++) {
                    String[] c = line.split("\t");
                    Field f = new Field(K5Rtos.hex(c[0]), Integer.parseInt(c[1]), K5Rtos.hex(c[2]),
                            K5Rtos.hex(c[3]), Effect.parse(c[4], c[5]), Effect.parse(c[6], c[7]));
                    int p = TABLE + 8 * i;
                    expect("field index", f.id, i);
                    expect("field offset", main.mem.load32(p), f.offset);
                    expect("field mask", main.mem.loadUnsigned8(p + 4), f.mask);
                    expect("field shift", main.mem.loadUnsigned8(p + 5), Integer.numberOfTrailingZeros(f.mask));
                    rows[i] = f;
                }
                expect("field count", i, rows.length);
            }
            return rows;
        }

        boolean skipSingle(int value) {
            return value == 255 && switch (id) {
                case 1, 2, 3, 0x13, 0x14, 0x18, 0x19, 0x1A -> true;
                default -> false;
            };
        }

        boolean skipBulk(int value, int[] packed) {
            return switch (id) {
                case 1, 2, 3, 4 -> value == 255;
                case 0x13, 0x14 -> value == 15;
                // Each test is on the preceding byte, including a skipped one.
                case 0x18, 0x19, 0x1A -> packed[offset - 1] == 255;
                default -> false;
            };
        }
    }

    private int u8(int addr) { return mem.loadUnsigned8(addr); }

    private void seed(int addr, int value) {
        expected[addr - BASE] = value;
        mem.store8(addr, value);
    }

    private void reset() {
        // Nonzero surrounding bytes expose writes of zero and damage to adjacent
        // bytes of the three paired big-endian settings. Dirty bits start clear.
        for (int p = BASE; p < END; p += 4) mem.store32(p, 0xA5A5A5A5);
        Arrays.fill(expected, 0xA5);
        for (int p = FLAGS; p <= 0x3463E; p++) seed(p, 0);
    }

    private void apply(Effect effect, int value) {
        for (int p : effect.bytes) expected[p - BASE] = value;
        for (Flag flag : effect.flags) expected[flag.addr - BASE] |= flag.bits;
    }

    private void check(int header, int id, int value) {
        for (int i = 0; i < expected.length; i++) {
            int actual = u8(BASE + i);
            if (actual != expected[i]) throw new AssertionError(String.format(
                    "%02X field/segment %02X vector %02X at %05X: %02X != %02X",
                    header, id, value, BASE + i, actual, expected[i]));
        }
    }

    private void receive(int header, int segment, int[] payload) throws Exception {
        mem.store8(0x342CE, header);
        mem.store8(0x342D6, segment);
        for (int i = 0; i < 13; i++) {
            int j = segment * 13 + i;
            mem.store8(PAYLOAD + i, j < payload.length ? payload[j] : 0);
        }
        start(0xDFC00);
        cpu.setReg(FrCPUState.SP, SP);
    }

    private void singles(K5BodyIpcChecks main, Field[] rows) throws Exception {
        for (Field f : rows) {
            expect("single dispatch", mem.load32(HANDLERS + f.id * 4), f.handler);
            for (int trial = 0; trial < (f.id == 0x36 ? 512 : 256); trial++) {
                int v = trial & 255;
                reset();
                if (f.id == 0x36) {
                    // The single handler updates one of four lower/upper limit pairs.
                    seed(0x345A4, trial >>> 8);
                    seed(0x34578, (v & 2) != 0 ? 0x40 : 0x10);
                    seed(0x34579, 0x58);
                    int bank = v < 2 ? 2 * v + (trial >>> 8) : 3;
                    expected[0x3464A + bank - BASE] = Math.max(u8(0x34578), LOWER[bank]);
                    expected[0x3464E + bank - BASE] = 0x58;
                }
                boolean active = f.single.bytes.length != 0 && !f.skipSingle(v);
                if (active) apply(f.single, v);
                receive(0x1E, 0, main.setting(f.id, v));
                until(f.handler);
                for (int t = 0; t < 2000 && cpu.pc != NOTIFY && cpu.pc != 0xDFC10; t++) emu.onClockTick();
                expect("single notification", cpu.pc, active ? NOTIFY : 0xDFC10);
                check(0x1E, f.id, v);
            }
        }
        System.out.println("Body 1E: 117 handlers x 256 values, including skips and paired writes [PASS]");
    }

    private void bulk(K5BodyIpcChecks main, Field[] rows) throws Exception {
        int[] values = new int[rows.length];
        for (int vector = 0; vector < 272; vector++) {
            for (int i = 0; i < values.length; i++) values[i] = (vector + i * 73) & 255;
            if (vector >= 256) {
                for (int i = 0; i < 4; i++) values[0x17 + i] = ((vector >> i) & 1) == 0 ? 0x40 + i : 255;
            }
            int[] packed = main.bulk(values);
            for (int segment = 0; segment < 6; segment++) {
                reset();
                for (Field f : rows) {
                    if (f.offset / 13 != segment) continue;
                    int value = (packed[f.offset] & f.mask) >>> Integer.numberOfTrailingZeros(f.mask);
                    if (!f.skipBulk(value, packed)) apply(f.bulk, value);
                }
                if (segment == 5) expected[FLAGS - BASE] |= 0x82;
                receive(5, segment, packed);
                until(SEGMENTS[segment]);
                until(NOTIFY);
                check(5, segment, vector);
            }
        }
        System.out.println("Body 05: 272 profiles x 6 segments, 16 adjacent FF combinations [PASS]");
    }

    private void shortProfiles(K5BodyIpcChecks main) throws Exception {
        // Command 06 has ten bytes and no segmentation. Bytes 2 and 3 share
        // one validity test, and two defaults depend on the previous value.
        int[] data = new int[10];
        int[] dest = {0x34A02, 0x34A42, 0x34A45, 0x34A56, 0x34A52, 0x34A4F, 0x34A0D, 0x34A14, 0x34A18, 0x34584};
        int[] flag = {0x3462E, 0x3462B, 0x3462B, 0x3462B, 0x3462E, 0x3462E, 0x34630, 0x34630, 0x34631, 0x34630};
        int[] bits = {2, 4, 8, 8, 8, 4, 16, 32, 1, 8};
        for (int v = 0; v < 512; v++) {
            reset();
            if (v >= 256) {
                seed(dest[1], 0);
                seed(dest[2], 0);
            }
            for (int i = 0; i < data.length; i++) {
                data[i] = (v + i * 73) & 255;
                int x = data[i];
                if (i != 7 && data[i == 3 ? 2 : i] == 255) {
                    if (v < 256 || (i != 1 && i != 2)) continue;
                    x = i == 1 ? 0x7C : 0x74;
                }
                expected[dest[i] - BASE] = x;
                expected[flag[i] - BASE] |= bits[i];
            }
            receive(6, 0, main.shortSettings(data));
            until(0xD8530);
            until(NOTIFY);
            check(6, 0, v);
        }
        System.out.println("Body 06: 512 short profiles including both defaults [PASS]");
    }

    private void isoInput(int bank, int state) throws Exception {
        for (int p = 0x34000; p < 0x35400; p += 4) mem.store32(p, 0);
        mem.store8(0x511, 0xE2);
        mem.store8(0x34090, state & 1);
        mem.store8(0x34060, (state & 2) << 1);
        mem.store8(0x34A4F, 0x30); // ISO 400 before the request
        mem.store8(0x34A4E, 0x30);
        mem.store8(0x34A49, 0x28);
        mem.store8(0x345A2, bank >>> 1);
        mem.store8(0x345A3, bank >>> 1);
        mem.store8(0x345A4, bank & 1);
        start(0x9E0EA, bank >>> 1);
        cpu.setReg(FrCPUState.SP, SP);
        until(RETURN);
        expect("upper ISO code", u8(0x346E1), bank < 2 ? 0x58 : 0x68);
    }

    private void notifyIso(int header, int... payload) throws Exception {
        receive(header, 0, payload);
        until(NOTIFY);
        until(0xDFC10);
    }

    private void iso(K5BodyIpcChecks main) throws Exception {
        int n = 0;
        for (int idx = 4; idx <= 41; idx++) {
            int iso = main.mem.loadUnsigned16(0x10777B24 + idx * 2);
            int code = main.call(0x1047F5A4, 0, idx);
            expect("numeric ISO", main.call(0x1047F4AE, 0, iso), code);
            expect("nonzero ISO table entry", main.mem.loadUnsigned16(0x1077753C + code * 2), iso);
            for (int bank = 0; bank < LOWER.length; bank++) {
                int limited = Math.max(LOWER[bank], Math.min(code, bank < 2 ? 0x58 : 0x68));
                isoInput(bank, 1);
                notifyIso(0x1E, 2, code);
                expect("single 02 source", u8(0x34A4F), 0x30);
                expect("single 02 result", u8(0x34A4E), 0x30);
                expect("single 02 copy", u8(0x34A4C), 0x30);

                isoInput(bank, 1);
                notifyIso(0x1E, 4, code);
                expect("single 04 source", u8(0x34A49), code);
                expect("single 04 result", u8(0x34A48), limited);
                for (int header : new int[]{5, 6}) {
                    isoInput(bank, 1);
                    if (header == 5) notifyIso(5, 0, 255, code, 255, 255, 0, 0, 0, 0, 0, 0, 0, 0);
                    else notifyIso(6, 255, 255, 255, 255, 255, code, 255, 0, 255, 255);
                    expect("profile lower limit", u8(0x346F1), LOWER[bank]);
                    expect("profile source", u8(0x34A4F), code);
                    expect("profile result", u8(0x34A4E), limited);
                    expect("profile copy", u8(0x34A4C), limited);
                }
                n += 4;
            }
        }
        expect("ISO cases", n, 608);
        for (int state = 0; state < 4; state++) {
            isoInput(0, state);
            notifyIso(0x1E, 2, 0x48);
            expect("source independent of branch", u8(0x34A4F), 0x30);
            expect("conditional recalculation", u8(0x34A4E), state == 2 ? 0x48 : 0x30);
            expect("conditional copy", u8(0x34A4C), state == 2 ? 0 : 0x30);
        }
        System.out.println("Body ISO: 38 values x 4 limit pairs x 4 routes, 4 notification states [PASS]");
    }

    static void verify(K5BodyIpcChecks main, File image) throws Exception {
        Field[] rows = Field.load(main);
        if (!image.isFile()) return;
        var body = new K5BodySettingsChecks(image);
        body.singles(main, rows);
        body.bulk(main, rows);
        body.shortProfiles(main);
        body.iso(main);
        new K5IntervalTimerChecks(body).verify();
    }
}
