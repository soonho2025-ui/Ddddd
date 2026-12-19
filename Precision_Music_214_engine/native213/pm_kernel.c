/* Precision Music 213 — portable C99 DSP kernel.
 * No platform headers beyond <math.h>/<string.h>; intended to build unchanged for Linux,
 * macOS, Windows and the Android NDK (arm64-v8a, armeabi-v7a, x86_64).
 * Every routine mirrors a numpy reference in qa/universal214 and is verified against it.
 */
#include <math.h>
#include <string.h>
#include "pm_kernel.h"

int pm_version(void) { return 213000; }

/* Direct-form II transposed biquad; z[2] carries state across blocks (K-SP-BIQ). */
void pm_biquad(const double *b, const double *a, const double *x, double *y, long n, double *z)
{
    double b0 = b[0], b1 = b[1], b2 = b[2], a1 = a[1], a2 = a[2];
    double z0 = z[0], z1 = z[1];
    for (long i = 0; i < n; ++i) {
        double xi = x[i];
        double yi = b0 * xi + z0;
        z0 = b1 * xi - a1 * yi + z1;
        z1 = b2 * xi - a2 * yi;
        y[i] = yi;
    }
    z[0] = z0; z[1] = z1;
}

/* Attack/release envelope follower (K-LD-ENV). a = exp(-1/(sr*att)), r = exp(-1/(sr*rel)). */
void pm_envelope(const double *x, double *e, long n, double a, double r)
{
    double v = 0.0;
    for (long i = 0; i < n; ++i) {
        double s = fabs(x[i]);
        v = (s > v) ? a * v + (1.0 - a) * s : r * v + (1.0 - r) * s;
        e[i] = v;
    }
}

/* Instant-attack / exponential-release gain smoothing used by the limiter (K-PR-LIM). */
void pm_release_smooth(const double *w, double *g, long n, double r)
{
    double v = 1.0;
    for (long i = 0; i < n; ++i) {
        double t = w[i];
        v = (t < v) ? t : r * v + (1.0 - r) * t;
        g[i] = v;
    }
}

/* Streaming forms (214): the same recursions started from a carried state; return the final state. */
double pm_envelope_from(const double *x, double *e, long n, double a, double r, double v)
{
    for (long i = 0; i < n; ++i) {
        double s = fabs(x[i]);
        v = (s > v) ? a * v + (1.0 - a) * s : r * v + (1.0 - r) * s;
        e[i] = v;
    }
    return v;
}

double pm_release_from(const double *w, double *g, long n, double r, double v)
{
    for (long i = 0; i < n; ++i) {
        double t = w[i];
        v = (t < v) ? t : r * v + (1.0 - r) * t;
        g[i] = v;
    }
    return v;
}

/* Sum of squares of a block (K-LD-LUFS block power), Neumaier-compensated. */
double pm_sumsq(const double *x, long n)
{
    double s = 0.0, c = 0.0;
    for (long i = 0; i < n; ++i) {
        double v = x[i] * x[i];
        double t = s + v;
        if (fabs(s) >= fabs(v)) c += (s - t) + v; else c += (v - t) + s;
        s = t;
    }
    return s + c;
}

/* Sample peak (K-LD-PEAK). */
double pm_peak(const double *x, long n)
{
    double p = 0.0;
    for (long i = 0; i < n; ++i) { double v = fabs(x[i]); if (v > p) p = v; }
    return p;
}

/* BS.1770 K-weighting coefficients for any sample rate (K-LD-KW). b1,a1,b2,a2 each [3]. */
void pm_kweight_coeffs(double sr, double *b1, double *a1, double *b2, double *a2)
{
    const double PI = 3.14159265358979323846;
    double f0 = 1681.974450955533, G = 3.999843853973347, Q = 0.7071752369554196;
    double K = tan(PI * f0 / sr);
    double Vh = pow(10.0, G / 20.0);
    double Vb = pow(Vh, 0.4996667741545416);
    double a0 = 1.0 + K / Q + K * K;
    b1[0] = (Vh + Vb * K / Q + K * K) / a0;
    b1[1] = 2.0 * (K * K - Vh) / a0;
    b1[2] = (Vh - Vb * K / Q + K * K) / a0;
    a1[0] = 1.0; a1[1] = 2.0 * (K * K - 1.0) / a0; a1[2] = (1.0 - K / Q + K * K) / a0;
    f0 = 38.13547087602444; Q = 0.5003270373238773;
    K = tan(PI * f0 / sr);
    double d = 1.0 + K / Q + K * K;
    b2[0] = 1.0; b2[1] = -2.0; b2[2] = 1.0;
    a2[0] = 1.0; a2[1] = 2.0 * (K * K - 1.0) / d; a2[2] = (1.0 - K / Q + K * K) / d;
}

/* Streaming integrated loudness accumulator for one channel group (K-LD-LUFS).
 * Caller feeds K-weighted, channel-weighted block powers; gating done in pm_lufs_finish. */
double pm_lufs_from_blocks(const double *z, long nb)
{
    double s = 0.0; long k = 0;
    for (long i = 0; i < nb; ++i) {
        double l = -0.691 + 10.0 * log10(z[i] > 1e-30 ? z[i] : 1e-30);
        if (l > -70.0) { s += z[i]; ++k; }
    }
    if (k == 0) return -INFINITY;
    double rel = -0.691 + 10.0 * log10(s / k) - 10.0;
    double s2 = 0.0; long k2 = 0;
    for (long i = 0; i < nb; ++i) {
        double l = -0.691 + 10.0 * log10(z[i] > 1e-30 ? z[i] : 1e-30);
        if (l > -70.0 && l > rel) { s2 += z[i]; ++k2; }
    }
    return -0.691 + 10.0 * log10(s2 / k2);
}
