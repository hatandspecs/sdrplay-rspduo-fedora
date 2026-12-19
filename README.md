# SDRplay RSPduo: documents, Fedora install, spectrum viewer

Vendor documents for the SDRplay RSPduo receive SDR, an install-and-test
script for Fedora, and a browser spectrum viewer and receiver. The radio
is the receiver for the 915 MHz weak-signal listener in
`mesh-geo-analysis` (see `docs/MESH-WEAK-SIGNAL-TECHNIQUES.md`, "Hardware and
first light").

## Quick start: Fedora and an RSPduo

The goal: run the RSPduo from a Fedora laptop through SoapySDR, in a
graphical program that tunes, shows the spectrum and waterfall, reads
signal levels, and demodulates. The program is SDR++, from Fedora's
repositories. Tested on Fedora 45, x86_64, with SELinux enforcing.

```
RSPduo (USB) -> SDRplay API service -> SoapySDRPlay3 driver -> SoapySDR -> SDR++
```

Six steps: check USB, get SDRplay's installer, install the API, install
the SoapySDR driver and SDR++, connect antennas, run SDR++.

**Needs:** `sudo` and `git`. Everything comes from Fedora's packages
except SDRplay's API, which SDRplay distributes, and the SoapySDRPlay3
driver, which is built from source. Conda is not needed for this path;
it is used only by the optional browser viewer at the end.

Every command below runs from the repository root:

```bash
git clone https://github.com/hatandspecs/sdrplay-rspduo-docs.git   # or an existing clone
cd sdrplay-rspduo-docs
```

### 1. Plug in the radio and check that Fedora sees it

```bash
lsusb -d 1df7:3020
lsusb -t | grep -i 'vendor specific'
```

Expect `ID 1df7:3020 SDRplay RSPduo` from the first, and `480M` at the
end of the second line (USB 2.0 high speed). Fedora names the radio
before any SDRplay software is installed. Nothing from the first
command means a bad cable or port; `12M` means a hub or cable that
cannot carry the sample stream. More detail, and how to read
`lsusb -v` and the device permissions:
[docs/fedora-usb.md](docs/fedora-usb.md).

### 2. Download SDRplay's Linux API installer into `refs/`

SDRplay's files are not redistributed in this repository, so `refs/`
starts empty on a fresh clone.

```bash
mkdir -p refs
curl -L -o refs/SDRplay_RSP_API-Linux-3.15.2.run \
    https://www.sdrplay.com/software/SDRplay_RSP_API-Linux-3.15.2.run
```

The install script checks its SHA-256 before running it, expecting
`3a97ca764263bbe76fb0f2220e6408942357e8864c19e1408a6d6987af382fe3`
(matched by a fresh download on 2026-12-19). `refs/` has to be inside
this repository: the script looks for the file there.

### 3. Install the SDRplay API and test it from Fedora's side

```bash
./install_sdrplay_fedora.sh --system-only
```

The SDRplay installer is interactive: RETURN to show the license, `q`
to leave the pager, `y` to accept, `y` for the default paths. The
script then labels the API service for SELinux and runs a C self-test
against the API. The tests check the software stack and the USB link,
not RF performance. With `--system-only`, the three conda rows below
report SKIP:

| Test | Passing means |
|---|---|
| Service | `sdrplay.service` is running under systemd |
| Library | `libsdrplay_api.so.3` is in the linker cache |
| SoapySDR driver (conda) | SoapySDR in the conda env loads the `sdrplay` driver |
| USB | `lsusb` sees `1df7:3020` |
| C self-test | The API opens the radio and streams from one tuner, then both, without dropped samples, and reads the bias-T as off |
| SoapySDR enumeration (conda) | SoapySDR in the env lists the RSPduo |
| Python capture (conda) | One second of samples arrives at the right rate. Fails on this machine as of 2026-12-19 ("no match"); Python control of the radio is deferred |

It ends with `all checks passed`. `./install_sdrplay_fedora.sh
--system-only --test-only` reruns the tests alone, for example after a
replug or a reboot. Details of each test are under "Tests and what a pass means".

### 4. Install SoapySDR, its SDRplay driver, and SDR++

```bash
./install_sdr_apps_fedora.sh
```

This installs SoapySDR and SDR++ (`sdrpp`) with dnf, then builds the
SoapySDRPlay3 driver against Fedora's SoapySDR and installs it under
`/usr/local`. Fedora's SDR++ is built without SDRplay support and
reaches the radio through SoapySDR, so it needs this driver; the copy
in the conda env (if built) is invisible to it. Expect
`PASS  system SoapySDR finds the RSPduo` and `all checks passed`.
`--test-only` reruns its checks.


### 5. Which antenna goes on which tuner

The RSPduo has three inputs, labeled on the top of the case. Both 50 ohm
ports cover 1 kHz to 2 GHz with the same built-in front-end filters; the
difference is that **only tuner 2 has a bias-T**, a switchable 4.7 V
supply for powering a preamplifier at the antenna.

| Input, as labeled | Name in SDR++ | Plug in | Keep off it |
|---|---|---|---|
| Tuner 1, 50Ω | `Tuner 1 50 ohm` | Any 50 ohm VHF or UHF antenna, and anything DC can damage: an inline band-pass or SAW filter, a filtered preamplifier with its own supply | |
| Tuner 2, 50Ω, BIAS | `Tuner 2 50 ohm` | A second 50 ohm antenna; an active antenna or masthead preamplifier that expects 4.7 V from the receiver | Filters and anything else DC damages, unless a DC block sits in line |
| Tuner 1, HIGH Z (screw terminals P, N, GND) | `Tuner 1 Hi-Z` | HF wire antennas below 30 MHz, balanced or unbalanced, into the supplied screw-terminal plug (1 kohm input; wiring per the datasheet) | Anything above 30 MHz |

**Reading the table.** One row per input. The middle column is the name
in SDR++'s antenna list. Single-tuner mode switches between the two
50 ohm ports in software, so both antennas can stay connected. Today the
choice between the two 50 ohm ports costs no signal either way; it
matters once something DC-sensitive goes in a line.

#### The bias-T, and what DC destroys

- **The bias-T puts DC on tuner 2's port only when software turns it
  on.** SDRplay's API specification gives `biasTEnable` a default of 0
  (off), and the API applies its defaults each time a program opens the
  radio.
- **Any program using the radio can turn it on.** SDRuno and SDRconnect,
  SDRplay's own programs, remember settings between sessions, so a
  bias-T switched on there comes back on the next time that program opens
  the radio. SoapySDR programs can set the driver's `biasT_ctrl`: Gqrx
  through its device string (`biasT_ctrl=true`), SDRangel through its
  device settings. SDR++'s SoapySDR source has no control for it.
  SoapySDRPlay3 0.5.3 does not change it when the radio opens.
- **This repository's tests force it off.** The C self-test and the
  Python capture write it off and fail if it reads back on.
- **Whether it survives a power cycle** is not stated in SDRplay's
  documents; the API's defaults-on-open behavior suggests the setting
  lives in software, not in the radio.
- **DC destroys a SAW filter.** The GPIO Labs 915 MHz band-pass filters
  used with this radio are rated "destroyed by DC". Two protections,
  both kept: the filter goes on tuner 1, which has no bias-T to supply
  DC, and an SMA DC block sits between any filter and the RSPduo. A
  resistive splitter passes DC, so a bias-T on the far side of one
  reaches a filter too.
- **What would put a filtered line on tuner 2:** a preamplifier at the
  antenna that takes its power from the bias-T. Then the line goes on
  tuner 2 with the bias-T deliberately on, and the filter sits on the
  antenna side of the preamplifier or behind a DC block.

#### This station's setup

A Tenmory 915 MHz whip on tuner 1, because a 915 MHz SAW filter goes in
that line later, and a 2 m / 70 cm SignalStuff Signal Stick on tuner 2,
which has nothing DC can damage. Checked four ways on 2026-12-19:

| Check | Finding |
|---|---|
| Datasheet | Bias-T "Tuner 2 Port only"; tuner 1 carries the 50 ohm port and the HIGH Z terminals |
| Case labels | Left socket `BIAS 50Ω Tuner 2` holds the Signal Stick; middle socket `50Ω Tuner 1` holds the 915 MHz whip |
| SoapySDRPlay3 source | `Tuner 1 50 ohm` and `Tuner 1 Hi-Z` select API tuner A; `Tuner 2 50 ohm` selects tuner B |
| Self-test, dual tuner at 100 MHz, same fixed gain on both | Peak 4595 on tuner B against 1131 on tuner A, about 12 dB more on tuner B |

**Reading the table.** The first three rows establish that the labels,
the software names and the bias-T agree. The last row checks the actual
cabling: 100 MHz is in the FM broadcast band, where the longer Signal
Stick picks up far more than a 19 cm 915 MHz whip, so the tuner with the
higher peak is the one carrying the Signal Stick. A peak is one sample
and a rough measure, but 12 dB is well beyond its scatter. Peaks are in
ADC counts out of 32767.

**Input limit.** 0 dBm continuous, 10 dBm briefly. A handheld
transmitter a few meters from a receive antenna can exceed it; a 30 dB
pad in line protects the input when transmitting nearby.

### 6. Run SDR++: tune, watch the waterfall, read levels, demodulate

Fedora's SDR++ ships its SoapySDR plugin but its default config does not
load it, so `SoapySDR` is missing from the Source list until
`sdrpp_enable_soapy.sh` adds it. SDR++ writes that config on its first
start, so on a fresh install:

```bash
sdrpp                      # first start: creates ~/.config/sdrpp/config.json; close it
./sdrpp_enable_soapy.sh    # adds the SoapySDR source (backup kept); SDR++ must be closed
sdrpp
```

`install_sdr_apps_fedora.sh` runs `sdrpp_enable_soapy.sh` itself when the
config already exists. The default config also lists sources whose
plugins Fedora does not ship, "SDRplay Source" among them; they fail to
load and do no harm.

1. Menu (top left) > **Source**: `SoapySDR`. Device: the entry ending
   `- Single Tuner`. Sample rate 2 MS/s. Antenna: the port from the
   table above. Gain: automatic on, `RFGR` 4 to start.
2. Press play (top left). The spectrum trace and the waterfall start.
3. **Tune:** click in the waterfall to move the receiver there, type a
   frequency into the large display at the top, or scroll over one of
   its digits.
4. **Observe:** the zoom and the spectrum's top and bottom (sliders at
   the right edge) set what the waterfall shows.
5. **Read levels:** the spectrum's vertical scale is in dB; the meter
   in the top bar shows the signal-to-noise ratio of the tuned channel.
6. **Demodulate:** menu > **Radio**: WFM for FM broadcast, NFM for 2 m
   and 70 cm voice and weather radio, AM for airband, USB or LSB for
   sideband. Bandwidth and squelch are set there too.

First signals that are on the air nearly everywhere: FM broadcast (88 to
108 MHz, WFM) and NOAA Weather Radio (162.400 to 162.550 MHz, NFM).

Gqrx works through the same driver as a second SoapySDR receiver:
`sudo dnf install gqrx`, then device string `soapy=0,driver=sdrplay`.

### Optional: conda env and the browser viewer

```bash
./install_sdrplay_fedora.sh      # without --system-only: adds the conda env (needs conda)
conda run -n sdrplay_rspduo python spectrum_viewer/viewer.py               # open http://127.0.0.1:8073/
conda run -n sdrplay_rspduo python spectrum_viewer/viewer.py --source sim  # no radio needed
```

The full run builds the conda env `sdrplay_rspduo` and its own copy of
the driver, for the repository's browser viewer and Python tests. The
viewer reaches the radio through the env's SoapySDR from Python, which
is the path failing on this machine as of 2026-12-19; `--source sim`
gives simulated stations around 98 MHz without the radio.

## Ready-made receivers: SDR++ and Gqrx

Fedora packages SDR++ (`sdrpp`), Gqrx and SDRangel, all built without
SDRplay support because the SDRplay API is closed source. SDR++ and Gqrx
reach radios through SoapySDR, so `install_sdr_apps_fedora.sh` builds
SoapySDRPlay3 against Fedora's system SoapySDR and installs it to
`/usr/local/lib64/SoapySDR/modules0.8`, a path Fedora's SoapySDR searches
and dnf does not own. The conda env keeps its own copy for the spectrum
viewer: SoapySDR loads modules only from its own install root. The build
runs with conda removed from the PATH, since CMake would otherwise pick up
the env's SoapySDR and compilers.

SDR++ is the preferred receiver: light, fast waterfall, every common
demodulator, and a frequency manager, recorder and scanner built in.

| Step in SDR++ | Setting |
|---|---|
| Source | `SoapySDR`, then pick an RSPduo device from the list (the driver lists single-tuner, dual-tuner and master/slave modes as separate entries; single tuner is the one to start with) |
| Antenna | `Tuner 1 50 ohm`, `Tuner 1 Hi-Z` (below 30 MHz, high-impedance wires) or `Tuner 2 50 ohm` |
| Sample rate | 2 MS/s is a comfortable start; higher widens the view and costs CPU |
| Gain | `IFGR` and `RFGR` are gain reductions: higher means less gain |
| Play button | Top left starts streaming |

Gqrx: at the device dialog, choose the SDRplay entry or type the device
string `soapy=0,driver=sdrplay`.

## Files

| File | What it is |
|---|---|
| `install_sdrplay_fedora.sh` | Installs the API, labels it for SELinux, builds the SoapySDR driver into the conda env, runs the tests |
| `sdrpp_enable_soapy.sh` | Adds the SoapySDR source to SDR++'s config, which Fedora's default config leaves out |
| `install_sdr_apps_fedora.sh` | Installs SoapySDR and SDR++ from Fedora and builds the SoapySDR driver for the system SoapySDR |
| `sdrplay_selftest.c` | C test against the SDRplay API: version, device list, single-tuner then dual-tuner streaming, sample rates, dropped data, bias-T off |
| `environment.yaml` | Conda env `sdrplay_rspduo`: SoapySDR, compilers, cmake, numpy, scipy, aiohttp, pytest |
| `docs/` | My own notes: [fedora-usb.md](docs/fedora-usb.md) |
| `refs/` | SDRplay's documents and Linux API installer (gitignored; table below) |
| `spectrum_viewer/` | Browser spectrum viewer and receiver (below) |
| `build/` | Created by the install script: SoapySDRPlay3 source and the compiled self-test |

Vendor documents, in `refs/`, which is gitignored: SDRplay's files are
not redistributed here, so a fresh clone needs them downloaded again from
sdrplay.com. "Dated" is each PDF's creation date from its metadata,
which approximates the revision date; filenames keep the vendor names
with the upload prefix removed.

| File | Pages | Dated | Contents |
|---|---|---|---|
| `refs/RSPduo_Datasheet.pdf` | 2 | 2020-06 | Specifications: coverage, ADC, tuners, noise figure, inputs, power |
| `refs/SDRplay_API_Specification_v3.15.pdf` | 41 | 2024-05 | The hardware API (`sdrplay_api.h`) that SDRconnect, SoapySDRPlay3 and custom code all sit on: device selection, RSPduo single, dual and master/slave modes, parameters, streaming callbacks. Downloaded from api.sdrplay.com 2026-12-15 |
| `refs/SDRplay_RSP_API-Linux-3.15.2.run` | | | Linux installer for API 3.15 (Makeself archive): library, service daemon and headers for amd64, arm64 and armhf. SHA-256 `3a97ca76...382fe3` |
| `refs/SDRplay-nRSPduo-Marketing-Flier-R1P0.pdf` | 2 | 2026-03 | Product flier for the nRSPduo (image only, no extractable text) |
| `refs/SDRconnect_WebSocket_API.pdf` | 7 | 2026-11 | SDRconnect WebSocket API 1.0.4: JSON control messages and binary sample streams; applies to SDRconnect GUI, SDRconnect Headless and the nRSP-ST |
| `refs/SDRconnect_WebSocket_API_nRSP-ST.pdf` | 2 | 2026-11 | Supplement: the API built into nRSP-ST firmware v1.0.23 and later, on port 5454, without an SDRconnect client |
| `refs/NodeRed_Module_Example.pdf` | 4 | 2026-01 | Driving SDRconnect's module system from Node-RED over the WebSocket interface (Windows example) |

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

`--test-only` runs the tests alone. `--system-only` skips steps 3 and 4
and the conda tests, and compiles the self-test with Fedora's `gcc`; it is
all SDR++ and Gqrx need, with `install_sdr_apps_fedora.sh` after it.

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
