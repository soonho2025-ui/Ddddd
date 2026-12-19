/* Calls the JNI entry points of jni/pm213_jni.c through a minimal C stand-in for JNIEnv (only the five array
 * functions the bridge uses), so the NDK-compiled bridge and kernel can run on ARM64/ARMv7 bionic under qemu user
 * emulation, where no Android runtime (ART) exists. Checks are the same as desktop_test/PmKernelDesktopTest.java.
 * This is NOT a run on an Android device or under ART.
 * args: case files (little-endian doubles: sr, channels, expected_lufs, expected_peak, 12 expected K coeffs, n, samples) */
#include <jni.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

jint Java_com_precisionmusic_pm213_PmKernel_version(JNIEnv *, jclass);
jdoubleArray Java_com_precisionmusic_pm213_PmKernel_kweightCoeffs(JNIEnv *, jclass, jdouble);
jdouble Java_com_precisionmusic_pm213_PmKernel_peak(JNIEnv *, jclass, jdoubleArray);
jdouble Java_com_precisionmusic_pm213_PmKernel_integratedLufs(JNIEnv *, jclass, jdoubleArray, jint, jdouble);

typedef struct { jsize n; double *d; } Arr;

static jsize GetArrayLength(JNIEnv *e, jarray a) { (void)e; return ((Arr *)a)->n; }
static jdouble *GetDoubleArrayElements(JNIEnv *e, jdoubleArray a, jboolean *c) { (void)e; if (c) *c = JNI_FALSE; return ((Arr *)a)->d; }
static void ReleaseDoubleArrayElements(JNIEnv *e, jdoubleArray a, jdouble *p, jint m) { (void)e; (void)a; (void)p; (void)m; }
static jdoubleArray NewDoubleArray(JNIEnv *e, jsize n)
{
    (void)e;
    Arr *a = calloc(1, sizeof(Arr));
    if (!a) return NULL;
    a->n = n; a->d = calloc((size_t)n, sizeof(double));
    return (jdoubleArray)a;
}
static void SetDoubleArrayRegion(JNIEnv *e, jdoubleArray a, jsize s, jsize n, const jdouble *b)
{
    (void)e;
    memcpy(((Arr *)a)->d + s, b, sizeof(double) * (size_t)n);
}

static double rd(FILE *f)
{
    unsigned char b[8]; double v; unsigned long long u = 0;
    if (fread(b, 1, 8, f) != 8) { fprintf(stderr, "short read\n"); exit(2); }
    for (int i = 7; i >= 0; --i) u = (u << 8) | b[i];
    memcpy(&v, &u, 8);
    return v;
}

int main(int argc, char **argv)
{
    struct JNINativeInterface fn;
    memset(&fn, 0, sizeof fn);
    fn.GetArrayLength = GetArrayLength;
    fn.GetDoubleArrayElements = GetDoubleArrayElements;
    fn.ReleaseDoubleArrayElements = ReleaseDoubleArrayElements;
    fn.NewDoubleArray = NewDoubleArray;
    fn.SetDoubleArrayRegion = SetDoubleArrayRegion;
    const struct JNINativeInterface *envp = &fn;
    JNIEnv *env = (JNIEnv *)&envp;
    int v = Java_com_precisionmusic_pm213_PmKernel_version(env, NULL);
    int all = (v == 213000);
    printf("version %d %s\n", v, v == 213000 ? "PASS" : "FAIL");
    for (int k = 1; k < argc; ++k) {
        FILE *f = fopen(argv[k], "rb");
        if (!f) { perror(argv[k]); return 2; }
        double sr = rd(f), ch = rd(f), lref = rd(f), pref = rd(f), kref[12];
        for (int i = 0; i < 12; ++i) kref[i] = rd(f);
        long n = (long)rd(f);
        Arr x = { (jsize)n, malloc(sizeof(double) * (size_t)n) };
        for (long i = 0; i < n; ++i) x.d[i] = rd(f);
        fclose(f);
        Arr *kc = (Arr *)Java_com_precisionmusic_pm213_PmKernel_kweightCoeffs(env, NULL, sr);
        double kerr = 0;
        for (int i = 0; i < 12; ++i) kerr = fmax(kerr, fabs(kc->d[i] - kref[i]));
        double pk = Java_com_precisionmusic_pm213_PmKernel_peak(env, NULL, (jdoubleArray)&x);
        double l = Java_com_precisionmusic_pm213_PmKernel_integratedLufs(env, NULL, (jdoubleArray)&x, (jint)ch, sr);
        int lok = (isinf(l) && l == lref) || fabs(l - lref) < 1e-9;
        int ok = kerr < 1e-12 && lok && pk == pref;
        all = all && ok;
        printf("case sr=%.0f ch=%d lufs=%.12f ref=%.12f kErr=%.3g peakOk=%s %s\n", sr, (int)ch, l, lref, kerr,
               pk == pref ? "true" : "false", ok ? "PASS" : "FAIL");
        free(x.d); free(kc->d); free(kc);
    }
    if (all) printf("ALL PASS\n");
    return all ? 0 : 1;
}
