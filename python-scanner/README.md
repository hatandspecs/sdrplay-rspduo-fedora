# python-scanner: an RSPduo band scanner and FM radio in Python

Two receive-only programs that take raw IQ samples from the SDRplay
RSPduo through SoapySDR and do all the signal processing themselves,
with NumPy and `scipy.signal`. No SDR++ and no GNU Radio in between.

| Program | What it does |
|---|---|
| `scanner_server.py` | Band scanner with a web page at http://127.0.0.1:8074/ |
| `fm_radio.py` | FM broadcast receiver in the terminal; type a frequency to retune |

The conda env, the SoapySDR driver and the SDRplay API service come from
`install_sdrplay_fedora.sh` in the repository root (see the root
`README.md`). Only one program can hold the radio, so close SDR++ first.

## Running

Each command runs from this directory with the env's interpreter, and
works from any shell location. `conda run` does not pass the keyboard
through, which `fm_radio.py` needs.

Scanner:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ~/.conda/envs/sdrplay_rspduo/bin/python scanner_server.py
```

Scanner on the simulator, no radio:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ~/.conda/envs/sdrplay_rspduo/bin/python scanner_server.py --source sim
```

FM radio:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ~/.conda/envs/sdrplay_rspduo/bin/python fm_radio.py 93.7
```

`scanner_server.py` options:

| Option | Default | Effect |
|---|---|---|
| `--source soapy\|sim` | `soapy` | `sim` is a simulated radio: no hardware, settings kept in memory |
| `--args` | `driver=sdrplay,mode=ST` | SoapySDR device string; `mode=ST` (single tuner) is required |
| `--rfgr` | `4` | RSPduo LNA state; 0 is the most gain |
| `--host`, `--port` | `127.0.0.1`, `8074` | Where the page is served |
| `--experimental-classify` | off | Voice and music detection; see below |

Ctrl-C stops the server and closes the page's connection cleanly.

## The page

**Left panel.** The frequency display (VFO) and its readout, the
transport buttons, and Settings. Hold spans the full width above the
transport buttons, and Add to skip list and Skip for 60 s the full width
below them, so each is a straight move up or down from any transport
button. The space bar presses Hold, except while typing in a box or the
frequency.

- **VFO.** Reads `XXX.XXX.XXX` MHz. One click selects the whole number,
  a second click a three-digit block, a third a single digit to
  overwrite. Typing a frequency and pressing Enter tunes there, in the
  mode of the group that owns it (checked or not), and holds; inside an
  amateur AM window that is the AM group. ↑ ↓ and the
  mouse wheel step by the selected digit's place value, or by the Tuning
  step when no single digit is selected.
- **Readout.** Fixed-width lines that do not change size: scan state,
  group, level above noise (`XX.X dB`), time on the channel (`XXX s`),
  and the signal state (present, gone and hanging, released).
- **Transport.**

  | Button | Action |
  |---|---|
  | ▶ Play / ■ Stop | Radio on and off, as in SDR++. The server starts with the radio off |
  | Hold | Stop scanning and hold the frequency playing now |
  | ◀ / ▶ | Find the next signal down or up, and hold it |
  | ◀◀ / ▶▶ | Scan continuously down or up |
  | Skip for 60 s | Leave this channel and resume |
  | Add to skip list | Skip this frequency permanently and resume |

- **Settings.** Volume, master squelch, hang time, three toggles (all
  on by default; see "Noise squelch and P25 detection" below):

  | Toggle | On | Off |
  |---|---|---|
  | Use skip list | Never stop on an entry in the Skip list tab | Ignore the whole list, clock harmonics included; timed skips still apply |
  | Noise squelch | Release a narrow FM channel that is only noise | Stop on anything above the squelch |
  | Skip P25 digital | Release P25 channels and leave them 10 minutes | Play them |

  Then Tuning step (Auto,
  5, 10, 12.5, 25 or 100 kHz; Auto uses the narrowest group's channel
  spacing), and *When a signal is found*:

  | Setting | Behavior |
  |---|---|
  | Play s seconds (default) | Listen for s seconds, then continue |
  | Hold until Skip | Stay until Skip or a transport button |
  | Until the signal stops | Stay until the signal has been gone for the hang time |
  | Until it stops or s seconds | Whichever comes first: a cap on the one above |

  s is set with the Seconds slider, 1 to 120. Changes apply at once,
  including to the channel being held. "Until the signal stops" with a
  hang of s seconds is the stop-and-wait-s-seconds behavior; the last
  mode caps it, so a long transmission or a broadcast station cannot
  keep the scan.

  Every setting here, the checked groups, the per-group squelch
  overrides and the page's volume and tuning step are saved as they are
  changed and restored on the next start (see "Saved state").

**Right panel, as tabs.**

- **Bands to scan.** A tree: Broadcast, HF, VHF and UHF, each with its groups
  under it. Check the groups to sweep. A category's own box checks or
  unchecks every group under it; it shows a dash when only some are
  checked, and clicking it then checks them all. Click a category's row
  to fold or unfold it; Expand all and Collapse all do every category,
  and the folds are remembered in the browser. Positions added is how
  many tuner positions a group adds to a sweep of the other checked
  groups; groups that overlap or sit close together share positions.
  Each group uses the master squelch unless its "Override master
  squelch" box is checked, which gives it its own level in dB.
- **Heard.** Every stop, as the same tree (category, then group, then
  the stops in it, newest first), up to 5,000 and saved between runs: time, frequency, group, length, peak level, why it ended, and a
  note. Click a frequency (or the note) to write a note; Enter or
  clicking away saves it, Escape cancels. Stops the noise squelch or P25
  check released before they were heard are "checked out" and hidden
  unless *Show checked out* is ticked; the tab counts both.
- **Skip list.** Every skipped frequency, as the same tree, with its
  reason, a note, and a delete button. Click the description to write a
  note. A frequency outside every group is listed under Other.
- **Export and Import**, on both tabs. Export writes the list to a JSON
  file through the browser's save dialog (a download where the browser
  has none); Import reads one through a file picker and merges it:
  Heard by entry, the skip list by frequency, keeping notes already
  made here. Unreadable entries are skipped and the page says how many
  were taken.
- **Info.** A quick start, then what each control does in use, then how the scanner works underneath, in plain terms.

## Groups

US allocations, in band order. AM and FM broadcast have a category of
their own, Broadcast; every other group goes under the category the
middle of its range falls in: HF below 30 MHz, VHF to 300 MHz, UHF
above. Mode is what the scanner demodulates.

**Broadcast**

| Group | MHz | Mode | Spacing (kHz) | Tuner | Checked by default |
|---|---|---|---|---|---|
| AM broadcast | 0.53–1.7 | AM | 10 | 1 | no |
| FM broadcast | 88.1–107.9 | WFM | 200 | 2 | no |

**HF**

| Group | MHz | Mode | Spacing (kHz) | Tuner | Checked by default |
|---|---|---|---|---|---|
| 160 m CW and data | 1.8–1.84 | USB | 2 | 1 | no |
| 160 m phone | 1.842–1.999 | LSB | 1 | 1 | no |
| 80 m CW and data | 3.5–3.598 | USB | 2 | 1 | no |
| 80 m phone | 3.6–4 | LSB | 1 | 1 | no |
| 75 m AM | 3.87–3.89 | AM | 5 | 1 | no |
| 60 m | 5.3305–5.4035 | USB | 5-channel list | 1 | no |
| 40 m CW and data | 7–7.123 | USB | 2 | 1 | no |
| 40 m phone | 7.125–7.3 | LSB | 1 | 1 | no |
| 40 m AM | 7.285–7.3 | AM | 5 | 1 | no |
| 30 m CW and data | 10.1–10.15 | USB | 2 | 1 | no |
| 20 m CW and data | 14–14.148 | USB | 2 | 1 | no |
| 20 m phone | 14.15–14.35 | USB | 1 | 1 | no |
| 17 m CW and data | 18.068–18.108 | USB | 2 | 1 | no |
| 17 m phone | 18.11–18.168 | USB | 1 | 1 | no |
| 15 m CW and data | 21–21.198 | USB | 2 | 1 | no |
| 15 m phone | 21.2–21.45 | USB | 1 | 1 | no |
| 12 m CW and data | 24.89–24.928 | USB | 2 | 1 | no |
| 12 m phone | 24.93–24.99 | USB | 1 | 1 | no |
| CB radio | 26.965–27.405 | AM | 40-channel list | 1 | no |
| CB sideband | 27.365–27.405 | LSB | 5-channel list | 1 | no |
| 10 m CW and data | 28–28.298 | USB | 2 | 1 | no |
| 10 m phone | 28.3–29.5 | USB | 1 | 1 | no |
| 10 m AM | 29–29.2 | AM | 5 | 1 | no |
| 10 m FM | 29.52–29.7 | NFM | 20 | 1 | no |

**VHF**

| Group | MHz | Mode | Spacing (kHz) | Tuner | Checked by default |
|---|---|---|---|---|---|
| VHF low band | 30–50 | NFM | 20 | 2 | no |
| 6 m CW and data | 50–50.098 | USB | 2 | 2 | no |
| 6 m SSB | 50.1–50.3 | USB | 1 | 2 | no |
| 6 m FM | 51–54 | NFM | 20 | 2 | no |
| Civil airband | 118–137 | AM | 25 | 2 | yes |
| 2 m amateur | 144–148 | NFM | 5 | 2 | yes |
| 2 m CW and data | 144–144.098 | USB | 2 | 2 | no |
| 2 m SSB | 144.1–144.275 | USB | 1 | 2 | no |
| VHF high band | 148–174 | NFM | 12.5 | 2 | yes |
| MURS | 151.82–154.6 | NFM | 5-channel list | 2 | yes |
| Marine VHF | 156–157.425 | NFM | 25 | 2 | yes |
| Railroad | 160.215–161.565 | NFM | 15 | 2 | yes |
| NOAA Weather Radio | 162.4–162.55 | NFM | 7-channel list | 2 | no |
| 1.25 m amateur | 222–225 | NFM | 20 | 2 | yes |

**UHF**

| Group | MHz | Mode | Spacing (kHz) | Tuner | Checked by default |
|---|---|---|---|---|---|
| Military airband | 225–400 | AM | 25 | 2 | no |
| 70 cm amateur | 420–450 | NFM | 12.5 | 2 | yes |
| 70 cm CW and data | 432–432.098 | USB | 2 | 2 | no |
| 70 cm SSB | 432.1–432.3 | USB | 1 | 2 | no |
| UHF land mobile | 450–470 | NFM | 12.5 | 2 | yes |
| FRS and GMRS | 462.55–467.725 | NFM | 30-channel list | 2 | yes |
| UHF T-band | 470–512 | NFM | 12.5 | 2 | no |
| 33 cm amateur | 902–928 | NFM | 25 | 1 | no |
| 23 cm amateur | 1240–1300 | NFM | 25 | 1 | no |

**Amateur bands are split per band** along the FCC Part 97.305 phone
sub-bands, at the Extra-class edges so every licensee's phone is
inside. Phone is LSB below 10 MHz and USB above, on a 1 kHz grid. CW and
data are played as USB on a 2 kHz grid: CW comes out as a tone, and FT8
or RTTY sound as they do on any receiver. A CW group stops one step
short of the phone group above it, so the boundary channel is phone's
(432.100 MHz is the 70 cm SSB calling frequency). 160 m phone ends at
1.999 MHz: 2.000 is a filter edge (below) and would cost a tuner
position on its own.

**Every frequency belongs to one group**, so a group's checkbox alone
decides whether it is heard. A group inside a wider one is cut out of
it:

| Outer group | Gives up | How much |
|---|---|---|
| VHF high band | Marine VHF, Railroad, NOAA Weather Radio | Their whole range |
| VHF high band | MURS | Its 5 channels only |
| UHF land mobile | FRS and GMRS | Its 30 channels only |
| CB radio | CB sideband | Channels 36 to 40 |
| 2 m amateur | 2 m CW and data, 2 m SSB | Their whole ranges |
| 70 cm amateur | 70 cm CW and data, 70 cm SSB | Their whole ranges |

"Whole range" also removes outer channels within half the outer
spacing of the range's edges; "channels only" removes outer channels
within half the outer spacing of each inner channel and keeps the
business and public-safety channels between them. Unchecking an inner
group silences it rather than handing it back to the outer group, so
CB channels 36 to 40 are only ever scanned in LSB, the US convention for
sideband on CB. Groups that only touch at an edge (2 m and VHF high at
148 MHz) keep one copy of the shared channel, in the narrower group.
The Bands tab lists each outer group's exclusions under its range.

**The amateur AM windows are overlays**, the one exception. Hams do not
keep sideband out of the AM windows, so 80, 40 and 10 m phone scan
their whole phone band in sideband, AM window included, and 75 m AM,
40 m AM and 10 m AM rescan their windows in AM:

| Checked | In the AM window |
|---|---|
| Phone only | Everything in sideband |
| AM only | Only signals with a carrier, in AM; sideband stations are passed over |
| Both | Each signal in its own mode: AM where there is a carrier, sideband where there is not |

A carrier is told from sideband on the raw samples, 122 Hz per bin: a
line within 150 Hz of the channel at least 10 dB above its audio, with
audio of matching level on both sides (AM's sidebands mirror each
other; sideband has one). With both checked, a sideband hit within 6 kHz
of an AM carrier is taken as that station's sideband and left to the AM
channel. A silent AM carrier and a single whistled tone on sideband look
alike, and both count as AM.

The group list lives in `bands.json` (see "Band plan file" below), each
group with its antenna input. Every HF group, CB and AM broadcast
included, is on the `hf` antenna, `Tuner 1 50 ohm`: the 75-10 m EFHW, which feeds 50 ohms through its
transformer, goes there in place of the 915 MHz whip (and any 915 MHz
filter, which would block HF). VHF and UHF stay on tuner 2, and 33 cm
and 23 cm on tuner 1. The RSPduo
itself tunes to 2 GHz; the scanner's 0.5–1300 MHz limit
(`FREQ_RANGE_MHZ` in `scanner.py`) follows the group list.

## Band plan file

The groups, their categories, antennas and default skip entries are read
from `bands.json` at startup. To use a different plan, for another
country or a local band plan, edit that file, or put a copy anywhere and
start the server with `SCANNER_BANDS` naming it:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && SCANNER_BANDS=/path/to/my_plan.json ~/.conda/envs/sdrplay_rspduo/bin/python scanner_server.py
```

A plan that does not load stops the server at startup with the file,
group and field at fault. Frequencies are in MHz.

| Key | What it holds |
|---|---|
| `antennas` | Names for the radio's antenna inputs, e.g. `"hf": "Tuner 1 50 ohm"`. The RSPduo's are `Tuner 1 50 ohm`, `Tuner 2 50 ohm` and `Tuner 1 Hi-Z`. Moving every HF group to another input is one edit here |
| `default_antenna` | The `antennas` name for a frequency outside every group |
| `categories` | The tree's top level, in order: `id`, `name`, and optionally `below_mhz`. A group with a `category` field goes there; any other goes in the first category whose `below_mhz` is above the middle of its range. A category without `below_mhz` (Broadcast) holds only groups that name it |
| `skip` | Default skip-list entries, `{"mhz": ..., "why": "..."}`, used until the page saves a skip list of its own. The RSPduo's 24 MHz clock harmonics are added to these by the code |
| `groups` | One entry per group, below |

Each group:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Short and unique; the page saves which groups are checked by id |
| `group` | yes | The name shown |
| `lo`, `hi` | yes | The range |
| `mode` | yes | `NFM`, `AM`, `WFM`, `LSB` or `USB` |
| `step_khz` or `channels` | one of them | A grid from `lo` to `hi` every `step_khz`, or a list of channel frequencies |
| `antenna` | no | An `antennas` name; `default_antenna` if left out |
| `category` | no | A `categories` id, overriding the frequency rule (AM and FM broadcast use `broadcast`) |
| `default` | no | `true` to check the group on a first run |
| `who`, `notes` | no | The text in the Bands tab |
| `owns_range` | no | For a channel-list group inside another: take the whole range from it, not only its channels (NOAA in VHF high) |
| `overlay` | no | Take nothing from the group it lies in and rescan its channels in its own mode (the amateur AM windows) |

Nesting needs no field: a group whose range lies inside a wider one's
takes its channels from it, as described under Groups. The plan is read
once, so restart the server after editing it. The skip list and Heard
list carry over and are sorted into the new groups. The saved checked
groups carry over too, less any id the new plan no longer has; to start
from each group's `default` instead, delete `scanner_settings.json`.

## How it works

**Sweeping.** The RSPduo sees 8 MHz at once, so the checked groups are
cut into tuner positions 7 MHz apart, visited in frequency order. At
each position the scanner takes 8 ms of samples at 8 MS/s, estimates the
spectrum with `scipy.signal.welch`, and compares every channel with the
noise floor. It stops on the next channel above its group's squelch in
the scan direction, past a cursor at the last frequency it was on.

**Listening.** The radio stays at 8 MS/s. The channel is cut out in
software by `demod.Channelizer` (two `scipy.signal.upfirdn` stages, /8
then /4) to 250 kHz, with the channel 62.5 kHz off center (1 MS/s and
150 kHz for broadcast FM), and `demod.ChannelDemod` produces 25 kHz
audio in NFM, AM, WFM, LSB or USB. Sideband uses a complex band-pass
(−3000 to −300 Hz for LSB, at least 61 dB rejection of the other side)
and a slow AGC; detection measures the sideband itself, since there is
no carrier. Keeping the sample rate fixed is deliberate: changing it on
every stop made the SDRplay API service stop responding.

**Reading.** A reader thread drains the driver into a queue capped at
0.5 s, so the driver's buffer (about 65 ms at 8 MS/s) never fills while
the scanner is busy. It reads 16384 samples (2 ms) at a time: a retune
clears the queue and discards the read in flight, which at 65536 was up
to 8 ms thrown away per position.

**Retuning ahead.** Once a position's samples are in, the radio is
retuned to the next position before the first is analyzed, so the
analysis (about 12 ms) overlaps the next position's settling; on a hit
the radio is tuned back. After a retune `SETTLE_S` (10 ms) of samples
is discarded; the radio measured settled within 5 ms every time.
`test_live.py` prints how long `setFrequency` blocks (median 17 ms, in
the driver, and the largest cost left), how long until the first new
block, and the settle time. Together these took the 18-position sweep
from 1.34 s to about 0.8 s on the radio. Dropped samples are counted as listening or sweeping and
shown on the page.

**Spill.** A strong station shows up on the channels beside it. Every
group's channels in view are measured, checked or not, and a hit counts
only where the signal peaks (within 10 kHz) and only if no channel
within 30 kHz is 20 dB or more stronger. In the simulator a strong NFM
station reads 62 to 65 dB above the next 12.5 kHz channel, so this
removes spill and still keeps two real stations of similar strength on
adjacent channels. Measuring unchecked channels is what stops a strong
NOAA station, unchecked, from stopping the scan on VHF high's 162.3875.

**Noise squelch and P25 detection** (`quality.py`). Power above the
noise floor cannot tell a voice from static, a signal too weak to hear,
or a digital channel; on 2026-12-19 most of the scanner's bad stops
passed a 10 dB squelch, and P25 control channels read up to 30 dB. Both
checks look at the FM discriminator output of the held channel at
25 kHz over the last half second, and run on narrow FM channels the
scanner finds, never on one typed or stepped to.

- **Before the audio plays.** A found channel is checked for its first
  half second, its audio held back meanwhile ("checking the signal" on
  the readout) and then played in full. A failing channel is released
  without a sound of it reaching the speaker.
- **Noise squelch.** A carrier quiets the discriminator: noise between
  5 and 10 kHz falls as the signal rises, talking or not. With no
  signal it sits at 67.6 dB re 1 Hz rms, set by the channel filter. A
  channel is noise unless that band is under 58 dB. Released at the
  start, it and every channel within 10 kHz (which carry the same
  noise) are left for 60 s ("no FM quieting (noise or digital)");
  later in a transmission it mutes the channel, and the hang time ends
  the stop. Measuring the absolute level rather than its ratio to the
  voice band keeps pauses in a conversation open.
- **P25.** Phase 1 (C4FM) is four-level FSK at 4800 symbols/s, ±600 and
  ±1800 Hz. Its discriminator output is a flat band ending sharply at
  2.4 kHz, steady in level, about 1.1 to 1.5 kHz rms, with the low
  kurtosis of four equally likely levels; every one of those must hold
  (`P25_RULES`). Detected at the start, or twice running later, the
  channel is released ("P25 digital") and left for 10 minutes, since a
  control channel never stops.

Measured on the radio, 2026-12-19, from 111 scanner stops and 3 s on
each of 32 hand-skipped frequencies:

| Recording | 5–10 kHz noise (dB) | P25 rule |
|---|---|---|
| Pure noise | 67.1 to 68.3 | never |
| Weak or noise-like stops | 58 to 63 | never |
| FM voice (146.43 MHz), pauses included | 33 to 43 | never |
| P25 control channels (7) | 35 and 52 (the two measured) | 91 to 100 % of half-second windows |

The seven P25 channels were 161.8125, 161.8875, 454.075, 454.9, 461.3,
463.975 and 464.75 MHz. Strong digital that is not P25 (DMR, 6.25 kHz
NXDN-like signals) fails the noise squelch instead, since it never
quiets the discriminator. Each check costs about 5 ms per 100 ms. AM
and sideband are not checked.

**The radio's own signals.** The DC spike at the tuned center is avoided
twice: each position ignores 150 kHz around its center, and alternate
sweeps shift by 400 kHz. A group narrow enough for one position is
centered in it, which keeps the tuner in that group's preselector filter.
Every harmonic of the 24 MHz reference clock that lands on a channel is
on the default skip list (120.000 MHz held the scanner on its first live
run). In the two "until the signal stops" settings, a carrier 18 dB or
more above the noise with no audio for 10 s is released and skipped for
60 s.

**Bias-T and notches** are forced off when the radio opens.

## Signal processing and dependencies

All demodulation is NumPy and `scipy.signal`, written out in `demod.py`
(scanner) and `fm_radio.py` (FM radio). No SDR framework does any of it.

| Package | Used for |
|---|---|
| SoapySDR (with SoapySDRPlay3 and the SDRplay API) | Opening the RSPduo and streaming complex IQ as `CF32` (complex float32) |
| NumPy | Mixing (complex oscillator multiply), the FM discriminator, the AM envelope, the SSB AGC, levels and statistics |
| `scipy.signal` | Filter design (`firwin`, `butter`), filtering with state kept across blocks (`lfilter`, `sosfilt`), polyphase decimation (`upfirdn`), the sweep spectrum (`welch`), resampling for the classifier (`resample_poly`) |
| aiohttp | The scanner's web server and WebSocket |
| Web Audio API (the browser) | Playing the scanner's audio: 16-bit PCM at 25 kHz over the WebSocket, queued as `AudioBuffer`s |
| `aplay` (alsa-utils) | Playing the FM radio's audio: raw `S16_LE` mono at 50 kHz on its stdin |
| `ai-edge-litert` | Experimental only: running YAMNet |

### Channel selection

`demod.Channelizer` takes the 8 MS/s sweep stream and produces what the
radio would give if it were tuned to the channel at the listening rate:

1. Mix by a complex oscillator (precomputed per block length,
   complex64) so the channel sits at the listening offset.
2. Decimate in `scipy.signal.upfirdn` stages, each with a `firwin`
   low-pass of 10 × d + 1 taps and a history buffer carried between
   blocks:
   - NFM, AM, LSB, USB: /8 to 1 MS/s (81 taps, 300 kHz cutoff), then /4
     to 250 kHz (41 taps, 100 kHz cutoff), channel at +62.5 kHz.
   - WFM: one /8 stage to 1 MS/s (81 taps, 400 kHz cutoff), channel at
     +150 kHz.

`demod.ChannelDemod` then mixes the channel to 0 Hz and low-passes it
with a `firwin` FIR (8 kHz cutoff for NFM, 5 kHz for AM and sideband,
100 kHz for WFM) applied by `lfilter`, decimating to 25 kHz (250 kHz for
WFM).

### Per mode

| Mode | Detector (NumPy) | After detection (`scipy.signal`) |
|---|---|---|
| NFM | Phase change per sample, `angle(x[n] · conj(x[n−1]))`, scaled so 5 kHz deviation is 1.0 | 300–3000 Hz Butterworth band-pass (`butter` order 4, `sosfilt`), which also removes CTCSS tones and DC |
| AM | Envelope `abs(x)`, divided by a running mean of itself, minus 1 (removes the carrier and levels the audio) | The same 300–3000 Hz band-pass |
| LSB / USB | 129-tap complex FIR: a 1350 Hz `firwin` low-pass shifted to −1650 Hz (LSB) or +1650 Hz (USB), passing −3000 to −300 Hz or +300 to +3000 Hz at −6 dB at the band edges, with at least 61 dB rejection of the other sideband from 300 to 3000 Hz; the real part is the audio | Slow AGC (fast attack, slow release, since there is no carrier to set the level), then the 300–3000 Hz band-pass |
| WFM | Phase change per sample at 250 kHz, scaled so 75 kHz deviation is 1.0 | 75 µs de-emphasis (one-pole IIR, `lfilter`), 101-tap 11 kHz `firwin` low-pass, decimate /10 to 25 kHz mono |

Every filter keeps its state between blocks, so the audio does not
depend on where the stream is cut into blocks. Sideband is detected
without a beat-frequency oscillator, so a station off frequency by a few
hundred hertz sounds high or low in pitch, as on any SSB receiver
without a clarifier.

The FM radio (`fm_radio.py`) is the WFM chain at a higher audio rate:
mix to 0 Hz, 100 kHz `firwin` low-pass and decimate to 250 kHz, the
same discriminator, 75 µs de-emphasis, then a 63-tap 15 kHz low-pass and
decimate by 5 to 50 kHz.

### Detection while sweeping

`scipy.signal.welch` over 8 ms at 8 MS/s: Hann-windowed segments of
8192 points (977 Hz per bin), no overlap, two-sided. A channel's level
is its mean power in dB against the median bin of the 8 MHz window,
which stands in for the noise floor. For sideband channels the power is
measured over the sideband itself, not the channel center.

A hit must be the strongest channel within 10 kHz (2 kHz for sideband,
where one station lights the 1 kHz channels within about 1.5 kHz of its
dial and stations sit a few kHz apart). The same 977 Hz bins place a
sideband stop to about 1 kHz of the station's dial, which is enough to
make voice sound high or low. Selecting the 100 Hz digit of the
frequency and stepping it with the arrow keys retunes by hand.

**Filter edges.** The RSPduo switches front-end filters at 2, 12 and 30
MHz (and higher), chosen by the tuned center. Below 30 MHz a tuner
position never reaches across one: from a center at 4 MHz, 160 m would
be heard through the 2-12 MHz filter. `FILTER_EDGES_HZ` in
`scanner.py` lists them; above 30 MHz the plan is unchanged.

## Saved state

| File | Holds | Default |
|---|---|---|
| `scanner_lockouts.json` | The skip list | Clock harmonics on channels, 144.3842 MHz (a steady local carrier) and 144.390 MHz APRS, used until the file exists |
| `scanner_settings.json` | Everything on the controls panel and Bands tab, written as it changes: checked groups, squelch, per-group overrides, hang, the three toggles, *When a signal is found* and s, the page's volume, tuning step and *Show checked out*, and the experimental switches | Each group's `default`; squelch 10, hang 2 s, toggles on, Play s seconds. A damaged file means defaults. Never saved: Play/Stop, Hold, scan direction; every start is radio off, scanning upward once Play is pressed |
| `scanner_heard.json` | The Heard list, with notes | Empty |

All are gitignored. `--source sim` writes none of them.

## Experimental: voice and music detection

Off unless the server is started with `--experimental-classify`. Without
the flag `classify.py` is never imported and the page shows none of it.
With it, the held audio is resampled to 16 kHz and scored every 0.5 s by
YAMNet, a general audio-event model, run with TensorFlow Lite through
`ai-edge-litert`. Settings gains an Experimental block:

- **Stop only on** Voice, Music, both, or neither (neither stops on
  anything, as without the flag). A channel whose first second scores
  below 0.3 for the chosen classes is released and left for 30 s; one
  that matched and then fails three windows in a row is released too.
  Typed frequencies are never gated.
- **Record held audio** writes each hold to
  `recordings/<UTC>_<MHz>_<mode>.wav` (25 kHz, mono) and a row in
  `recordings/index.csv` with the voice and music scores, the top class,
  and an empty `label` column to fill in by hand.

YAMNet was trained on wideband web audio, not 3 kHz radio channels, so
its scores on scanner audio need measuring; the labeled recordings are
the way to do it. First measurement, FM broadcast on 2026-12-20, 13
stations through the scanner's WFM chain, scored every 0.5 s, and again
band-limited to 300-3000 Hz as NFM or AM audio would be:

| Station audio | Frames over 0.3, full | Band-limited |
|---|---|---|
| Talk, 2 stations | voice 100%, music 0% | voice 95-100% |
| Music, 11 stations | music 89-100% (one 57% before the change below), voice 0% | music 61-100% |

Music is scored over "Music", "Singing", "Choir", "Rapping" and every
genre and mood class: a choral station scored "Vocal music" and "Gospel
music" while "Music" stayed under 0.3. Tone bursts on 2 m (2.1-2.6 kHz)
scored as music too, so on amateur and public-safety channels stop only
on Voice. Narrow audio costs music more than voice. The model and class map are downloaded once into
`models/`, with checksums recorded in `models/SHA256SUMS`:

Download the model (once):

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ./fetch_yamnet.sh
```

Run with the flag:

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ~/.conda/envs/sdrplay_rspduo/bin/python scanner_server.py --experimental-classify
```

`models/` and `recordings/` are gitignored.

## FM radio

`fm_radio.py 93.7` tunes 93.7 MHz on tuner 2 (`--antenna "Tuner 1 50
ohm"` for the other port) and plays through `aplay`. Type a frequency in
MHz and Enter to retune, or `q` to quit. The tuner sits off the station
so the DC spike falls outside its 200 kHz; the chain is mix to 0 Hz,
low-pass and decimate to 250 kHz, FM discriminator, 75 µs de-emphasis,
then 15 kHz low-pass to 50 kHz mono audio.

## Tests

Two tiers. The first needs no radio: synthetic signals and the
simulator, about 15 minutes because the simulator produces the full
8 MS/s (generating it is about 70% of the run time). Besides tone
transmitters, `SimRadio` has `NOISE` (static about 12 kHz wide, reading
66.6 dB where the radio's reads 67.6) and `P25` (four-level FSK at
4800 symbols/s) for the noise squelch and P25 tests.
`test_classify.py` skips its model tests until `fetch_yamnet.sh` has
run.

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && ~/.conda/envs/sdrplay_rspduo/bin/python -m pytest -q test_fm_radio.py test_scanner.py test_classify.py
```

The second, `test_live.py`, runs the RSPduo and the app, receive only,
and is skipped unless `RSPDUO_LIVE=1`. It refuses to start while another
program holds the radio. It checks:

- no TX channel, bias-T off and notches off;
- the 8 MS/s stream rate;
- the 144.000 MHz clock harmonic through the channelizer;
- three real sweeps, timed;
- the strongest FM station, demodulated;
- the scanner server as a separate process, driven over its WebSocket.

While it runs it watches the server's output for tracebacks and the
radio's serial number, the server's CPU and memory in `/proc`, and the
`sdrplay` service journal for errors.

```bash
cd ~/git_repos/sdrplay-rspduo-fedora/python-scanner && RSPDUO_LIVE=1 ~/.conda/envs/sdrplay_rspduo/bin/python -m pytest -v -s test_live.py
```

Live run of 2026-12-19, 7 of 7 passed, after the speed changes: 7.75
MS/s; the 144.000 MHz harmonic 24.5 dB above the floor and locked by the
app at 23.6 dB; 93.7 MHz FM at 24.6 dB; settle after a retune at most
5 ms; `setFrequency` a median 17 ms; no dropped samples listening or
sweeping. Each tuner position took a median 47 ms (62 ms before) and an
app sweep 0.8 s (1.34 s before). The first sweep of a run is slower,
2.3 s, while the driver warms up.

## Files

| File | What it is |
|---|---|
| `scanner_server.py` | Web server (aiohttp): serves the page, runs the scanner thread, streams status and audio over a WebSocket |
| `scanner.html` | The page |
| `scanner.py` | Sweep, detection, hold modes, skip list; `SoapyRadio` (reader thread) and `SimRadio` |
| `bands.json` | The band plan: groups, categories, antennas, default skips |
| `bands.py` | Loads and checks the band plan; which group owns a frequency; the clock-harmonic skip defaults |
| `demod.py` | `Channelizer` and `ChannelDemod` (NFM, AM, WFM, LSB, USB) |
| `quality.py` | Noise squelch and P25 detection for a held NFM channel |
| `soapy_env.py` | Points SoapySDR at this env's driver, quiets its logging, counts overflows |
| `fm_radio.py` | Terminal FM receiver |
| `classify.py` | Experimental YAMNet gate and recorder |
| `fetch_yamnet.sh` | Downloads the YAMNet model and class map |
| `test_*.py` | Tests, as above |
