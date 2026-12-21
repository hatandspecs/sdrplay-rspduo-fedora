# AGENTS.md — SDRplay RSPduo on Fedora

Install, test and use an SDRplay RSPduo on Fedora: two install scripts, a
C self-test against the SDRplay API, my notes in
`docs/`, and SDRplay's documents in `refs/`. The RSPduo is the receiver for
the 915 MHz weak-signal listener in `mesh-geo-analysis`
(`docs/MESH-WEAK-SIGNAL-TECHNIQUES.md`, "Hardware and first light"). The
first-light write-up is `_articles/rspduo-first-light-2026-12.md` in
`hamradio-source`, `published: false`.

The repository was renamed from `sdrplay-rspduo-docs` to
`sdrplay-rspduo-fedora` on 2026-12-19, locally and on GitHub (GitHub
redirects the old URL). Related upstream and downstream names are to be
renamed later, at the user's decision.

## Start here

| Read | For |
|---|---|
| `README.md` | Quick start (six steps), install details, tests |
| `install_sdrplay_fedora.sh` | SDRplay API, SELinux label, conda env and its driver, tests |
| `install_sdr_apps_fedora.sh` | SoapySDR and SDR++ from dnf (Gqrx dropped 2026-12-19: one program for first light), the system SoapySDR driver, tests |
| `docs/fedora-usb.md` | What `lsusb` shows for the radio and how to read it |
| `refs/` | Vendor PDFs and the API installer; gitignored |
| `python/fm_radio.py` | Example: FM broadcast receiver reading the radio directly through SoapySDR |
| `~/git_repos/SDRScannerPy` | The Python band scanner, moved out 2026-12-20; its own AGENTS.md |

## Where it stands (2026-12-19)

- **The radio enumerates**: `1df7:3020`, 480M, `Driver=[none]`, confirmed
  by the user on the laptop.
- **`install_sdrplay_fedora.sh` ran 2026-12-19: 8 of 9 checks passed.**
  API 3.15 installed, service running, SELinux label set, conda driver
  built, C self-test passed on one tuner and on both (0 gaps), SoapySDR
  enumerated the radio. The Python capture failed with
  `SoapySDR::Device::make() no match`, one second after the enumeration
  test. Cause, found 2026-12-19: Python must name the RSPduo mode
  (`driver=sdrplay,mode=ST`); see the conda Python bullet below. The
  capture now opens that way; not yet rerun. Both install scripts need
  the user's sudo password and the SDRplay installer is interactive, so
  the user runs them and pastes the output back. Quick-start steps 1
  (USB) and 2 (download) were run by the user 2026-12-19; the download
  matched the script's SHA-256.
- **First-light goal (the user's, 2026-12-19):** run the RSPduo from the
  laptop through SoapySDR in a graphical program that tunes, shows the
  waterfall, reads levels and demodulates. That is SDR++ (Fedora
  `sdrpp`). Of the SoapySDR wiki's graphical platforms, Fedora 45 has
  SDR++, Gqrx (via gr-osmosdr), SDRangel (`libinputsoapysdr.so`) and
  Quisk; CubicSDR and SigDigger are in neither Fedora nor Flathub.
- **The browser spectrum viewer was removed 2026-12-19**, at the user's
  call: SDR++ does everything it did, and it had only ever run on its
  simulator, since it opened the radio through the failing conda Python
  path. It is in git history (`spectrum_viewer/`, commit 662ab90).
- **The Python scanner and FM radio moved out on 2026-12-20**, to their
  own repository SDRScannerPy (`~/git_repos/SDRScannerPy`, GitHub
  `hatandspecs/SDRScannerPy`, private), extracted with `git filter-repo`
  so their history went with them. Their notes, tests and to-dos live
  there. `fm_radio.py` came back on 2026-12-20, to `python/` with its own
  copy of `soapy_env.py` and its test, as the concise direct-control
  example; SDRScannerPy is only the scanner now. Both run in this
  repository's conda env `sdrplay_rspduo`,
  since that is where the SoapySDRPlay3 module is built: keep its
  Python packages (numpy, scipy, aiohttp, ai-edge-litert) in
  `environment.yaml` while that holds.
- **Lead for the Python work, untested:** Fedora packages
  `python3-SoapySDR` 0.8.1, the same SoapySDR that SDR++ uses here and
  that sees the radio. Plain `python3` with it may open the RSPduo and
  sidestep the conda failure. The user chose conda for the build on
  2026-12-16, so moving to a dnf Python package is the user's call, not
  a default.
- **The quick start uses `--system-only`** (added 2026-12-19): API,
  SELinux and the C self-test compiled with Fedora's `gcc`, no conda.
  Checked with a fake `lsusb` hiding the radio: software rows pass.
- **Python must name the RSPduo mode to open it.**
  `SoapySDR.Device("driver=sdrplay")` raises "no match" from conda
  Python, though enumeration from Python returns all four modes and
  `SoapySDRUtil --probe` opens the radio from C++.
  `"driver=sdrplay,mode=ST"` (single tuner) opens it
  (`diagnose_soapy_python.sh`, run 2026-12-19, section 6). Not timing;
  10 retries over 10 s had all failed. Every program and the installer's
  capture check now default to `mode=ST`. Dual-tuner work would need
  `mode=DT` and is untried.
- **Conda SoapySDR finds its driver through `$CONDA_PREFIX`**, not its
  own prefix, and ignores `SOAPY_SDR_ROOT`. `~/.conda/envs/sdrplay_rspduo/bin/python`
  run by path from `(base)` loads no sdrplay module and gives the same
  "no match" error, even with `mode=ST`. `soapy_env.py` (in `python/`, and
  a copy in SDRScannerPy) sets `CONDA_PREFIX` to `sys.prefix`; every
  program imports it before SoapySDR. `conda run` and `conda activate` need no help.
- **The sdrplay driver logs the serial at INFO** on every open and tuner
  swap (`SerNo: ...`). `soapy_env.py` sets the SoapySDR log level to
  WARNING. Any new program must import it, or terminal captures pasted
  into an article will carry the serial.
- **`install_sdr_apps_fedora.sh` ran clean 2026-12-19**, twice (the second
  installed nothing and passed again): `sdrpp` 1.2.1-9, `SoapySDR-devel`,
  driver in `/usr/local/lib64/SoapySDR/modules0.8`, system
  `SoapySDRUtil --find` lists four modes. `--system-only` also ran clean
  the same day. Next: run `sdrpp` (article step 6). dnf's "pending
  offline transaction will be invalidated" warning cancels a scheduled
  OS update; unrelated to the radio.
- **Bench setup:** the SignalStuff Signal Stick (2 m / 70 cm) on tuner 2,
  the Tenmory 915 MHz whip on tuner 1, on a tripod on the kitchen table.

## Things that cost a lot to rediscover

- **Fedora's SDR++, Gqrx and SDRangel have no SDRplay support.** The API
  is closed, so Fedora's `sdrpp` ships `soapy_source.so` but no
  `sdrplay_source`, and SDRangel has no SDRplay plugin. SDR++ and Gqrx
  reach the RSPduo only through SoapySDR plus a SoapySDRPlay3 build.
- **There are two copies of the SoapySDRPlay3 driver on purpose.**
  SoapySDR loads modules only from its own install root. The conda env
  `sdrplay_rspduo` (Python: SDRScannerPy) gets one from
  `install_sdrplay_fedora.sh`; Fedora's system SoapySDR (SDR++, Gqrx)
  gets one in `/usr/local/lib64/SoapySDR/modules0.8` from
  `install_sdr_apps_fedora.sh`. Fedora's SoapySDR 0.8.1 searches that
  path (`SoapySDRUtil --info` lists it) and dnf owns nothing there.
- **The system build runs with conda off the PATH.** With conda base
  active, CMake finds conda's SoapySDR config and compilers first and
  builds a module Fedora's SoapySDR cannot load. The script sets
  `PATH=/usr/bin:/usr/sbin` and unsets the conda variables.
- **`refs/` is gitignored and empty on a fresh clone.** The installer is
  at `https://www.sdrplay.com/software/SDRplay_RSP_API-Linux-3.15.2.run`
  (checked 2026-12-19, served as `application/x-makeself`); the script
  checks its SHA-256. Moved from the repository root on 2026-12-19; the
  script's `RUN_FILE` points into `refs/`.
- **Two installer messages are harmless on Fedora**: "Failed to restart
  udev.service: Unit udev.service not found" (Fedora's unit is
  `systemd-udevd`, so SDRplay's hwdb is not reloaded until reboot;
  Fedora's own hwdata already names the radio) and "USB name database
  not found". The installer asks for a reboot; the hardware tests passed
  without one.
- **SDRplay's license, section 6**: the software "may, without further
  notification, transmit details of any radio device using the Software
  ... to an SDRplay server". Quoted in the first-light article.
- **The SDRplay installer expects Debian.** It calls
  `dpkg --print-architecture`; the script supplies a stand-in `dpkg` for
  that one call. SELinux is enforcing on this machine, so the service
  binary is labeled `bin_t`.
- **Tuner choice is about the bias-T.** Both 50 ohm ports cover 1 kHz to
  2 GHz with the same front-end and notch filters; only tuner 2 has the
  4.7 V bias-T. Anything DC destroys (the GPIO Labs 915 MHz SAW filters)
  goes on tuner 1. The bias-T, the FM notch and the DAB notch all
  default to off in the API (spec v3.15, `sdrplay_api_RspDuoTunerParamsT`),
  SoapySDRPlay3 0.5.3 does not set them on open, and SDR++'s SoapySDR
  source has no control for them. **DC appears only when a program turns
  the bias-T on**, but any program can: SDRuno and SDRconnect remember it
  between sessions, Gqrx sets it from a device string (`biasT_ctrl=true`),
  SDRangel from its device settings. Hence both protections, tuner 1 and
  a DC block. Whether the setting survives a power cycle is not stated in
  SDRplay's documents. The README's "The bias-T, and what DC destroys"
  holds the full reasoning and the four-way check of the cabling
  (2026-12-19).
- **The FM notch costs more than 3 dB on 144 to 148 MHz** (datasheet).
  Off by default; keep it off for 2 m.
- **Fedora gives the logged-in user access without SDRplay's udev rule.**
  systemd's `70-software-radio.hwdb` lists `1df7:3020` as
  `ID_SOFTWARE_RADIO=1`, and `70-uaccess.rules` adds a seat ACL
  (`getfacl` shows `user:natale:rw-`). The device node shows
  `crw-rw-r--+`.
- **`iSerial 0`:** the USB descriptor has no serial string. The API and
  SoapySDR report the serial; keep it out of articles and screenshots.
- **Input limit 0 dBm continuous, 10 dBm briefly.** Free-space estimates
  in the first-light article: a 5 W handheld at 3 m is about +12 dBm.
  The APRS gateway (antenna at 27 ft, run at 5 to 75 W) can exceed the
  limit on the Signal Stick; its power on the bench day is an open
  question. A 30 dB pad in the 2 m line covers it.
- **Fedora's SDR++ has no SoapySDR source until its config gets one.**
  `sdrpp` 1.2.1-9.fc45 ships `soapy_source.so`, but the default
  `~/.config/sdrpp/config.json` (written on first start) has no
  `soapy_source` instance and lists 11 sources whose plugins Fedora does
  not ship, "SDRplay Source" among them. Symptom: SDR++ runs, no
  SoapySDR in the Source list, `"source": ""`. `sdrpp_enable_soapy.sh`
  adds `"SoapySDR Source": {"enabled": true, "module": "soapy_source"}`
  with a timestamped backup; SDR++ must be closed, because it rewrites
  the file. Applied to the user's config 2026-12-19 (backup
  `config.json.bak-20261219-144843`).
- **SDR++ first-use defaults (1.2.1, 2026-12-19), all wrong for
  first light:** Source `Audio` (the sound card) until SoapySDR is
  chosen; then the driver's first entry everywhere: 62.5 kHz sample
  rate, `Tuner 1 50 ohm`, AGC off with `IFGR` 20 and `RFGR` 0 (full
  gain); WFM 150 kHz and 50 µs de-emphasis. US FM needs 200 kHz and
  75 µs; Band Plan `General`, which ends 40 m at 7.2 MHz
  (Region 1). The `USA` plan has US edges (40 m to 7.3 MHz). The article's step 6 has the table.
- **SDR++ center tuning (the ⌖ button beside the frequency) parks the
  VFO on the zero IF DC spike**, which CW mode turns into a steady tone
  that follows the VFO. Normal tuning (⇆) with the VFO 10 kHz or more off
  center avoids it. Seen 2026-12-19 on 20 m and 40 m.
- **With AGC on, SDR++'s `IFGR` slider shows the stored value, not the
  AGC's.** Seen 2026-12-19: switching to fixed `IFGR` 30 moved levels
  10 dB on tuner 1 and 2 dB on tuner 2, both showing 20 under AGC.
- **SDR++ runs as a native Wayland client here** (GLFW 3.4, connected
  to `wayland-0` only), so the touchscreen most likely does nothing;
  trackpad two-finger scroll works as a wheel. `env -u WAYLAND_DISPLAY
  sdrpp` would run it under XWayland; untried.
- **SoapySDRPlay3 lists the RSPduo once per mode**: `- Single Tuner`,
  `- Dual Tuner`, `- Master`, `- Master (RSPduo sample rate=8Mhz)`
  (modes ST, DT, MA, MA8). `- Slave` appears only while another program
  holds Master; the 2026-12-19 run listed four. Single tuner can switch antenna ports while streaming; dual
  tuner has no Hi-Z. Gains are `IFGR` (20 to 59) and `RFGR` (0 to 9),
  both reductions.
- **A shallow clone of tag `soapy-sdrplay3-0.5.3` warns "is not a
  commit"** (seen 2026-12-19 with `--depth 1 --branch`); the scripts use a
  full clone plus `checkout`, untested on this machine until the first
  install run. If that checkout fails, the tag is the first suspect.
- **Fedora's `rtl-433` links SoapySDR**, so it can decode 433 MHz sensors
  through the system driver once `install_sdr_apps_fedora.sh` has run.
  Not part of any script.

## How I work — standing preferences

These are the same in every repository of mine. They are restated in each one
so that any assistant reads them, not only the one configured on my machine.

**Git is mine.** Never run `git commit` or `git push`, in any repository, for
any reason. Reading history is encouraged — `log`, `diff`, `status`, `show` —
and so is telling me when a good commit point has been reached, or drafting a
commit message for me to use. Finish the work, leave it uncommitted, and say
what changed and where.

**Hardware is mine.** Do not build SD-card images, `rsync` to a device, open an
`ssh` session to one, or run anything on a Raspberry Pi or the cyberdeck unless
I ask in that message. Hand me the exact commands to copy and paste — one block
per step, in order — say what each should print, and stop. I will run them and
paste the output back. Local work in the repository needs no such restraint.

**Writing.** No British spellings; US throughout. Design documents are
declarative: no hero's-journey narrative, no second-person "you", and never
state something as fact and then refute it a few lines later. For an article
already published, ask whether I want a dated update section or an in-place
rewrite. A dated update is the better default, because the wrong turns are part
of why a piece is worth reading, but it is my call rather than a rule. Do not repeat
a warning I have already acknowledged.

**Images.** Look at any photograph or screenshot before adding it to an
article, a slide deck, or a repository. Phone numbers show up in radio screens
and log captures, coordinates show up in beacon lines and station pages, and
backgrounds show rooms. Say what you found and redact it rather than guess.

**Destructive commands.** `/dev/sdX` stays a placeholder in any flashing or
disk-writing instructions. Never substitute a real device node.

**Amateur radio.** Test traffic uses my own callsign and its SSIDs — never
another operator's call, unless I explicitly ask for one.

**Working style.** I start fresh sessions often rather than carrying one for
weeks, so assume no memory of previous conversations. Everything you need
should be in this file or in the documents it points at.

**Keeping this file true is part of the work.** Anything dated here records
what was true on that date, not what is true now — check it against the
repository before relying on it, and correct it when it is wrong. When a
session has changed how the project works, turned up a gotcha worth the next
session not rediscovering, or outdated something in a "where it stands"
section, propose the edit to this file before the session ends. Do not wait to
be asked, and do not save it for a tidy-up later: the next session starts cold,
and this file is most of what it gets.
