# SDRplay RSPduo: documents, Fedora install, spectrum viewer

Vendor documents for the SDRplay RSPduo receive SDR, an install-and-test
script for Fedora, and a browser spectrum viewer and receiver. The radio
is the receiver for the 915 MHz weak-signal listener in
`mesh-geo-analysis` (see `MESH-WEAK-SIGNAL-TECHNIQUES.md`, "Hardware and
first light").

## Quick start

```bash
./install_sdrplay_fedora.sh            # API, SELinux label, conda env, driver, tests
conda run -n sdrplay_rspduo python spectrum_viewer/viewer.py
# open http://127.0.0.1:8073/
```

The viewer runs without a radio too: `--source sim` gives simulated
stations around 98 MHz.

## Files

| File | What it is |
|---|---|
| `install_sdrplay_fedora.sh` | Installs the API, labels it for SELinux, builds the SoapySDR driver into the conda env, runs the tests |
| `sdrplay_selftest.c` | C test against the SDRplay API: version, device list, single-tuner then dual-tuner streaming, sample rates, dropped data, bias-T off |
| `environment.yaml` | Conda env `sdrplay_rspduo`: SoapySDR, compilers, cmake, numpy, scipy, aiohttp, pytest |
| `spectrum_viewer/` | Browser spectrum viewer and receiver (below) |
| `build/` | Created by the install script: SoapySDRPlay3 source and the compiled self-test |

Vendor documents. "Dated" is each PDF's creation date from its metadata,
which approximates the revision date; filenames keep the vendor names
with the upload prefix removed.

| File | Pages | Dated | Contents |
|---|---|---|---|
| `RSPduo_Datasheet.pdf` | 2 | 2020-06 | Specifications: coverage, ADC, tuners, noise figure, inputs, power |
| `SDRplay_API_Specification_v3.15.pdf` | 41 | 2024-05 | The hardware API (`sdrplay_api.h`) that SDRconnect, SoapySDRPlay3 and custom code all sit on: device selection, RSPduo single, dual and master/slave modes, parameters, streaming callbacks. Downloaded from api.sdrplay.com 2026-12-15 |
| `SDRplay_RSP_API-Linux-3.15.2.run` | | | Linux installer for API 3.15 (Makeself archive): library, service daemon and headers for amd64, arm64 and armhf. SHA-256 `3a97ca76...382fe3` |
| `SDRplay-nRSPduo-Marketing-Flier-R1P0.pdf` | 2 | 2026-03 | Product flier for the nRSPduo (image only, no extractable text) |
| `SDRconnect_WebSocket_API.pdf` | 7 | 2026-11 | SDRconnect WebSocket API 1.0.4: JSON control messages and binary sample streams; applies to SDRconnect GUI, SDRconnect Headless and the nRSP-ST |
| `SDRconnect_WebSocket_API_nRSP-ST.pdf` | 2 | 2026-11 | Supplement: the API built into nRSP-ST firmware v1.0.23 and later, on port 5454, without an SDRconnect client |
| `NodeRed_Module_Example.pdf` | 4 | 2026-01 | Driving SDRconnect's module system from Node-RED over the WebSocket interface (Windows example) |

## The software stack

```
browser (index.html)  <-WebSocket->  viewer.py  (conda env)
                                        |
                                     SoapySDR  (conda env, open source)
                                        |
                              SoapySDRPlay3 module  (built into the env, MIT)
                                        |
                           libsdrplay_api.so.3  (/usr/local/lib, closed)
                                        |
                           sdrplay_apiService  (systemd, root, closed)
                                        |
                                     RSPduo (USB 1df7:3020)
```

Everything above the API library is open and lives in the conda env.
The API library and its service come from SDRplay's installer and are
system-wide, because the service runs as root under systemd.

## Install script

`./install_sdrplay_fedora.sh` runs as the normal user and calls `sudo`
where it needs root. Steps, in order:

1. **SDRplay API.** Checks the installer's SHA-256, then runs it. The
   installer is interactive: RETURN to show the license, `q` to leave the
   pager, `y` to accept, `y` for the default paths. It reads the machine
   architecture with `dpkg --print-architecture`; Fedora has no `dpkg`, so
   the script puts a stand-in `dpkg` on the PATH for that one call. The
   rest of the installer handles Fedora: it finds `yum` (an alias for
   `dnf`) and checks for `libusb1` and `systemd-libs`. Skipped if the
   library is already installed, unless `--reinstall`.
2. **SELinux.** Labels `/opt/sdrplay_api` as `bin_t` so systemd runs the
   service as an ordinary unconfined service, then restarts it.
3. **Conda env** from `environment.yaml`, created or updated.
4. **SoapySDRPlay3**, cloned into `build/`, built with the env's
   compilers and installed into the env's `lib/SoapySDR/modules0.8`.
   No sudo. The default ref is the `soapy-sdrplay3-0.5.3` tag.
   `SOAPY_REF=master` builds the development branch instead, which adds
   one sample-aligned stream carrying both tuners in dual-tuner mode (what
   two-channel bearings need); the project marks that code as
   AI-generated and unreleased.
5. **Tests**, below.

`--test-only` runs the tests alone.

What SDRplay's installer writes:

| Path | What |
|---|---|
| `/opt/sdrplay_api/sdrplay_apiService` | The API service, run as root by systemd |
| `/etc/systemd/system/sdrplay.service` | Unit file; enabled and started by the installer |
| `/usr/local/lib/libsdrplay_api.so.3.15` | The library, with `.so.3` and `.so` symlinks |
| `/usr/local/include/sdrplay_api*.h` | Headers, the definitive form of the specification |
| `/etc/udev/rules.d/66-sdrplay.rules` | Opens USB IDs `1df7:*` to all users (mode 0666); the RSPduo is `1df7:3020` |
| `/etc/udev/hwdb.d/20-sdrplay.hwdb` | Device names for `lsusb` |
| `~/sdrplay_license.txt` | Copy of the license |

The binaries need only glibc 2.14 or later, libstdc++ and libusb-1.0.
`/usr/local/lib` is in the linker path on this machine
(`/etc/ld.so.conf.d/usr-local.conf`).

### Tests and what a pass means

| Test | Pass means | Needs the radio |
|---|---|---|
| Service | `sdrplay.service` is active | no |
| Library | `libsdrplay_api.so.3` is in the linker cache | no |
| SoapySDR driver | SoapySDR in the env lists the `sdrplay` factory | no |
| Self-test compiles | Headers and library agree with the C code | no |
| USB | `lsusb -d 1df7:3020` sees the RSPduo | yes |
| C self-test | Library and service versions match; single tuner (tuner A, zero IF) delivers 2.048 MS/s within 5% with no sample-number gaps; dual tuner (6 MHz ADC, 1.620 MHz IF) delivers 2 MS/s per tuner, with the two tuners' sample counts within 1% of each other; bias-T reads off in both | yes |
| SoapySDR enumeration | `SoapySDRUtil --find=driver=sdrplay` returns the device | yes |
| Python capture | One second through SoapySDR at 2.048 MS/s arrives within 5% of rate; prints the rms level in dBFS (decibels relative to ADC full scale) and confirms `biasT_ctrl` is false | yes |

Without the radio plugged in, the hardware rows report SKIP and the
script still exits 0 if the software rows passed. A "gap" is a callback
whose first sample number does not follow on from the previous one, which
means samples were lost between the radio and the program. The
single-tuner test runs before the dual-tuner test on purpose: with API
3.15 on Linux, dual-tuner mode has been reported to fail when it is the
first thing opened after the service starts, and single tuner first is
the known workaround.

## Spectrum viewer

`spectrum_viewer/viewer.py` serves a page at `http://127.0.0.1:8073/`.
It listens on localhost only; `--host` changes that, and the page is an
unauthenticated control surface for the radio.

| Control | Action |
|---|---|
| Mouse wheel | Zoom around the cursor, down to 64 FFT bins across the screen |
| Drag | Pan within the captured span |
| Click | Tune the receiver (VFO) there, snapped to the step |
| Double-click | Move the hardware tuner's center there |
| Left and right arrow keys | Step the VFO |
| Band buttons | Move the tuner by 0.8 of the span |
| Tune MHz box | Tune anywhere; the tuner recenters if the frequency is outside the span |
| Mode | WFM, NFM, AM, USB, LSB |
| Gain sliders | Built from the driver's gain list. On the RSPduo, `IFGR` and `RFGR` are gain *reductions*: higher means less gain. `IFGR` is disabled while IF AGC is on |
| Floor and Range | Color scale of the waterfall and vertical scale of the trace, in dBFS |

Display: the top trace is the spectrum in dBFS (0 dB is a full-scale
tone), averaged over recent rows; where several FFT bins share a screen
pixel the trace shows the strongest, so a narrow carrier is not averaged
away. The waterfall is one blue hue from dark (weak) to light (strong),
newest row at the top, about 20 s of history at 25 rows per second. The
orange line is the VFO, the shaded band the demodulator's passband, and
the level readout is the strongest bin inside that passband. Retuning
the hardware clears the waterfall, because old rows would sit at the
wrong frequencies.

Default settings: 2.048 MS/s, 8192-point FFT (250 Hz per bin), 98.0 MHz.
`--rate`, `--nfft`, `--freq`, `--antenna` and `--args` change them; `--args`
takes any SoapySDR device string, so another SoapySDR radio works the
same way.

### Signal chain

```
IQ at 2.048 MS/s -> mix VFO to 0 Hz -> lowpass, /8 -> 256 kHz
    WFM: discriminator, 75 us de-emphasis, lowpass 15 kHz, /8 -> audio
    NFM: lowpass 8 kHz, /8, discriminator (5 kHz deviation = full scale), lowpass 3.5 kHz
    AM:  lowpass 5 kHz, /8, envelope, DC removal, AGC
    USB: lowpass 4 kHz, /8, complex band-pass +300 to +3000 Hz, real part, AGC
    LSB: as USB, band-pass -3000 to -300 Hz
audio: 32 kHz, 16-bit, sent to the browser and played with Web Audio
```

Audio starts with the Start audio button, because browsers allow sound
only after a click. The bias-T is forced off when the radio opens and the
viewer has no control for it: DC on tuner 2's port destroys the 915 MHz
SAW filters.

The DSP uses about 0.37 s of one CPU core per second of IQ at
2.048 MS/s.

### Tests

```bash
cd spectrum_viewer && conda run -n sdrplay_rspduo python -m pytest -q test_dsp.py
```

On synthetic signals: each mode recovers a 1 kHz test tone with the peak
more than 20 dB above everything else between 100 Hz and 8 kHz; the USB
demodulator rejects a lower-sideband signal by more than 40 dB;
two-tone SSB keeps both pitches; a full-scale tone reads 0 dB; filters
give identical output whatever the block size. The viewer was also
checked end to end against the simulator: 25 rows per second, continuous
audio at the right pitch in every mode, and click, wheel, drag and
double-click driven through headless Chrome.

### Simulator

`--source sim` replaces the radio with stations at fixed frequencies:
AM 97.3, WFM 97.5 and 98.1, USB 97.7, LSB 98.4, NFM 98.55, and a few on
14.230 (USB), 7.200 (LSB) and 146.520 MHz (NFM). They carry test tones,
not program audio. One second of signal is built per tuner frequency and
looped, so each retune of the simulator takes about 2 s.
