import java.io.File;
import java.util.Arrays;

/** Compare both reserved pages at the end of startup and after each simulated file transfer. */
final class K5ModuleCaptureProbe {
    public static void main(String[] args) throws Exception {
        var modules = Arrays.asList(args).subList(2, args.length);
        for (var mode : new K5MediaChecks.Mode[]{
                K5MediaChecks.Mode.PEF_PAIR, K5MediaChecks.Mode.STOP_DNG, K5MediaChecks.Mode.FAIL_JPG}) {
            var rt = new K5CpuComChecks(new File(args[0]));
            K5PoolChecks.markPages(rt);
            var capture = rt.multipleExposureSession(new K5BodyLink(new File(args[1])));
            K5PoolChecks.checkStartupFields(rt, modules.contains("filmsim"), modules.contains("video"));

            int[] boot = new int[2 * K5PoolChecks.UNIT / 4];
            for (int i = 0; i < boot.length; i++) boot[i] = rt.word(K5PoolChecks.FILM + 4 * i);
            capture.runMedia(mode);
            for (int i = 0; i < boot.length; i++) {
                int p = K5PoolChecks.FILM + 4 * i;
                K5Rtos.expect(mode + " SRAM " + Integer.toHexString(p), rt.word(p), boot[i]);
            }
            System.out.println(modules + " " + mode + " module SRAM intact [PASS]");
        }
    }
}
