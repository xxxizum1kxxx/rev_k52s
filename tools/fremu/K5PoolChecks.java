import java.io.File;

/** Drive the stock memory manager all the way to the low boundary of SRAM pool 8. */
final class K5PoolChecks extends K5Rtos {
    static final int FILM = 0x6A017000;
    static final int VIDEO = FILM + 0x100;
    private static final int LIMIT = 0x6A030000;
    private static final int METADATA = 0x6A02F900;
    static final int UNIT = 0x100;
    private static final int POOLS = 0x6A010E28;
    private final int base;
    private int manager;

    private K5PoolChecks(File image, boolean reserved) throws Exception {
        super(image, new Services());
        base = reserved ? VIDEO + UNIT : FILM;
    }

    static void verify(File image, boolean reserved) throws Exception {
        new K5PoolChecks(image, reserved).exercise();
        if (reserved) checkStartup(image);
        new K5ServiceChecks(image).verify(reserved);
    }

    private static void checkStartup(File image) throws Exception {
        // The module-specific UI probes call individual hooks with test objects.
        // Also run real startup with dirty SRAM and no UI calls from the harness.
        K5ScheduledLensChecks run = new K5ScheduledLensChecks(image, new Services());
        boolean film = run.word(K5FilmSimHarness.CI_ENTER_VTABLE_SITE) != K5FilmSimHarness.CI_SCREEN_ON_SHOW;
        boolean video = run.word(K5VideoModHarness.S117_SHOW_VTABLE_SITE) != K5VideoModHarness.S117_STOCK_ON_SHOW;
        markPages(run);
        run.verify();
        checkStartupFields(run, film, video);
        System.out.println("Module SRAM: startup writes confined to expected fields [PASS]");
    }

    static void markPages(K5Rtos run) {
        expect("reserved pool 8 base", run.word(0x106F1E08), VIDEO + UNIT);
        for (int p = FILM; p < VIDEO + UNIT; p += 4) run.mem.store32(p, ~p);
    }

    static void checkStartupFields(K5Rtos run, boolean film, boolean video) {
        if (!film && !video) throw new AssertionError("Reserved SRAM with no module installed");
        for (int i = 0; i < UNIT; i += 4) {
            if (!film || (i != 0x20 && i != 0x24 && i != 0x34)) {
                expect("unchanged FilmSim word", run.word(FILM + i), ~(FILM + i));
            }
            if (!video || i == 0x30 || i == 0x34 || (i >= 0x80 && (i < 0xC0 || i > 0xC8))) {
                expect("unchanged video word", run.word(VIDEO + i), ~(VIDEO + i));
            }
        }
        if (film) expect("FilmSim FBV1", run.word(FILM + 0x34), 0x46425631);
        if (video) {
            expect("video VID1", run.word(VIDEO), K5VideoModHarness.VID1_MAGIC);
            expect("video VFB1", run.word(VIDEO + 0x60), 0x56464231);
            expect("stock video mode", run.word(VIDEO + 4), 0);
        }
        if (film && video) {
            expect("same display", run.word(FILM + 0x20), run.word(VIDEO + 0x58));
            expect("same framebuffer", run.word(FILM + 0x24), run.word(VIDEO + 0x5C));
        }
    }

    private void checkDescriptors() {
        expect("eight pools", word(manager + 0xA0), 8);
        for (int i = 0; i < 8; i++) {
            int descriptor = 0x106F1D90 + 16 * i;
            int entry = manager + 20 * i;
            int pool = POOLS + 32 * i;
            int size = word(descriptor + 4);
            int first = word(descriptor + 8);
            int unit = word(descriptor + 12);
            int bytes = ((size - 4) / (unit + 4)) * unit;
            expect("ROM size mirror", word(0x106F1D50 + i * 4), size);
            expect("ROM base mirror", word(0x106F1D70 + i * 4), first);
            expect("manager enabled", u8(entry), 1);
            expect("manager base", word(entry + 4), first);
            expect("manager end", word(entry + 8), first + size - 1);
            expect("manager ID", word(entry + 12), i + 1);
            expect("manager size", word(entry + 16), size);
            expect("pool payload", word(pool + 16), bytes);
            expect("pool unit", word(pool + 20), unit);
            expect("pool base", word(pool + 24), first);
            expect("pool metadata", word(pool + 28), first + bytes);
        }
        expect("pool 7 high boundary", word(manager + 6 * 20 + 8), FILM - 1);
        expect("pool 8 low boundary", word(manager + 7 * 20 + 4), base);
        expect("pool 8 high boundary", word(manager + 7 * 20 + 8), LIMIT - 1);
        expect("pool 8 unit", word(POOLS + 7 * 32 + 20), UNIT);
        expect("pool 8 metadata", word(POOLS + 7 * 32 + 28), METADATA);
    }

    private int allocate(int bytes) throws Exception {
        return call(0x101F52B4, manager, bytes, 7);
    }

    private void release(int block) throws Exception {
        expect("release", call(0x101F52FC, manager, block), 1);
    }

    private void checkCanaries() {
        for (int p = FILM; p < base; p += 4) expect("module SRAM", word(p), ~p);
    }

    private void exercise() throws Exception {
        // Start with dirty SRAM. This also catches any reset-stack store above SP.
        for (int p = FILM; p < base; p += 4) mem.store32(p, ~p);
        boot();
        manager = call(0x101F5282);
        checkDescriptors();
        checkCanaries();

        // Only the first request occurs in the observed boot path. The rest are
        // deliberate pressure. Both historical state addresses are allocatable.
        int first = allocate(512);
        expect("normal allocation", first, 0x6A02F700);
        int bulk = allocate(0x17D00);
        expect("bulk allocation", bulk, 0x6A017A00);
        int oldVideo = allocate(UNIT);
        int oldFilm = allocate(UNIT);
        expect("old video address", oldVideo, 0x6A017900);
        expect("old FilmSim address", oldFilm, 0x6A017800);
        int low = allocate(oldFilm - base);
        expect("lowest block", low, base);
        expect("exhausted", allocate(1), 0);
        for (int p = base; p < METADATA; p += 4) mem.store32(p, p);
        checkCanaries();
        for (int block : new int[]{oldVideo, low, first, oldFilm, bulk}) release(block);

        int count = (METADATA - base) / UNIT;
        for (int i = 0; i < count; i++) {
            expect("one-byte request rounded up", allocate(1), METADATA - (i + 1) * UNIT);
        }
        expect("no extra block", allocate(UNIT), 0);
        for (int i = 0; i < count; i += 2) release(base + i * UNIT);
        expect("fragmented", allocate(UNIT + 1), 0);
        for (int i = 1; i < count; i += 2) release(base + i * UNIT);
        expect("coalesced region", allocate(count * UNIT), base);
        expect("no further allocation", allocate(1), 0);
        release(base);
        checkDescriptors();
        checkCanaries();
        System.out.printf("Pool 8: %d units, base %08X, exhaustion and coalescing [PASS]%n", count, base);
    }
}
