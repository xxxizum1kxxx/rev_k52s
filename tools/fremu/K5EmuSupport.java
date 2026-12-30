import com.nikonhacker.disassembly.OutputOption;
import com.nikonhacker.disassembly.StatementContext;
import com.nikonhacker.disassembly.fr.FrCPUState;
import com.nikonhacker.disassembly.fr.FrInstructionSet;
import com.nikonhacker.disassembly.fr.FrStatement;
import com.nikonhacker.emu.FrEmulator;
import com.nikonhacker.emu.MasterClock;
import com.nikonhacker.emu.Platform;
import com.nikonhacker.emu.memory.DebuggableMemory;
import com.nikonhacker.emu.peripherials.interruptController.fr.FrInterruptController;

import java.awt.image.BufferedImage;
import java.io.File;
import java.util.EnumSet;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Shared stateless utility helpers for all FR80 FrEmulator verification harnesses in tools/fremu/.
 */
final class K5EmuSupport {
    static final int FW_BASE = 0x10000000;
    static final int SDRAM_BASE = 0xC0000000;
    static final int SDRAM_SIZE = 0x01000000;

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

    private K5EmuSupport() {}

    record Region(int base, int size, boolean readable, boolean writable, boolean executable) {}

    @FunctionalInterface
    interface KeyRisingCaller {
        int callKeyRising(int keyCode) throws Exception;
    }

    static Region rw(int base, int size) {
        return new Region(base, size, true, true, false);
    }

    static Region rwx(int base, int size) {
        return new Region(base, size, true, true, true);
    }

    static DebuggableMemory loadFirmware(File image, int loadAddr, Region... regions) throws Exception {
        DebuggableMemory mem = new DebuggableMemory(false);
        mem.loadFile(image, loadAddr, false);
        for (Region r : regions) {
            mem.map(r.base, r.size, r.readable, r.writable, r.executable);
        }
        mem.setLogMemoryMessages(false);
        return mem;
    }

    static DebuggableMemory loadStandardFirmware(File image, Region... extraRegions) throws Exception {
        Region[] all = new Region[1 + extraRegions.length];
        all[0] = rw(SDRAM_BASE, SDRAM_SIZE);
        System.arraycopy(extraRegions, 0, all, 1, extraRegions.length);
        return loadFirmware(image, FW_BASE, all);
    }

    static FrEmulator createEmulator(DebuggableMemory mem, FrCPUState cpu) {
        return createEmulator(createPlatform(mem, cpu));
    }

    static Platform createPlatform(DebuggableMemory mem, FrCPUState cpu) {
        Platform platform = new Platform(new MasterClock());
        platform.setCpuState(cpu);
        platform.setMemory(mem);
        platform.setInterruptController(new FrInterruptController(platform));
        return platform;
    }

    static FrEmulator createEmulator(Platform platform) {
        FrEmulator emu = new FrEmulator(platform);
        emu.setOutputOptions(OutputOption.defaultFormatOptions);
        emu.setContextFromPlatform(platform);
        return emu;
    }

    static int parseHexField(String json, String field) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(field) + "\"\\s*:\\s*\"(0x[0-9a-fA-F]+)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing field: " + field);
        return Integer.parseUnsignedInt(m.group(1).substring(2), 16);
    }

    static byte[] parseBytesHex(String json) {
        Pattern p = Pattern.compile("\"bytes_hex\"\\s*:\\s*\"([0-9a-fA-F]*)\"");
        Matcher m = p.matcher(json);
        if (!m.find()) throw new IllegalArgumentException("Missing bytes_hex");
        String hex = m.group(1);
        if ((hex.length() & 1) != 0) throw new IllegalArgumentException("Incomplete byte in bytes_hex");
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }

    static void disassemble(DebuggableMemory mem, int start, int end, boolean clampMinStep, boolean trimRaw) {
        Set<OutputOption> opts = EnumSet.noneOf(OutputOption.class);
        FrInstructionSet.init(opts);
        FrStatement.initFormatChars(opts);
        FrCPUState.initRegisterLabels(opts);
        FrStatement st = new FrStatement(start);
        StatementContext ctx = new StatementContext();
        ctx.cpuState = new FrCPUState(start);
        int pc = start;
        while (pc < end) {
            st.reset();
            st.getNextStatement(mem, pc);
            st.fillInstruction();
            if (st.getInstruction() == null) {
                System.out.printf("%08x  %04x  <unknown>%n", pc, st.data[0]);
                pc += 2;
                continue;
            }
            st.decodeOperands(pc, mem);
            ctx.cpuState.pc = pc;
            st.formatOperandsAndComment(ctx, false, opts);
            StringBuilder raw = new StringBuilder();
            for (int i = 0; i < st.numData; i++) {
                raw.append(String.format("%04x ", st.data[i]));
            }
            String rawStr = trimRaw ? raw.toString().trim() : raw.toString();
            System.out.printf("%08x  %-15s %s %s%n", pc, rawStr,
                    st.getInstruction().getName(), st.getOperandString());
            pc += clampMinStep ? Math.max(2, st.numData * 2) : (st.numData << 1);
        }
    }

    static void clearKeys(DebuggableMemory mem, int keyObjAddr, int activeLowEndOffset) {
        for (int i = 0; i < 0x48; i++) {
            int v = (i >= 0x04 && i < activeLowEndOffset) ? 0xFF : 0x00;
            mem.store8(keyObjAddr + i, v);
        }
    }

    static void setKeyState(DebuggableMemory mem, int keyObjAddr, int byteIdx, int mask, boolean down) {
        int p = mem.loadUnsigned8(keyObjAddr + 0x04 + byteIdx);
        mem.store8(keyObjAddr + 0x04 + byteIdx, down ? (p & ~mask) : (p | mask));
        int r = mem.loadUnsigned8(keyObjAddr + 0x15 + byteIdx);
        int f = mem.loadUnsigned8(keyObjAddr + 0x26 + byteIdx);
        int rp = mem.loadUnsigned8(keyObjAddr + 0x37 + byteIdx);
        mem.store8(keyObjAddr + 0x15 + byteIdx, down ? (r | mask) : (r & ~mask));
        mem.store8(keyObjAddr + 0x26 + byteIdx, down ? (f | mask) : (f & ~mask));
        mem.store8(keyObjAddr + 0x37 + byteIdx, down ? (rp | mask) : (rp & ~mask));
    }

    static void setDialDelta(DebuggableMemory mem, int keyObjAddr, int byteIdx, int signedDelta) {
        int raw = signedDelta & 0xFF;
        int flag = (signedDelta != 0) ? 0x01 : 0x00;
        mem.store8(keyObjAddr + 0x04 + byteIdx, raw);
        mem.store8(keyObjAddr + 0x15 + byteIdx, flag);
        mem.store8(keyObjAddr + 0x26 + byteIdx, flag);
        mem.store8(keyObjAddr + 0x37 + byteIdx, flag);
    }

    static void setDialState(DebuggableMemory mem, int keyObjAddr, int byteIdx, boolean active) {
        setDialDelta(mem, keyObjAddr, byteIdx, active ? 1 : 0);
    }

    static void pressKey(DebuggableMemory mem, int keyObjAddr, int keyCode, boolean down) {
        switch (keyCode) {
            case KEY_SWS: setKeyState(mem, keyObjAddr, 0, 0x01, down); break;
            case KEY_SWR: setKeyState(mem, keyObjAddr, 0, 0x02, down); break;
            case KEY_OK: setKeyState(mem, keyObjAddr, 0, 0x40, down); break;
            case KEY_MENU: setKeyState(mem, keyObjAddr, 0, 0x80, down); break;
            case KEY_INFO: setKeyState(mem, keyObjAddr, 2, 0x01, down); break;
            case KEY_4WU: setKeyState(mem, keyObjAddr, 3, 0x01, down); break;
            case KEY_4WD: setKeyState(mem, keyObjAddr, 3, 0x02, down); break;
            case KEY_4WR: setKeyState(mem, keyObjAddr, 3, 0x04, down); break;
            case KEY_4WL: setKeyState(mem, keyObjAddr, 3, 0x08, down); break;
            case KEY_AEL: setKeyState(mem, keyObjAddr, 3, 0x10, down); break;
            case KEY_GREEN: setKeyState(mem, keyObjAddr, 3, 0x20, down); break;
            case KEY_ISO: setKeyState(mem, keyObjAddr, 5, 0x20, down); break;
            case KEY_ERASE: setKeyState(mem, keyObjAddr, 6, 0x08, down); break;
            case KEY_FDL: setDialState(mem, keyObjAddr, 9, down); break;
            case KEY_RDL: setDialState(mem, keyObjAddr, 10, down); break;
            default: throw new IllegalArgumentException("Unsupported key: 0x" + Integer.toHexString(keyCode));
        }
    }

    static int tapKeyNative(DebuggableMemory mem, int keyObjAddr, int activeLowEndOffset,
                            int keyCode, KeyRisingCaller caller) throws Exception {
        clearKeys(mem, keyObjAddr, activeLowEndOffset);
        pressKey(mem, keyObjAddr, keyCode, true);
        int riseRet = caller.callKeyRising(keyCode);
        clearKeys(mem, keyObjAddr, activeLowEndOffset);
        caller.callKeyRising(keyCode);
        return riseRet;
    }

    static void fillFb(DebuggableMemory mem, int fbAddr, int fbSize, int val) {
        for (int i = 0; i < fbSize; i++) mem.store8(fbAddr + i, val & 0xFF);
    }

    static int countNotEqual(DebuggableMemory mem, int fbAddr, int fbSize, int val) {
        int bad = 0;
        for (int i = 0; i < fbSize; i++) {
            if (mem.loadUnsigned8(fbAddr + i) != (val & 0xFF)) bad++;
        }
        return bad;
    }

    static int countNonZeroPixels(DebuggableMemory mem, int fbAddr, int pitch,
                                  int y0, int y1, int x0, int x1) {
        int nz = 0;
        for (int y = y0; y < y1; y++) {
            for (int x = x0; x < x1; x++) {
                if (mem.loadUnsigned8(fbAddr + y * pitch + x) != 0) nz++;
            }
        }
        return nz;
    }

    static int countNonZeroRange(DebuggableMemory mem, int fbAddr, int len) {
        int nz = 0;
        for (int i = 0; i < len; i++) {
            if (mem.loadUnsigned8(fbAddr + i) != 0) nz++;
        }
        return nz;
    }

    static int osdPaletteArgb(int v, boolean includeBlack02) {
        switch (v) {
            case 0x00: return 0xFF0F172A;
            case 0x02: return includeBlack02 ? 0xFF000000 : 0xFF475569;
            case 0x7F: return 0xFF1E293B;
            case 0x2E: return 0xFF0B1120;
            case 0xFF: return 0xFFF8FAFC;
            case 0x14: return 0xFFFACC15;
            default:   return 0xFF475569;
        }
    }

    static BufferedImage renderOsdFb(DebuggableMemory mem, int fbAddr, int width, int height,
                                     int extraHeight, boolean includeBlack02) {
        BufferedImage img = new BufferedImage(width, height + extraHeight, BufferedImage.TYPE_INT_ARGB);
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                int v = mem.loadUnsigned8(fbAddr + y * width + x);
                img.setRGB(x, y, osdPaletteArgb(v, includeBlack02));
            }
        }
        return img;
    }
}
