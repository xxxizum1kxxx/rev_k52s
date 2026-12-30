import com.nikonhacker.emu.memory.DebuggableMemory;

/** Cross-check the emitted TIFF using the ROM's input stream and a separate tag object. */
final class K5TiffInput {
    @FunctionalInterface
    interface Call {
        int run(int pc, int... args) throws Exception;
    }

    private final DebuggableMemory mem;
    private final Call call;
    private final int stream, tag, origin, end, capacity;

    K5TiffInput(DebuggableMemory mem, Call call, int stream, int tag, int capacity, int buffer, int length, int origin)
            throws Exception {
        this.mem = mem;
        this.call = call;
        this.stream = stream;
        this.tag = tag;
        this.origin = origin;
        this.capacity = capacity;
        end = buffer + length;
        call.run(0x10579730, stream);
        call.run(0x10579B28, stream, buffer, length);
        mem.store32(stream + 0x10, length); // Preload the input cache, without a backing card.
        call.run(0x10579AE2, stream, origin - buffer);
    }

    private void checkRange(int address, int size) {
        if (address < origin || address > end || size < 0 || size > end - address)
            throw new AssertionError("TIFF value outside the supplied buffer");
    }

    // Only the types used by the tested IFDs. The size calculation is independent
    // of the firmware's value-size helper and of the in-memory writer objects.
    private int byteCount(int entry) {
        int width = switch (mem.loadUnsigned16(entry + 2)) {
            case 1, 2, 6, 7 -> 1;
            case 3, 8 -> 2;
            case 4, 9 -> 4;
            case 5, 10 -> 8;
            default -> throw new AssertionError("unexpected TIFF tag type");
        };
        return Math.multiplyExact(width, mem.load32(entry + 4));
    }

    // The tag and its external storage are reused. Consume the result before
    // reading the next entry. Callers supply "capacity" bytes at tag + 64.
    int read(int entry, int expectedSize) throws Exception {
        checkRange(entry, 12);
        int n = byteCount(entry);
        K5StillChecks.expect("independent TIFF byte count", n, expectedSize);
        if (n < 0 || n > capacity) throw new AssertionError("unexpected TIFF tag size");
        int stored = n <= 4 ? entry + 8 : origin + mem.load32(entry + 8);
        checkRange(stored, n);
        int result = n <= 4 ? tag + 8 : tag + 64;
        mem.store32(tag, -1);
        mem.store32(tag + 4, -1);
        mem.store32(tag + 12, n <= 4 ? 0 : result);
        for (int i = 0; i < n; i++) mem.store8(result + i, mem.loadUnsigned8(stored + i) ^ 255);
        K5StillChecks.expect("native readback", call.run(0x1056D45E, tag, stream, entry - origin), 1);
        K5StillChecks.expect("read number and type", mem.load32(tag), mem.load32(entry));
        K5StillChecks.expect("read count", mem.load32(tag + 4), mem.load32(entry + 4));
        for (int i = 0; i < n; i++)
            K5StillChecks.expect("read value", mem.loadUnsigned8(result + i), mem.loadUnsigned8(stored + i));
        return tag;
    }
}
