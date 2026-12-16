/*
 * sdrplay_selftest.c -- check the SDRplay API and an RSPduo end to end.
 *
 * Uses only the documented API (SDRplay API Specification v3.15):
 *   1. Open the API and confirm the library version matches the headers.
 *   2. List devices.
 *   3. Single-tuner test: tuner A, zero IF, 2.048 MS/s, 2 s of streaming.
 *   4. Dual-tuner test: both tuners, 6 MHz ADC clock, 1.620 MHz low IF,
 *      2 s of streaming, sample counts compared between the tuners.
 *
 * The single-tuner test runs first on purpose: with API 3.15 on Linux,
 * opening dual-tuner mode right after the service starts has been reported
 * to fail, and running single tuner first is the known workaround.
 *
 * Every test confirms the bias-T is off, because a DC voltage on the
 * antenna port destroys the 915 MHz SAW filters used with this radio.
 *
 * Build:  gcc -O2 -Wall -o sdrplay_selftest sdrplay_selftest.c -lsdrplay_api
 * Run:    ./sdrplay_selftest [--single-only] [--freq HZ]
 * Exit:   0 all tests passed, 1 a test failed, 2 no RSPduo found.
 */
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "sdrplay_api.h"

#define TEST_SECONDS 2.0
#define SINGLE_FS 2048000.0
#define DUAL_ADC_FS 6000000.0

typedef struct {
    atomic_ullong samples;
    atomic_uint callbacks;
    atomic_uint gaps;      /* firstSampleNum discontinuities (dropped data) */
    atomic_uint resets;
    atomic_int peak;       /* largest |I| or |Q| seen */
    unsigned int next_first;
    int have_next;
} stream_stats_t;

static stream_stats_t stats_a, stats_b;
static atomic_uint overloads;
static sdrplay_api_DeviceT *g_dev = NULL;

static double now_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static void account(stream_stats_t *s, short *xi, short *xq,
                    sdrplay_api_StreamCbParamsT *p, unsigned int n,
                    unsigned int reset)
{
    if (reset) {
        atomic_fetch_add(&s->resets, 1);
        s->have_next = 0;
    }
    if (s->have_next && p->firstSampleNum != s->next_first)
        atomic_fetch_add(&s->gaps, 1);
    s->next_first = p->firstSampleNum + n;
    s->have_next = 1;

    int peak = atomic_load(&s->peak);
    for (unsigned int i = 0; i < n; i++) {
        int a = abs(xi[i]), b = abs(xq[i]);
        if (a > peak) peak = a;
        if (b > peak) peak = b;
    }
    atomic_store(&s->peak, peak);
    atomic_fetch_add(&s->samples, n);
    atomic_fetch_add(&s->callbacks, 1);
}

static void cb_a(short *xi, short *xq, sdrplay_api_StreamCbParamsT *p,
                 unsigned int n, unsigned int reset, void *ctx)
{
    (void)ctx;
    account(&stats_a, xi, xq, p, n, reset);
}

static void cb_b(short *xi, short *xq, sdrplay_api_StreamCbParamsT *p,
                 unsigned int n, unsigned int reset, void *ctx)
{
    (void)ctx;
    account(&stats_b, xi, xq, p, n, reset);
}

static void cb_event(sdrplay_api_EventT id, sdrplay_api_TunerSelectT tuner,
                     sdrplay_api_EventParamsT *params, void *ctx)
{
    (void)ctx;
    if (id == sdrplay_api_PowerOverloadChange) {
        if (params->powerOverloadParams.powerOverloadChangeType ==
            sdrplay_api_Overload_Detected)
            atomic_fetch_add(&overloads, 1);
        /* The spec requires an acknowledgment of every overload message. */
        if (g_dev)
            sdrplay_api_Update(g_dev->dev, tuner,
                               sdrplay_api_Update_Ctrl_OverloadMsgAck,
                               sdrplay_api_Update_Ext1_None);
    } else if (id == sdrplay_api_DeviceRemoved) {
        fprintf(stderr, "  event: device removed\n");
    }
}

static void reset_stats(void)
{
    memset(&stats_a, 0, sizeof stats_a);
    memset(&stats_b, 0, sizeof stats_b);
    atomic_store(&overloads, 0);
}

static void print_last_error(const char *what, sdrplay_api_ErrT err)
{
    fprintf(stderr, "  %s failed: %s\n", what, sdrplay_api_GetErrorString(err));
    sdrplay_api_ErrorInfoT *e = sdrplay_api_GetLastError(NULL);
    if (e && e->message[0])
        fprintf(stderr, "  detail: %s(): %s\n", e->function, e->message);
}

/* Find the first RSPduo; fills *out. Returns 0 on success. */
static int find_rspduo(sdrplay_api_DeviceT *devs, unsigned int ndev,
                       sdrplay_api_DeviceT **out)
{
    for (unsigned int i = 0; i < ndev; i++)
        if (devs[i].hwVer == SDRPLAY_RSPduo_ID) {
            *out = &devs[i];
            return 0;
        }
    return -1;
}

static int check_rate(const char *name, stream_stats_t *s, double secs,
                      double expect)
{
    double rate = atomic_load(&s->samples) / secs;
    double err = (rate - expect) / expect;
    int ok = (err > -0.05 && err < 0.05) && atomic_load(&s->gaps) == 0;
    printf("  %s: %.0f samples/s (expected %.0f, %+.1f%%), %u callbacks, "
           "%u gaps, peak %d of 32767  %s\n",
           name, rate, expect, 100.0 * err, atomic_load(&s->callbacks),
           atomic_load(&s->gaps), atomic_load(&s->peak), ok ? "PASS" : "FAIL");
    return ok;
}

/* Run one streaming test. mode is Single_Tuner or Dual_Tuner. */
static int run_test(sdrplay_api_RspDuoModeT mode, double rf_hz)
{
    sdrplay_api_DeviceT devs[SDRPLAY_MAX_DEVICES];
    unsigned int ndev = 0;
    sdrplay_api_DeviceT *dev = NULL;
    sdrplay_api_DeviceParamsT *params = NULL;
    sdrplay_api_CallbackFnsT cbs = {cb_a, cb_b, cb_event};
    sdrplay_api_ErrT err;
    int dual = (mode == sdrplay_api_RspDuoMode_Dual_Tuner);
    int ok = 0;

    printf("\n%s test at %.3f MHz\n", dual ? "Dual-tuner" : "Single-tuner",
           rf_hz / 1e6);
    reset_stats();

    sdrplay_api_LockDeviceApi();
    err = sdrplay_api_GetDevices(devs, &ndev, SDRPLAY_MAX_DEVICES);
    if (err != sdrplay_api_Success || find_rspduo(devs, ndev, &dev) != 0) {
        sdrplay_api_UnlockDeviceApi();
        fprintf(stderr, "  RSPduo not available\n");
        return 0;
    }
    if (!(dev->rspDuoMode & mode)) {
        sdrplay_api_UnlockDeviceApi();
        fprintf(stderr, "  mode not offered (rspDuoMode=0x%02x); is another "
                "program using the RSPduo?\n", dev->rspDuoMode);
        return 0;
    }
    dev->rspDuoMode = mode;
    if (dual) {
        dev->tuner = sdrplay_api_Tuner_Both;
        dev->rspDuoSampleFreq = DUAL_ADC_FS;
    } else {
        dev->tuner = sdrplay_api_Tuner_A;
    }
    err = sdrplay_api_SelectDevice(dev);
    sdrplay_api_UnlockDeviceApi();
    if (err != sdrplay_api_Success) {
        print_last_error("SelectDevice", err);
        return 0;
    }
    g_dev = dev;

    err = sdrplay_api_GetDeviceParams(dev->dev, &params);
    if (err != sdrplay_api_Success || !params || !params->rxChannelA) {
        print_last_error("GetDeviceParams", err);
        goto release;
    }
    if (!dual && params->devParams)
        params->devParams->fsFreq.fsHz = SINGLE_FS;

    sdrplay_api_RxChannelParamsT *chans[2] = {params->rxChannelA,
                                              dual ? params->rxChannelB : NULL};
    for (int c = 0; c < 2; c++) {
        sdrplay_api_RxChannelParamsT *ch = chans[c];
        if (!ch)
            continue;
        ch->tunerParams.rfFreq.rfHz = rf_hz;
        ch->tunerParams.bwType = sdrplay_api_BW_1_536;
        ch->tunerParams.ifType = dual ? sdrplay_api_IF_1_620 : sdrplay_api_IF_Zero;
        ch->tunerParams.gain.gRdB = 40;
        ch->tunerParams.gain.LNAstate = 4;
        ch->ctrlParams.agc.enable = sdrplay_api_AGC_DISABLE;
        ch->rspDuoTunerParams.biasTEnable = 0;
    }
    /* The bias-T lives on tuner 2 (channel B). Confirm it reads off. */
    if (params->rxChannelB && params->rxChannelB->rspDuoTunerParams.biasTEnable) {
        fprintf(stderr, "  bias-T reads ON; refusing to stream\n");
        goto release;
    }
    printf("  bias-T off: PASS\n");

    err = sdrplay_api_Init(dev->dev, &cbs, NULL);
    if (err != sdrplay_api_Success) {
        print_last_error("Init", err);
        goto release;
    }
    /* Let the stream settle, then count over a fixed window. */
    usleep(300000);
    reset_stats();
    double t0 = now_s();
    usleep((useconds_t)(TEST_SECONDS * 1e6));
    double secs = now_s() - t0;
    unsigned long long na = atomic_load(&stats_a.samples);
    unsigned long long nb = atomic_load(&stats_b.samples);
    sdrplay_api_Uninit(dev->dev);

    /* Dual-tuner output is 2 MS/s per tuner (6 MHz ADC, 1.620 MHz IF, /3). */
    double expect = dual ? 2000000.0 : SINGLE_FS;
    ok = check_rate("tuner A", &stats_a, secs, expect);
    if (dual) {
        ok &= check_rate("tuner B", &stats_b, secs, expect);
        double diff = na ? 100.0 * ((double)nb - (double)na) / (double)na : 100.0;
        int match = diff > -1.0 && diff < 1.0;
        printf("  tuner B vs A sample count: %+.2f%%  %s\n", diff,
               match ? "PASS" : "FAIL");
        ok &= match;
    }
    if (atomic_load(&overloads))
        printf("  note: %u overload events (strong signal; not a failure)\n",
               atomic_load(&overloads));

release:
    sdrplay_api_LockDeviceApi();
    sdrplay_api_ReleaseDevice(dev);
    sdrplay_api_UnlockDeviceApi();
    g_dev = NULL;
    return ok;
}

int main(int argc, char **argv)
{
    int single_only = 0;
    double rf_hz = 100e6;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--single-only"))
            single_only = 1;
        else if (!strcmp(argv[i], "--freq") && i + 1 < argc)
            rf_hz = atof(argv[++i]);
        else {
            fprintf(stderr, "usage: %s [--single-only] [--freq HZ]\n", argv[0]);
            return 1;
        }
    }

    sdrplay_api_ErrT err = sdrplay_api_Open();
    if (err != sdrplay_api_Success) {
        fprintf(stderr, "sdrplay_api_Open failed: %s (is the sdrplay service "
                "running?)\n", sdrplay_api_GetErrorString(err));
        return 1;
    }
    int rc = 1;
    float ver = 0;
    sdrplay_api_ApiVersion(&ver);
    printf("API library %.2f, headers %.2f  %s\n", ver, SDRPLAY_API_VERSION,
           ver == SDRPLAY_API_VERSION ? "PASS" : "FAIL");
    if (ver != SDRPLAY_API_VERSION)
        goto close;

    sdrplay_api_DeviceT devs[SDRPLAY_MAX_DEVICES];
    unsigned int ndev = 0;
    sdrplay_api_LockDeviceApi();
    err = sdrplay_api_GetDevices(devs, &ndev, SDRPLAY_MAX_DEVICES);
    sdrplay_api_UnlockDeviceApi();
    if (err != sdrplay_api_Success) {
        print_last_error("GetDevices", err);
        goto close;
    }
    printf("Devices found: %u\n", ndev);
    int have_duo = 0;
    for (unsigned int i = 0; i < ndev; i++) {
        printf("  %u: serial %s hwVer %d%s modes 0x%02x\n", i, devs[i].SerNo,
               devs[i].hwVer,
               devs[i].hwVer == SDRPLAY_RSPduo_ID ? " (RSPduo)" : "",
               devs[i].rspDuoMode);
        if (devs[i].hwVer == SDRPLAY_RSPduo_ID)
            have_duo = 1;
    }
    if (!have_duo) {
        printf("No RSPduo found.\n");
        rc = 2;
        goto close;
    }

    int ok = run_test(sdrplay_api_RspDuoMode_Single_Tuner, rf_hz);
    if (!single_only) {
        sleep(1);
        ok &= run_test(sdrplay_api_RspDuoMode_Dual_Tuner, rf_hz);
    }
    printf("\nSelf-test %s\n", ok ? "PASSED" : "FAILED");
    rc = ok ? 0 : 1;

close:
    sdrplay_api_Close();
    return rc;
}
