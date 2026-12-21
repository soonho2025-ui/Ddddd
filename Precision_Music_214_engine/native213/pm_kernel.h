#ifndef PM_KERNEL_H
#define PM_KERNEL_H
#ifdef __cplusplus
extern "C" {
#endif
int pm_version(void);
void pm_biquad(const double *b, const double *a, const double *x, double *y, long n, double *z);
void pm_envelope(const double *x, double *e, long n, double a, double r);
void pm_release_smooth(const double *w, double *g, long n, double r);
double pm_sumsq(const double *x, long n);
double pm_peak(const double *x, long n);
void pm_kweight_coeffs(double sr, double *b1, double *a1, double *b2, double *a2);
double pm_lufs_from_blocks(const double *z, long nb);
double pm_envelope_from(const double *x, double *e, long n, double a, double r, double v);
double pm_release_from(const double *w, double *g, long n, double r, double v);
#ifdef __cplusplus
}
#endif
#endif
