/** Independent integer reference for the stock lens checks. No firmware reads or pixel processing. */
final class K5LensModel {
    // Byte numbers here and in the notes exclude the object's four-byte vtable pointer.
    static final int[] OFFSETS = { 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 78, 79, 80, 81 };
    private static final int[] INDEX = { 5, 4, 6, 7, 2, 3, 1, 0 };
    private static final int[] BIAS = { 256, 127, 118, 82, 54, 33, 15, 0 };
    private static final int[] GAIN = { 0, 138, 208, 240, 254, 256, 256, 256 };

    private static int signedBits(int[] data, int pos, int count) {
        int value = 0;
        for (int i = pos; i < pos + count; i++) {
            value = (value << 1) | ((data[i / 8] >>> (7 - i % 8)) & 1);
        }
        return value << (32 - count) >> (32 - count);
    }

    record Profile(int index, int factor, int active, int[] coefficients) {}

    static Profile unpack(int[] payload) {
        int[] b = new int[16];
        for (int i = 0; i < b.length; i++) b[i] = payload[OFFSETS[i]];
        int index = INDEX[payload[15] & 7];
        int flags = (payload[2] & 12) != 0 ? b[15] & 0xFC : b[15];
        int[] coefficients = new int[9];
        int pos = 0;
        int active = 0;
        for (int g = 0; g < 3; g++) {
            int count = g == 0 ? 12 : 9;
            int shift = ((b[11] >>> (4 - 2 * g)) & 3) + (g == 0 ? 2 : 0);
            int bias = g == 0 ? b[12] : (byte) b[12 + g];
            if ((flags & (0x80 >> g)) != 0) bias *= 2;
            int gain = (flags & (0x10 >> g)) != 0 ? GAIN[index] : 256;
            for (int i = 0; i < 3; i++) {
                // The two halfword stores narrow BEFORE scaling. Division truncates towards zero.
                int v = (short) (signedBits(b, pos, count) << shift);
                pos += count;
                if (i == 2) v = (short) (v + bias * BIAS[index] / 256);
                v = v * gain / 256;
                coefficients[3 * g + i] = v;
                if (v != 0) active |= flags & (g == 0 ? 2 : 1);
            }
        }
        return new Profile(index, (payload[2] & 0x10) != 0 ? 0x37A0 : 0x5488, active, coefficients);
    }

    static int radiusEntry(int i) {
        return (int) Math.round(Math.hypot(2048, 2048.0 * i / 1023));
    }

    static int distance(int x, int y) {
        int small = Math.min(Math.abs(x), Math.abs(y));
        int large = Math.max(Math.abs(x), Math.abs(y));
        return large * (small == large ? 0xB50 : radiusEntry((small << 10) / large));
    }

    // Q19 input and result. The firmware rescales intermediates at 0x8CCCC.
    // Keep int multiplication, signed truncation and the order of the divisions.
    static int scale(int r, int[] k) {
        boolean high = r >= 0x8CCCC;
        int v = r / (high ? 32 : 16);
        int p2 = v * v / 2048;
        int p3 = p2 / 16 * v / 2048;
        int p4 = p3 / 16 * v / 2048;
        int p5 = p4 / (high ? 32 : 16) * (r / 16) / 2048;
        int p6 = p5 / 16 * v / 2048;
        int p7 = p6 / 16 * (r / 16) / 2048;
        int sum = p7 / (high ? 4 : 256) * k[0]
                + p5 / (high ? 8 : 256) * k[1]
                + p3 / (high ? 32 : 256) * k[2]
                + p2 / (high ? 64 : 256) * k[3] + r / 256 * k[4];
        return 0x80000 + sum / 256;
    }

    final int[][] mix = new int[3][5];
    final int tile, columns, rows, zoom, step, x0, y0, cx, cy;
    private final int factor;

    static K5LensModel fromAxes(Profile p, int mode, int width, int height, int mask) {
        int[] dx = { 0, -12, 0, -12, 0, 12, -12, 12 };
        int[] dy = { 0, 0, 12, 12, 0, 0, 0, 12 };
        return new K5LensModel(p, mode, width, height, dx[mask], dy[mask]);
    }

    K5LensModel(Profile p, int mode, int width, int height, int dx, int dy) {
        factor = p.factor;
        cx = width / 2 + dx;
        cy = height / 2 + dy;
        int size = 16;
        while (size < 256 && size * 18 < width) size *= 2;
        tile = size;
        columns = (width + tile - 1) / tile;
        rows = (height + tile - 1) / tile;
        // Both tests feed a single branch at 0x106478A2. The job selects the groups.
        if (p.active != 0) {
            for (int plane = 0; plane < 3; plane++) {
                if ((mode & 1) != 0) System.arraycopy(p.coefficients, 0, mix[plane], 0, 3);
                if ((mode & 2) != 0 && plane != 1) {
                    int src = plane == 0 ? 3 : 6;
                    for (int j = 0; j < 3; j++) mix[plane][2 + j] += p.coefficients[src + j];
                }
            }
        }
        zoom = p.active == 0 ? 256 : fit(width / 2, height / 2, Math.abs(dx), Math.abs(dy));
        step = tile * zoom / 256;
        x0 = cx * (256 - zoom) / 256;
        y0 = cy * (256 - zoom) / 256;
    }

    private int normalize(int distance) {
        return Integer.divideUnsigned(distance << 8, factor) * 5;
    }

    // Five edge-to-corner radii on each plane bound the common sampling step.
    private int fit(int x, int y, int ax, int ay) {
        int near = (x - ax > y - ay) ? distance(ax, y) : distance(x, ay);
        int far = distance(x + ax, y + ay);
        int peak = 0;
        for (int j = 0; j <= 4; j++) {
            int r = normalize(near + (far - near) * j / 4);
            for (int[] k : mix) peak = Math.max(peak, scale(r, k));
        }
        int z = 0x08000000 / peak * 255 / 256;
        // The constructor initializes +0x38 to 256 before the first grid.
        int span = rows * 256;
        int delta = span * 256 / z - span;
        if (delta < -255) return (span - 256) * 256 / span;
        if (delta > 255) return (span + 255) * 256 / span;
        return z;
    }

    int radius(int col, int row) {
        return normalize(distance(x0 + col * step - cx, y0 + row * step - cy));
    }

    static int command(int center, int position, int scale) {
        return (center * 256 + (position - center) * scale / 2048) & 0x3FFFFF;
    }
}
