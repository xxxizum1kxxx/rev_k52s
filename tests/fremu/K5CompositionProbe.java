import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;

/** Test peer for test_composition_link.py. One line per GPIO edge or FIFO transfer. */
final class K5CompositionProbe {
    private final BufferedReader input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII));
    private final HexFormat hex = HexFormat.of();
    private final K5CpuComChecks main;
    private final K5BodyLink body;
    private final K5BodySubLink link;

    private K5CompositionProbe() throws Exception {
        main = new K5CpuComChecks(new File("fw/fwdc218b_dec.bin"));
        body = new K5BodyLink(new File("fw/bodycpu_fr.bin"));
        link = new K5BodySubLink(body);
    }

    private void exchange(boolean fromArm) throws Exception {
        if (!fromArm) link.request();
        System.out.println(fromArm ? "IRQ" : "REQUEST");
        byte[] reply = hex.parseHex(input.readLine());
        if (fromArm) {
            body.enterSubIrq();
            link.request();
        }
        System.out.println("DATA " + hex.formatHex(link.exchange(reply)));
        if (!"LOW".equals(input.readLine())) throw new AssertionError("Missing FM3 release");
        link.release();
        if (fromArm) {
            body.leaveSubIrq();
            link.checkStatus(reply);
        }
    }

    private void poll() throws Exception {
        body.subCommand(0xC82B8); // conditional 5B request
        exchange(false);
        body.until(K5StillChecks.RETURN);
        exchange(true); // FM3 5B on a second transaction, Body IRQ 12 sends 00
        System.out.println("READ " + hex.formatHex(main.readHorizon(body)));
    }

    // Label each source byte in the private emulator image. The disk file is
    // read-only and this run ends before any control loop uses the test data.
    private void markCalibration() {
        int[] ids = {1, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x1A, 0x1B, 0x1C};
        int next = 1;
        for (int id : ids) {
            int entry = 0xF8006 + 6 * id;
            K5StillChecks.expect("calibration directory ID", body.mem.loadUnsigned16(entry), id);
            int offset = body.mem.loadUnsigned16(entry + 2);
            int size = body.mem.loadUnsigned16(entry + 4);
            for (int i = 0; i < size; i++) body.mem.store8(0xF8000 + offset + i, next++);
        }
        K5StillChecks.expect("calibration source bytes", next - 1, 232);
    }

    private void control(boolean sendAxes) throws Exception {
        body.subCommand(0xE4D36);
        exchange(false); // 02
        if (sendAxes) exchange(false); // conditional 05
        body.until(K5StillChecks.RETURN);
    }

    private void run(byte[] axes, boolean reset) throws Exception {
        main.startup(body);
        K5StillChecks.expect("Body after startup reports", body.cpu.pc, 0xC6EC0);
        if (axes == null) markCalibration();
        for (int i = 0; i < 23; i++) exchange(false); // 04 and 22 segments of 1F
        body.until(0xC6EC6);
        if (axes == null) return;

        // Align the first 02 with the FM3's queued 4E version report.
        control(false);
        K5StillChecks.expect("FM3 version", body.mem.load32(0x34898), 0x01071810);

        main.setAxes(body, axes);
        poll(); // C82F8 derives the composition bit from the newly received settings
        control((axes[0] | axes[1] | axes[2]) != 0);
        for (int i = 0; i < 5; i++) poll(); // input low, then active ticks 9, 10, 11 and 23
        main.verifyComposition(35);
        if (reset) {
            main.resetAxes(body);
            poll();
            control(false);
            poll();
            main.enterComposition(body);
            poll();
            control(true);
            poll(); // input held high
            poll(); // ninth active tick after a new edge
            poll(); // tenth active tick
            main.verifyComposition(45);
        }
    }

    public static void main(String[] args) throws Exception {
        byte[] axes = args.length == 0 ? null : HexFormat.of().parseHex(args[0]);
        new K5CompositionProbe().run(axes, args.length == 2 && args[1].equals("reset"));
        System.out.println("DONE");
    }
}
