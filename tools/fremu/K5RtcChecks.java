import java.io.File;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.YearMonth;
import java.time.temporal.ChronoUnit;
import java.util.Arrays;

/** RTC transport, boot validity gate and calendar arithmetic. Only a register
 * buffer and the normal simulated startup peripherals are supplied. */
final class K5RtcChecks extends K5Rtos {
    private static final int DATA = 0x5C005009, CONTROL = 0x5C005000;
    private static final int DATE = 0xC0F01000, READBACK = DATE + 16, SECONDS = DATE + 32;
    private static final int VALID = 0xA55A5AA5;
    private static final LocalDateTime EPOCH = LocalDate.of(2011, 1, 1).atStartOfDay();
    private static final LocalDateTime FALLBACK = LocalDate.of(2012, 1, 1).atStartOfDay();
    private static final LocalDateTime SAMPLE = LocalDateTime.of(2024, 2, 29, 23, 42, 55);
    private static final int[] QUARTERS = {
            44, 48, 44, 48, 48, 48, 48, 48, 48, 52, 52, 56, 44, 48, 52, 52, 52, 52, 56, 56, 58, 60, 64, 62, 64,
            66, 66, 67, 68, 70, 72, 76, 72, 76, 72, 72, 72, 76, 76, 76, 76, 76, 80, 80, 84, 76, 82, 84, 88, 92,
            92, 0, 4, 8, 12, 12, 12, 16, 16, 20, 24, 24, 24, 28, 20, 24, 28, 28, 32, 32, 32, 48, 48, 48, 48
    };
    private final int[] tx = new int[18], rx = new int[16];
    private int owner, calendar, device, port, writeCount, readCount, polls;
    private int failAt;

    K5RtcChecks(File image) throws Exception {
        super(image, new Services());
    }

    @Override
    void observe(int pc, int from) {
        if (startupIo(pc, from)) return;
        if (pc == 0x105EBE0A) owner = r(4);
        if (pc == 0x10682A04 && word(r(4) + 0x30) == DATA) {
            port = r(4);
            tx[writeCount++] = r(5) & 255;
        }
        if (pc == 0x10682A54 && word(r(4) + 0x18) == CONTROL) {
            expect("RTC port", r(4), port);
            if (readCount == 0) expect("RTC transmit byte", u8(DATA), tx[writeCount - 1]);
            if (++polls == failAt) mem.store8(CONTROL, u8(CONTROL) | 0x80);
        }
        if (pc == 0x10682A0C && word(r(4) + 0x30) == DATA) {
            expect("RTC receive port", r(4), port);
            mem.store8(DATA, rx[readCount++]);
        }
    }

    private static int bcd(int n) { return (n / 10 << 4) + n % 10; }

    private void sample(LocalDateTime t) {
        Arrays.fill(rx, 0);
        rx[0] = rx[1] = 0x20;
        rx[2] = bcd(t.getSecond());
        rx[3] = bcd(t.getMinute());
        rx[4] = bcd(t.getHour());
        rx[5] = t.getDayOfWeek().getValue() % 7;
        rx[6] = bcd(t.getDayOfMonth());
        rx[7] = bcd(t.getMonthValue());
        rx[8] = bcd(t.getYear() - 2000);
        rx[9] = 0x2B;
    }

    private void resetBus() {
        writeCount = readCount = polls = failAt = 0;
        mem.store8(CONTROL, u8(CONTROL) & ~0x80);
    }

    private void bus(boolean write) {
        expect("RTC write length", writeCount, write ? 18 : 3);
        expect("RTC read length", readCount, write ? 0 : 16);
        expect("RTC ready polls", polls, writeCount + readCount);
        expect("RTC address", tx[0], 0x64);
        expect("RTC start register", tx[1], 0xE0);
        if (write) {
            for (int i = 0; i < 16; i++) expect("RTC encoded byte", tx[2 + i], rx[i]);
        } else {
            expect("RTC read address", tx[2], 0x65);
            for (int i = 0; i < 16; i++) expect("RTC received byte", u8(device + 0x28 + i), rx[i]);
        }
        expect("RTC saved byte 0", u8(device + 0x38), rx[0]);
        expect("RTC saved byte 1", u8(device + 0x39), rx[1]);
    }

    private void date(int addr, LocalDateTime t) {
        expect("year", u16(addr), t.getYear());
        expect("month", u8(addr + 2), t.getMonthValue());
        expect("day", u8(addr + 3), t.getDayOfMonth());
        expect("hour", u8(addr + 5), t.getHour());
        expect("minute", u8(addr + 6), t.getMinute());
        expect("second", u8(addr + 7), t.getSecond());
    }

    private void pack(LocalDateTime t) throws Exception {
        int result = call(0x104813C6, DATE, t.getYear(), t.getMonthValue(), t.getDayOfMonth(),
                0xA5, t.getHour(), t.getMinute(), t.getSecond());
        expect("date ctor", result, DATE);
    }

    private void bootGate() throws Exception {
        sample(SAMPLE);
        boot();
        runTo(0x10481D52, 8_000_000);
        calendar = word(call(0x104A8A1E) + 4);
        device = word(calendar + 4);
        expect("RTC driver", word(device + 0x10), port);
        expect("RTC control", word(port + 0x18), CONTROL);
        expect("RTC status", word(port + 0x1C), CONTROL + 1);
        expect("RTC data", word(port + 0x30), DATA);
        bus(false);
        expect("base year", word(0xC005CA04), 2011);
        expect("default year", u16(0x1077924C), 2012);
        int store = word(owner + 0x14);
        expect("default profile", call(0x1048D522, store), 0);
        call(0x104A810C, calendar, READBACK);
        date(READBACK, FALLBACK);
        int accepted = 0;
        for (int valid : new int[]{0, 1}) {
            for (int status = 0; status <= 255; status++) {
                call(0x1048D1C2, store, valid);
                resetBus();
                rx[1] = status;
                call(0x105EBE0A, owner);
                bus(false);
                int error = (status & 16) != 0 ? 2 : (status & 32) == 0 ? 3 : 0;
                expect("RTC status code", word(device + 0x14), error);
                boolean useSample = valid == 1 && error == 0;
                if (useSample) accepted++;
                expect("local validity marker", word(store + 0x1C), useSample ? VALID : -1);
                expect("shared validity marker", word(word(store + 12) + 8), useSample ? VALID : -1);
                call(0x104A810C, calendar, READBACK);
                date(READBACK, useSample ? SAMPLE : FALLBACK);
            }
        }
        expect("accepted samples", accepted, 64);
        // The dial cannot select these dates. Inject each through the same
        // startup reader to distinguish underflow from the epoch clamp.
        for (int year : new int[]{2010, 2011}) {
            resetBus();
            sample(year == 2010 ? EPOCH.minusDays(1) : EPOCH);
            call(0x1048D1C2, store, 1);
            call(0x105EBE0A, owner);
            bus(false);
            expect("out-of-menu date accepted", word(device + 0x14), 0);
            call(0x104A810C, calendar, READBACK);
            date(READBACK, year == 2010 ? EPOCH.plusSeconds(0x100000000L - 86400) : EPOCH.plusHours(6));
        }
    }

    private void transfers() throws Exception {
        for (int x = 0; x < 256; x++) {
            expect("encoder", u8(0x1077ABE0 + x), x < 160 ? bcd(x) : 0);
            expect("decoder", u8(0x1077ACE0 + x), (x >>> 4) * 10 + (x & 15));
        }
        // Include the century leap day, all minute and second values, and
        // every valid BCD byte for the two-digit year.
        for (int i = 0; i < 100; i++) {
            LocalDateTime t = LocalDate.of(2000 + i, 2, 1).plusMonths(1).minusDays(1)
                    .atTime(i % 24, i % 60, 59 - i % 60);
            sample(t);
            pack(t);
            resetBus();
            expect("RTC encode", call(0x10489A2E, device, DATE, rx[9]), 1);
            bus(true);
            // Change the weekday in the input. The getters use the date, and
            // reading the RTC does not import byte 5 into date byte 4.
            rx[5] = (rx[5] + 1) % 7;
            mem.store32(READBACK, 0);
            mem.store32(READBACK + 4, 0xA5000000);
            resetBus();
            expect("RTC read", call(0x104A7FB4, calendar, READBACK), 1);
            bus(false);
            date(READBACK, t);
            expect("untouched extra byte", u8(READBACK + 4), 0xA5);
            expect("computed weekday", call(0x1048151A, READBACK), t.getDayOfWeek().getValue() % 7);
        }
        sample(SAMPLE);
        pack(SAMPLE);
        for (boolean write : new boolean[]{false, true}) {
            for (int i = 1; i <= (write ? 18 : 19); i++) {
                resetBus();
                failAt = i;
                int result = write ? call(0x10489A2E, device, DATE, 0x2B) : call(0x104A7FB4, calendar, READBACK);
                expect("bus error", result, 0);
                expect("driver error", word(device + 0x14), 1);
                expect("stop on error", polls, i);
            }
        }
        resetBus();
        expect("RTC recovered", call(0x104A7FB4, calendar, READBACK), 1);
        bus(false);
        date(READBACK, SAMPLE);
        expect("driver error cleared", word(device + 0x14), 0);
    }

    private void calendarMath() throws Exception {
        for (int year = 2000; year < 2400; year++) {
            for (int month = 1; month <= 12; month++) {
                int days = YearMonth.of(year, month).lengthOfMonth();
                expect("month length", call(0x104816EA, DATE, year, month), days);
            }
        }
        for (int i = 0; i < QUARTERS.length; i++) {
            int base = QUARTERS[i] * 900;
            expect("offset table", word(0x10780FF4 + 4 * i), base);
            for (int dst : new int[]{0, 1}) {
                int seconds = base + dst * 3600;
                expect("effective offset", call(0x104A893C, calendar, i, dst), seconds);
                // Exchange the two configured slots. Confirm which offset is
                // selected independently of direct conversions.
                for (int selected : new int[]{0, 1}) {
                    int a = selected == 0 ? i : 51, b = selected == 0 ? 51 : i;
                    call(0x104A8268, calendar, selected, a, b,
                            selected == 0 ? dst : 1 - dst, selected == 1 ? dst : 1 - dst);
                    expect("active slot", call(0x104A8230, calendar), i);
                    expect("active DST", call(0x104A824C, calendar), dst);
                    pack(SAMPLE);
                    call(0x104A807A, calendar, DATE);
                    long millis = (ChronoUnit.SECONDS.between(EPOCH, SAMPLE) - seconds) * 1000;
                    expect("set_tim high", word(CLOCK), (int) (millis >>> 32));
                    expect("set_tim low", word(CLOCK + 4), (int) millis);
                    call(0x104A810C, calendar, READBACK);
                    date(READBACK, SAMPLE);
                }
            }
        }
        int dates = 0;
        // The RTC stores 2000..2099. The kernel calendar counts seconds from
        // 2011. Use the zero-offset row when checking their shared range.
        for (int year = 2011; year <= 2099; year++) {
            for (int month = 1; month <= 12; month++) {
                var t = YearMonth.of(year, month).atEndOfMonth().atTime(23, 59, 59);
                pack(t);
                call(0x104A8586, calendar, SECONDS, DATE, 51, 0);
                int value = (int) ChronoUnit.SECONDS.between(EPOCH, t);
                expect("end of month", word(SECONDS), value);
                call(0x104A8384, calendar, READBACK, value, 51, 0);
                date(READBACK, t);
                call(0x104A8384, calendar, READBACK, value + 1, 51, 0);
                date(READBACK, t.plusSeconds(1));
                dates++;
            }
        }
        expect("month boundaries", dates, 1068);
    }

    private void edits() throws Exception {
        int menu = DATE + 0x80;
        int cases = 0;
        for (LocalDate t = LocalDate.of(2012, 1, 1); t.getYear() <= 2061; t = t.plusDays(1)) {
            int y = t.getYear(), m = t.getMonthValue(), d = t.getDayOfMonth();
            for (int dir = 0; dir <= 1; dir++) {
                int step = dir == 0 ? -1 : 1;
                int newYear = 2012 + Math.floorMod(y - 2012 + step, 50);
                int newMonth = 1 + Math.floorMod(m - 1 + step, 12);
                int newDay = 1 + Math.floorMod(d - 1 + step, t.lengthOfMonth());
                dial(menu, t, 0x102416C2, dir, t.withYear(newYear));
                dial(menu, t, 0x102416FC, dir, t.withMonth(newMonth));
                dial(menu, t, 0x10241724, dir, t.withDayOfMonth(newDay));
                cases += 3;
            }
        }
        expect("menu edits", cases, 109578);
    }

    private void dial(int menu, LocalDate from, int entry, int dir, LocalDate to) throws Exception {
        mem.store16(menu + 0xB6, from.getYear());
        mem.store8(menu + 0xB8, from.getMonthValue());
        mem.store8(menu + 0xB9, from.getDayOfMonth());
        call(entry, menu, dir);
        expect("edited year", u16(menu + 0xB6), to.getYear());
        expect("edited month", u8(menu + 0xB8), to.getMonthValue());
        expect("edited day", u8(menu + 0xB9), to.getDayOfMonth());
    }

    private void menuSave() throws Exception {
        int menu = DATE + 0x80, camera = DATE + 0x200, store = word(owner + 0x14);
        mem.store32(menu + 0x54, camera);
        mem.store32(camera + 0x10, store);
        mem.store8(menu + 0xAC, 2);
        mem.store8(menu + 0xAD, 1);
        mem.store16(menu + 0xB6, 2024);
        mem.store8(menu + 0xB8, 2);
        mem.store8(menu + 0xB9, 29);
        mem.store8(menu + 0xBA, 23);
        mem.store8(menu + 0xBB, 58);
        LocalDateTime chosen = SAMPLE.withMinute(58).withSecond(0);
        for (int i = 0; i <= 18; i++) {
            resetBus();
            sample(chosen);
            rx[9] = 0; // The boot fixture's adjustment value.
            call(0x1048D1C2, store, 0);
            call(0x104A8028, calendar);
            mem.store8(menu + 0xB5, 33);
            failAt = i;
            call(0x10241A20, menu);
            if (i == 0) bus(true);
            expect("save attempts", polls, i == 0 ? 18 : i);
            expect("save error", word(device + 0x14), i == 0 ? 0 : 1);
            expect("date order", call(0x104FBE8A, camera, 0x1A4), 2);
            expect("clock format", call(0x104FBE8A, camera, 0x1A5), 1);
            // Stock save ignores the driver's result. Capture both the kernel
            // time and the two RAM markers, without claiming NOR persistence.
            expect("local marker after save", word(store + 0x1C), VALID);
            expect("shared marker after save", word(word(store + 12) + 8), VALID);
            call(0x104A810C, calendar, READBACK);
            date(READBACK, chosen);
            if (i == 1) {
                resetBus();
                // Simulate a device retaining the older time after the failed address byte.
                sample(SAMPLE);
                call(0x105EBE0A, owner);
                bus(false);
                call(0x104A810C, calendar, READBACK);
                date(READBACK, SAMPLE);
            }
        }
        resetBus();
    }

    void verify() throws Exception {
        bootGate();
        transfers();
        edits();
        menuSave();
        calendarMath();
        System.out.println("RTC: 512 boot cases, 37 bus errors, 109578 edits, 18 failed saves [PASS]");
        System.out.println("Calendar: 4800 month lengths, 1068 rollovers, 75 offset rows in both slots [PASS]");
    }
}
