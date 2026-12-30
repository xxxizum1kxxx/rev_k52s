import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.memory.DebuggableMemory;

import javax.imageio.ImageIO;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * Full native-call-chain FrEmulator verification harness for Module 3 (`mods/video`)
 * on PENTAX K-5 IIs 1.07 (both `bugfix+video` and combined `bugfix+filmsim+video` builds).
 *
 * Dynamically executes REAL patched FR80 instructions inside Nikon FrEmulator to verify:
 *   - V0: Cold-boot isolation, Still capture/LV pass-through, and FilmSim ("CISC") coexistence.
 *   - V1: All 3 custom high-IQ video modes (16:9 24p HQ, 3x3 Open-Gate, 2.39:1 Wide),
 *         Slot 6 3:2 PAR fix, YUV 4:2:0 / 4:2:2 planar memory budgets (<= 0x3FC000), LV 0x10 16:9 framing, TimingMgr Row 11
 *         24.0002 fps timing, 2.0 MiB SD write staging immediates, and real OpenDML AVI RIFF
 *         header generation across BOTH Sound=ON (0x106282FE) and Sound=OFF (0x106289BA).
 *   - V2: 3-axis exposure lock (Auto P, Fixed Av, Cinema TAv 180d + Auto-ISO, Manual M) and
 *         live mid-recording zero-jump AE-L freeze via real lv_shutter_integ_calc & lv_gain_commit.
 *   - V3: Screen 0x0117 seamless Movie 1/2 <-> Movie 2/2 UI, live -MV woken ISO / ERASE / AE-L
 *         shortcuts, 2.39:1 CinemaScope framing guides, Shadow-Lift & Flat-Log 4K LUTs,
 *         WM8978 manual mic PGA (ALC OFF), Clean HDMI toggle, and 4 GiB seamless rollover.
 */
public class K5VideoModHarness {
    static final int FB_ADDR = 0xC0800000;
    static final int FB_W = 720;
    static final int FB_H = 480;
    static final int FB_SIZE = FB_W * FB_H;

    static final int FILMSIM_STATE = K5PoolChecks.FILM;
    static final int VID_STATE = K5PoolChecks.VIDEO;
    static final int VID1_MAGIC = 0x56494431;
    static final int S117_MAGIC = 0x53313137;
    static final int CISC_MAGIC = 0x43495343;

    static final int KEYOBJ_ADDR = 0xC0900040;
    static final int HW_DISP_OBJ = 0xC09000C0;
    static final int S117_OBJ = 0xC0900200;
    static final int S117_ROOT_WIDGET = 0xC0900400;
    static final int STUB_COUNTERS = 0xC0900600;
    static final int CIS_OBJ = 0xC0901000;
    static final int CIS_VTABLE = 0xC0901800;
    static final int MOVIE_OBJ = 0xC0902000;
    static final int AVI_OBJ = 0xC0904000;
    static final int AVI_CFG_PTR = 0xC0905800;
    static final int AVI_CFG = 0xC0905820;
    static final int WM_OBJ = 0xC0905900;
    static final int CAM_PARAM_MGR = 0xC005D9A0;
    static final int CAM_PARAM_INIT_FLAG = 0xC005DC0C;
    static final int CAM_PARAM_BACKEND_OBJ = 0xC0905A00;
    static final int UI_CTRL_PTR_ADDR = 0xC006A8E0;
    static final int UI_CTRL_OBJ = 0xC0906000;
    static final int LV_HOME_SCREEN_OBJ = 0xC0906800;
    static final int PLAYBACK_SCREEN_OBJ = 0xC0906900;
    static final int AVI_PARAM_WRAPPER = 0xC0905E00;
    static final int AVI_PARAM_BASE = 0xC0905F00;
    static final int WH_OUT = 0xC0905B00;
    static final int LV_FLAG_CELL = 0xC0905D00;
    static final int LV_OBJ = 0xC0930000;
    static final int OSD_CTX = 0xC004CF2C;
    static final int STACK_TOP = 0xC0F80000;

    static final int RET_SENTINEL = 0x10ABFFF0;
    static final int TRAP_CIS_TVD = 0x10ABFFD0;
    static final int TRAP_CIS_TH = 0x10ABFFD4;

    static final int LCD_MMIO_BASE = 0x40040000;
    static final int LCD_ALPHA_REG = 0x400400C0;
    static final int LCD_OSD_WIDTH_REG = 0x400400C4;
    static final int LCD_OSD_HEIGHT_REG = 0x400400C6;
    static final int LCD_OSD_ADDR_REG = 0x400400C8;
    static final int LCD_OSD_PITCH_REG = 0x400400CC;
    static final int HDMI_ALPHA_REG = 0x400408C0;

    // Patched firmware entry points (verified against real constructors & UiController 0x102B1D08)
    static final int S117_PRIMARY_VTABLE = 0x10759280;
    static final int S117_SHOW_VTABLE_SITE = 0x107592F4;
    static final int S117_HIDE_VTABLE_SITE = 0x107592FC;
    static final int S117_STOCK_ON_SHOW = 0x104084A6;
    static final int S117_STOCK_ON_HIDE = 0x1022FF60;

    static final int KEY_IS_PRESSED = 0x104B73A2;
    static final int KEY_IS_RISING = 0x104B744E;
    static final int KEY_IS_FALLING = 0x104B747C;
    static final int KEY_IS_REPEAT = 0x104B74AA;
    static final int KEY_GET_VALUE = 0x104B74D8;

    static final int LV_GRID_3_2_SITE = 0x1040EF9E;
    static final int LV_GRID_3_2_END = 0x1040EFA8;
    static final int ISP_NEUTRAL_GAMMA_SITE = 0x104EE238;
    static final int ISP_NEUTRAL_GAMMA_END = 0x104EE244;
    static final int ISP_CCM_NEUTRAL_SITE = 0x104F0402;
    static final int ISP_CCM_NEUTRAL_END = 0x104F040A;
    static final int CAM_MODE_GET = 0x104F5C2C;
    static final int CAM_PARAM_GET_MOVIE_RES = 0x104FAC3E;
    static final int CAM_PARAM_GET = 0x104FBE8A;
    static final int CAM_PARAM_BACKEND = 0x1048E68A;
    static final int GAMMA_LUT_SITE = 0x104EFBF2;
    static final int GAMMA_LUT_RESUME_STOCK = 0x104EFBFA;
    static final int GAMMA_LUT_RESUME_CUSTOM = 0x104EFC18;
    static final int RES_ENUM_TO_WH = 0x104FF9EA;
    static final int MOVIE_CALC_TARGET_BYTES = 0x104FFDEC;
    static final int START_MOVIE_FPS_SITE = 0x1052B96A;
    static final int START_MOVIE_FPS_END = 0x1052B972;
    static final int STOP_DONE_ROLLOVER_SITE = 0x105440A2;
    static final int STOP_DONE_ROLLOVER_END = 0x105440AC;
    static final int STOP_DONE_HELPER = 0x1055281A;
    static final int LV_VSYNC_GAIN_SITE = 0x1054755E;
    static final int LV_VSYNC_GAIN_END = 0x10547566;
    static final int LV_LETTERBOX_SHIFT_SITE = 0x1054DC80;
    static final int LV_LETTERBOX_SHIFT_MOVIE = 0x1054DC88;
    static final int LV_LETTERBOX_SHIFT_SKIP = 0x1054DCDA;
    static final int RESIZE_ACTIVE_H_SITE = 0x1054DF62;
    static final int RESIZE_ACTIVE_H_END = 0x1054DF72;
    static final int LV_GET_DISP_HEIGHT = 0x105524A2;
    static final int JPEG_CROP_H_SITE = 0x1054F93C;
    static final int JPEG_CROP_H_END = 0x1054F94E;
    static final int MOVIE_SETUP_ENC_PLANES = 0x1054F962;
    static final int LV_STANDBY_AE_GATE_SITE = 0x10551A62;
    static final int LV_STANDBY_AE_SKIP = 0x10551B8E;
    static final int LV_GAIN_COMMIT_SITE = 0x10551A6E;
    static final int LV_GAIN_COMMIT_END = 0x10551A78;
    static final int CIS_SET_DGAIN_SCALE = 0x10697B30;
    static final int LV_GET_OUT_W = 0x105525C0;
    static final int LV_GET_OUT_H = 0x105525E2;
    static final int LV_CIS_CONFIG_LOOKUP = 0x10552664;
    static final int LV_CIS_LOOKUP_DONE = 0x105526D4;
    static final int LV_CIS_LOOKUP_STOCK_LV = 0x105526B6;
    static final int LV_SHUTTER_CALC = 0x10556CB0;
    static final int LV_SHUTTER_AFTER_DIV = 0x10556E4A;
    static final int MOVIE_CHECK_4GB_SITE = 0x10627FE6;
    static final int MOVIE_CHECK_4GB_END = 0x10627FF0;
    static final int AVI_BUILD_ODML_ON = 0x106282FE;
    static final int AVI_BUILD_ODML_OFF = 0x106289BA;
    static final int AVI_STREAM_WRITE_HELPER = 0x10629680;
    static final int AVI_GET_FPS_ENUM = 0x10629B6C;
    static final int CIS_SET_LV_MODE = 0x10697396;
    static final int CIS_SET_LV_MODE_APPLY = 0x106973EA;
    static final int LCD_DMA_SET_OSD_ADDR = 0x1069D482;
    static final int HDMI_ALPHA_ENABLE = 0x1069F1D4;
    static final int WM8978_WRITE_REG = 0x106AA9F8;
    static final int WM8978_SPI_A = 0x10686B46;
    static final int WM8978_SPI_B = 0x10686B52;
    static final int WIDGET_INVALIDATE_ALL = 0x104FB81E;
    static final int UI_SCREEN_REQUEST_REDRAW = 0x10230018;
    static final int CPP_ATEXIT = 0x106F1402;

    static final int FLAT_LOG_LUT_VA = 0x107D2800;
    static final int SHADOW_LIFT_LUT_VA = 0x107B4EF2;

    // Hardware key codes
    static final int KEY_SWS = 0x00;
    static final int KEY_SWR = 0x01;
    static final int KEY_OK = 0x06;
    static final int KEY_MENU = 0x07;
    static final int KEY_INFO = 0x09;
    static final int KEY_4WU = 0x11;
    static final int KEY_4WD = 0x12;
    static final int KEY_4WR = 0x13;
    static final int KEY_4WL = 0x14;
    static final int KEY_AEL = 0x15;
    static final int KEY_GREEN = 0x16;
    static final int KEY_ISO = 0x21;
    static final int KEY_ERASE = 0x26;
    static final int KEY_FDL = 0x2A;
    static final int KEY_RDL = 0x2B;

    static boolean mockIsMovieMode = false;
    static int mockCisTvdUs = 41666;
    static int mockCisThNs = 38518;
    static int mockCamParam010F = 0;
    static int mockCamParam010C = 0x38; // FullHD 1920x1080
    static int mockCamParam0111 = 1;    // Stock NVRAM 25fps
    static int mockCamParam0113 = 4;    // Toy Camera Movie Digital Filter
    static int lastCisScale = -1;
    static final List<Integer> wm8978Words = new ArrayList<>();

    static void setUiMovieLive(DebuggableMemory mem, boolean movieDial, boolean lvActive, int activeScreen) {
        mockIsMovieMode = movieDial;
        mem.store32(CAM_PARAM_INIT_FLAG, 1);
        mem.store32(CAM_PARAM_MGR + 0x0C, CAM_PARAM_BACKEND_OBJ);
        mem.store32(CAM_PARAM_MGR + 0x10, CAM_PARAM_BACKEND_OBJ);
        mem.store32(UI_CTRL_PTR_ADDR, UI_CTRL_OBJ);
        mem.store32(UI_CTRL_OBJ + 0x3EC, lvActive ? 1 : 0);
        mem.store32(UI_CTRL_OBJ + 0x114, LV_HOME_SCREEN_OBJ);
        mem.store32(UI_CTRL_OBJ + 0x9C, activeScreen);
    }

    // Bytes 0..8 at +0x04 are active-low GPIO ports (0xFF = idle);
    // bytes 9..10 (+0x0D, +0x0E) are active-high FDL/RDL dial pulse counters (0x00 = idle).
    static void clearKeys(DebuggableMemory mem) { K5EmuSupport.clearKeys(mem, KEYOBJ_ADDR, 0x0D); }
    static void pressKey(DebuggableMemory mem, int keyCode, boolean down) { K5EmuSupport.pressKey(mem, KEYOBJ_ADDR, keyCode, down); }
    static void fillFb(DebuggableMemory mem, int val) { K5EmuSupport.fillFb(mem, FB_ADDR, FB_SIZE, val); }
    static int countNotEqual(DebuggableMemory mem, int val) { return K5EmuSupport.countNotEqual(mem, FB_ADDR, FB_SIZE, val); }
    static int countNonZeroPixels(DebuggableMemory mem, int y0, int y1, int x0, int x1) {
        return K5EmuSupport.countNonZeroPixels(mem, FB_ADDR, FB_W, y0, y1, x0, x1);
    }

    static boolean handleTraps(FrCPUState cpu, DebuggableMemory mem) {
        int pc = cpu.pc;
        if (pc == CAM_MODE_GET) {
            if (cpu.getReg(4) != CAM_PARAM_MGR) {
                throw new AssertionError("CAM_MODE_GET called with wrong singleton: 0x"
                        + Integer.toHexString(cpu.getReg(4)));
            }
            // Simulate realistic ABI clobber of caller-saved R2/R3/R5..R7 to verify caller saves them!
            cpu.setReg(2, 0xDEADBEEF);
            cpu.setReg(3, 0xCAFEBABE);
            cpu.setReg(4, mockIsMovieMode ? 0x1E : 0x00);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == TRAP_CIS_TVD) {
            cpu.setReg(4, mockCisTvdUs);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == TRAP_CIS_TH) {
            cpu.setReg(4, mockCisThNs);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == CAM_PARAM_BACKEND) {
            int paramId = cpu.getReg(5);
            int val;
            if (paramId == 0x010F) val = mockCamParam010F;
            else if (paramId == 0x010C) val = mockCamParam010C;
            else if (paramId == 0x0111) val = mockCamParam0111;
            else if (paramId == 0x0113) val = mockCamParam0113;
            else val = 0;
            cpu.setReg(4, val);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == CIS_SET_DGAIN_SCALE) {
            lastCisScale = cpu.getReg(5);
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == S117_STOCK_ON_SHOW) {
            int self = cpu.getReg(4);
            mem.store8(self + 0x49, 1);
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == S117_STOCK_ON_HIDE) {
            int self = cpu.getReg(4);
            mem.store8(self + 0x49, 0);
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == WIDGET_INVALIDATE_ALL) {
            mem.store32(STUB_COUNTERS, mem.load32(STUB_COUNTERS) + 1);
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == UI_SCREEN_REQUEST_REDRAW) {
            mem.store32(STUB_COUNTERS + 4, mem.load32(STUB_COUNTERS + 4) + 1);
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == AVI_STREAM_WRITE_HELPER || pc == STOP_DONE_HELPER || pc == CPP_ATEXIT) {
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == WM8978_SPI_A) {
            // wm8978_write_reg stages the 16-bit control word (reg<<9 | val) at this+0x8E before
            // shifting it out byte-wise; capture it on the first (high-byte) transfer.
            wm8978Words.add(mem.loadUnsigned16(WM_OBJ + 0x8E));
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        if (pc == WM8978_SPI_B) {
            cpu.setReg(4, 0);
            cpu.pc = cpu.getReg(FrCPUState.RP);
            return true;
        }
        return false;
    }

    static int call(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem,
                    int entry, int r4, int r5, int r6, int r7) throws Exception {
        return runUntil(emu, cpu, mem, entry, r4, r5, r6, r7, RET_SENTINEL, 4_000_000);
    }

    static int runUntil(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem,
                        int entry, int r4, int r5, int r6, int r7,
                        int stopPc, long maxSteps) throws Exception {
        cpu.clear();
        cpu.pc = entry;
        cpu.setReg(4, r4);
        cpu.setReg(5, r5);
        cpu.setReg(6, r6);
        cpu.setReg(7, r7);
        cpu.setReg(FrCPUState.SP, STACK_TOP);
        cpu.setReg(FrCPUState.RP, RET_SENTINEL);
        long steps = 0;
        while (cpu.pc != stopPc && steps < maxSteps) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
            steps++;
        }
        if (cpu.pc != stopPc) {
            throw new IllegalStateException(String.format(
                    "Run 0x%08X -> 0x%08X hung at pc=0x%08X after %d steps",
                    entry, stopPc, cpu.pc, steps));
        }
        return cpu.getReg(4);
    }

    // Feed the same AE value to the service and VSYNC independently. The latter reads a ring slot.
    private static void checkMovieGain(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem,
                                       int gain, int expected) throws Exception {
        int slot = LV_OBJ + 0x3588 + 2 * 4;
        mem.store16(LV_OBJ + 0x3572, 2);
        mem.store32(slot, gain);
        mem.store32(LV_OBJ + 0x3550, gain);
        for (int entry : new int[]{LV_GAIN_COMMIT_SITE, LV_VSYNC_GAIN_SITE}) {
            boolean vsync = entry == LV_VSYNC_GAIN_SITE;
            int end = vsync ? LV_VSYNC_GAIN_END : LV_GAIN_COMMIT_END;
            mem.store32(VID_STATE + 0x54, -1);
            cpu.clear();
            cpu.pc = entry;
            cpu.setReg(8, LV_OBJ);
            cpu.setReg(9, 0x76543210);
            cpu.setReg(FrCPUState.SP, STACK_TOP - 0x40);
            if (vsync) {
                cpu.setReg(13, 0x3572);
                cpu.setReg(0, 0x3588);
            }
            for (int step = 0; cpu.pc != end && step < 5000; step++) {
                if (!handleTraps(cpu, mem)) emu.onClockTick();
            }
            if (cpu.pc != end || cpu.getReg(0) != expected || mem.load32(VID_STATE + 0x54) != expected
                    || mem.load32(LV_OBJ + 0x3550) != expected || mem.load32(slot) != gain
                    || cpu.getReg(9) != 0x76543210 || cpu.getReg(FrCPUState.SP) != STACK_TOP - 0x40) {
                throw new AssertionError(String.format(
                        "V2: %08X gain=%d AE=%d applied=%d expected=%d got=%d pc=%08X",
                        entry, gain, mem.load32(VID_STATE + 0x4C), mem.load32(VID_STATE + 0x50),
                        expected, cpu.getReg(0), cpu.pc));
            }
        }
    }

    static final int[] MANUAL_GAINS = {0x2000, 0x2D41, 0x4000, 0x5A82, 0x8000, 0xB505, 0x10000, 0x16A0A,
                                        0x20000, 0x2D414, 0x40000, 0x5A828, 0x80000, 0xB5050, 0x100000};

    static int compensatedGain(int gain, int ae, int applied) {
        if (ae == 0 || applied == 0) return gain;
        return (int) Math.max(0x2000, Math.min(0x100000, (long) gain * ae / applied));
    }

    private static void checkMovieExposure(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem)
            throws Exception {
        // Isolate the requested gain from the downstream hardware limit in these cases.
        mem.store32(LV_OBJ + 0x42AC, 0);
        // Synthetic CCisDriver periods in us and line times in ns. Exercise all menu Tv positions.
        int[] times = {0, 0, 41666, 40000, 33333, 20833, 20000, 16667, 10417, 10000,
                       8000, 5556, 4000, 2857, 2000, 1333, 1000, 667, 500, 250};
        int count = 0;
        for (int[] timing : new int[][]{{41666, 38518}, {40000, 20000}, {33333, 22222}}) {
            mockCisTvdUs = timing[0];
            mockCisThNs = timing[1];
            int lines = mockCisTvdUs * 1000 / mockCisThNs;
            for (int mode = 0; mode <= 3; mode++) {
                for (int tv = 0; tv < times.length; tv++) {
                    int shr = tv == 19 ? lines - 1 : tv == 18 ? lines - 11 : 41;
                    int ae = Math.max(250, (lines - shr) * mockCisThNs / 1000);
                    int gain = tv == 19 ? 0x4000 : 0x4001;
                    int target = tv == 1 ? mockCisTvdUs / 2 : times[tv];
                    boolean lock = mode >= 2 && tv != 0;
                    mem.store32(VID_STATE + 8, mode);
                    mem.store32(VID_STATE + 12, tv);
                    for (int freeze = 0; freeze <= 1; freeze++) {
                        mem.store32(VID_STATE + 0x10, freeze == 1 ? 9 : 0);
                        mem.store32(VID_STATE + 0x14, freeze);
                        mem.store32(VID_STATE + 0x18, 12345);
                        mem.store32(VID_STATE + 0x1C, 0x12345);
                        int applied = freeze == 1 ? 12345 : lock ? Math.min(target, mockCisTvdUs - 64) : ae;
                        int stop = freeze == 1 || lock ? 0x10556D32 : 0x10556CC0;
                        runUntil(emu, cpu, mem, LV_SHUTTER_CALC, LV_OBJ, 0, shr, 0, stop, 5000);
                        if (mem.load32(VID_STATE + 0x4C) != ae || mem.load32(VID_STATE + 0x50) != applied
                                || cpu.getReg(11) != (freeze == 1 || lock ? applied : 0x7D00)) {
                            throw new AssertionError("V2: wrong shutter mode=" + mode + " Tv=" + tv
                                    + " period=" + mockCisTvdUs + " freeze=" + freeze);
                        }
                        int expected = freeze == 1 ? 0x12345 : lock ? compensatedGain(gain, ae, applied) : gain;
                        checkMovieGain(emu, cpu, mem, gain, expected);
                        count++;
                    }
                }
            }
        }
        // Include absent timing samples, gain limits, long AE intervals and products wider than 32 bits.
        mem.store32(VID_STATE + 8, 2);
        mem.store32(VID_STATE + 12, 19);
        mem.store32(VID_STATE + 0x10, 0);
        mem.store32(VID_STATE + 0x14, 0);
        int ratios = 0;
        for (int gain : new int[]{0x2000, 0x4000, 0x23457, 0x80000, 0x100000}) {
            for (int ae : new int[]{0, 250, 251, 423, 3119, 40058, 65536, 262144, 1500000}) {
                for (int applied : new int[]{0, 250, 500, 1000, 20833, 41602}) {
                    mem.store32(VID_STATE + 0x4C, ae);
                    mem.store32(VID_STATE + 0x50, applied);
                    checkMovieGain(emu, cpu, mem, gain, compensatedGain(gain, ae, applied));
                    ratios++;
                }
            }
        }
        // The ISO row can override the mode's initial selection, including TAv's Auto ISO.
        for (int mode = 0; mode <= 3; mode++) {
            mem.store32(VID_STATE + 8, mode);
            for (int i = 0; i < MANUAL_GAINS.length; i++) {
                mem.store32(VID_STATE + 0x10, i + 1);
                checkMovieGain(emu, cpu, mem, 0x23457, MANUAL_GAINS[i]);
            }
        }
        System.out.printf("Video exposure: %d shutter, %d Auto ISO, %d manual ISO at both hooks [PASS]%n",
                count, ratios, 4 * MANUAL_GAINS.length);
    }

    private static void checkSplitBoundaries(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem)
            throws Exception {
        mem.store32(VID_STATE + 12, 19);
        mem.store32(VID_STATE + 0x10, 0);
        mem.store32(VID_STATE + 0x4C, 250);
        mem.store32(VID_STATE + 0x50, 250);
        for (int split : new int[]{28740, 41057, 45875, 65536, 131072}) {
            mem.store32(LV_OBJ + 0x42AC, split);
            mem.store32(VID_STATE + 8, 2);
            int limit = 8 * split - 1;
            for (int gain = limit - 1; gain <= limit + 2; gain++) {
                checkMovieGain(emu, cpu, mem, gain, Math.min(gain, limit));
            }
            // A frozen high gain follows the current ceiling. Stock P without an override passes through.
            mem.store32(VID_STATE + 8, 0);
            mem.store32(VID_STATE + 0x14, 1);
            mem.store32(VID_STATE + 0x1C, 0x100000);
            checkMovieGain(emu, cpu, mem, 0x2000, limit);
            mem.store32(VID_STATE + 0x14, 0);
            checkMovieGain(emu, cpu, mem, 0x100000, 0x100000);
        }
        mem.store32(LV_OBJ + 0x42AC, 0);
    }

    static int turnDialNative(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem,
                              int keyCode, int signedDelta) throws Exception {
        clearKeys(mem);
        int byteIdx = (keyCode == KEY_FDL) ? 9 : 10;
        K5EmuSupport.setDialDelta(mem, KEYOBJ_ADDR, byteIdx, signedDelta);
        int val = call(emu, cpu, mem, KEY_GET_VALUE, KEYOBJ_ADDR, keyCode, 0, 0);
        call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, keyCode, 0, 0);
        clearKeys(mem);
        call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, keyCode, 0, 0);
        return val;
    }

    static int tapKeyNative(FrEmulator emu, FrCPUState cpu, DebuggableMemory mem, int keyCode) throws Exception {
        return K5EmuSupport.tapKeyNative(mem, KEYOBJ_ADDR, 0x0D, keyCode,
                kc -> call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, kc, 0, 0));
    }

    static int loadLe32(DebuggableMemory mem, int addr) {
        return mem.loadUnsigned8(addr)
                | (mem.loadUnsigned8(addr + 1) << 8)
                | (mem.loadUnsigned8(addr + 2) << 16)
                | (mem.loadUnsigned8(addr + 3) << 24);
    }

    static int findAscii4(DebuggableMemory mem, int start, int len, String tag) {
        int b0 = tag.charAt(0), b1 = tag.charAt(1), b2 = tag.charAt(2), b3 = tag.charAt(3);
        for (int i = 0; i <= len - 4; i++) {
            int a = start + i;
            if (mem.loadUnsigned8(a) == b0
                    && mem.loadUnsigned8(a + 1) == b1
                    && mem.loadUnsigned8(a + 2) == b2
                    && mem.loadUnsigned8(a + 3) == b3) {
                return a;
            }
        }
        return -1;
    }

    static void saveFbPng(DebuggableMemory mem, Path outPng) throws Exception {
        ImageIO.write(K5EmuSupport.renderOsdFb(mem, FB_ADDR, FB_W, FB_H, 0, true), "png", outPng.toFile());
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: K5VideoModHarness <patched_fr80_dec.bin> [out_dir]");
            System.exit(2);
        }
        File image = new File(args[0]);
        K5PoolChecks.verify(image, true);
        Path outDir = args.length >= 2 ? Path.of(args[1]) : null;
        if (outDir != null) Files.createDirectories(outDir);

        DebuggableMemory mem = K5EmuSupport.loadFirmware(
                image,
                K5EmuSupport.FW_BASE,
                K5EmuSupport.rw(0x6A000000, 0x00018000),
                K5EmuSupport.rw(0xC0000000, 0x01000000),
                K5EmuSupport.rw(LCD_MMIO_BASE, 0x00001000));

        // ---------------------------------------------------------------------
        // Static In-Place & Cave Assertions on Pre-Patched FR80 Image
        // ---------------------------------------------------------------------
        int s117ShowHook = mem.load32(S117_SHOW_VTABLE_SITE);
        int s117HideHook = mem.load32(S117_HIDE_VTABLE_SITE);
        if (s117ShowHook < 0x107CF000 || s117ShowHook >= 0x107D2000
                || s117HideHook < 0x107CF000 || s117HideHook >= 0x107D2000) {
            throw new AssertionError("Screen 0x0117 vtable hooks not installed in 0x107CF000 cave");
        }
        // Auto-detect SD staging mode: consistently 2.0 MiB OR consistently stock 879 KiB
        boolean staging2M = mem.load32(0x1062BCE4) == 0xC026B546
                && mem.load32(0x1062C12E) == 0xC025B545
                && mem.load32(0x1062C150) == 0xC025B545
                && mem.load32(0x1062C18A) == 0xC026B546;
        boolean stagingStock = mem.load32(0x1062BCE4) == 0x9BD6BC00
                && mem.load32(0x1062C12E) == 0x9BD5BC00
                && mem.load32(0x1062C150) == 0x9BD5BC00
                && mem.load32(0x1062C18A) == 0x9BD6BC00;
        if (!staging2M && !stagingStock) {
            throw new AssertionError("Inconsistent SD write staging immediates (expected all 2.0 MiB or all 879 KiB)");
        }
        // Auto-detect chroma mode: consistently YUV 4:2:2 OR consistently stock YUV 4:2:0
        boolean is422 = mem.loadUnsigned16(0x1054AE58) == 0xC01C
                && mem.loadUnsigned16(0x1054DFA4) == 0xB01C
                && mem.loadUnsigned16(0x1054F8E2) == 0xC011
                && mem.loadUnsigned16(0x1054F9C6) == 0xB01C;
        boolean is420 = mem.loadUnsigned16(0x1054AE58) == 0xC02C
                && mem.loadUnsigned16(0x1054DFA4) == 0xB02C
                && mem.loadUnsigned16(0x1054F8E2) == 0xC021
                && mem.loadUnsigned16(0x1054F9C6) == 0xB02C;
        if (!is422 && !is420) {
            throw new AssertionError("Inconsistent chroma subsampling patches (expected all 4:2:2 or all 4:2:0)");
        }
        if (mem.loadUnsigned16(0x107C54F0) != 17578 || mem.loadUnsigned16(0x107C5562) != 1081) {
            throw new AssertionError("TimingMgr Row 11 24.0002 fps (VD=17578, VL=1081) missing");
        }
        // Verify dropped 48p sites remain untouched at stock values
        if (mem.load32(0x107C3338) != 0x10697800) {
            throw new AssertionError("CIS 0x11 route should remain stock (48p removed)");
        }
        if (mem.load32(0x107A2598) != 0x411A || mem.load32(0x107A25C0) != 0x411A) {
            throw new AssertionError("OpenDML AVI fps_enum=3 table entries should remain stock");
        }
        // Verify Flat-Log 4 KiB LUT monotonicity & dynamic range endpoints
        int prevLut = 0;
        for (int i = 0; i < 4096; i++) {
            int v = mem.loadUnsigned8(FLAT_LOG_LUT_VA + i);
            if (v < prevLut) {
                throw new AssertionError("Flat-Log LUT non-monotonic at " + i);
            }
            prevLut = v;
        }
        if (mem.loadUnsigned8(FLAT_LOG_LUT_VA) != 0
                || mem.loadUnsigned8(FLAT_LOG_LUT_VA + 256) < 25
                || mem.loadUnsigned8(FLAT_LOG_LUT_VA + 4095) != 255) {
            throw new AssertionError("Flat-Log LUT curve endpoints unexpected");
        }

        // Verify Screen 0x0117 constructor literally writes primary vptr 0x10759280
        // and that the wrong old hide slot 0x107592DC remains untouched stock (0x1023017E)!
        if (mem.load32(0x104083FC) != S117_PRIMARY_VTABLE) {
            throw new AssertionError("Screen 0x0117 ctor vptr mismatch vs 0x10759280");
        }
        if (mem.load32(0x107592DC) != 0x1023017E) {
            throw new AssertionError("Unrelated vtable slot 0x107592DC was unexpectedly modified");
        }
        // Set up OSD MMIO, Screen 0x0117 mock object, CCisDriver mock vtable, and dirty cold-boot SRAM
        mem.store16(LCD_OSD_WIDTH_REG, FB_W);
        mem.store16(LCD_OSD_HEIGHT_REG, FB_H);
        mem.store16(LCD_OSD_PITCH_REG, FB_W);
        mem.store32(LCD_OSD_ADDR_REG, 0);
        mem.store16(LCD_ALPHA_REG, 0);
        mem.store16(HDMI_ALPHA_REG, 0);
        mem.store32(OSD_CTX, 0);

        mem.store32(S117_OBJ + 0x00, S117_PRIMARY_VTABLE);
        mem.store8(S117_OBJ + 0x49, 0);
        mem.store32(S117_OBJ + 0x64, S117_ROOT_WIDGET);
        mem.store32(S117_OBJ + 0x90, 0x01170006);

        // Set up AVI param table for Mode 0 auto 1080p25->30p check (0x1048CD8C reads base + 0xEA + paramId)
        mem.store32(AVI_OBJ + 0x04, AVI_PARAM_WRAPPER);
        mem.store32(AVI_PARAM_WRAPPER + 0x10, AVI_PARAM_BASE);
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x010C, 0x38); // FullHD 1920x1080
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x0111, 1);    // Stale stock NVRAM 25fps

        // Cold-boot state: CameraParam singleton and UiController not yet initialized!
        mem.store32(CAM_PARAM_INIT_FLAG, 0);
        mem.store32(UI_CTRL_PTR_ADDR, 0);

        mem.store32(LV_OBJ + 0x84, CIS_OBJ);
        mem.store32(LV_OBJ + 0x3740, LV_FLAG_CELL);
        mem.store32(CIS_OBJ + 0x04, CIS_VTABLE);
        mem.store16(CIS_VTABLE + 0x90, 0);
        mem.store32(CIS_VTABLE + 0x94, TRAP_CIS_TVD);
        mem.store16(CIS_VTABLE + 0x98, 0);
        mem.store32(CIS_VTABLE + 0x9C, TRAP_CIS_TH);

        for (int i = 0; i < 0x100; i++) {
            mem.store8(FILMSIM_STATE + i, 0x00);
            mem.store8(VID_STATE + i, 0xA5); // dirty cold-boot SRAM!
        }
        for (int i = 0; i < 0x20; i += 4) mem.store32(STUB_COUNTERS + i, 0);
        clearKeys(mem);

        FrCPUState cpu = new FrCPUState();
        FrEmulator emu = K5EmuSupport.createEmulator(mem, cpu);

        // =====================================================================
        // V0: Cold-Boot Isolation, Still Mode Pass-Through, Playback Safety & FilmSim Coexistence
        // =====================================================================
        // 0a) True cold boot (CAM_PARAM_INIT_FLAG=0, UI_CTRL=0): MENU+Power-ON & driver hooks safe!
        runUntil(emu, cpu, mem, CIS_SET_LV_MODE, CIS_OBJ, 1, 0, 0, CIS_SET_LV_MODE_APPLY, 100);
        if (cpu.getReg(5) != 0x09 || mem.load32(VID_STATE) != 0xA5A5A5A5) {
            throw new AssertionError("V0: Read-only CIS driver hook modified cold-boot SRAM");
        }
        clearKeys(mem);
        pressKey(mem, KEY_MENU, true);
        int menuCold = call(emu, cpu, mem, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_MENU, 0, 0);
        clearKeys(mem);
        if (menuCold != 1 || mem.load32(VID_STATE) != 0xA5A5A5A5) {
            throw new AssertionError("V0: Cold-boot MENU+Power-ON check failed or dirtied SRAM");
        }

        // 0b) Still mode (dial != -MV): zero OSD writes, zero key swallowing
        setUiMovieLive(mem, false, true, LV_HOME_SCREEN_OBJ);
        fillFb(mem, 0x55);
        call(emu, cpu, mem, LCD_DMA_SET_OSD_ADDR, HW_DISP_OBJ, FB_ADDR, 0, 0);
        if (mem.load32(LCD_OSD_ADDR_REG) != (FB_ADDR & 0x3FFFFFF0) || countNotEqual(mem, 0x55) != 0) {
            throw new AssertionError("V0: Cold-boot Still/INFO OSD framebuffer was altered");
        }
        for (int kc : new int[]{KEY_ERASE, KEY_ISO, KEY_AEL}) {
            clearKeys(mem);
            pressKey(mem, kc, true);
            int p = call(emu, cpu, mem, KEY_IS_PRESSED, KEYOBJ_ADDR, kc, 0, 0);
            int r = call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, kc, 0, 0);
            clearKeys(mem);
            if (p != 1 || r != 1) {
                throw new AssertionError("V0: Key 0x" + Integer.toHexString(kc) + " swallowed outside -MV");
            }
        }
        // 0c) Playback / MENU while mode dial IS on -MV: LV stopped or active_screen != screen[0x1D]
        //     -> ERASE MUST pass through for Playback delete and -MV badge MUST NOT bleed!
        setUiMovieLive(mem, true, false, PLAYBACK_SCREEN_OBJ);
        fillFb(mem, 0x66);
        call(emu, cpu, mem, LCD_DMA_SET_OSD_ADDR, HW_DISP_OBJ, FB_ADDR, 0, 0);
        clearKeys(mem);
        pressKey(mem, KEY_ERASE, true);
        int eraseInPlayback = call(emu, cpu, mem, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        if (eraseInPlayback != 1 || countNotEqual(mem, 0x66) != 0) {
            throw new AssertionError("V0: video hijacked ERASE or bled OSD into Playback while dial=-MV");
        }
        // Even with LV still running, an overlay screen (e.g. INFO Control Panel / WB) must NOT bleed!
        setUiMovieLive(mem, true, true, PLAYBACK_SCREEN_OBJ);
        fillFb(mem, 0x77);
        call(emu, cpu, mem, LCD_DMA_SET_OSD_ADDR, HW_DISP_OBJ, FB_ADDR, 0, 0);
        if (countNotEqual(mem, 0x77) != 0) {
            throw new AssertionError("V0: video bled OSD onto non-0x1D overlay screen while dial=-MV");
        }
        // 0d) Coexistence with FilmSim Screen 0x0113 ("CISC" @ 0x6A017070) while dial is in -MV:
        setUiMovieLive(mem, true, true, LV_HOME_SCREEN_OBJ);
        mem.store32(FILMSIM_STATE + 0x70, CISC_MAGIC);
        clearKeys(mem);
        pressKey(mem, KEY_ERASE, true);
        int eraseDuringCisc = call(emu, cpu, mem, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_ERASE, 0, 0);
        clearKeys(mem);
        mem.store32(FILMSIM_STATE + 0x70, 0);
        if (eraseDuringCisc != 1) {
            throw new AssertionError("V0: video intercepted ERASE while FilmSim Screen 0x0113 was open");
        }

        // 0e) Mode 0 stale NVRAM 1080p30 -> 25p self-heal when --unlock-1080p30 is NOT active,
        //     while keeping 720p30 (2), 1080p25 (1), and 1080p24 (0) untouched!
        mem.store32(VID_STATE + 0x04, 0);
        boolean unlock30 = mem.loadUnsigned16(0x1040AC34) == 0xA82C;
        int exp1080p30 = unlock30 ? 2 : 1;
        mockCamParam010C = 0x38;
        mockCamParam0111 = 2; // stale 30p in NVRAM
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x010C, 0x38);
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x0111, 2);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0111, 0, 0) != exp1080p30) {
            throw new AssertionError("V0: Mode 0 1080p+30p cam_param mismatch (unlock30=" + unlock30 + ")");
        }
        if (call(emu, cpu, mem, AVI_GET_FPS_ENUM, AVI_OBJ, 0, 0, 0) != exp1080p30) {
            throw new AssertionError("V0: Mode 0 1080p+30p AVI fps_enum mismatch (unlock30=" + unlock30 + ")");
        }
        mockCamParam010C = 0x26; // 720p30 stays 30p
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x010C, 0x26);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0111, 0, 0) != 2
                || call(emu, cpu, mem, AVI_GET_FPS_ENUM, AVI_OBJ, 0, 0, 0) != 2) {
            throw new AssertionError("V0: Mode 0 wrongly altered 720p30 fps");
        }
        mockCamParam010C = 0x38;
        mockCamParam0111 = 1; // 1080p25 stays 25p
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x010C, 0x38);
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x0111, 1);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0111, 0, 0) != 1
                || call(emu, cpu, mem, AVI_GET_FPS_ENUM, AVI_OBJ, 0, 0, 0) != 1) {
            throw new AssertionError("V0: Mode 0 wrongly altered 1080p25 fps");
        }
        mockCamParam0111 = 0; // 1080p24 stays 24p
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x0111, 0);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0111, 0, 0) != 0
                || call(emu, cpu, mem, AVI_GET_FPS_ENUM, AVI_OBJ, 0, 0, 0) != 0) {
            throw new AssertionError("V0: Mode 0 wrongly altered 1080p24 fps");
        }
        mockCamParam0111 = 1;
        mem.store8(AVI_PARAM_BASE + 0x3B4 + 0xEA + 0x0111, 1);
        setUiMovieLive(mem, false, false, 0);

        // V1-PAR: Verify Slot 6 (LV 0x10) anisotropic 3:2 pixel aspect hook @ 0x1054DF3C
        int[] parModes = {0x10, 0x04, 0x02};
        for (int lm : parModes) {
            mem.store32(LV_OBJ + 0x3770, lm);
            mem.store16(LV_OBJ + 0x176, 0);
            mem.store16(LV_OBJ + 0x178, 0);
            cpu.clear();
            cpu.pc = 0x1054DF3C;
            cpu.setReg(0, LV_OBJ + 0x16C);
            cpu.setReg(12, lm);
            cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
            int guard = 0;
            while (cpu.pc != 0x1054DF48 && guard++ < 200) {
                emu.onClockTick();
            }
            int expPitchV = (lm == 0x10) ? 0x0180 : 0x0100;
            if (mem.loadUnsigned16(LV_OBJ + 0x176) != 0x0100
                    || mem.loadUnsigned16(LV_OBJ + 0x178) != expPitchV) {
                throw new AssertionError(String.format(
                        "V1-PAR: lv_mode=0x%02X got +0x176=0x%X +0x178=0x%X (exp 0x100/0x%X)",
                        lm, mem.loadUnsigned16(LV_OBJ + 0x176),
                        mem.loadUnsigned16(LV_OBJ + 0x178), expPitchV));
            }
        }

        // =====================================================================
        // V1: All 3 Custom High-IQ Video Modes, YUV Planes & OpenDML AVI
        // =====================================================================
        // Columns: {mode, lvId, cisId, outW, outH, bufH, cropFlag, target3Star, fpsInt, aviFpsEnum, uspf}
        int[][] modeSpecs = {
            {1, 0x10, 0x15, 1920, 1080, 1088, 1, 262144, 24, 0, 41666},
            {2, 0x02, 0x09, 1616, 1072, 1072, 0, 421888, 24, 0, 41666},
            {3, 0x10, 0x15, 2176,  912,  912, 0, 430080, 24, 0, 41666},
        };
        for (int[] sp : modeSpecs) {
            int mode = sp[0], expLv = sp[1], expCis = sp[2], expW = sp[3], expH = sp[4];
            int expBufH = sp[5], expCrop = sp[6], expBytes = sp[7], expFps = sp[8];
            int expAviEnum = sp[9], expUspf = sp[10];

            mem.store32(VID_STATE + 0x04, mode);

            // 1) Still res_enum=0x01 (stock table entry 0x104FFA18 -> 4320x2880) & Still LV (R6=0) untouched!
            call(emu, cpu, mem, RES_ENUM_TO_WH, 0, 0x01, WH_OUT, WH_OUT + 2);
            if (mem.loadUnsigned16(WH_OUT) != 4320 || mem.loadUnsigned16(WH_OUT + 2) != 2880) {
                throw new AssertionError("V1: Still 16MP resolution altered in mode " + mode);
            }
            runUntil(emu, cpu, mem, LV_CIS_CONFIG_LOOKUP, LV_OBJ, 0, 0, 0, LV_CIS_LOOKUP_STOCK_LV, 10_000);

            // 2) Movie LV slot routing (R6=1) & CCisDriver::set_lv_mode sensor timing routing
            runUntil(emu, cpu, mem, LV_CIS_CONFIG_LOOKUP, LV_OBJ, 0, 1, 0, LV_CIS_LOOKUP_DONE, 10_000);
            if (cpu.getReg(8) != expLv) {
                throw new AssertionError(String.format("V1 mode %d LV id: got 0x%X exp 0x%X",
                        mode, cpu.getReg(8), expLv));
            }
            runUntil(emu, cpu, mem, CIS_SET_LV_MODE, CIS_OBJ, expLv, 0, 0, CIS_SET_LV_MODE_APPLY, 10_000);
            if (cpu.getReg(5) != expCis) {
                throw new AssertionError(String.format("V1 mode %d CIS id: got 0x%X exp 0x%X",
                        mode, cpu.getReg(5), expCis));
            }

            // 3) Width, MCU buffer height, resizer active height, & SOF0 1088->1080 crop gate
            int gotW = call(emu, cpu, mem, LV_GET_OUT_W, LV_OBJ, 1, 0, 0);
            int gotBufH = call(emu, cpu, mem, LV_GET_OUT_H, LV_OBJ, 1, 0, 0);
            if (gotW != expW || gotBufH != expBufH) {
                throw new AssertionError(String.format("V1 mode %d out/buf WH: got %dx%d exp %dx%d",
                        mode, gotW, gotBufH, expW, expBufH));
            }
            int frameR14 = STACK_TOP - 0x40;
            cpu.clear();
            cpu.pc = RESIZE_ACTIVE_H_SITE;
            cpu.setReg(4, gotBufH);
            cpu.setReg(14, frameR14);
            cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
            while (cpu.pc != RESIZE_ACTIVE_H_END) emu.onClockTick();
            if (mem.load32(frameR14 - 0x14) != expH) {
                throw new AssertionError("V1 mode " + mode + " resize active H mismatch");
            }
            runUntil(emu, cpu, mem, JPEG_CROP_H_SITE, 0, 0, 0, 0, JPEG_CROP_H_END, 10_000);
            if (cpu.getReg(1) != expCrop) {
                throw new AssertionError("V1 mode " + mode + " JPEG crop flag mismatch");
            }

            // 4) YUV 4:2:0 / 4:2:2 encoder planar buffer setup (must fit <= 0x3FC000 = 4,177,920 B!)
            //    movie_setup_enc_planes(lv_obj, base, cookie, res_idx) -> lv+0x3724/28/2C (Y/Cb/Cr),
            //    lv+0x3730/32 (W/bufH), lv+0x3734 (stride)
            int planeBase = 0xC0400000;
            call(emu, cpu, mem, MOVIE_SETUP_ENC_PLANES, LV_OBJ, planeBase, 0, 1);
            int yAddr = mem.load32(LV_OBJ + 0x3724);
            int cbAddr = mem.load32(LV_OBJ + 0x3728);
            int crAddr = mem.load32(LV_OBJ + 0x372C);
            int encW = mem.loadUnsigned16(LV_OBJ + 0x3730);
            int encH = mem.loadUnsigned16(LV_OBJ + 0x3732);
            int lumaBytes = expW * expBufH;
            int totalYuv = is422 ? (lumaBytes * 2) : ((lumaBytes * 3) / 2);
            int expCrOff = is422 ? (lumaBytes / 2) : (lumaBytes / 4);
            if (yAddr != planeBase
                    || encW != expW || encH != expBufH
                    || cbAddr != planeBase + lumaBytes
                    || crAddr != planeBase + lumaBytes + expCrOff
                    || totalYuv > 0x3FC000) {
                throw new AssertionError(String.format(
                        "V1 mode %d YUV %s planes invalid: %dx%d Y=0x%X Cb=0x%X Cr=0x%X total=%d",
                        mode, is422 ? "4:2:2" : "4:2:0", encW, encH, yAddr, cbAddr, crAddr, totalYuv));
            }

            // 5) res_enum_to_wh(0x38), M-JPEG target byte budget (3/2/1-star), fps_int, & AVI fps enum
            call(emu, cpu, mem, RES_ENUM_TO_WH, 0, 0x38, WH_OUT, WH_OUT + 2);
            if (mem.loadUnsigned16(WH_OUT) != expW || mem.loadUnsigned16(WH_OUT + 2) != expH) {
                throw new AssertionError("V1 mode " + mode + " movie res_enum_to_wh mismatch");
            }
            int b3 = call(emu, cpu, mem, MOVIE_CALC_TARGET_BYTES, 0, 0, 0x38, 0);
            int b2 = call(emu, cpu, mem, MOVIE_CALC_TARGET_BYTES, 0, 1, 0x38, 0);
            int b1 = call(emu, cpu, mem, MOVIE_CALC_TARGET_BYTES, 0, 2, 0x38, 0);
            if (b3 != expBytes || b2 != (expBytes * 3) / 4 || b1 != (expBytes * 17) / 32) {
                throw new AssertionError("V1 mode " + mode + " bitrate target scaling mismatch");
            }
            cpu.clear();
            cpu.pc = START_MOVIE_FPS_SITE;
            cpu.setReg(0, 30);
            cpu.setReg(10, expBytes);
            cpu.setReg(14, frameR14);
            cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
            while (cpu.pc != START_MOVIE_FPS_END) emu.onClockTick();
            if (mem.load32(frameR14 - 0x10) != expFps) {
                throw new AssertionError("V1 mode " + mode + " start_movie fps_int mismatch");
            }
            // If opt-in --video-diag is enabled, verify VSYNC/ENC counter lifecycle once
            if (mode == 1 && mem.load32(VID_STATE + 0xC0) == 1) {
                if (mem.load32(VID_STATE + 0xC4) != 0 || mem.load32(VID_STATE + 0xC8) != 0) {
                    throw new AssertionError("DIAG counters not zeroed on start_movie");
                }
                cpu.clear();
                cpu.pc = RESIZE_ACTIVE_H_SITE;
                cpu.setReg(4, gotBufH);
                cpu.setReg(14, frameR14);
                cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
                while (cpu.pc != RESIZE_ACTIVE_H_END) emu.onClockTick();
                if (mem.load32(VID_STATE + 0xC8) != 1 || mem.load32(frameR14 - 0x14) != expH) {
                    throw new AssertionError("DIAG enc counter or active height mismatch");
                }
                mem.store16(LV_OBJ + 0x3572, 2);
                mem.store32(LV_OBJ + 0x3588 + 8, 0x4000);
                cpu.clear();
                cpu.pc = LV_VSYNC_GAIN_SITE;
                cpu.setReg(8, LV_OBJ);
                cpu.setReg(13, 0x3572);
                cpu.setReg(0, 0x3588);
                cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
                while (cpu.pc != LV_VSYNC_GAIN_END) {
                    if (handleTraps(cpu, mem)) continue;
                    emu.onClockTick();
                }
                if (mem.load32(VID_STATE + 0xC4) != 1) {
                    throw new AssertionError("DIAG vsync counter did not increment");
                }
                cpu.clear();
                cpu.pc = STOP_DONE_ROLLOVER_SITE;
                cpu.setReg(8, 0xC0001000);
                cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
                while (cpu.pc != STOP_DONE_ROLLOVER_END) {
                    if (handleTraps(cpu, mem)) continue;
                    emu.onClockTick();
                }
                if (mem.load32(VID_STATE + 0xC0) != 0) {
                    throw new AssertionError("DIAG rec_active did not freeze on stop");
                }
                // Extra resize tick after stop must NOT increment frozen counter
                cpu.clear();
                cpu.pc = RESIZE_ACTIVE_H_SITE;
                cpu.setReg(4, gotBufH);
                cpu.setReg(14, frameR14);
                cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
                while (cpu.pc != RESIZE_ACTIVE_H_END) emu.onClockTick();
                if (mem.load32(VID_STATE + 0xC8) != 1) {
                    throw new AssertionError("DIAG enc counter moved after stop freeze");
                }
            }
            int gotAviEnum = call(emu, cpu, mem, AVI_GET_FPS_ENUM, AVI_OBJ, 0, 0, 0);
            if (gotAviEnum != expAviEnum) {
                throw new AssertionError("V1 mode " + mode + " avi_get_fps_enum mismatch");
            }

            // 5b) Screen 0x1D LiveView aspect framing & Rear LCD composition grid:
            //     Mode 2 (3x3 Open-Gate) returns 0x01 -> full 3:2 480px LCD + R1=0 3:2 grid;
            //     Modes 1, 3 return 0x38 -> 16:9 base framing + R1=1 16:9 grid.
            int uiRes = call(emu, cpu, mem, CAM_PARAM_GET_MOVIE_RES, CAM_PARAM_MGR, 0, 0, 0);
            int expUiRes = (mode == 2) ? 0x01 : 0x38;
            if (uiRes != expUiRes) {
                throw new AssertionError("V1 mode " + mode + " cam_param_get_movie_res UI mismatch: " + uiRes);
            }
            runUntil(emu, cpu, mem, LV_GRID_3_2_SITE, uiRes, 0, 0, 0, LV_GRID_3_2_END, 1_000);
            int expGrid = (mode == 2) ? 0 : 1;
            if (cpu.getReg(1) != expGrid) {
                throw new AssertionError("V1 mode " + mode + " Rear LCD grid aspect mismatch: " + cpu.getReg(1));
            }

            // 6) Real OpenDML AVI RIFF header build: BOTH Sound=ON (0x106282FE) & Sound=OFF (0x106289BA)
            mem.store32(AVI_CFG_PTR, AVI_CFG);
            mem.store32(AVI_CFG_PTR + 4, AVI_CFG + 0x40);
            mem.store32(AVI_CFG + 0x00, 1920);
            mem.store32(AVI_CFG + 0x04, 1080);
            mem.store32(AVI_CFG + 0x08, 1);
            mem.store32(AVI_CFG + 0x44, 48000);
            mem.store16(AVI_CFG + 0x4A, 2);
            for (int entry : new int[]{AVI_BUILD_ODML_ON, AVI_BUILD_ODML_OFF}) {
                for (int i = 0; i < 0x1200; i += 4) mem.store32(AVI_OBJ + i, 0);
                call(emu, cpu, mem, entry, AVI_OBJ, AVI_CFG_PTR, 0, 0);
                int avihPos = findAscii4(mem, AVI_OBJ, 0x1000, "avih");
                int strfPos = findAscii4(mem, AVI_OBJ, 0x1000, "strf");
                if (avihPos == -1 || strfPos == -1) {
                    throw new AssertionError(String.format(
                            "V1 mode %d AVI avih/strf chunk missing for 0x%08X", mode, entry));
                }
                int hdrUspf = loadLe32(mem, avihPos + 8);
                int hdrW = loadLe32(mem, avihPos + 8 + 32);
                int hdrH = loadLe32(mem, avihPos + 8 + 36);
                int biW = loadLe32(mem, strfPos + 12);
                int biH = loadLe32(mem, strfPos + 16);
                if (hdrUspf != expUspf || hdrW != expW || hdrH != expH || biW != expW || biH != expH) {
                    throw new AssertionError(String.format(
                            "V1 mode %d AVI header mismatch (0x%08X): uspf=%d avih=%dx%d strf=%dx%d",
                            mode, entry, hdrUspf, hdrW, hdrH, biW, biH));
                }
            }
        }

        // Verify LV 0x10 16:9 LiveView framing hooks coexist cleanly with bugfix W3B-B1 (LV=1 & LV=3)
        for (int[] tc : new int[][]{{0x10, 0x1054AF30}, {0x01, 0x1054AF30}, {0x03, 0x1054AF92}}) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x1054AF20;
            cpu.setReg(4, LV_OBJ);
            cpu.setReg(1, 7);
            long st = 0;
            while (cpu.pc != 0x1054AF30 && cpu.pc != 0x1054AF92 && st < 200) {
                emu.onClockTick();
                st++;
            }
            if (cpu.pc != tc[1]) {
                throw new AssertionError("V1 LV 16:9 AF20 framing failed for LV=0x"
                        + Integer.toHexString(tc[0]));
            }
        }
        for (int[] tc : new int[][]{{0x10, 0x195}, {0x01, 0x195}, {0x03, 0x1E0}}) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            runUntil(emu, cpu, mem, 0x1054AFE0, LV_OBJ, 0, 0, 0, 0x1054B00A, 200);
            if (cpu.getReg(0) != tc[1]) {
                throw new AssertionError("V1 LV 16:9 AFE0 height failed for LV=0x"
                        + Integer.toHexString(tc[0]));
            }
        }

        for (int[] tc : new int[][]{{0x10, 0x195, 0x25}, {0x01, 0x195, 0x25}, {0x03, 0x1E0, 0x00}}) {
            mem.store32(LV_OBJ + 0x3770, tc[0]);
            cpu.clear();
            cpu.pc = 0x10555270;
            cpu.setReg(8, LV_OBJ);
            cpu.setReg(6, LV_OBJ + 0x100);
            long st = 0;
            while (cpu.pc != 0x10555294 && st < 200) {
                emu.onClockTick();
                st++;
            }
            if (cpu.pc != 0x10555294 || cpu.getReg(3) != tc[1] || cpu.getReg(4) != tc[2]) {
                throw new AssertionError(String.format("V1 LV 16:9 5270 LCD framing failed LV=0x%X: R3=0x%X R4=0x%X",
                        tc[0], cpu.getReg(3), cpu.getReg(4)));
            }
        }

        // Verify Mode 2 (3x3 Open-Gate) Rear LCD full 3:2 LiveView height (0x1A8 = 424 px vs 0x168 = 360 px)
        // and zero 64-row YUV top-letterbox DMA shift (0x1054DC80 -> 0x1054DCDA with live R0/R3/R4/R5 intact)!
        for (int[] tc : new int[][]{{2, 0x1A8, LV_LETTERBOX_SHIFT_SKIP}, {1, 0x168, LV_LETTERBOX_SHIFT_MOVIE},
                {3, 0x168, LV_LETTERBOX_SHIFT_MOVIE}, {0, 0x168, LV_LETTERBOX_SHIFT_MOVIE}}) {
            mem.store32(VID_STATE + 0x04, tc[0]);
            int sp = STACK_TOP - 0x60;
            mem.store32(sp, 1); // arg4 = movie_res_idx = 1 (1080p 16:9 in NVRAM)
            cpu.clear();
            cpu.pc = LV_GET_DISP_HEIGHT;
            cpu.setReg(4, LV_OBJ);
            cpu.setReg(5, 0); // disp_type = 0 (Rear LCD 640x480)
            cpu.setReg(6, 0); // is_zoom = 0
            cpu.setReg(7, 1); // is_movie = 1
            cpu.setReg(FrCPUState.SP, sp);
            cpu.setReg(FrCPUState.RP, RET_SENTINEL);
            long st = 0;
            while (cpu.pc != RET_SENTINEL && st < 500) {
                emu.onClockTick();
                st++;
            }
            if (cpu.pc != RET_SENTINEL || cpu.getReg(4) != tc[1]) {
                throw new AssertionError(String.format("V1 lv_get_disp_height failed mode=%d: got=0x%X exp=0x%X",
                        tc[0], cpu.getReg(4), tc[1]));
            }
            // Test 0x1054DC80 letterbox shift gate
            int fp = STACK_TOP - 0x200;
            mem.store8(fp + 0x1F, 1); // is_movie = 1
            cpu.clear();
            cpu.pc = LV_LETTERBOX_SHIFT_SITE;
            cpu.setReg(0, 0x1234);
            cpu.setReg(3, 0x56);
            cpu.setReg(4, 0x789A);
            cpu.setReg(5, 0xBCDE);
            cpu.setReg(14, fp);
            cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
            st = 0;
            while (cpu.pc != LV_LETTERBOX_SHIFT_MOVIE && cpu.pc != LV_LETTERBOX_SHIFT_SKIP && st < 200) {
                emu.onClockTick();
                st++;
            }
            if (cpu.pc != tc[2] || cpu.getReg(0) != 0x1234 || cpu.getReg(3) != 0x56
                    || cpu.getReg(4) != 0x789A || cpu.getReg(5) != 0xBCDE || cpu.getReg(6) != 0) {
                throw new AssertionError(String.format("V1 LV letterbox shift hook failed mode=%d: pc=0x%X",
                        tc[0], cpu.pc));
            }
        }

        // =====================================================================
        // V2: 3-Axis Exposure Lock (P, Av, Cinema TAv, Manual M) & AE-L Freeze
        // =====================================================================
        setUiMovieLive(mem, true, true, LV_HOME_SCREEN_OBJ);
        mockCamParam010F = 0; // stock Movie Aperture Control = Auto (0)

        // 1) Auto P (exp_mode=0) -> cam_param_get(0x010F)=0; Av/TAv/M (1..3) -> 1 (Fixed)
        mem.store32(VID_STATE + 0x08, 0);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x010F, 0, 0) != 0) {
            throw new AssertionError("V2: Auto P altered cam_param 0x010F");
        }
        for (int em = 1; em <= 3; em++) {
            mem.store32(VID_STATE + 0x08, em);
            if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x010F, 0, 0) != 1) {
                throw new AssertionError("V2: exp_mode=" + em + " did not lock cam_param 0x010F=1");
            }
        }

        checkMovieExposure(emu, cpu, mem);
        checkSplitBoundaries(emu, cpu, mem);

        // 2) Continue past the override into the stock SVR/SHR conversion at all three rates.
        mem.store32(VID_STATE + 0x08, 2);
        mem.store32(VID_STATE + 0x0C, 1);
        mem.store32(VID_STATE + 0x10, 0);
        mem.store32(VID_STATE + 0x14, 0);
        for (int[] t : new int[][]{{41666, 38518, 42, 541}, {40000, 20000, 100, 1000},
                                   {33333, 22222, 100, 750}}) {
            mockCisTvdUs = t[0];
            mockCisThNs = t[1];
            runUntil(emu, cpu, mem, LV_SHUTTER_CALC, LV_OBJ, 0, t[2], 0, LV_SHUTTER_AFTER_DIV, 50_000);
            if (mem.load32(VID_STATE + 0x50) != t[0] / 2 || cpu.getReg(9) != 0
                    || Math.abs(cpu.getReg(10) - t[3]) > 2) {
                throw new AssertionError("V2: 180-degree shutter failed: period=" + t[0]
                        + " us=" + mem.load32(VID_STATE + 0x50) + " SHR=" + cpu.getReg(10));
            }
        }

        // 3) Cinema TAv: 40058 us at ISO 200, locked at 10000 us. Expect floor(16384 * 40058 / 10000).
        mockCisTvdUs = 41666;
        mockCisThNs = 38518;
        mem.store32(VID_STATE + 0x0C, 9);
        runUntil(emu, cpu, mem, LV_SHUTTER_CALC, LV_OBJ, 0, 41, 0, LV_SHUTTER_AFTER_DIV, 50_000);
        checkMovieGain(emu, cpu, mem, 0x4000, 65631);

        // 4) Manual M (exp_mode=3, tv_idx=11 -> 1/180s = 5556 us, iso_idx=9 -> ISO 1600 = 0x20000)
        mem.store32(VID_STATE + 0x08, 3);
        mem.store32(VID_STATE + 0x0C, 11);
        mem.store32(VID_STATE + 0x10, 9);
        runUntil(emu, cpu, mem, LV_SHUTTER_CALC, LV_OBJ, 0, 500, 0, LV_SHUTTER_AFTER_DIV, 50_000);
        if (mem.load32(VID_STATE + 0x50) != 5556) throw new AssertionError("V2: Manual M Tv lock failed");
        checkMovieGain(emu, cpu, mem, 0x2000, 0x20000);
        checkMovieGain(emu, cpu, mem, 0x4000, 0x20000);

        // Standby -MV LV gate (R0 == 0): when Manual M / TAv / AE-L active, applies 0x400 unity
        // scale and enters LV_GAIN_COMMIT_SITE (0x10551A6E); in Auto P or Still LV, skips to 0x10551B8E.
        lastCisScale = -1;
        cpu.clear();
        cpu.pc = LV_STANDBY_AE_GATE_SITE;
        cpu.setReg(0, 0);
        cpu.setReg(8, LV_OBJ);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x40);
        while (cpu.pc != LV_GAIN_COMMIT_SITE && cpu.pc != LV_STANDBY_AE_SKIP) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (cpu.pc != LV_GAIN_COMMIT_SITE || lastCisScale != 0x0400) {
            throw new AssertionError("V2: Standby -MV LV gate did not enforce WYSIWYG gain & 0x400 scale");
        }
        setUiMovieLive(mem, false, true, LV_HOME_SCREEN_OBJ); // Still LV -> must skip!
        lastCisScale = -1;
        cpu.clear();
        cpu.pc = LV_STANDBY_AE_GATE_SITE;
        cpu.setReg(0, 0);
        cpu.setReg(8, LV_OBJ);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x40);
        while (cpu.pc != LV_GAIN_COMMIT_SITE && cpu.pc != LV_STANDBY_AE_SKIP) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (cpu.pc != LV_STANDBY_AE_SKIP || lastCisScale != -1) {
            throw new AssertionError("V2: Standby LV gate altered Still LiveView");
        }
        setUiMovieLive(mem, true, true, LV_HOME_SCREEN_OBJ);

        // 5) Live -MV AE-L (0x15) zero-jump freeze & unfreeze
        int aelSwallowed = tapKeyNative(emu, cpu, mem, KEY_AEL);
        if (aelSwallowed != 0 || mem.load32(VID_STATE + 0x14) != 1
                || mem.load32(VID_STATE + 0x18) != 5556
                || mem.load32(VID_STATE + 0x1C) != 0x20000) {
            throw new AssertionError("V2: Live AE-L freeze snapshot failed");
        }
        // Change user Tv/ISO while AE-L is frozen -> applied shutter & gain MUST remain frozen!
        mem.store32(VID_STATE + 0x0C, 2);
        mem.store32(VID_STATE + 0x10, 1);
        runUntil(emu, cpu, mem, LV_SHUTTER_CALC, LV_OBJ, 0, 100, 0, LV_SHUTTER_AFTER_DIV, 50_000);
        if (mem.load32(VID_STATE + 0x50) != 5556) throw new AssertionError("V2: AE-L shutter drifted");
        checkMovieGain(emu, cpu, mem, 0x4000, 0x20000);
        tapKeyNative(emu, cpu, mem, KEY_AEL);
        if (mem.load32(VID_STATE + 0x14) != 0) {
            throw new AssertionError("V2: Second AE-L press failed to unfreeze");
        }

        // =====================================================================
        // V3: Screen 0x0117 (FilmSim-style ERASE modal Movie 2/2), -MV Shortcuts & Extras
        // =====================================================================
        setUiMovieLive(mem, false, false, S117_OBJ);
        fillFb(mem, 0);
        // Prime cached OSD framebuffer handle once (as prior screens do before onShow),
        // then verify video_s117_enter_hook IMMEDIATELY stamps "[ERS:...]" on initial onShow!
        call(emu, cpu, mem, LCD_DMA_SET_OSD_ADDR, HW_DISP_OBJ, FB_ADDR, 0, 0);
        mem.store32(S117_OBJ + 0x90, 0x01170006);
        call(emu, cpu, mem, s117ShowHook, S117_OBJ, 0, 0, 0);
        if (mem.load32(VID_STATE + 0x30) != S117_MAGIC || mem.load32(VID_STATE + 0x38) != 0) {
            throw new AssertionError("V3: Screen 0x0117 onShow did not arm S117 on Movie 1/2");
        }
        if (countNonZeroPixels(mem, 0, 48, 200, FB_W) < 400) {
            throw new AssertionError("V3: Movie 1/2 top-right ERASE hint not stamped immediately on onShow");
        }

        // Verify stock 4WD/4WU pass through untouched on Movie 1/2 (no fragile wrap hijack!)
        mem.store32(S117_OBJ + 0x90, 0x01170055);
        int p1DownRet = tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (p1DownRet != 1 || mem.load32(VID_STATE + 0x38) != 0) {
            throw new AssertionError("V3: 4WD on Movie 1/2 should remain 100% stock");
        }
        // Verify ERASE is ignored when a stock sub-dropdown (e.g. 0x01170014) is open!
        mem.store32(S117_OBJ + 0x90, 0x01170014);
        int ddEraseRet = tapKeyNative(emu, cpu, mem, KEY_ERASE);
        if (ddEraseRet != 1 || mem.load32(VID_STATE + 0x38) != 0) {
            throw new AssertionError("V3: ERASE wrongly opened Movie 2/2 while sub-dropdown was open");
        }

        // Open Movie 2/2 via single-button ERASE on main Movie 1/2 row (0x01170006)
        mem.store32(S117_OBJ + 0x90, 0x01170006);
        int eraseOpenRet = tapKeyNative(emu, cpu, mem, KEY_ERASE);
        if (eraseOpenRet != 0 || mem.load32(VID_STATE + 0x38) != 1 || mem.load32(VID_STATE + 0x3C) != 0) {
            throw new AssertionError("V3: ERASE on Movie 1/2 failed to open Movie 2/2");
        }
        // Inside Movie 2/2, 4WU at Row 0 wraps cleanly to Row 6 (and 4WD wraps back to Row 0)
        tapKeyNative(emu, cpu, mem, KEY_4WU);
        if (mem.load32(VID_STATE + 0x38) != 1 || mem.load32(VID_STATE + 0x3C) != 6) {
            throw new AssertionError("V3: 4WU at Row 0 did not wrap to Row 6 inside Movie 2/2");
        }
        tapKeyNative(emu, cpu, mem, KEY_4WD);
        if (mem.load32(VID_STATE + 0x38) != 1 || mem.load32(VID_STATE + 0x3C) != 0) {
            throw new AssertionError("V3: 4WD at Row 6 did not wrap to Row 0 inside Movie 2/2");
        }
        int p2Pixels = countNonZeroPixels(mem, 0, FB_H, 0, FB_W);
        if (p2Pixels < 250_000
                || mem.loadUnsigned8(FB_ADDR + 10) != 0x2E
                || mem.loadUnsigned8(FB_ADDR + 200 * FB_W + (FB_W - 1)) != 0x7F
                || mem.loadUnsigned8(FB_ADDR + (FB_H - 1) * FB_W + 10) != 0x2E) {
            throw new AssertionError("V3: Full-screen 720x480 Movie 2/2 render failed: px=" + p2Pixels);
        }
        if (outDir != null) {
            saveFbPng(mem, outDir.resolve("movie_page2_720x480.png"));
        }

        // Row 0 (Mode): reset via GREEN -> 0, then RDL x3 -> Mode 3 (2.39:1 Wide)
        tapKeyNative(emu, cpu, mem, KEY_GREEN);
        if (mem.load32(VID_STATE + 0x04) != 0) throw new AssertionError("V3: GREEN reset on Row 0 failed");
        for (int i = 0; i < 3; i++) tapKeyNative(emu, cpu, mem, KEY_RDL);
        if (mem.load32(VID_STATE + 0x04) != 3) throw new AssertionError("V3: RDL step to Mode 3 failed");

        // Close Movie 2/2 -> Movie 1/2 via OK: verify widget_invalidate_all + ui_screen_request_redraw
        // + same-tick key_is_falling swallow_grace!
        int invBefore = mem.load32(STUB_COUNTERS);
        int redBefore = mem.load32(STUB_COUNTERS + 4);
        clearKeys(mem);
        pressKey(mem, KEY_OK, true);
        int okRise = call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        int okFallSameTick = call(emu, cpu, mem, KEY_IS_FALLING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        clearKeys(mem);
        call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, KEY_OK, 0, 0);
        if (okRise != 0 || okFallSameTick != 0
                || mem.load32(VID_STATE + 0x38) != 0
                || mem.load32(STUB_COUNTERS) != invBefore + 1
                || mem.load32(STUB_COUNTERS + 4) != redBefore + 1) {
            throw new AssertionError("V3: Closing Movie 2/2 via OK failed redraw/grace checks");
        }
        // Exit Screen 0x0117 via real onHide (0x107592FC -> 0x1022FF60)
        call(emu, cpu, mem, s117HideHook, S117_OBJ, 0, 0, 0);
        if (mem.load32(VID_STATE + 0x30) != 0) {
            throw new AssertionError("V3: Screen 0x0117 onHide did not clear S117 sentinel");
        }

        // Live -MV woken ISO (0x21) + ERASE (0x26) shutter via Front Dial ONLY (signed left/right),
        // leaving Rear Dial (0x2B) 100% unswallowed & dedicated to Aperture!
        setUiMovieLive(mem, true, true, LV_HOME_SCREEN_OBJ);
        mem.store32(VID_STATE + 0x08, 0); // Auto P
        mem.store32(VID_STATE + 0x0C, 1); // 180d Sync
        mem.store32(VID_STATE + 0x10, 0); // ISO AUTO
        tapKeyNative(emu, cpu, mem, KEY_ISO);
        if (mem.load32(VID_STATE + 0x40) != 1) throw new AssertionError("V3: -MV ISO button did not arm tune_axis=1");
        int fdlSwallowedR1 = turnDialNative(emu, cpu, mem, KEY_FDL, +1); // Right -> AUTO(0) -> 100(1)
        int fdlSwallowedR2 = turnDialNative(emu, cpu, mem, KEY_FDL, +2); // Right -> 100(1) -> 140(2)
        int fdlSwallowedL1 = turnDialNative(emu, cpu, mem, KEY_FDL, -1); // Left  -> 140(2) -> 100(1)
        if (fdlSwallowedR1 != 0 || fdlSwallowedR2 != 0 || fdlSwallowedL1 != 0
                || mem.load32(VID_STATE + 0x10) != 1) {
            throw new AssertionError("V3: -MV Front Dial signed L/R step or key_get_value swallow failed: iso_idx="
                    + mem.load32(VID_STATE + 0x10));
        }
        // Rear Dial (+2 / -2) in -MV MUST pass through key_get_value untouched for Aperture and NOT touch iso_idx!
        int rdlPassR = turnDialNative(emu, cpu, mem, KEY_RDL, +2);
        int rdlPassL = turnDialNative(emu, cpu, mem, KEY_RDL, -2);
        if (rdlPassR != 2 || rdlPassL != -2 || mem.load32(VID_STATE + 0x10) != 1) {
            throw new AssertionError("V3: Rear Dial was hijacked or blocked in -MV: r=" + rdlPassR
                    + " l=" + rdlPassL + " iso=" + mem.load32(VID_STATE + 0x10));
        }
        tapKeyNative(emu, cpu, mem, KEY_ERASE);
        if (mem.load32(VID_STATE + 0x40) != 2 || mem.load32(VID_STATE + 0x08) != 2) {
            throw new AssertionError("V3: -MV ERASE did not arm tune_axis=2 & promote P->Cinema TAv");
        }
        turnDialNative(emu, cpu, mem, KEY_FDL, +1); // 180d(1) -> 1/24(2)
        turnDialNative(emu, cpu, mem, KEY_FDL, +1); // 1/24(2) -> 1/25(3)
        turnDialNative(emu, cpu, mem, KEY_FDL, -1); // 1/25(3) -> 1/24(2)
        if (mem.load32(VID_STATE + 0x0C) != 2) {
            throw new AssertionError("V3: -MV Tv Front Dial signed L/R step failed: tv_idx="
                    + mem.load32(VID_STATE + 0x0C));
        }
        // Verify GREEN (0x16) is swallowed in -MV tuning and resets Tv -> 180d (1)
        clearKeys(mem);
        pressKey(mem, KEY_GREEN, true);
        int greenSwallowed = call(emu, cpu, mem, KEY_IS_PRESSED, KEYOBJ_ADDR, KEY_GREEN, 0, 0);
        clearKeys(mem);
        tapKeyNative(emu, cpu, mem, KEY_GREEN);
        if (greenSwallowed != 0 || mem.load32(VID_STATE + 0x0C) != 1) {
            throw new AssertionError("V3: -MV GREEN swallow or Tv reset failed");
        }
        tapKeyNative(emu, cpu, mem, KEY_OK);
        if (mem.load32(VID_STATE + 0x40) != 0) throw new AssertionError("V3: OK did not exit -MV tuning");

        // 2.39:1 Wide (Mode 3): verify y=0..105 & y=375..479 replace transparent 0x7F AND
        // semi-transparent grid pixels (CLUT 0x10) with steady opaque pure black (CLUT 0xC1, b3=0),
        // native opaque OSD icons survive untouched, y=106 & y=374 are 1px yellow (0x14),
        // and y=107..373 stay 0x7F (with active-area 0x10 grid lines untouched)!
        fillFb(mem, 0x7F);
        mem.store8(FB_ADDR + 20 * FB_W + 650, 0xFF);  // simulated native REC/battery icon in top bar
        mem.store8(FB_ADDR + 450 * FB_W + 600, 0xFF); // simulated native Aperture/timer icon in bottom bar
        mem.store8(FB_ADDR + 80 * FB_W + 240, 0x10);  // simulated semi-transparent grid line in top black bar
        mem.store8(FB_ADDR + 400 * FB_W + 240, 0x10); // simulated semi-transparent grid line in bottom black bar
        mem.store8(FB_ADDR + 240 * FB_W + 240, 0x10); // simulated grid line inside active 2.39:1 frame
        call(emu, cpu, mem, LCD_DMA_SET_OSD_ADDR, HW_DISP_OBJ, FB_ADDR, 0, 0);
        if (mem.loadUnsigned8(FB_ADDR + 50 * FB_W + 360) != 0xC1
                || mem.loadUnsigned8(FB_ADDR + 420 * FB_W + 360) != 0xC1
                || mem.loadUnsigned8(FB_ADDR + 80 * FB_W + 240) != 0xC1
                || mem.loadUnsigned8(FB_ADDR + 400 * FB_W + 240) != 0xC1
                || mem.loadUnsigned8(FB_ADDR + 240 * FB_W + 240) != 0x10
                || mem.loadUnsigned8(FB_ADDR + 20 * FB_W + 650) != 0xFF
                || mem.loadUnsigned8(FB_ADDR + 450 * FB_W + 600) != 0xFF
                || mem.loadUnsigned8(FB_ADDR + 106 * FB_W + 360) != 0x14
                || mem.loadUnsigned8(FB_ADDR + 374 * FB_W + 360) != 0x14
                || mem.loadUnsigned8(FB_ADDR + 240 * FB_W + 360) != 0x7F) {
            throw new AssertionError("V3: -MV 2.39:1 opaque black letterbox / grid absorption / icon preservation failed");
        }
        if (outDir != null) {
            saveFbPng(mem, outDir.resolve("mv_239_letterbox_720x480.png"));
        }

        // Gamma LUT hook (0=stock, 1=Shadow-Lift 0x107B4EF2, 2=Flat-Log 0x107D2800) + automatic
        // bypass of Movie Digital Filter (0x0113), Custom Image sliders/Key+4, and FilmSim CCM!
        int ispParam = 0xC0907000;
        int ispStage = 0xC0907200;
        mem.store32(VID_STATE + 0x20, 1);
        runUntil(emu, cpu, mem, GAMMA_LUT_SITE, 0, 0, 0, 0, GAMMA_LUT_RESUME_CUSTOM, 10_000);
        if (cpu.getReg(1) != SHADOW_LIFT_LUT_VA || cpu.getReg(2) != SHADOW_LIFT_LUT_VA) {
            throw new AssertionError("V3: Shadow-Lift Gamma LUT pointer mismatch");
        }
        mem.store32(VID_STATE + 0x20, 2);
        runUntil(emu, cpu, mem, GAMMA_LUT_SITE, 0, 0, 0, 0, GAMMA_LUT_RESUME_CUSTOM, 10_000);
        if (cpu.getReg(1) != FLAT_LOG_LUT_VA || cpu.getReg(2) != FLAT_LOG_LUT_VA) {
            throw new AssertionError("V3: Flat-Log Gamma LUT pointer mismatch");
        }
        // In -MV with Flat-Log: Movie Digital Filter (0x0113) -> 0 (OFF), CI sliders/Key+4 -> neutral, CCM -> Natural
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0113, 0, 0) != 0) {
            throw new AssertionError("V3: Movie Digital Filter 0x0113 not bypassed on Flat-Log");
        }
        mem.store32(ispParam + 0x40, 5); // Film slot
        mem.store32(ispParam + 0x04, 7); // Contrast +3
        mem.store32(ispParam + 0x08, 8); // High/Low Key +4!
        mem.store32(ispParam + 0x0C, 6); // Saturation +2
        mem.store8(ispParam + 0x67, 1);  // Shadow Correction ON
        mem.store8(ispParam + 0x6E, 1);  // Monochrome ON
        mem.store8(ispParam + 0xC9, 1);  // Cross-Process ON
        cpu.clear();
        cpu.pc = ISP_NEUTRAL_GAMMA_SITE;
        cpu.setReg(11, ispParam);
        cpu.setReg(14, STACK_TOP - 0x100);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x500);
        while (cpu.pc != ISP_NEUTRAL_GAMMA_END) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (mem.load32(ispParam + 0x40) != 1 || mem.load32(ispParam + 0x04) != 4
                || mem.load32(ispParam + 0x08) != 4 || mem.load32(ispParam + 0x0C) != 4
                || mem.loadUnsigned8(ispParam + 0x67) != 0 || mem.loadUnsigned8(ispParam + 0x6E) != 0
                || mem.loadUnsigned8(ispParam + 0xC9) != 0) {
            throw new AssertionError("V3: Custom Image Key+4 / sliders not neutralized on Flat-Log");
        }
        cpu.clear();
        cpu.pc = ISP_CCM_NEUTRAL_SITE;
        cpu.setReg(4, 0x107CE000); // FilmSim custom CCM descriptor
        cpu.setReg(8, ispStage);
        cpu.setReg(9, ispParam);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x80);
        while (cpu.pc != ISP_CCM_NEUTRAL_END) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (mem.load32(ispStage + 0x20) != 0xC006CAF8) {
            throw new AssertionError("V3: FilmSim CCM not bypassed to Natural 0xC006CAF8 on Flat-Log");
        }
        // In Still photography (mockIsMovieMode = false), even if gamma_mode == 2: 100% untouched!
        setUiMovieLive(mem, false, true, LV_HOME_SCREEN_OBJ);
        if (call(emu, cpu, mem, CAM_PARAM_GET, CAM_PARAM_MGR, 0x0113, 0, 0) != mockCamParam0113) {
            throw new AssertionError("V3: Flat-Log leaked param 0x0113 lockout outside -MV");
        }
        cpu.clear();
        cpu.pc = GAMMA_LUT_SITE;
        cpu.setReg(14, STACK_TOP - 0x100);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x500);
        while (cpu.pc != GAMMA_LUT_RESUME_STOCK && cpu.pc != GAMMA_LUT_RESUME_CUSTOM) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (cpu.pc != GAMMA_LUT_RESUME_STOCK) {
            throw new AssertionError("V3: Flat-Log LUT leaked into Still mode");
        }
        setUiMovieLive(mem, true, true, LV_HOME_SCREEN_OBJ);

        // WM8978 manual mic gain: ALC OFF (R0x20=0x038), 0..+30 dB PGA (0x190..0x1B8),
        // and PGABOOSTL/R (R0x2F/R0x30=0x100) ALWAYS connected across manual modes 1..5!
        wm8978Words.clear();
        mem.store32(VID_STATE + 0x24, 3); // Man +12 dB (0x1A0)
        call(emu, cpu, mem, WM8978_WRITE_REG, WM_OBJ, 0x20, 0x138, 0);
        call(emu, cpu, mem, WM8978_WRITE_REG, WM_OBJ, 0x2D, 0x110, 0);
        call(emu, cpu, mem, WM8978_WRITE_REG, WM_OBJ, 0x2F, 0x000, 0);
        mem.store32(VID_STATE + 0x24, 5); // Man +30 dB (0x1B8)
        call(emu, cpu, mem, WM8978_WRITE_REG, WM_OBJ, 0x2D, 0x110, 0);
        call(emu, cpu, mem, WM8978_WRITE_REG, WM_OBJ, 0x30, 0x000, 0);
        List<Integer> wmw = new ArrayList<>();
        for (int i = 0; i < wm8978Words.size(); i += 2) wmw.add(wm8978Words.get(i)); // 2 byte-xfers/word
        if (wmw.size() != 5
                || wmw.get(0) != ((0x20 << 9) | 0x038)
                || wmw.get(1) != ((0x2D << 9) | 0x1A0)
                || wmw.get(2) != ((0x2F << 9) | 0x100)
                || wmw.get(3) != ((0x2D << 9) | 0x1B8)
                || wmw.get(4) != ((0x30 << 9) | 0x100)) {
            throw new AssertionError("V3: WM8978 SPI words mismatch: " + wmw);
        }

        // Clean HDMI runtime toggle (0x400408C0=0x8000 OFF when clean_hdmi=1, LCD 0x400400C0 untouched)
        mem.store16(LCD_ALPHA_REG, 0x0000);
        mem.store32(VID_STATE + 0x2C, 0);
        call(emu, cpu, mem, HDMI_ALPHA_ENABLE, 0, 1, 0, 0);
        if (mem.loadUnsigned16(HDMI_ALPHA_REG) != 0x0000) {
            throw new AssertionError("V3: HDMI OSD disabled even when clean_hdmi=0");
        }
        mem.store32(VID_STATE + 0x2C, 1);
        call(emu, cpu, mem, HDMI_ALPHA_ENABLE, 0, 1, 0, 0);
        if (mem.loadUnsigned16(HDMI_ALPHA_REG) != 0x8000 || mem.loadUnsigned16(LCD_ALPHA_REG) != 0x0000) {
            throw new AssertionError("V3: Clean HDMI failed to isolate 0x400408C0 from rear LCD");
        }

        // 4 GiB seamless auto-continue rollover: boundary -> stop callback -> 1-shot SWR (0x01) pulse!
        mem.store32(VID_STATE + 0x28, 1); // auto_4gb = ON
        mem.store32(VID_STATE + 0x44, 0); // seg_count = 0
        mem.store32(VID_STATE + 0x48, 0); // rollover_pending = 0
        mem.store8(MOVIE_OBJ + 0x67C, 0);
        mem.store32(MOVIE_OBJ + 0x01C, 0xFCE00000); // >= 4 GiB - 50 MiB threshold
        mem.store32(MOVIE_OBJ + 0x6E4, 0);
        cpu.clear();
        cpu.pc = MOVIE_CHECK_4GB_SITE;
        cpu.setReg(10, MOVIE_OBJ);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x40);
        while (cpu.pc != MOVIE_CHECK_4GB_END) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (mem.load32(VID_STATE + 0x44) != 1 || mem.load32(VID_STATE + 0x48) != 2) {
            throw new AssertionError("V3: 4 GiB boundary did not arm rollover_pending=2");
        }
        cpu.clear();
        cpu.pc = STOP_DONE_ROLLOVER_SITE;
        cpu.setReg(8, LV_OBJ);
        cpu.setReg(FrCPUState.SP, STACK_TOP - 0x40);
        while (cpu.pc != STOP_DONE_ROLLOVER_END) {
            if (handleTraps(cpu, mem)) continue;
            emu.onClockTick();
        }
        if (mem.load32(VID_STATE + 0x48) != 1) {
            throw new AssertionError("V3: Movie stop callback did not advance rollover_pending=1");
        }
        clearKeys(mem);
        int swrPulse1 = call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, KEY_SWR, 0, 0);
        int swrPulse2 = call(emu, cpu, mem, KEY_IS_RISING, KEYOBJ_ADDR, KEY_SWR, 0, 0);
        if (swrPulse1 != 1 || swrPulse2 != 0 || mem.load32(VID_STATE + 0x48) != 0) {
            throw new AssertionError("V3: 4 GiB rollover failed 1-shot SWR auto-continue pulse");
        }

        new K5MovieGainChecks(emu, cpu, mem).verify();
        System.out.printf(
                "PASS: K5VideoModHarness verified V0(isolation/FilmSim), V1(3 modes + PAR3:2 + YUV"
                        + (is422 ? "422" : "420") + " + OpenDML AVI 24p), "
                + "V2(P/Av/TAv/M + AE-L), V3(Movie 2/2 px=%d, -MV ISO/Tv/2.39, Flat-Log, WM8978, CleanHDMI, 4GB rollover).%n",
                p2Pixels);
    }
}
