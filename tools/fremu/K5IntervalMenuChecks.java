import com.nikonhacker.emu.memory.DebuggableMemory;

/** Native interval menu editors and commits. Stop before the graphical redraws. */
final class K5IntervalMenuChecks {
    private final K5StillChecks main;
    private final DebuggableMemory mem;
    private final int menu, camera;
    private static final int[] COUNT = {0x10391050, 0x103910DA, 0x1039115E};
    private static final int[] PERIOD = {0x103911E2, 0x10391240, 0x1039129C};
    private static final int[] PLACE = {1, 10, 100};

    K5IntervalMenuChecks(K5StillChecks main, int menu, int camera) {
        this.main = main;
        this.mem = main.mem;
        this.menu = menu;
        this.camera = camera;
    }

    private int u8(int offset) { return mem.loadUnsigned8(menu + offset); }
    private int u16(int offset) { return mem.loadUnsigned16(menu + offset); }
    private static void expect(String field, int got, int want) { K5StillChecks.expect(field, got, want); }

    private void digits(int offset, int n) {
        for (int i = 0; i < 3; i++) mem.store16(menu + offset + i * 2, n / PLACE[i] % 10);
    }

    private void counts() throws Exception {
        // Each dial edits just one digit. In mode 1, reducing the tens or
        // hundreds to give a total of 0 or 1 also sets a UI flag.
        for (int mode = 0; mode <= 1; mode++) {
            mem.store8(menu + 0xC8, mode);
            for (int n = 0; n < 1000; n++) {
                for (int i = 0; i < COUNT.length; i++) {
                    for (int dir = 0; dir < 2; dir++) {
                        digits(0xCE, n);
                        mem.store8(menu + 0xA5, 0xAA);
                        main.call(COUNT[i], menu, dir);
                        int digit = n / PLACE[i] % 10;
                        int next = (digit + (dir == 1 ? 1 : 9)) % 10;
                        int count = n + (next - digit) * PLACE[i];
                        boolean below = count < mode + 1;
                        if (below) count = i == 0 && dir == 0 ? 9 : mode + 1;
                        for (int j = 0; j < 3; j++)
                            expect("count digit", u16(0xCE + 2 * j), count / PLACE[j] % 10);
                        expect("minimum flag", u8(0xA5), below && count == 2 ? 1 : 0);
                    }
                }
            }
        }
    }

    private void periods() throws Exception {
        // Use an independent model of the three circular dials. The only
        // valid 24-hour value is 24:00:00. Zero seconds is never a period.
        int edits = 0;
        int[] original = new int[3];
        for (int t = 1; t <= 86400; t++) {
            original[0] = t / 3600;
            original[1] = t / 60 % 60;
            original[2] = t % 60;
            for (int i = 0; i < PERIOD.length; i++) {
                for (int dir = 0; dir < 2; dir++) {
                    for (int j = 0; j < 3; j++) mem.store8(menu + 0xCB + j, original[j]);
                    main.call(PERIOD[i], menu, dir);
                    int h = original[0], m = original[1], s = original[2];
                    int step = dir == 1 ? 1 : -1;
                    if (i == 0) h = (h + 25 + step) % 25;
                    if (h == 24) m = s = 0;
                    else if (i == 1) m = (m + 60 + step) % 60;
                    else if (i == 2) s = (s + 60 + step) % 60;
                    if (h + m + s == 0) s = i == 2 && dir == 0 ? 59 : 1;
                    expect("interval hours", u8(0xCB), h);
                    expect("interval minutes", u8(0xCC), m);
                    expect("interval seconds", u8(0xCD), s);
                    edits++;
                }
            }
        }
        expect("interval edits", edits, 518400);
        for (int t = 0; t < 1440; t++) {
            for (int dir = 0; dir < 2; dir++) {
                int h = t / 60, m = t % 60, step = dir == 1 ? 1 : -1;
                mem.store8(menu + 0xD5, h);
                mem.store8(menu + 0xD6, m);
                main.call(0x103912F6, menu, dir);
                expect("start hour", u8(0xD5), (h + 24 + step) % 24);
                expect("minute unchanged", u8(0xD6), m);
                main.call(0x1039131A, menu, dir);
                expect("start minute", u8(0xD6), (m + 60 + step) % 60);
                expect("hour unchanged", u8(0xD5), (h + 24 + step) % 24);
            }
        }
    }

    private int setting(int key) throws Exception {
        return main.call(0x104FBE8A, camera, key);
    }

    private void finish(int entry, int redraw, int event) throws Exception {
        main.start(entry, menu, event);
        main.until(redraw);
    }

    private void pair(int saved, int size, int want) {
        for (int offset : new int[]{saved, saved + 0x0C})
            expect("staged and saved", size == 2 ? u16(offset) : u8(offset), want);
    }

    private void commits() throws Exception {
        for (int n : new int[]{0, 1, 2, 9, 999, 1000, 65535, 65536, -1}) {
            main.call(0x104F8FE6, camera, n);
            expect("count high", setting(0x106), n >>> 8 & 255);
            expect("count low", setting(0x107), n & 255);
            expect("count read", main.call(0x104F9018, camera), n & 65535);
        }
        // Check every slot of all four jump tables, and out-of-range events.
        for (int index = -1; index <= 29; index++) {
            int event = index == 29 ? 255 : index;
            boolean accept = event == 0 || event == 1 || event == 4 || event == 5
                    || event == 7 || event == 8 || event == 11 || event == 23 || event == 27;
            main.call(0x104F8EF8, camera, 1, 2, 3);
            main.call(0x104F8FE6, camera, 1);
            main.call(0x104F8EE4, camera, 0);
            main.call(0x104F8F78, camera, 4, 5);
            main.call(0x104FBE76, camera, 0x108, 37);
            for (int i = 0; i < 3; i++) {
                mem.store8(menu + 0xBF + i, 1 + i);
                mem.store8(menu + 0xCB + i, 21 + i);
            }
            digits(0xC2, 1);
            digits(0xCE, 987);
            mem.store8(menu + 0xA5, 0);
            mem.store8(menu + 0xC8, 0);
            mem.store8(menu + 0xD4, 1);
            mem.store8(menu + 0xC9, 4);
            mem.store8(menu + 0xCA, 5);
            mem.store8(menu + 0xD5, 15);
            mem.store8(menu + 0xD6, 16);
            finish(0x10391940, 0x103915BC, event);
            finish(0x103919CC, 0x10391554, event);
            expect("count of one", u8(0xA5), accept ? 0 : 1);
            main.call(0x10391A64, menu, event);
            finish(0x10391AA0, 0x10391684, event);
            int count = accept ? 987 : 1;
            for (int i = 0; i < 3; i++) {
                int component = (accept ? 21 : 1) + i;
                pair(0xBF + i, 1, component);
                expect("period", setting(0x105 - i), component);
                pair(0xC2 + 2 * i, 2, count / PLACE[i] % 10);
            }
            expect("count", main.call(0x104F9018, camera), count);
            pair(0xC8, 1, accept ? 1 : 0);
            expect("mode", setting(0x102), u8(0xC8));
            for (int i = 0; i < 2; i++) {
                pair(0xC9 + i, 1, (accept ? 15 : 4) + i);
                expect("start", setting(0x10A - i), u8(0xC9 + i));
            }
            expect("start seconds untouched", setting(0x108), 37);
        }
    }

    void verify() throws Exception {
        counts();
        periods();
        commits();
        System.out.println("Interval menu: 12000 count edits, 518400 period edits, 5760 start edits, 124 exits [PASS]");
    }
}
