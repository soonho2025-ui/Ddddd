/* JNI bridge from Java/Kotlin (com.precisionmusic.pm213.PmKernel) to the C99 kernel in native213/pm_kernel.c.
 * The same source builds on the desktop (verified with the JDK by desktop_test) and with the Android NDK
 * (CMakeLists.txt; NOT built or run here: no NDK, SDK or device in the build environment). */
#include <jni.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "../../native213/pm_kernel.h"

JNIEXPORT jint JNICALL Java_com_precisionmusic_pm213_PmKernel_version(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return pm_version();
}

/* returns {b1[3], a1[3], b2[3], a2[3]} */
JNIEXPORT jdoubleArray JNICALL Java_com_precisionmusic_pm213_PmKernel_kweightCoeffs(JNIEnv *env, jclass cls, jdouble sr)
{
    (void)cls;
    double c[12];
    pm_kweight_coeffs(sr, c, c + 3, c + 6, c + 9);
    jdoubleArray out = (*env)->NewDoubleArray(env, 12);
    if (out) (*env)->SetDoubleArrayRegion(env, out, 0, 12, c);
    return out;
}

JNIEXPORT jdouble JNICALL Java_com_precisionmusic_pm213_PmKernel_peak(JNIEnv *env, jclass cls, jdoubleArray x)
{
    (void)cls;
    jsize n = (*env)->GetArrayLength(env, x);
    jdouble *p = (*env)->GetDoubleArrayElements(env, x, NULL);
    if (!p) return NAN;
    double r = pm_peak(p, (long)n);
    (*env)->ReleaseDoubleArrayElements(env, x, p, JNI_ABORT);
    return r;
}

/* Integrated loudness (ITU-R BS.1770-4 / EBU R128) of an interleaved buffer.
 * Channel weights follow k_loud.CHANNEL_WEIGHTS (L, R, C = 1; LFE of 5.1 excluded; surrounds 1.41). */
JNIEXPORT jdouble JNICALL Java_com_precisionmusic_pm213_PmKernel_integratedLufs(JNIEnv *env, jclass cls,
        jdoubleArray inter, jint channels, jdouble sr)
{
    (void)cls;
    if (channels < 1) return NAN;
    jsize total = (*env)->GetArrayLength(env, inter);
    long n = (long)(total / channels);
    long win = (long)llround(0.4 * sr), hop = (long)llround(0.1 * sr);
    if (n < win) return -INFINITY;
    jdouble *p = (*env)->GetDoubleArrayElements(env, inter, NULL);
    if (!p) return NAN;
    double b1[3], a1[3], b2[3], a2[3];
    pm_kweight_coeffs(sr, b1, a1, b2, a2);
    double *x = malloc(sizeof(double) * (size_t)n), *y = malloc(sizeof(double) * (size_t)n);
    long nb = 1 + (n - win) / hop;
    double *z = calloc((size_t)nb, sizeof(double));
    if (!x || !y || !z) { free(x); free(y); free(z); (*env)->ReleaseDoubleArrayElements(env, inter, p, JNI_ABORT); return NAN; }
    for (int c = 0; c < channels; ++c) {
        double w = 1.0;   /* same table as k_loud.CHANNEL_WEIGHTS */
        if (channels == 4) w = (c >= 2) ? 1.41 : 1.0;
        else if (channels == 5) w = (c >= 3) ? 1.41 : 1.0;
        else if (channels == 6) w = (c == 3) ? 0.0 : (c >= 4 ? 1.41 : 1.0);
        if (w == 0.0) continue;
        double s1[2] = {0, 0}, s2[2] = {0, 0};
        for (long i = 0; i < n; ++i) x[i] = p[i * channels + c];
        pm_biquad(b1, a1, x, y, n, s1);
        pm_biquad(b2, a2, y, x, n, s2);
        for (long k = 0; k < nb; ++k) z[k] += w * pm_sumsq(x + k * hop, win) / (double)win;
    }
    double l = pm_lufs_from_blocks(z, nb);
    free(x); free(y); free(z);
    (*env)->ReleaseDoubleArrayElements(env, inter, p, JNI_ABORT);
    return l;
}
