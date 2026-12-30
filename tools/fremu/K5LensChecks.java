import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.Random;
import java.util.Set;

/** Native lens RX, ISP gates, packed coefficients and tile commands. */
final class K5LensChecks extends K5StillChecks {
    private final K5FileTags tags;
    private final K5BodyIpcChecks ipc;
    private final K5LensDriverChecks driver;

    K5LensChecks(DebuggableMemory mem, FrCPUState cpu, FrEmulator emu, K5FileTags tags) {
        super(mem, cpu, emu);
        this.tags = tags;
        ipc = new K5BodyIpcChecks(mem, cpu, emu);
        driver = new K5LensDriverChecks(mem);
    }

    private static final int PACKET = RX + 0x800;
    private static final int SLOT0 = RX + 0x1000;
    private static final int SLOT1 = RX + 0x1100;
    private static final int LENS = ISP + 0x2A8 + 0x3C;
    private static final int SYS = 0xC005C868;
    private static final int JOB = ISP + 0x18A4;
    private static final int WORKER = 0xC0A70000;
    private static final int GRID = WORKER + 0x40;
    private static final int SOURCE = ISP + 0xD54;
    private static final int CONTROLLER = WORKER + 0x2000;
    private static final int COMMANDS = 0xC0B00000;
    private static final int HORIZON = ISP + 0x2A8 + 0x2F0;
    private static final int IMAGE = MAKER + 0x200;
    private static final int TIFF = MAKER + 0x300;
    private static final int[] DX = { 0, -12, 0, -12, 0, 12, -12, 12 };
    private static final int[] DY = { 0, 0, 12, 12, 0, 0, 0, 12 };

    private void bindWriters() throws Exception {
        mem.store32(IMAGE + 4, ISP + 0x2A8);
        mem.store32(TIFF, IMAGE);
        mem.store32(MAKER, IMAGE);
        expect("TIFF binder", call(0x10585CFE, TIFF), 1);
        expect("MakerNote binder", call(0x10589A52, MAKER), 1);
        expect("TIFF horizon", mem.load32(TIFF + 0x18), HORIZON);
        expect("TIFF settings", mem.load32(TIFF + 0x1C), SETTINGS);
        expect("MakerNote lens", mem.load32(MAKER + 0x1C), LENS);
        expect("MakerNote horizon", mem.load32(MAKER + 0x44), HORIZON);
        expect("MakerNote settings", mem.load32(MAKER + 0x50), SETTINGS);
    }

    private void checkMakerCopy(int id, int[] expected) throws Exception {
        int tag = tags.maker(false, id);
        int value = mem.load32(tag + 12);
        for (int i = 0; i < expected.length; i++) mem.store8(value + i, expected[i] ^ 0xFF);
        mem.store8(value - 1, 0xCC);
        mem.store8(value + expected.length, 0xDD);
        expect("MakerNote copy dispatch", call(0x10588A38, MAKER, tag), 1);
        for (int i = 0; i < expected.length; i++) expect("MakerNote byte", mem.loadUnsigned8(value + i), expected[i]);
        expect("MakerNote leading guard", mem.loadUnsigned8(value - 1), 0xCC);
        expect("MakerNote trailing guard", mem.loadUnsigned8(value + expected.length), 0xDD);
    }

    private void receive(int slot, int full) throws Exception {
        start(0x1049513A, RX, 0x46);
        until(0x104954A6); // Stop before notifying the RTOS.
        expect("lens RX index", cpu.getReg(10), full == 1 ? 25 : 8);
        expect("published slot", mem.load32(RX + 0x134), slot);
        expect("last full", mem.loadUnsigned8(RX + 0x1E4), full);
        call(0x1049479E, RX, LENS);
        expect("reader released", mem.load32(RX + 0x138), 0);
    }

    private void checkRx() throws Exception {
        mem.store32(RX + 0x74, SLOT0);
        mem.store32(RX + 0x78, SLOT1);
        for (int obj : new int[] { SLOT0, SLOT1, LENS }) {
            call(0x10496886, obj);
            expect("lens vtable", mem.load32(obj), 0x1077E1F4);
        }
        // The first short update after a full record inherits its unselected bytes.
        int[] offsets = { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 21, 22, 24, 26, 27, 28,
                          31, 39, 45, 52, 58 };
        int[] expected = new int[91];
        for (int i = 0; i < expected.length; i++) {
            expected[i] = 0x20 + i;
            mem.store8(PACKET + i, expected[i]);
        }
        receive(1, 1);
        for (int i = 0; i < expected.length; i++) expect("full RX", mem.loadUnsigned8(LENS + 4 + i), expected[i]);
        checkMakerCopy(0x0207, expected);
        checkGates(1, 1, 0, 0, 0);
        checkPacked(expected);
        for (int slot = 0; slot <= 1; slot++) {
            for (int i = 0; i < offsets.length; i++) {
                expected[offsets[i]] = i == 0 ? 0 : 0x80 + slot * 0x20 + i;
                mem.store8(PACKET + i, expected[offsets[i]]);
            }
            receive(slot, 0);
            for (int i = 0; i < expected.length; i++) expect("short RX", mem.loadUnsigned8(LENS + 4 + i), expected[i]);
            checkMakerCopy(0x0207, expected);
            checkGates(1, 1, 0, 0, 0);
            checkPacked(expected);
        }
    }

    private void checkGates(int dist, int ca, int fine, int force, int loaded) throws Exception {
        mem.store8(SETTINGS + 0xEA + 0x52, dist);
        mem.store8(SETTINGS + 0xEA + 0x53, ca);
        mem.store8(SETTINGS + 0x9C + 6, fine);
        mem.store8(SYS, loaded);
        mem.store8(SYS + 0x1E, force);
        mem.store8(ISP + 0x57, 0xFF);
        mem.store8(ISP + 0x58, 0xFF);
        mem.store8(ISP + 0x48, 0xFF);
        mem.store8(ISP + 0x42, 0);
        boolean enabled = (mem.loadUnsigned8(LENS + 6) & 0x20) != 0;
        start(0x10509FA2); // Native dispatch through vtable slots +0x140 .. +0x158.
        cpu.setReg(8, ISP);
        until(0x1050A01A);
        int d = enabled && dist == 1 ? 1 : 0;
        int c = enabled && ca == 1 ? 1 : 0;
        expect("distortion", mem.loadUnsigned8(ISP + 0x57), d);
        expect("lateral CA", mem.loadUnsigned8(ISP + 0x58), c);
        expect("dispatch gate", mem.loadUnsigned8(ISP + 0x55), d | c);
        int f = fine != 0 || d + c != 0 || (loaded != 0 && force != 0) ? 1 : 0;
        expect("fine sharpness", mem.loadUnsigned8(ISP + 0x48), f);

        // Cross-check the two bytes exported by the independent MakerNote 0x007D writer.
        // The factory declares three bytes. Only bytes 0 and 1 change in this writer.
        int tag = tags.maker(true, 0x007D);
        mem.store32(tag + 8, 0xCCCCDDDD);
        expect("MakerNote 007D dispatch", call(0x10588A38, MAKER, tag), 1);
        expect("MakerNote 007D", mem.load32(tag + 8), (d << 24) | (c << 16) | 0xDDDD);

        checkJob(d, c, 1);
        checkJob(d, c, 0);
    }

    private void checkJob(int d, int c, int other) throws Exception {
        mem.store8(ISP + 0x42, other);
        call(0x1051080C, ISP);
        call(0x1050DFF6, ISP);
        expect("image stage", mem.loadUnsigned8(JOB + 0x48), d | c | other);
        expect("distortion job", mem.loadUnsigned8(JOB + 0x54), d);
        expect("CA job", mem.loadUnsigned8(JOB + 0x55), c);
        expect("job lens object", mem.load32(JOB + 0x58), LENS);
    }

    private K5LensModel.Profile checkPacked(int[] payload) throws Exception {
        K5LensModel.Profile p = K5LensModel.unpack(payload);
        call(0x10646AD4, GRID, LENS);
        expect("coefficient index", mem.loadUnsigned8(GRID + 0x30), p.index());
        expect("geometry factor", mem.load32(GRID + 0xE28), p.factor());
        for (int i = 0; i < 9; i++) {
            int actual = (short) mem.loadUnsigned16(GRID + 0x18 + 2 * i);
            if (actual != p.coefficients()[i]) expect("coefficient " + i, actual, p.coefficients()[i]);
        }
        expect("distortion data", mem.loadUnsigned8(GRID + 0xE31), p.active() >> 1);
        expect("CA data", mem.loadUnsigned8(GRID + 0xE32), p.active() & 1);
        return p;
    }

    private void writePayload(int[] payload, int target) {
        for (int i = 0; i < payload.length; i++) mem.store8(target + i, payload[i]);
    }

    private void verifyPacking() throws Exception {
        int[] p = new int[91];
        Random random = new Random(107);
        for (int i = 0; i < 8192; i++) {
            for (int offset : K5LensModel.OFFSETS) p[offset] = random.nextInt(256);
            p[2] = 0x20 | ((i >>> 11) << 2);
            p[15] = (i >>> 8) & 7;
            p[81] = i & 255;
            writePayload(p, LENS + 4);
            checkPacked(p);
        }
        // Flip every payload bit against nonzero data, including the skipped byte 77.
        p[2] = 0x20;
        p[15] = 4;
        p[81] = 3;
        writePayload(p, LENS + 4);
        for (int i = 0; i < p.length; i++) {
            for (int bit = 1; bit <= 128; bit *= 2) {
                p[i] ^= bit;
                mem.store8(LENS + 4 + i, p[i]);
                checkPacked(p);
                p[i] ^= bit;
            }
            mem.store8(LENS + 4 + i, p[i]);
        }
        // Vary the number alone. This only constrains the tested initialization path.
        for (int id = 0; id <= 0xFFFF; id++) {
            mem.store8(LENS + 7, id >>> 8);
            mem.store8(LENS + 8, id);
            checkPacked(p);
        }
        System.out.println("Lens coefficients: 8192 vectors, 728 bit flips, 65536 IDs [PASS]");
    }

    private void initWorker() throws Exception {
        // Native constructor following RTOS initialization. R9 is its zero register here.
        start(0x104C8C8A);
        cpu.setReg(8, WORKER);
        until(0x104C8DB4);
        mem.store32(WORKER + 4, 0x10782744);
        mem.store32(WORKER + 0x34, K5LensDriverChecks.ENGINE);
        mem.store32(WORKER + 0xE88, COMMANDS);
        mem.store32(WORKER + 0xE8C, COMMANDS);
    }

    private void verifyGeometry() throws Exception {
        initWorker();
        for (int i = 0; i < 1024; i++) {
            expect("radius table", mem.loadUnsigned16(GRID + 0x7C + 2 * i), K5LensModel.radiusEntry(i));
        }
        for (int i = 0; i <= 360; i++) {
            double a = i * Math.PI / 1440;
            expect("sine table", mem.loadUnsigned16(GRID + 0x87C + 2 * i), (int) Math.round(256 * Math.sin(a)));
            expect("cosine table", mem.loadUnsigned16(GRID + 0xB4E + 2 * i), (int) Math.round(256 * Math.cos(a)));
        }
        for (int i = 0; i < 128; i++) {
            int angle = (int) Math.round(Math.atan(i / 128.0) * 2880 / Math.PI);
            expect("arctan table", mem.loadUnsigned16(0x107BC63A + 2 * i), angle);
        }
        int[] k = new int[5];
        for (int r : new int[] { 0, 0x40000, 0x80000, 0x8CCCB, 0x8CCCC, 0x8CCCD, 0x100000 }) {
            for (int i = 0; i < 5; i++) {
                k[i] = 256;
                checkScale(r, k);
                k[i] = 0;
            }
        }
        Random random = new Random(107);
        for (int i = 0; i < 20_000; i++) {
            int r = random.nextInt(0x100001);
            for (int j = 0; j < 5; j++) k[j] = (short) random.nextInt();
            checkScale(r, k);
        }
        System.out.println("Lens geometry: 1874 lookup entries, 35 basis and 20000 radial cases [PASS]");
    }

    private void checkScale(int r, int[] k) throws Exception {
        for (int i = 0; i < 3; i++) mem.store32(STACK + 4 * i, k[i + 2]);
        int actual = call(0x10649218, GRID, r, k[0], k[1]);
        expect("radial scale Q19", actual, K5LensModel.scale(r, k));
    }

    // Receive the same eight-byte record in the raw getter and the image job.
    private int checkHorizon(int[] data) throws Exception {
        writePayload(data, PACKET);
        start(0x1049513A, RX, 0x5B);
        until(0x104954A6);
        expect("AutoHorizontal RX index", cpu.getReg(10), 21);
        call(0x10494E0E, RX, HORIZON);
        expect("AutoHorizontal reader released", mem.load32(RX + 0x1C8), 0);
        for (int i = 0; i < 8; i++) expect("AutoHorizontal RX", mem.loadUnsigned8(HORIZON + 4 + i), data[i]);
        // The 13-byte Body frame has five padding bytes following the eight-byte record.
        checkMakerCopy(0x022B, Arrays.copyOf(data, 8));
        call(0x1050DFF6, ISP);
        int mask = 0;
        for (int i = 0; i < 3; i++) {
            expect("raw axis byte", call(0x104981E4, HORIZON, 10 + i), data[5 + i]);
            expect("live readback", ipc.readAxis(i), data[5 + i]);
            int present = data[5 + i] == 0 ? 0 : 1;
            expect("job axis boolean", mem.load32(JOB + 0x5C + i * 4), present);
            mask |= present << i;
        }
        return mask;
    }

    private void verifyHorizon() throws Exception {
        mem.store32(RX + 0xEC, RX + 0x1200);
        mem.store32(RX + 0xF0, RX + 0x1240);
        for (int obj : new int[] { RX + 0x1200, RX + 0x1240, HORIZON }) {
            call(0x10498154, obj);
            expect("AutoHorizontal vtable", mem.load32(obj), 0x1077E62C);
        }
        int[] data = new int[8];
        for (int axis = 0; axis < 3; axis++) {
            for (int value = 0; value < 256; value++) {
                data[5 + axis] = value;
                expect("single axis", checkHorizon(data), value == 0 ? 0 : 1 << axis);
            }
            data[5 + axis] = 0;
        }
        System.out.println("AutoHorizontal: 768 raw byte vs job boolean checks [PASS]");
        int[] orientation = { 1, 1, 3, 6, 8, 1, 1, 1 };
        for (int header = 0; header < 256; header++) {
            data[0] = header;
            for (int j = 1; j < data.length; j++) data[j] = (header * 17 + j) & 255;
            checkHorizon(data);
            for (int setting : new int[] { 0, 1, 2, 255 }) {
                mem.store8(SETTINGS + 0xEA + 0xDF, setting);
                int tag = tags.image((header & 1) != 0, 0, 0x0112, 3, 1);
                mem.store32(tag + 8, 0xCCCCDDDD);
                expect("orientation dispatch", call(0x10585D4E, TIFF, tag, 0, 0), 1);
                int code = setting == 0 ? orientation[header & 7] : 1;
                expect("TIFF orientation", mem.load32(tag + 8), (code << 16) | 0xDDDD);
            }
        }
        mem.store8(SETTINGS + 0xEA + 0xDF, 0);
        System.out.println("MakerNote 022B and 1024 TIFF orientations [PASS]");
    }

    static void checkCommands(DebuggableMemory mem, K5LensModel g, int w, int h,
                              int grid, int commands, int untouched) {
        int count = 3 * g.columns * g.rows;
        expect("tile step", mem.load32(grid + 0x34), g.tile);
        expect("tile columns", mem.load32(grid + 0x3C), g.columns);
        expect("tile rows", mem.load32(grid + 0x40), g.rows);
        expect("tile zoom", mem.loadUnsigned16(grid + 0x2A), g.zoom);
        expect("sampling step", mem.load32(grid + 0x38), g.step);
        expect("sampling start x", (short) mem.loadUnsigned16(grid + 0x44), g.x0);
        expect("sampling start y", (short) mem.loadUnsigned16(grid + 0x46), g.y0);
        expect("allocated command count", mem.load32(grid + 0x14), count + 1);
        int stride = (w + 255) & ~255;
        int nodes = (g.columns + 1) * (g.rows + 1);
        int radii = commands + 0xB0000;
        int scales = radii + 4 * (nodes + g.columns + g.rows - 2);
        expect("radius workspace", mem.load32(grid + 0xE40), radii);
        expect("scale workspace", mem.load32(grid + 0xE44), scales);
        for (int i = 0; i < count; i++) {
            int plane = i / (g.columns * g.rows);
            int col = i % g.columns;
            int row = (i / g.columns) % g.rows;
            int addr = commands + i * 64;
            int src = mem.load32(SOURCE + 4 + 4 * plane) - stride * 128;
            int dst = src - stride * 512 + (row * stride + col) * g.tile;
            expect("destination tile", mem.load32(addr + 0x20), dst);
            int tileCode = Integer.numberOfTrailingZeros(g.tile) & 7;
            expect("tile code", mem.loadUnsigned8(addr + 0x24), tileCode);
            expect("second tile code", mem.loadUnsigned8(addr + 0x25), tileCode);
            expect("second byte wins", mem.loadUnsigned8(addr + 0x26), mem.loadUnsigned8(grid + 0x49));
            expect("untouched command byte", mem.loadUnsigned8(addr + 0x27), untouched);
            expect("source plane", mem.load32(addr + 0x28), src);
            for (int off = 0x34; off < 64; off += 4) expect("command tail", mem.load32(addr + off), 0);
            expect("source stride and width", mem.load32(addr + 0x2C), (w << 16) | w);
            expect("height and destination stride", mem.load32(addr + 0x30), (h << 16) | stride);
            for (int j = 0; j < 4; j++) {
                int x = col + (j & 1);
                int y = row + (j >> 1);
                int node = y * (g.columns + 1) + x;
                int r = g.radius(x, y);
                int scale = K5LensModel.scale(r, g.mix[plane]);
                expect("node radius", mem.load32(radii + node * 4), r);
                expect("node scale", mem.load32(scales + (plane * nodes + node) * 4), scale);
                int xy = addr + j * 8;
                expect("corner x", mem.load32(xy), K5LensModel.command(g.cx, g.x0 + x * g.step, scale));
                expect("corner y", mem.load32(xy + 4), K5LensModel.command(g.cy, g.y0 + y * g.step, scale));
            }
        }
        int end = commands + count * 64;
        for (int i = 0; i < 64; i++) {
            // The native stores hit +0x26 twice and leave +0x27 untouched, even in the end record.
            expect("end record", mem.loadUnsigned8(end + i), i == 0x27 ? untouched : 0);
        }
    }

    private void frames(int w, int h) {
        // These plane pointers are tokens. The emulator never reads or writes pixels.
        for (int i = 0; i < 3; i++) mem.store32(SOURCE + 4 + 4 * i, 0xC2000000 + 0x02000000 * i);
        for (int frame : new int[] { SOURCE, ISP + 0xCAC, ISP + 0xD00 }) {
            mem.store16(frame + 0x10, w);
            mem.store16(frame + 0x12, h);
            mem.store16(frame + 0x14, w);
        }
    }

    private void grid(K5LensModel.Profile profile, int mode, int w, int h, int mask) throws Exception {
        grid(profile, mode, w, h, mask, false);
    }

    private void grid(K5LensModel.Profile profile, int mode, int w, int h, int mask, boolean alternate)
            throws Exception {
        initWorker();
        frames(w, h);
        mem.store8(ISP + 0x54, alternate ? 1 : 0);
        checkGates(mode & 1, mode >> 1, 0, 0, 0);
        mem.store32(CONTROLLER + 0x58, WORKER);
        start(0x105157E6, CONTROLLER, ISP);
        until(0x101F5202);
        expect("worker queue", cpu.getReg(4), WORKER + 8);
        int message = cpu.getReg(5);
        expect("image job message", mem.load32(message + 8), 0x00708001);
        expect("image job payload", mem.load32(message + 4), JOB);
        expect("source descriptor", mem.load32(JOB + 0x4C), SOURCE);
        expect("alternate path", mem.loadUnsigned8(JOB + 0x2A), alternate ? 1 : 0);
        // Resume after the RTOS queue and clock setup. Use the message just built.
        start(0x104C8FE6);
        cpu.setReg(8, message);
        cpu.setReg(9, WORKER);
        if (mode == 0) {
            until(0x104C9538);
            return;
        }
        if (alternate) {
            until(0x104C98EE);
            cpu.pc = cpu.getReg(FrCPUState.RP);
        }
        until(0x104CA732);
        // Bypass the preceding pixel transfer. Descriptors on the native stack remain live.
        cpu.pc = cpu.getReg(FrCPUState.RP);
        until(0x104CAACE);
        expect("grid call site", cpu.getReg(FrCPUState.RP), alternate ? 0x104C9504 : 0x104C9394);
        K5LensModel g = new K5LensModel(profile, mode, w, h, DX[mask], DY[mask]);
        int size = 64 * (3 * g.columns * g.rows + 1);
        for (int i = -4; i <= size; i += 4) mem.store32(COMMANDS + i, 0xA5A5A5A5);
        until(0x106479A2);
        expect("job mode", mem.load32(GRID), mode);
        expect("center delta x", (short) mem.loadUnsigned16(GRID + 0x6E), DX[mask]);
        expect("center delta y", (short) mem.loadUnsigned16(GRID + 0x70), DY[mask]);
        for (int j = 0; j < 5; j++) {
            for (int plane = 0; plane < 3; plane++) {
                int addr = cpu.getReg(14) - 0x5C + 4 * (3 * j + plane);
                expect("plane coefficient", mem.load32(addr), g.mix[plane][j]);
            }
        }
        until(0x104CACAA, 3_000_000);
        checkCommands(mem, g, w, h, GRID, COMMANDS, 0xA5);
        int count = cpu.getReg(4);
        expect("returned command count", count, 3 * g.columns * g.rows);
        expect("leading command guard", mem.load32(COMMANDS - 4), 0xA5A5A5A5);
        expect("trailing command guard", mem.load32(COMMANDS + size), 0xA5A5A5A5);
        bypass(0x101F4E30);
        until(0x101F5202);
        expect("engine queue", cpu.getReg(4), K5LensDriverChecks.ENGINE + 8);
        driver.consume(cpu.getReg(5), WORKER, COMMANDS, count, w, h,
                mem.load32(COMMANDS + 0x28), mem.load32(COMMANDS + 0x20));
        bypass(0x101F5202);
        bypass(0x101F4E50);
        bypass(0x101F4E30);
        until(0x104CACC8);
    }

    static int[] fixture(int flags) {
        int[] packed = { 4, 0x12, 0x22, 0x17, 0x31, 2, 3, 6, 7, 8, 9, 0, 0, 0, 0, flags };
        int[] p = new int[91];
        p[0] = 1;
        p[2] = 0x20;
        p[15] = 3;
        for (int i = 0; i < 16; i++) p[K5LensModel.OFFSETS[i]] = packed[i];
        return p;
    }

    private K5LensModel.Profile fullRecord(int[] p) throws Exception {
        writePayload(p, PACKET);
        receive(1 - mem.load32(RX + 0x134), 1);
        for (int i = 0; i < p.length; i++) expect("RX payload", mem.loadUnsigned8(LENS + 4 + i), p[i]);
        checkMakerCopy(0x0207, p);
        return checkPacked(p);
    }

    private void verifyGrids() throws Exception {
        checkHorizon(new int[8]);
        K5LensModel.Profile p = fullRecord(fixture(3));
        grid(p, 3, 4992, 3284, 0, true);
        // A separate caller enters with R8=0 and suppresses the flags after the builder.
        start(0x10502E96);
        cpu.setReg(10, ISP);
        cpu.setReg(14, STACK + 0x100);
        until(0x10502EB4);
        expect("suppressed image stage", mem.loadUnsigned8(JOB + 0x48), 0);
        expect("suppressed flags", mem.loadUnsigned16(JOB + 0x54), 0);
        for (int mode = 0; mode <= 3; mode++) grid(p, mode, 4992, 3284, 0);
        int[] origin = { 0x1331, 0x0D0E, 0x1298, 0x0CA9, 0x1154, 0x0BD4 };
        for (int i = 0; i < origin.length; i++) {
            expect("combined Q8 origin", mem.load32(COMMANDS + (i / 2) * 260 * 64 + (i % 2) * 4), origin[i]);
        }
        int[] both = new int[780 * 16];
        for (int i = 0; i < both.length; i++) both[i] = mem.load32(COMMANDS + 4 * i);
        for (int flags = 0; flags < 3; flags++) {
            grid(fullRecord(fixture(flags)), 3, 4992, 3284, 0);
            if (flags == 0) continue;
            for (int i = 0; i < both.length; i++) expect("joint enable", mem.load32(COMMANDS + 4 * i), both[i]);
        }
        // Synthetic extremes drive both limits of the first-grid sampling fit.
        for (int a : new int[] { 1023, -2048 }) {
            int[] extreme = new int[91];
            extreme[0] = 1;
            extreme[2] = 0x30;
            for (int bit = 0; bit < 36; bit++) {
                extreme[65 + bit / 8] |= ((a >>> (11 - bit % 12)) & 1) << (7 - bit % 8);
            }
            extreme[76] = 0x20;
            extreme[81] = 2;
            grid(fullRecord(extreme), 3, 4992, 3284, 0);
            expect("clamped zoom", mem.loadUnsigned16(GRID + 0x2A), a > 0 ? 275 : 236);
        }
        p = fullRecord(fixture(3));
        int[][] sizes = { { 4992, 3344 }, { 4928, 3264 }, { 128, 64 }, { 288, 289 },
                          { 289, 288 }, { 640, 480 }, { 2048, 2048 }, { 480, 640 } };
        for (int mask = 0; mask < 8; mask++) {
            int[] axes = { 0, 0, 0, 0, 0, (mask & 1) * 255, (mask & 2) * 64, (mask & 4) * 17 };
            int state = checkHorizon(axes);
            expect("center flags", state, mask);
            grid(p, 3, sizes[mask][0], sizes[mask][1], state);
        }
        System.out.println("Lens grid: 780 commands at 4992x3284, all corners, 8 center states [PASS]");
        System.out.println("Lens driver: 40160000 register writes, IRQ gates and both callbacks [PASS]");
    }

    private void verifyBody(K5BodyStillChecks body) throws Exception {
        checkHorizon(new int[8]);
        for (int kind : new int[] { 7, 4 }) {
            int supported = 0;
            Set<String> unique = new HashSet<>();
            for (int type = 0; type <= 255; type++) {
                boolean present = kind == 7
                        ? type >= 0xD9 && type <= 0xF4 && ((0x0EFEBF0F >>> (0xF4 - type)) & 1) != 0
                        : switch (type) {
                            case 3, 0x18, 0x27, 0x33, 0x34, 0x38, 0xE4, 0xED, 0xEF, 0xF5, 0xF6, 0xF7,
                                 0xF8, 0xFA, 0xFB, 0xFC, 0xFD, 0xFE -> true;
                            default -> false;
                        };
                if (present) supported++;
                for (int selector = 0; selector < 8; selector++) {
                    int[] packet = body.profile(kind, type, selector);
                    int[] b = new int[16];
                    for (int i = 0; i < 16; i++) b[i] = packet[K5LensModel.OFFSETS[i]];
                    expect("body capability", (packet[2] >>> 5) & 1, present ? 1 : 0);
                    expect("body profile present", Arrays.equals(b, new int[16]) ? 0 : 1, present ? 1 : 0);
                    K5LensModel.Profile p = fullRecord(packet);
                    checkGates(1, 1, 0, 0, 0);
                    if (present && unique.add(Arrays.toString(b))) grid(p, 3, 4992, 3284, 0);
                }
            }
            expect("supported type count", supported, kind == 7 ? 21 : 18);
            expect("distinct sample blocks", unique.size(), kind == 7 ? 29 : 12);
        }
        body.verifyFixedBranch();
        System.out.println("Body FR to FR80: 4096 profile cases, 21/18 type codes, FD row invariant [PASS]");

        int[] f = fixture(3);
        int[] raw = new int[16];
        for (int i = 0; i < 16; i++) raw[i] = f[K5LensModel.OFFSETS[i]];
        int[] packet = body.serial(raw);
        for (int i = 0; i < 16; i++) expect("serial to TX", packet[K5LensModel.OFFSETS[i]], raw[i]);
        K5LensModel.Profile p = fullRecord(packet);
        grid(p, 3, 4992, 3284, 0);
        int[] update = body.compact();
        writePayload(update, PACKET);
        receive(1 - mem.load32(RX + 0x134), 0);
        packet[0] = 0;
        packet[15] = 7;
        packet[21] = 0x91;
        packet[58] = 0x92;
        for (int i = 0; i < 91; i++) expect("compact handoff", mem.loadUnsigned8(LENS + 4 + i), packet[i]);
        checkMakerCopy(0x0207, packet);
        p = checkPacked(packet);
        int seen = 0;
        int cases = 0;
        var fixture = K5LensChecks.class.getResourceAsStream("/composition.tsv");
        if (fixture == null) throw new AssertionError("Add tools/fremu/fixtures to the classpath");
        try (var lines = new BufferedReader(new InputStreamReader(fixture, StandardCharsets.US_ASCII))) {
            for (String line; (line = lines.readLine()) != null;) {
                if (line.startsWith("#")) continue;
                String[] fields = line.split("\t");
                byte[] command = HexFormat.of().parseHex(fields[3]);
                byte[] report = HexFormat.of().parseHex(fields[4]);
                int mask = 0;
                for (int i = 0; i < 3; i++) {
                    int input = Integer.parseInt(fields[i]);
                    expect("FM3 input", command[3 + i], input);
                    if (input != 0) mask |= 1 << i;
                }
                ipc.composition(body, command);
                expect("Body to FR80 center", checkHorizon(body.horizon(command, report)), mask);
                grid(p, 3, 4992, 3284, mask);
                seen |= 1 << mask;
                cases++;
            }
        }
        expect("all center masks", seen, 0xFF);
        expect("composition vectors", cases, 18);
        System.out.println("Composition: 18 bulk/single writes, conditional Body 05 and FM3 5B replay [PASS]");
        System.out.println("Body FR to FR80: serial input, full/compact RX and 5B centers [PASS]");
    }

    void verifyLens(File image) throws Exception {
        K5BodyStillChecks body = image.isFile() ? new K5BodyStillChecks(image) : null;
        ipc.verify(body);
        K5BodySettingsChecks.verify(ipc, image);
        mem.store32(ISP + 0x42C0, 0x1078C554);
        bindWriters();
        mem.store32(0xC005CA00, 1); // The native SysParam singleton is already constructed.
        mem.store32(RX + 0x10, PACKET);
        frames(4992, 3284);
        verifyHorizon();
        checkRx();
        System.out.println("MakerNote 0207: 91 bytes after full and compact RX [PASS]");
        for (int flags = 0; flags < 256; flags++) {
            mem.store8(LENS + 6, flags);
            expect("lens field 9", call(0x1049695C, LENS, 9), (flags >>> 5) & 1);
            checkGates(1, 1, 0, 0, 0);
        }
        for (int id : new int[] { 0, 0x1234, 0xFFFF }) {
            mem.store8(LENS + 7, id >>> 8);
            mem.store8(LENS + 8, id);
            expect("lens number", call(0x10496914, LENS, 10), id);
            for (int flags : new int[] { 0, 0x20 }) {
                mem.store8(LENS + 6, flags);
                for (int d = 0; d <= 2; d++) {
                    for (int c = 0; c <= 2; c++) {
                        for (int f = 0; f < 8; f++) checkGates(d, c, f & 1, (f >> 1) & 1, f >> 2);
                    }
                }
            }
        }
        System.out.println("Lens RX full/short, 256 flag bytes, 432 ISP/MakerNote combinations [PASS]");
        verifyPacking();
        verifyGeometry();
        verifyGrids();
        tags.verifyMakerNotes();
        if (body != null) verifyBody(body);
        else System.out.println("Body FR to FR80: missing bodycpu_fr.bin [SKIP]");
    }
}
