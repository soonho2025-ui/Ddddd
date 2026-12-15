package com.precisionmusic.pm213;

/** Java face of the native kernel. On Android the library is libpm213jni.so packaged by CMakeLists.txt
 *  (not built or verified here). On the desktop it is loaded from -Dpm213.lib=/path/libpm213jni.so. */
public final class PmKernel {
    private PmKernel() {}

    static {
        String p = System.getProperty("pm213.lib");
        if (p != null) System.load(p); else System.loadLibrary("pm213jni");
    }

    /** 213000 for this release. */
    public static native int version();
    /** K-weighting biquads for any sample rate: {b1[3], a1[3], b2[3], a2[3]}. */
    public static native double[] kweightCoeffs(double sampleRate);
    /** Largest absolute sample value. */
    public static native double peak(double[] x);
    /** Gated integrated loudness in LUFS of an interleaved buffer (1, 2, 3 or 5.1 channels). */
    public static native double integratedLufs(double[] interleaved, int channels, double sampleRate);
}
