import java.io.File;
import java.util.ArrayList;
import java.util.List;

/** Device events for scheduled still jobs. Pixel buffers are address tokens. */
abstract class K5ImageRtos extends K5Rtos {
    static final int ENGINE = 11, WORKER = 19, CONTROL = 36;
    static final int ISP = K5StillChecks.ISP;
    static final int WIDTH = 4992, HEIGHT = 3284;
    private static final int TRANSFER = 0x40020000, FILTER = 0x40060000, LENS = 0x40160000;
    private static final int DISPATCH_RETI = 0x100F924A;
    private static final int IRQ26_RETI = 0x106A0256, IRQ28_RETI = 0x106A02A6;
    private static final int ENCODER = 15, CODEC = 0x40090000;
    private final List<Integer> masks = new ArrayList<>();
    private final List<Integer> callbacks = new ArrayList<>();
    enum Layout { SYNTHETIC, PEF, DNG }
    private int commands, replies, imageWidth, imageHeight, axes, fineTransfers, rgbTransfers;
    private int controller, worker, engine;
    private int imageDispatches, engineDispatches, gridIrqs;
    private Layout layout;
    private K5LensModel grid;
    private int encoder, status, bytes, rawIrqs, rawReplies, rawDispatches, rawCallbacks;
    private int lengthRegistrations, tagCallbacks, previousTag = -1;
    private boolean encoded;

    K5ImageRtos(File image, Services services) throws Exception {
        super(image, services);
    }

    final int imageController() {
        return word(tcb(CONTROL) + 64) - 20;
    }

    final void checkTagCallbacks(int count) {
        expect("MakerNote size registration", lengthRegistrations, 1);
        expect("MakerNote callbacks", tagCallbacks, count);
        // The next file in the same capture starts its own sorted directory.
        tagCallbacks = 0;
        previousTag = -1;
    }

    // Task offsets are also checked against the ROM vtables in the boot probe.
    final void watchLens(int[] lens, int mask, int mode, Layout layout) {
        this.layout = layout;
        controller = imageController();
        worker = word(tcb(WORKER) + 64) - 8;
        engine = word(tcb(ENGINE) + 64) - 8;
        expect("registered grid worker", word(controller + 0x58), worker);
        expect("registered engine", word(worker + 0x34), engine);
        expect("engine event flag", word(engine + 0x28), 24);
        expect("worker event flag", word(worker + 0x38), 31);
        imageWidth = layout == Layout.SYNTHETIC ? WIDTH : 4928;
        imageHeight = layout == Layout.SYNTHETIC ? HEIGHT : 3264;
        axes = mask;
        grid = K5LensModel.fromAxes(K5LensModel.unpack(lens), mode, imageWidth, imageHeight, mask);
    }

    final void checkLensJob() {
        expect("grid dispatch", imageDispatches, 1);
        expect("engine dispatch", engineDispatches, 1);
        expect("grid commands", grid.columns * grid.rows * 3, 780);
        expect("grid completion", gridIrqs, 1);
        expect("controller replies", replies, 2);
        expect("fine transfers", fineTransfers, layout == Layout.SYNTHETIC ? 0 : 1);
        expect("RGB transfers", rgbTransfers, layout == Layout.DNG ? 1 : 0);
        List<Integer> expected = new ArrayList<>(List.of(1, 4, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 1, 1, 1));
        if (layout == Layout.DNG) expected.add(1);
        if (layout != Layout.SYNTHETIC) expected.add(1);
        if (!masks.equals(expected) || !callbacks.equals(expected)) {
            throw new AssertionError("Event mask trace " + masks + " callbacks " + callbacks);
        }
        for (int id : new int[]{ENGINE, WORKER}) {
            expect("blocked on mailbox", u16(tcb(id) + 0x1E), 0x406);
            expect("mailbox ID", u16(tcb(id) + 0x20), id == ENGINE ? 7 : 15);
            expect("wait forever", word(tcb(id) + 0x34), -1);
            expect("worker stack guard", word(word(tcb(id) + 16)), 0x5AA55AA5);
        }
        expect("driver stopped", u16(LENS + 2), 0x60);
        expect("IRQ disabled", u16(LENS + 4), 0);
        expect("observer released", word(word(engine + 0x24) + 0x14), 0);
        grid = null;
    }

    final void watchEncoder(int result, int length) {
        encoder = word(tcb(ENCODER) + 64) - 8;
        expect("registered codec worker", word(imageController() + 0x68), encoder);
        expect("codec flag", word(encoder + 0x28), 28);
        status = result;
        bytes = length;
    }

    final void checkEncoder() {
        expect("RAW dispatch", rawDispatches, 1);
        expect("RAW IRQ stages", rawIrqs, 3);
        expect("RAW IRQ callback", rawCallbacks, 1);
        expect("RAW reply", rawReplies, 1);
        expect("codec interrupt disabled", u16(CODEC + 4), 0);
        expect("codec worker idle", word(tcb(ENCODER) + 30), 0x0406000B);
        expect("codec worker guard", word(word(tcb(ENCODER) + 16)), 0x5AA55AA5);
        expect("compression retained", u8(ISP + 0x45), status == 1 ? 0 : 1);
        expect("result processed", u8(ISP + 0x2A5), 1);
        expect("codec result", word(ISP + 0x1390), Math.min(status, 3));
        expect("codec byte count", word(ISP + 0x1388), bytes);
        encoder = 0;
    }

    private boolean encoderIo(int pc, int from) {
        if (from == IRQ28_RETI) {
            mem.store32(0x580, 0);
            // The ISR acknowledged bit 15. The three result bits remain readable.
            expect("codec acknowledge", u16(CODEC + 6), 0x8000);
            mem.store16(CODEC + 6, status);
            if (dispatchRequested()) return true;
        }
        if (from == DISPATCH_RETI && !encoded && waitsFor(ENCODER, 28)) {
            expect("worker waits on bit 0", word(tcb(ENCODER) + 0x24), 1);
            expect("codec enabled", u16(CODEC + 4), 0x8000);
            expect("codec width", u16(CODEC + 8), WIDTH);
            expect("codec height", u16(CODEC + 10), u16(ISP + 0x1BE));
            expect("predictor seed", u16(CODEC + 0x18), u16(ISP + 0x1394));
            encoded = true;
            mem.store32(CODEC + 0x5C, 0xF8000000 | bytes);
            mem.store16(CODEC + 6, 0x8000 | status);
            mem.store32(0x580, 1 << 13);
            interrupt(0x28);
            return true;
        }
        switch (pc) {
            case 0x104CDA4A -> {
                expect("codec worker task", current(), ENCODER);
                expect("codec worker", r(4), encoder);
                expect("codec message", r(5), ISP + 8);
                expect("codec opcode", word(r(5) + 8), 1);
                expect("codec job", word(r(5) + 4), ISP + 0x1374);
                rawDispatches++;
            }
            case 0x1052010E -> {
                expect("image IRQ mask", r(5), 1 << 13);
                expect("image IRQ entry", rawIrqs++, 0);
            }
            case 0x1051FDE0 -> {
                expect("codec pending bit", word(0x580), 1 << 13);
                expect("codec IRQ handler", rawIrqs++, 1);
            }
            case 0x1052020A -> expect("codec IRQ notification", rawIrqs++, 2);
            case 0x10524650 -> {
                expect("codec ISR", cpu.getPS() & 0x20, 0);
                expect("codec event", r(5), 0x8000001F);
                expect("codec reason", r(6), 1);
                rawCallbacks++;
            }
            case 0x10513EFC -> {
                expect("codec reply task", current(), ENCODER);
                expect("codec reply controller", r(4), imageController());
                expect("codec reply", r(5), 1);
                expect("codec image", r(6), ISP);
                rawReplies++;
            }
        }
        return false;
    }

    final boolean imageIo(int pc, int from) {
        if (pc == 0x1056DB74) {
            expect("tag factory", r(4), 0xC005E400);
            lengthRegistrations++;
        }
        if (pc == 0x10588A38) {
            int id = u16(r(5));
            if (id <= previousTag) throw new AssertionError("unordered MakerNote callback");
            previousTag = id;
            tagCallbacks++;
        }
        if (encoder != 0) return encoderIo(pc, from);
        if (grid == null) return false;
        // Only interrupt immediately after RETI or at a known idle loop boundary.
        if (from == IRQ28_RETI) {
            mem.store32(0x580, 0);
            mem.store16(TRANSFER + 12, 0);
        }
        if (from == IRQ26_RETI) mem.store16(FILTER + 0x12, 0);
        if ((from == IRQ26_RETI || from == IRQ28_RETI) && dispatchRequested()) return true;
        if (from == DISPATCH_RETI && supplyDeviceCompletion()) return true;
        switch (pc) {
            case 0x104C9F8C -> {
                expect("RGB worker", r(4), worker);
                expect("RGB thumbnail", r(5), ISP + 0xD1C);
                expect("RGB output", r(6), word(ISP + 0x180));
                expect("RGB stage", replies, 1);
                rgbTransfers++;
            }
            case 0x104C8F90 -> {
                expect("worker", current(), WORKER);
                expect("worker this", r(4), worker);
                expect("worker message", r(5), ISP + 8);
                expect("worker job", word(r(5) + 4), ISP + 0x18A4);
                expect("worker opcode", word(r(5) + 8), 0x00708001);
                for (int i = 0; i < 3; i++) {
                    expect("job axis", word(ISP + 0x1900 + i * 4), (axes >>> i) & 1);
                }
                imageDispatches++;
            }
            case 0x104CACAA -> {
                expect("command count", r(4), 3 * grid.columns * grid.rows);
                commands = word(worker + 0xE88);
                expect("grid center X", (short) u16(worker + 0xAE), grid.cx - imageWidth / 2);
                expect("grid center Y", (short) u16(worker + 0xB0), grid.cy - imageHeight / 2);
                K5LensChecks.checkCommands(mem, grid, imageWidth, imageHeight, worker + 0x40, commands, 0);
            }
            case 0x104BC2D4 -> {
                expect("engine", current(), ENGINE);
                expect("engine this", r(4), engine);
                expect("engine opcode", word(r(5) + 8), 0x00708001);
                expect("engine observer", word(r(5)), worker + 4);
                expect("command list", word(word(r(5) + 4) + 0x34), commands);
                engineDispatches++;
            }
            case 0x104BC2B2 -> {
                expect("lens IRQ event", r(5), 0x02020001);
                expect("ISR stack", cpu.getPS() & 0x20, 0);
                gridIrqs++;
            }
            case 0x104C8F32 -> {
                expect("worker observer", r(4), worker);
                callbacks.add(switch (r(5)) {
                    case 0x00300001 -> 1;
                    case 0x020A0002 -> 2;
                    case 0x020B0001 -> 4;
                    default -> throw new AssertionError("Unexpected worker event " + Integer.toHexString(r(5)));
                });
            }
            case 0x104CA478 -> {
                expect("fine parameters", r(5), ISP + 0x18D4);
                expect("fine input", r(6), ISP + 0xCC8);
                expect("fine output", r(7), ISP + 0xCE4);
                expect("fine flag", u8(ISP + 0x18D0), 1);
                expect("no four-pixel extension", u8(r(5) + 12), 0);
                fineTransfers++;
            }
            case 0x10513EFC -> {
                expect("controller context", current(), WORKER);
                expect("controller this", r(4), controller);
                expect("controller event", r(5), 0x020F0001 + replies++);
                expect("controller image", r(6), ISP);
            }
        }
        return false;
    }

    private boolean waitsFor(int id, int flag) {
        return u16(tcb(id) + 0x1E) == 0x0403 && u16(tcb(id) + 0x20) == flag;
    }

    // The scheduler has actually parked the task on a flag. Supply the corresponding
    // device status, using the real vector, listener table and callback fan-out.
    private boolean supplyDeviceCompletion() {
        if (!waitsFor(WORKER, 31)) return false;
        int mask = word(tcb(WORKER) + 0x24);
        if (mask == 4 && !waitsFor(ENGINE, 24)) return false;
        masks.add(mask);
        switch (mask) {
            case 1 -> {
                if (fineTransfers != 0) {
                    expect("fine transfer dimensions", word(TRANSFER + 0x18), WIDTH << 16 | imageHeight);
                    expect("fine transfer strides", word(TRANSFER + 0x20), WIDTH << 16 | WIDTH);
                    expect("fine source", word(TRANSFER + 0x30), word(ISP + 0xCCC) & 0x3FFFFFF0);
                    expect("fine target", word(TRANSFER + 0x40), word(ISP + 0xCE8) & 0x3FFFFFF0);
                } else if (rgbTransfers != 0) {
                    expect("RGB dimensions", word(TRANSFER + 0x18), 160 << 16 | 120);
                    expect("RGB strides", word(TRANSFER + 0x20), 160 << 16 | 480);
                    expect("chroma stride", word(TRANSFER + 0x24), 80 << 16);
                    for (int i = 0; i < 3; i++)
                        expect("RGB source", word(TRANSFER + 0x30 + 4 * i), word(ISP + 0xD20 + 4 * i) & 0x3FFFFFF0);
                    expect("RGB target", word(TRANSFER + 0x40), word(ISP + 0x180) & 0x3FFFFFF0);
                }
                expect("transfer IRQ enabled", u16(TRANSFER + 10), 0x8000);
                mem.store16(TRANSFER + 12, 0x8000);
                mem.store32(0x580, 1 << 11);
                interrupt(0x28);
            }
            case 2 -> {
                expect("filter IRQ enabled", u16(FILTER + 0x10), 0x20);
                mem.store16(FILTER + 0x12, 0x20);
                interrupt(0x26);
            }
            case 4 -> {
                expect("engine waits on bit 1", word(tcb(ENGINE) + 0x24), 1);
                expect("lens start", u16(LENS + 2), 0x4060);
                expect("lens IRQ enabled", u16(LENS + 4), 0x8000);
                expect("lens command count", u16(LENS + 0x42), 3 * grid.columns * grid.rows);
                expect("lens list DMA", word(LENS + 0x44), commands & 0x3FFFFFF0);
                mem.store16(LENS + 4, 0x8080);
                mem.store32(0x580, 1 << 19);
                interrupt(0x28);
            }
            default -> throw new AssertionError("Unknown worker mask " + mask);
        }
        return true;
    }
}
