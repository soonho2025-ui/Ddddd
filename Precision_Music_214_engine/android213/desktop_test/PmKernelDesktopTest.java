import com.precisionmusic.pm213.PmKernel;
import java.io.DataInputStream;
import java.io.FileInputStream;
import java.io.BufferedInputStream;

/** Desktop check of the JNI bridge against reference values written by the Python engine.
 *  args: case file (little-endian doubles: sr, channels, expected_lufs, expected_peak, 12 expected K coeffs, n, samples...) */
public class PmKernelDesktopTest {
    static double readLE(DataInputStream in) throws Exception {
        return Double.longBitsToDouble(Long.reverseBytes(in.readLong()));
    }
    public static void main(String[] args) throws Exception {
        if (PmKernel.version() != 213000) throw new AssertionError("version " + PmKernel.version());
        int failures = 0;
        for (String path : args) {
            try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(path)))) {
                double sr = readLE(in); int ch = (int) readLE(in);
                double lufsRef = readLE(in), peakRef = readLE(in);
                double[] kRef = new double[12];
                for (int i = 0; i < 12; i++) kRef[i] = readLE(in);
                int n = (int) readLE(in);
                double[] x = new double[n];
                for (int i = 0; i < n; i++) x[i] = readLE(in);
                double[] k = PmKernel.kweightCoeffs(sr);
                double kErr = 0; for (int i = 0; i < 12; i++) kErr = Math.max(kErr, Math.abs(k[i] - kRef[i]));
                double l = PmKernel.integratedLufs(x, ch, sr);
                double pk = PmKernel.peak(x);
                boolean lOk = (Double.isInfinite(l) && l == lufsRef) || Math.abs(l - lufsRef) < 1e-9;
                boolean ok = kErr < 1e-12 && lOk && pk == peakRef;
                System.out.printf("case sr=%.0f ch=%d lufs=%.12f ref=%.12f kErr=%.3g peakOk=%s %s%n", sr, ch, l, lufsRef, kErr,
                                  pk == peakRef, ok ? "PASS" : "FAIL");
                if (!ok) failures++;
            }
        }
        if (failures > 0) { System.out.println("FAILURES " + failures); System.exit(1); }
        System.out.println("ALL PASS");
    }
}
