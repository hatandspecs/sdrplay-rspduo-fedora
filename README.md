# SDRplay RSPduo: documents and Fedora install

Vendor documents for the SDRplay RSPduo receive SDR, and install-and-test
scripts for Fedora that end in SDR++ running the radio. The radio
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
it is used only by the optional conda install at the end.

Every command below runs from the repository root:

```bash
git clone https://github.com/hatandspecs/sdrplay-rspduo-fedora.git   # or an existing clone
cd sdrplay-rspduo-fedora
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
| Python capture (conda) | One second of samples arrives at the right rate. Opens with `driver=sdrplay,mode=ST`; the bare `driver=sdrplay` fails with "no match" |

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

### Optional: the conda env

```bash
./install_sdrplay_fedora.sh      # without --system-only: adds the conda env (needs conda)
```

The full run builds the conda env `sdrplay_rspduo` and its own copy of
the driver, for Python programs such as SDRScannerPy. Python opens the
radio only when the device string names the RSPduo mode:
`driver=sdrplay,mode=ST` for a single tuner. Plain `driver=sdrplay`
fails with `SoapySDR::Device::make() no match`. So does SoapySDR when
`CONDA_PREFIX` names another env, because it looks for its driver
there; `python/soapy_env.py` corrects that for programs that import it.
`diagnose_soapy_python.sh` checks enumeration and opening step by step.

## Python: driving the radio directly

`python/fm_radio.py` is a broadcast FM receiver in under 200 lines,
written as an example of reading the RSPduo from Python with nothing in
between: SoapySDR hands it raw complex samples, numpy and scipy
demodulate them, and `aplay` plays the audio. It shows the pieces any
such program needs: opening the radio by device string, setting the
sample rate, bandwidth, antenna and gain, tuning off the station so the
radio's DC spike misses it, and reading the stream in blocks.

Close SDR++ first, since only one program can hold the radio, then:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python && ~/.conda/envs/sdrplay_rspduo/bin/python fm_radio.py 93.7
```

While it plays, type a frequency in MHz and Enter to retune, or `q` to
quit. `--antenna "Tuner 1 50 ohm"` picks the other input.

`python/soapy_env.py` is imported before SoapySDR. It points SoapySDR at
this env's driver (see the `no match` note above) and keeps the driver's
log, which includes the radio's serial number, out of the terminal.
`python/test_fm_radio.py` checks the demodulator on a synthetic station,
no radio needed:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python && ~/.conda/envs/sdrplay_rspduo/bin/python -m pytest -q test_fm_radio.py
```

A full program built the same way is
[SDRScannerPy](https://github.com/hatandspecs/SDRScannerPy), a band
scanner with a desktop window, in its own repository. It runs in this
repository's conda env, so install here first.

## Ready-made receivers: SDR++ and Gqrx

Fedora packages SDR++ (`sdrpp`), Gqrx and SDRangel, all built without
SDRplay support because the SDRplay API is closed source. SDR++ and Gqrx
reach radios through SoapySDR, so `install_sdr_apps_fedora.sh` builds
SoapySDRPlay3 against Fedora's system SoapySDR and installs it to
`/usr/local/lib64/SoapySDR/modules0.8`, a path Fedora's SoapySDR searches
and dnf does not own. The conda env keeps its own copy for Python:
SoapySDR loads modules only from its own install root. The build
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
| `environment.yaml` | Conda env `sdrplay_rspduo`: SoapySDR, compilers, cmake, and the Python packages SDRScannerPy runs on (numpy, scipy, aiohttp, ai-edge-litert) |
| `python/` | `fm_radio.py`, an FM receiver reading the radio straight from Python; `soapy_env.py`; a test |
| `docs/` | My own notes: [fedora-usb.md](docs/fedora-usb.md) |
| `refs/` | SDRplay's documents and Linux API installer (gitignored; table below) |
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
SDR++  (Fedora sdrpp)                    SDRScannerPy  (conda env)
   |                                        |
SoapySDR  (Fedora, open source)          SoapySDR  (conda env)
   |                                        |
SoapySDRPlay3  (/usr/local/lib64, MIT)   SoapySDRPlay3  (built into the env)
   |                                        |
   +-------------------+--------------------+
                       |
            libsdrplay_api.so.3  (/usr/local/lib, closed)
                       |
            sdrplay_apiService  (systemd, root, closed)
                       |
            RSPduo (USB 1df7:3020)
```

Everything above the API library is open source. SoapySDRPlay3 is MIT
licensed and built from source for each SoapySDR that uses it.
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
