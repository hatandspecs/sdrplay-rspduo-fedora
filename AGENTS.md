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
| `python-scanner/README.md` | The Python FM radio and band scanner: page, groups, internals, tests (directory renamed from `python/` on 2026-12-19) |
| `refs/` | Vendor PDFs and the API installer; gitignored |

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
- **Python programs added 2026-12-19.** `fm_radio.py 93.7` played music
  from the radio on 2026-12-19, run by path from `(base)`. The scanner
  opened the radio the same day and locked on 120.000 MHz (5 x 24 MHz,
  a reference harmonic) for good; it had not yet completed a sweep on the
  radio, so real sweep time is still unmeasured. Since then, at the user's
  request: AM and FM broadcast bands (WFM demod in `demod.py`, locked at
  1 MS/s), four hold modes, ◀ ▶ seek and ◀◀ ▶▶ scan with a cursor,
  direct tuning by typed MHz, a typed and per-row skip list, a
  steady-carrier release rule, harmonic lockouts on every channel that is
  a multiple of 24 MHz, and one-window bands centered on themselves
  (preselector). 20 tests pass on `SimRadio`. None of this has run on the
  radio yet. DSP is NumPy and `scipy.signal` at the user's request
  (generally regarded packages, not hand-rolled).
- **The scanner never changes the sample rate after startup** (since
  2026-12-19). The first live run died with `sdrplay_api_Update ...
  ServiceNotResponding` then `readStream returned -1`, after switching
  8 MS/s to 250 kS/s and back on each stop. Stops now channelize the
  8 MS/s stream in software (`demod.Channelizer`); only tuner positions
  retune, and `SoapyRadio.tune` skips a repeat frequency. Do not
  reintroduce per-stop rate or bandwidth changes. A read error restarts
  the stream, and the scanner thread reports and retries instead of
  dying.
- **Tier 2 live tests ran once, 2026-12-19, 6 of 6 passed** with the
  user's one-time permission (`test_live.py`, `RSPDUO_LIVE=1`). Measured:
  - 8.08 MS/s sustained;
  - 144.000 MHz harmonic at 22 dB;
  - 29 ms median per tuner position (28 ms of it sampling), with a 1.6 s
    first position;
  - default-band sweep 0.53 to 0.6 s wall;
  - 93.7 MHz the strongest FM station at 28 dB;
  - the server at 46% of one core and 142 MB.

  Running them touches the radio: hand the user the command unless they
  say otherwise in that message. The driver prints a bare `O` per
  overflow; the app test now counts them (added after that run).
- **Driver overflow marks are counted, not printed.** The sdrplay
  driver writes a bare `O` per buffer overflow at the SSI log level,
  which `setLogLevel` does not filter; the user saw a line of 35 after
  startup. `soapy_env.py` registers a log handler that counts them. The
  scanner splits the count into sweeping (harmless) and listening (an
  audio gap, also printed), and shows both on the page. The first live
  report (2026-12-20) had listening overflows in bursts on UHF channels
  (442.650, 453.3625, 488.2875 MHz) after a long run, not at stream
  start, so the startup-stall theory does not explain them. The listen
  block costs ~22 ms of its 50 ms budget offline, so steady overload is
  not it either. The printed line now splits driver overflows (host or
  USB fell behind) from queue drops (the scanner loop stalled 0.5 s) and
  gives the longest pause between reads; read that before changing
  anything.
- **`SoapyRadio` reads on its own thread** (since 2026-12-19). The
  driver's buffer is fixed at 8 x 65536 samples, 65 ms at 8 MS/s, with no
  stream argument to enlarge it (`build/SoapySDRPlay3-system/
  SoapySDRPlay.hpp`). Reading only when the DSP was ready dropped samples
  at almost every stop, plus every few seconds on some channels (the
  user's run, after the rate fix). The binding releases the GIL in
  `readStream`. A retune clears the queue and discards blocks read before
  it; the queue is capped at 0.5 s. The scanner sorts drops into
  listening and sweeping, and ignores drops after more than 1 s without
  a read (radio off, or Hold with nothing playing). A fake device in
  `test_scanner.py` checks it without the radio. Not yet run on the radio.
- **Ctrl-C closes the pages' sockets in `on_shutdown`**; without that,
  aiohttp printed a page of CancelledError/InvalidStateError tracebacks.
- **Squelch is per group by choice.** The master squelch applies to
  every group unless its "Override master squelch" box on the Bands tab
  is checked. Overrides persist in `python-scanner/scanner_settings.json`
  (gitignored, in memory for `--source sim`).
- **Hold-mode changes apply at once**, including to a channel tuned by
  hand or found with ◀ ▶; only the Hold button keeps a channel
  regardless. The picker is a segmented button group, and volume,
  master squelch and hang sit in the left panel's Settings.
- **CB and CB sideband (added 2026-12-19).** CB is 40 AM channels as
  an explicit list (the gaps are the old radio-control frequencies).
  `cb_ssb` owns channels 36 to 40 in LSB, the US convention; unchecked,
  they are not scanned at all (the user wants no AM there). LSB/USB in `demod.py` use a complex band-pass (passes -3000 to
  -300 Hz for LSB, at least 61 dB rejection of the other side) and a slow
  AGC. Detection measures the sideband itself (`DET_CENTER_HZ`), since
  there is no carrier.
- **Every frequency has one owner (`bands.owner_map`, 2026-12-19).** The
  user's rule: unchecking a group inside another must silence it, not
  hand it back to the outer group. Gridded inner groups and NOAA
  (`OWNS_RANGE`) take their whole range from the outer group; MURS,
  FRS/GMRS and CB sideband take only their channels. Before this,
  "narrowest wins" kept 37 Railroad/VHF high pairs 2.5 to 5 kHz apart
  (15 vs 12.5 kHz grids) and one at MURS 151.82. A new group needs no
  flag unless it is a channel list that should own its whole range.
- **Spill needs unchecked channels measured.** `_sweep_step` measures
  every owner channel in the window (`KNOWN_F`) but stops only on
  checked ones, and a hit counts only if nothing within `SPILL_HZ` (30
  kHz) is `SPILL_DB` (20 dB) stronger. `PEAK_HZ` (10 kHz) alone never
  compared 12.5 kHz neighbors, so a strong station could also stop the
  scan on the channel beside it. The leak test fails if either piece is
  removed (checked by disabling the measurement).
- **Noise squelch and P25 detection (`quality.py`, 2026-12-19).** Built
  from a radio survey of 111 scanner stops plus 3 s on each of the
  user's 32 hand skips; the thresholds and the recordings' numbers are
  in `python-scanner/README.md`. Two lessons: the noise test must use
  the absolute 5-10 kHz discriminator level (58 dB re 1 Hz rms; pure
  noise is 67.6), because its ratio to the voice band calls every pause
  in a conversation noise; and P25 control channels look like clean FM
  on noise alone (quiet discriminator, steady envelope), so they need
  their own test (flat band to 2.4 kHz, four levels). NFM only, never on
  a typed frequency; a found channel's audio is held for the first half
  second. Toggles, with "Use skip list", persist in
  `scanner_settings.json`, all on by default.
- **Headless Chrome hangs, not errors, on a page script that never
  settles.** A state handler that forced a band-table redraw hung
  `--virtual-time-budget` and `--timeout` alike, with a blank page and
  nothing in the console. To find such a fault, bisect on a scratch copy
  of `python-scanner/`, served with `--source sim`; serving the HTML
  statically renders fine and hides it.
- **Heard is server-side (`scanner_heard.json`, 2026-12-19)**, up to
  5,000 entries with notes, sent whole in `hello`; each stop has an `id`,
  a UTC time and `rejected` (released by a quality check before it was
  heard). Imports merge and skip bad entries rather than raising: a
  command that raises in the radio thread sends the scanner into its
  error-recovery path.
- **Do not replace a page function by slicing to the next function's
  name.** Replacing `drawLockouts` up to `logRow` silently deleted
  `status()` and the experimental UI between them; the page loaded with
  "status is not a function". Replace exact text, then compare the
  page's function names with a copy from before the edit.
- **Scan speed is mostly the retune.** `setFrequency` blocks a median
  17 ms inside the driver. Reads are 16384 samples (a retune discards
  the read in flight), the next position is tuned before the current
  one is analyzed, and `SETTLE_S` is 10 ms against a measured settle of
  at most 5 ms (`test_settle_after_retune`, 2026-12-19). Sweep 1.34 s
  to 0.8 s. Re-measure before lowering `SETTLE_S` further.
- **The AGC moves the gain after most retunes** (2026-12-20): 3 to 9 dB,
  starting 11 to 39 ms after `setFrequency`, in 152 of 200 retunes with
  AGC on and 0 of 200 with it off. `test_settle_after_retune` turns AGC
  off to measure the tuner alone (settle at most 6 ms). A sweep reads at
  10 to 18 ms, so a few reads straddle a step. Measured the same day
  (100 retunes per case, read at 10 ms and again at 60 ms on the same
  retune): on the FM broadcast window the SNR differs by a median 0.03
  dB, 5-95% within 1.5 dB, and 700 of 700 detections agree, AGC on or
  off. So the sweep does not wait for the AGC. The lagging gain shows as
  a higher peak at 10 ms (0.49 of full scale against 0.15 at 60 ms), well
  short of clipping. On VHF high the two reads disagree both ways and as
  much with AGC off: that is bursty traffic, not gain. With AGC off the
  peak was 0.06 and VHF high gave 23 detections against 91 with it on;
  the runs were minutes apart, so unconfirmed, but do not switch to
  fixed gain without checking it costs no weak signals.
- **`test_app_end_to_end` tunes 168.000 MHz**, not 144.000: 144.000 is in
  the 2 m CW group (USB), which listens above the dial, so a bare
  carrier on the dial reads near zero there. Correct behavior, stale
  test.
- **The band plan is `python-scanner/bands.json`** (2026-12-20), or the
  file `SCANNER_BANDS` names; `bands.py` only loads, checks and answers
  ownership. Edit groups there, not in Python. Field reference: README,
  "Band plan file". Categories are `broadcast` (by the groups'
  `category` field: AM and FM broadcast), then `hf`/`vhf`/`uhf` by
  `below_mhz`.
- **Settings persist** (2026-12-20) in `scanner_settings.json`, written
  on every change listed in `Scanner.SAVED`, atomically. Checked groups,
  hold mode and s, hang, squelch, toggles, and the page's own
  prefs (volume, tuning step, show checked out) via the `page` command.
  An explicit `enabled=` to `Scanner` wins over the file, which the
  tests rely on. First-run hold mode is "timed" (Play s seconds). Power, Hold and direction are deliberately not
  saved: every start is radio off (the user's rule, 2026-12-20).
- **HF groups (2026-12-20)** are per band, phone and CW-and-data, all on
  the `hf` antenna (tuner 1, where the EFHW goes). None is checked by
  default, and none has been heard on the radio yet.
- **The amateur AM windows are overlays**, the one break in "every
  frequency has one owner": phone scans its whole band in sideband and
  the AM group rescans its window in AM. `KNOWN_F` therefore has one
  entry per frequency *and mode*; the peak and spill rules compare only
  channels measured the same way; `am_carrier` (a 122 Hz look at the
  raw block, carrier plus mirrored sidebands) decides AM against
  sideband. Proven on the simulator only.
- **Enter in the VFO used to press the focused button too.** After a
  click on a scan button, typing 146.850 and Enter tuned there and then
  started a scan, which stopped in VHF high: it looked like a wrong group
  lookup. Buttons now blur on click and the VFO claims Enter and Escape.
  Space (Hold) relies on the same blur.
- **A seek looks into the DC-mask blind spot.** Channels within 150 kHz
  of a position's center are measured only from the other parity, a
  sweep later, so a seek used to pass over them; it now checks those
  ahead of it from the shifted center before moving on.
- **A sideband stop is only good to about 1 kHz.** The sweep's 977 Hz
  bins cannot place a carrierless signal closer, which is enough to make
  voice sound off-pitch. A fine search after the lock (for the
  suppressed-carrier edge, on the 250 kS/s channel) is the fix, best
  designed from real 40 m and 80 m recordings rather than the
  simulator's single-tone sideband, which gives every candidate dial
  within 2 kHz the same score.
- **The planner's filter clamp once looped forever**: clamping a center
  inside its filter edge, then stepping on, clamped it back each time,
  and the window list grew until the machine ran out of memory and
  took VS Code with it. The clamped window is the last one in its span.
  `test_tuner_positions_stay_inside_the_hf_filters` bounds the count.
- **Headless Chrome's virtual clock skips idle time**, so a page script
  that waits for the server with `setTimeout` sees no reply. Drive
  clicks over the DevTools protocol with real-time waits instead (aiohttp
  is enough; no Playwright or Selenium here).
- **Tuning step.** ↑ ↓ and the wheel step by the page's Tuning step.
  Auto uses the narrowest gridded group's channel spacing, or a list
  group's closest spacing (`step_hz` in `band_table`). A single selected
  digit steps by its own place value instead. A hand-tuned frequency
  inside the current 8 MHz takes no retune.
- **Experimental voice/music gate (added 2026-12-19), behind
  `--experimental-classify` only.** The user's requirement: without the
  flag none of it is imported, shown or running; `test_classify.py`
  checks that through `/proc/self/maps`. `classify.Experiment` is the
  scanner's `tap` (hooks `start`, `audio`, `verdict`, `end`, plus its
  own commands `want` and `record`), run on a worker thread. YAMNet via
  `ai-edge-litert` 2.5.0 (pip, in `environment.yaml`); the model and
  class map come from `python-scanner/fetch_yamnet.sh` into `python-scanner/models/`
  (gitignored, `SHA256SUMS` written). THRESHOLD 0.3, SKIP_S 30,
  FAILS_TO_RELEASE 3. Recordings and `index.csv` (with an empty `label`
  column) go to `python-scanner/recordings/` (gitignored). Not yet run on radio
  audio; whether a wideband model works on 3 kHz NFM is the open
  question, and the labeled recordings are how to answer it.
- **Listening costs 19 to 26 ms of CPU per 50 ms block** (worst case
  33 ms, WFM highest); stage 1 of the channelizer (`upfirdn`, 81 taps,
  /8) is 12 ms of that. A numpy polyphase version and `oaconvolve` were
  both slower; splitting stage 1 into /4 and /2 saved under 1 ms.
- **The page vocabulary is fixed by the user:**
  - ▶ Play / ■ Stop is radio power: `power` command, and the server
    starts with it off.
  - "Hold" stops the scan and holds the playing frequency (the `pause`
    command internally).
  - ◀ ▶ "find next signal ... and hold".
  - The left panel holds the VFO, the readout and the controls only.
    Bands to scan, Heard, Skip list and Info are tabs on the right, with
    Info last.
  - The readout under the VFO has fixed one-line rows, because changing
    heights made the panel hard to read.
  - No "Reading the table" paragraphs in the app. The blog's editorial
    style is for articles. Help lives in the Info tab, with the two
    paragraphs the user specified, and in tooltips.
- **`--source sim` keeps lockouts in memory.** A sim run once wrote
  `python-scanner/scanner_lockouts.json`, the file the live scanner loads, and
  put 146.52 MHz in it. That file also overrides `DEFAULT_LOCKOUTS`
  entirely once it exists: delete it to pick up new defaults.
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
  "no match" error, even with `mode=ST`. `python-scanner/soapy_env.py` sets
  `CONDA_PREFIX` to `sys.prefix`; both programs import it before
  SoapySDR. `conda run` and `conda activate` need no help.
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
  `sdrplay_rspduo` (Python, deferred) gets one from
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
