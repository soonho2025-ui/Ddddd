package com.precisionmusic.pm213;

import android.app.Instrumentation;
import android.os.Build;
import android.os.Bundle;
import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.InputStream;

/** Runs inside the installed APK: PmKernel loads libpm213jni.so with System.loadLibrary from the APK's
 *  lib/<abi>/ folder (no -Dpm213.lib), then checks the same case files as PmKernelDesktopTest (packed as assets).
 *  Same tolerances: K coefficients < 1e-12, LUFS < 1e-9 (or both -inf), peak bit-exact. */
public class PmApkCheck extends Instrumentation {
    @Override public void onCreate(Bundle arguments) { super.onCreate(arguments); start(); }

    static double readLE(DataInputStream in) throws Exception {
        return Double.longBitsToDouble(Long.reverseBytes(in.readLong()));
    }

    @Override public void onStart() {
        StringBuilder out = new StringBuilder();
        int failures = 0, cases = 0;
        try {
            out.append("abi=").append(Build.SUPPORTED_ABIS[0]).append(" sdk=").append(Build.VERSION.SDK_INT)
               .append(" vm=").append(System.getProperty("java.vm.version"))
               .append(" lib=").append(getContext().getApplicationInfo().nativeLibraryDir).append('\n');
            int v = PmKernel.version();
            out.append("version=").append(v).append('\n');
            if (v != 213000) failures++;
            String[] names = getContext().getAssets().list("cases");
            java.util.Arrays.sort(names);
            for (String name : names) {
                cases++;
                try (InputStream raw = getContext().getAssets().open("cases/" + name);
                     DataInputStream in = new DataInputStream(new BufferedInputStream(raw, 1 << 16))) {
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
                    out.append(String.format(java.util.Locale.ROOT, "%s sr=%.0f ch=%d lufs=%.12f ref=%.12f kErr=%.3g peakOk=%s %s%n",
                               name, sr, ch, l, lufsRef, kErr, pk == peakRef, ok ? "PASS" : "FAIL"));
                    if (!ok) failures++;
                }
            }
        } catch (Throwable t) {
            failures++;
            out.append("ERROR ").append(t).append('\n');
        }
        out.append(failures == 0 && cases > 0 ? "ALL PASS cases=" + cases : "FAILURES " + failures + " cases=" + cases).append('\n');
        Bundle b = new Bundle();
        b.putString(Instrumentation.REPORT_KEY_STREAMRESULT, out.toString());
        finish(failures == 0 && cases > 0 ? 0 : 1, b);
    }
}
