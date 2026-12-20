"""Band scanner core: sweep, lock, hold, release.

Sweep. The RSPduo shows at most 8 MHz at once, so the checked bands are
cut into tuner positions ("windows") 7 MHz apart. At each window the
scanner takes about 8 ms of samples at 8 MS/s, estimates the spectrum with
scipy.signal.welch (8 Hann-windowed segments of 8192 points, 977 Hz per
bin), and compares the power at every channel in the
window with the window's noise floor (the median bin). A channel more
than the squelch setting above the floor is a hit; the strongest hit that
is not locked out wins.

The radio's own DC offset makes a hump at the tuned center, so each
window ignores 150 kHz either side of its center. Alternate sweeps shift
every window by 400 kHz, so a channel hidden by the center on one sweep
is seen on the next.

Lock. On a hit the radio drops to 250 kHz, tuned 62.5 kHz below the
channel (again to keep the channel off the center), and demodulates NFM
or AM to 25 kHz audio. Audio plays while the channel stays within 3 dB of
the squelch setting, and the sweep resumes once it has been quiet for the
hang time.

Time is counted in samples read, not wall-clock time, so the simulator
runs the same logic faster than real time in tests.
"""

import collections
import json
import os
import queue
import threading
import time

import numpy as np
from scipy import signal

from bands import (BANDS, BY_ID, DEFAULT_ANTENNA, DEFAULT_LOCKOUTS, OVERLAY_CHANNELS, OWNER,
                   channel_map, contains, owns_range, _given_up)
from demod import AUDIO_RATE, ChannelDemod, Channelizer
from quality import Quality

SWEEP_FS = 8_000_000
SWEEP_BW = 8_000_000
USABLE_HZ = 3_500_000          # each side of the window center
DC_MASK_HZ = 150_000           # each side of the window center
SHIFT_HZ = 400_000             # window shift on alternate sweeps
SETTLE_S = 0.01                # discarded after a retune; measured max 5 ms (test_live)
NFFT = 8192
FRAMES = 8
LOCK_FS = 250_000
LOCK_BW = 200_000
LOCK_OFFSET_HZ = 62_500
# Per mode: (channel sample rate, channel offset) after the Channelizer.
# The radio stays at SWEEP_FS while locked; the channel is cut out of the
# 8 MHz in software. Switching the RSPduo's sample rate on every stop
# overloaded the SDRplay API service (ServiceNotResponding, 2026-12-19).
# A 200 kHz broadcast FM station does not fit at 250 kS/s, so WFM uses
# 1 MS/s with the station 150 kHz up, as fm_radio.py does.
LOCK = {"NFM": (LOCK_FS, LOCK_OFFSET_HZ),
        "AM": (LOCK_FS, LOCK_OFFSET_HZ),
        "WFM": (1_000_000, 150_000),
        "LSB": (LOCK_FS, LOCK_OFFSET_HZ),
        "USB": (LOCK_FS, LOCK_OFFSET_HZ)}
LOCK_READ = SWEEP_FS // 20          # 50 ms; a multiple of every decimation
MANUAL_SHIFT_HZ = 1_000_000         # a typed frequency sits this far above the tuner
DET_HALF_HZ = {"NFM": 4_000, "AM": 3_000, "WFM": 75_000, "LSB": 1_350, "USB": 1_350}
# Where each mode's energy sits, from the channel frequency: a sideband
# signal has no carrier, only its audio 300 Hz to 3 kHz to one side.
DET_CENTER_HZ = {"LSB": -1_650, "USB": 1_650}
LOCKOUT_TOL_HZ = 3_000
HEARD_MAX = 5_000                 # Heard entries kept (and saved), newest first
NOTE_MAX = 500                    # characters in a note
PEAK_HZ = 10_000               # a hit must be the strongest channel this close
# Farther out, a hit this far below a channel within SPILL_HZ is that
# channel's spill, not a station: a strong NFM signal measured 62-65 dB
# above the next 12.5 kHz channel's own reading in the simulator. Two real
# stations of similar strength on adjacent channels are both kept.
SPILL_HZ = 30_000
SPILL_DB = 20.0
SKIP_S = 60.0
# Steady-carrier rule. A bare carrier demodulates to receiver noise only,
# whose level tracks the SNR: about NOISE_K * 10**(-snr/20) after the voice
# filter (measured on synthetic carriers, demod.py). Speech beats that by
# far at a strong SNR. A channel open DEAD_S seconds with no 50 ms block
# above DEAD_MARGIN times the carrier noise is released and skipped.
# Below DEAD_MIN_SNR the two overlap, so the rule stays out of it.
DEAD_S = 10.0
# Noise squelch and P25 detection (quality.py), NFM only, never on a channel
# tuned by hand. A found channel is checked for the first half second before
# its audio plays, so a false stop is never heard.
NOISE_SKIP_S = 60.0               # a channel released as noise is left this long
DIGITAL_SKIP_S = 600.0            # a P25 control channel transmits for good
DEAD_MARGIN = 2.5
DEAD_MIN_SNR = 18.0
NOISE_K = {"AM": 0.63, "NFM": 0.25}
# What to do on finding a signal. "s" means the page's seconds setting.
HOLD_MODES = {
    "timed": "Play s seconds",
    "park": "Hold until Skip",
    "until_quiet": "Until the signal stops",
    "until_quiet_or_timed": "Until it stops or s seconds",
}
# The RSPduo's front-end filters change at these frequencies, chosen by the
# tuned center; a frequency on an edge belongs to the filter above it. A tuner position stays between two of them, so 160 m is not
# heard through the 2-12 MHz filter from a center at 4 MHz. Only the HF
# edges are listed; above 30 MHz the plan is as it was.
FILTER_EDGES_HZ = (2_000_000, 12_000_000, 30_000_000)
# Sideband stations sit a few kHz apart and have no carrier: a hit need
# only be the strongest within 2 kHz, and spill is looked for within 6. One
# station lights the 1 kHz channels within about 1.5 kHz of its dial (the
# sweep's bins are 977 Hz), so 3 kHz hid a second station 4 kHz away.
# The same bins limit where a sideband stop lands to about +/-1 kHz.
PEAK_MODE_HZ = {"LSB": 2_000, "USB": 2_000}
SPILL_MODE_HZ = {"LSB": 6_000, "USB": 6_000}
# Every group's channels, for measuring: one entry per frequency and mode,
# so an overlay's channel (AM on 40 m) is measured as AM beside the phone
# group's sideband measurement of the same frequency.
_KNOWN = sorted([(f, b["mode"], b["id"]) for f, b in OWNER.items()]
                + [(f, b["mode"], b["id"]) for f, b in OVERLAY_CHANNELS])
KNOWN_F = np.array([k[0] for k in _KNOWN], dtype=np.int64)
KNOWN_MODE = np.array([k[1] for k in _KNOWN])
KNOWN_BAND = [BY_ID[k[2]] for k in _KNOWN]
# Full-carrier AM, told from sideband on the same frequency (am_carrier):
# within 150 Hz of the channel a line stands AM_CARRIER_DB above the audio
# 0.3 to 3 kHz either side, and the two sides match within AM_SYMMETRY_DB
# (AM's sidebands mirror each other; a sideband signal has one side only).
# The sweep's 977 Hz bins cannot see this, so the raw block is looked at
# again, 122 Hz per bin, for the few channels that need it.
AM_CARRIER_DB = 10.0
AM_SYMMETRY_DB = 10.0
FREQ_RANGE_MHZ = (0.5, 1300.0)      # what the page may tune or add to the skip list


def band_for(f):
    """The group a typed frequency f (Hz) belongs to, checked or not.

    A channel is its owner's. Between channels it is the narrowest group
    containing f, except a group of scattered channels (MURS, FRS/GMRS)
    claims only frequencies beside one of its own. Outside every band:
    listen in narrow FM on tuner 2."""
    f = int(round(f))
    for b in BANDS:                     # an AM window is typed into for its AM
        if b["overlay"] and b["lo"] * 1e6 - 1 <= f <= b["hi"] * 1e6 + 1:
            return b
    if f in OWNER:
        return OWNER[f]
    inside = [b for b in BANDS if b["lo"] * 1e6 - 1 <= f <= b["hi"] * 1e6 + 1 and not b["overlay"]]
    inside = [b for b in inside
              if owns_range(b) or not any(contains(o, b) for o in BANDS)
              or any(_given_up(f, o, b) for o in BANDS if contains(o, b))]
    if inside:
        return min(inside, key=lambda b: b["hi"] - b["lo"])
    return dict(id=None, group="Outside the band list", mode="NFM", antenna=DEFAULT_ANTENNA,
                lo=f / 1e6, hi=f / 1e6)


def _tag_bands(entries, key, scale):
    """Set each entry's "band" to the id of the group its frequency belongs
    to (None outside every group), for the page's trees. Redone on every
    load, so entries follow the band list when it changes."""
    for e in entries:
        try:
            e["band"] = band_for(float(e[key]) * scale)["id"]
        except (KeyError, TypeError, ValueError):
            e["band"] = None
    return entries


def plan_windows(chan, parity):
    """Group channels {f: band} into tuner windows for one sweep.

    Returns [(center_hz, antenna, [f, ...])]. Channels within DC_MASK_HZ of
    a center are left out of that sweep; the other parity covers them.
    """
    by_ant = {}
    for f, b in chan.items():
        by_ant.setdefault(b["antenna"], []).append(f)
    out = []
    shift = SHIFT_HZ * parity
    for ant, freqs in sorted(by_ant.items()):
        freqs = np.array(sorted(freqs))
        # Split into spans separated by more than one window, so empty
        # stretches between bands are not swept, and at the filter edges.
        side = np.searchsorted(FILTER_EDGES_HZ, freqs, side="right")
        cuts = np.where((np.diff(freqs) > 2 * USABLE_HZ) | (np.diff(side) != 0))[0] + 1
        for span in np.split(freqs, cuts):
            k = int(np.searchsorted(FILTER_EDGES_HZ, span[0], side="right"))
            top = FILTER_EDGES_HZ[k] if k < len(FILTER_EDGES_HZ) else None
            if span[-1] - span[0] <= 2 * (USABLE_HZ - SHIFT_HZ):
                # Fits in one window: center on it. This keeps the tuner in
                # the band's own preselector filter; AM broadcast would
                # otherwise be tuned at 4 MHz, inside the 2-12 MHz filter.
                c = int((span[0] + span[-1]) / 2) - SHIFT_HZ // 2 + shift
                d = np.abs(span - c)
                out.append((c, ant, [int(f) for f in span[d > DC_MASK_HZ]]))
                continue
            c, done = span[0] - shift + USABLE_HZ, -np.inf
            while c - USABLE_HZ <= span[-1]:
                last = top is not None and c > top - USABLE_HZ - shift
                if last:                            # stay inside the filter
                    c = top - USABLE_HZ - shift
                d = np.abs(span - c)
                sel = span[(d <= USABLE_HZ) & (d > DC_MASK_HZ) & (span > done)]
                if len(sel):
                    out.append((int(c), ant, [int(f) for f in sel]))
                if last:
                    break
                done = c + USABLE_HZ
                c += 2 * USABLE_HZ
    out.sort(key=lambda w: w[0])                    # frequency order, both tuners
    return out


class SoapyRadio:
    """The RSPduo (or any SoapySDR receiver) behind a small interface."""

    def __init__(self, args="driver=sdrplay,mode=ST", rfgr=4):
        import soapy_env  # noqa: F401  (before SoapySDR)
        import SoapySDR
        from SoapySDR import SOAPY_SDR_CF32, SOAPY_SDR_RX
        self.S, self.RX = SoapySDR, SOAPY_SDR_RX
        self.dev = SoapySDR.Device(args)
        keys = [s.key for s in self.dev.getSettingInfo()]
        # The bias-T puts DC on tuner 2's port; nothing here needs it.
        if "biasT_ctrl" in keys:
            self.dev.writeSetting("biasT_ctrl", "false")
        # The MW/FM broadcast notch and the DAB notch would silence the two
        # broadcast bands; the scanner wants every band it offers.
        for k in ("rfnotch_ctrl", "dabnotch_ctrl"):
            if k in keys:
                self.dev.writeSetting(k, "false")
        self.dev.setGainMode(self.RX, 0, True)
        if "RFGR" in self.dev.listGains(self.RX, 0):
            self.dev.setGain(self.RX, 0, "RFGR", rfgr)
        if self.dev.hasDCOffsetMode(self.RX, 0):
            self.dev.setDCOffsetMode(self.RX, 0, True)
        self.fs = None
        self.antenna = None
        self.freq = None
        self.stream = self.dev.setupStream(self.RX, SOAPY_SDR_CF32)
        self.active = False
        self.name = self.dev.getHardwareKey()
        # A reader thread drains the stream all the time. The driver holds
        # only 8 x 65536 samples (65 ms at 8 MS/s) and drops the rest, so
        # reading only when the DSP is ready dropped samples at nearly every
        # stop on the first live runs. The binding releases the GIL while it
        # waits in readStream, so the thread runs alongside the DSP.
        self.cv = threading.Condition()
        self.q = collections.deque()
        self.qn = 0
        self.gen = 0                              # bumped on every retune
        self.err = None
        self.sw_drops = 0
        self.last_read = 0.0
        self._run = False
        self._thr = None
        # Retune timing, for the live tests: how long setFrequency blocks,
        # and how long until the first block read after it arrives.
        self.tune_ms = collections.deque(maxlen=500)
        self.first_ms = collections.deque(maxlen=500)
        self._t_tuned = None

    def _start(self):
        if self.active:
            return
        self.dev.activateStream(self.stream)
        self.active = True
        self.err = None
        self._run = True
        self._thr = threading.Thread(target=self._reader, daemon=True, name="rspduo-reader")
        self._thr.start()

    def _pause(self):
        if self.active:
            self._run = False
            if self._thr:
                self._thr.join(timeout=2)
            self.dev.deactivateStream(self.stream)
            self.active = False
            with self.cv:
                self.q.clear()
                self.qn = 0

    def _reader(self):
        # 16384 samples (2 ms) per read: a retune discards the read in
        # flight, and with 65536 that was up to 8 ms thrown away each time.
        buf = np.empty(1 << 14, np.complex64)
        timeouts = 0
        while self._run:
            gen = self.gen
            sr = self.dev.readStream(self.stream, [buf], len(buf), timeoutUs=200_000)
            if sr.ret > 0:
                timeouts = 0
                with self.cv:
                    if gen == self.gen:           # not from before a retune
                        if self._t_tuned is not None:
                            self.first_ms.append((time.monotonic() - self._t_tuned) * 1e3)
                            self._t_tuned = None
                        self.q.append(buf[:sr.ret].copy())
                        self.qn += sr.ret
                        cap = int((self.fs or 8e6) * 0.5)
                        while self.qn > cap:      # nobody read for half a second
                            self.qn -= len(self.q.popleft())
                            self.sw_drops += 1    # the scanner decides if it mattered
                    self.cv.notify()
            elif sr.ret == -4:                    # driver overflow; soapy_env counts it
                continue
            else:                                 # -1 is a timeout
                timeouts += 1
                if timeouts >= 10:                # 2 s with no samples
                    with self.cv:
                        self.err = f"readStream returned {sr.ret} for 2 s"
                        self.cv.notify()
                    timeouts = 0

    def configure(self, fs, bw, antenna):
        if fs == self.fs and antenna == self.antenna:
            return
        self._pause()
        if antenna != self.antenna:
            self.dev.setAntenna(self.RX, 0, antenna)
            self.antenna = antenna
        if fs != self.fs:
            self.dev.setSampleRate(self.RX, 0, fs)
            try:
                self.dev.setBandwidth(self.RX, 0, bw)
            except Exception:
                pass
            self.fs = fs

    def tune(self, hz):
        if hz != self.freq:                       # each change is an API update
            t = time.monotonic()
            self.dev.setFrequency(self.RX, 0, hz)
            self.freq = hz
            with self.cv:                         # what is queued is the old frequency
                self.gen += 1
                self.q.clear()
                self.qn = 0
                self._t_tuned = time.monotonic()
            self.tune_ms.append((self._t_tuned - t) * 1e3)

    def read(self, n):
        self._start()
        out = np.empty(n, np.complex64)
        got = 0
        deadline = time.monotonic() + 3.0
        with self.cv:
            while got < n:
                if self.err:
                    e, self.err = self.err, None
                    raise RuntimeError(e + "; is the SDRplay API service running?")
                if not self.q:
                    if time.monotonic() > deadline:
                        raise RuntimeError("no samples for 3 s; is the SDRplay API service running?")
                    self.cv.wait(0.25)
                    continue
                deadline = time.monotonic() + 3.0     # samples are flowing
                blk = self.q[0]
                k = min(len(blk), n - got)
                out[got:got + k] = blk[:k]
                got += k
                if k == len(blk):
                    self.q.popleft()
                else:
                    self.q[0] = blk[k:]
                self.qn -= k
            self.last_read = time.monotonic()
        return out

    def stop_stream(self):
        """Radio off (the page's Stop). The next read starts it again."""
        self._pause()

    def overflows(self):
        """Samples dropped: by the driver, or by the queue while listening."""
        return sum(self.drop_counts())

    def drop_counts(self):
        """(driver overflows, queue drops). The driver's mean the host or USB
        did not keep up; the queue's mean the scanner loop stalled 0.5 s."""
        import soapy_env
        return soapy_env.overflows(), self.sw_drops

    def recover(self):
        """Restart the stream after an error; settings stay as they were."""
        try:
            self._pause()
        except Exception:
            self.active = False
        time.sleep(0.5)
        self._start()

    def skip(self, n):
        self.read(n)

    def close(self):
        if self.dev is None:                      # already closed (the scanner closes on exit)
            return
        self._pause()
        self.dev.closeStream(self.stream)
        self.dev = None                           # unmakes the device: radio released
        import gc
        gc.collect()


class SimRadio:
    """Simulated receiver: noise plus transmitters that key on and off.

    Each transmitter is (freq_hz, mode, on_s, off_s, start_s, level): it
    transmits for on_s, is silent for off_s, and repeats, starting at
    start_s. off_s = 0 means always on. Modulation is a 600 Hz tone, except
    NOISE (noise about 12 kHz wide: static, as the noise squelch sees it) and
    P25 (four-level FSK at 4800 symbols/s, +/-600 and +/-1800 Hz).
    """

    DEFAULT_TX = [
        (146_940_000, "NFM", 3.0, 9.0, 1.0, 0.05),     # 2 m repeater
        (462_562_500, "NFM", 2.0, 11.0, 4.0, 0.03),    # FRS channel 1
        (121_900_000, "AM", 2.5, 10.0, 6.0, 0.04),     # ground control
        (154_570_000, "NFM", 2.0, 14.0, 8.0, 0.02),    # MURS
        (160_785_000, "NFM", 3.0, 20.0, 2.0, 0.03),    # railroad
        (443_000_000, "NFM", 3.0, 15.0, 10.0, 0.04),   # 70 cm repeater
        (127_000_000, "AM", 1.0, 0.0, 0.0, 0.02),      # ATIS, never stops
        (144_000_000, "CW", 1.0, 0.0, 0.0, 0.01),      # the clock spur
    ]

    def __init__(self, tx=None, noise=1e-3, realtime=False, seed=1):
        self.tx = list(self.DEFAULT_TX if tx is None else tx)
        self.noise = noise
        self.realtime = realtime
        self.rng = np.random.default_rng(seed)
        self.t = 0.0
        self.fs = SWEEP_FS
        self.fc = 146e6
        self.name = "simulator"
        r = np.random.default_rng(seed + 1)
        # Periodic tables, so a transmitter is continuous across reads.
        # Noise 12 kHz wide, made in the frequency domain at 200 kHz so the
        # table is periodic and nothing of it lands on the next channels.
        n, fs = 1 << 18, 200_000
        spec = np.zeros(n, complex)
        k = int(6_000 * n / fs)
        spec[:k + 1] = r.standard_normal(k + 1) + 1j * r.standard_normal(k + 1)
        spec[-k:] = r.standard_normal(k) + 1j * r.standard_normal(k)
        z = np.fft.ifft(spec)
        self._noise = z / np.sqrt(np.mean(np.abs(z) ** 2))
        self._noise_fs = fs
        lev = np.array([-1800.0, -600.0, 600.0, 1800.0])[r.integers(0, 4, 4096)]
        self._p25 = lev
        # Phase at each symbol center, frequency linear between centers.
        T = 1 / 4800
        steps = 2 * np.pi * T * (lev + np.roll(lev, -1)) / 2
        self._p25_ph = np.concatenate(([0.0], np.cumsum(steps)))

    def configure(self, fs, bw, antenna):
        self.fs = fs

    def tune(self, hz):
        self.fc = hz

    def _advance(self, n):
        if self.realtime:
            time.sleep(n / self.fs)
        self.t += n / self.fs

    def skip(self, n):
        self._advance(n)

    def read(self, n):
        t = self.t + np.arange(n) / self.fs
        x = self.noise * (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n))
        for f, mode, on, off, start, level in self.tx:
            df = f - self.fc
            if abs(df) > 0.45 * self.fs:
                continue
            if off:
                keyed = ((t - start) % (on + off) < on) & (t >= start)
            else:
                keyed = t >= start
            if not keyed.any():
                continue
            carrier = np.exp(2j * np.pi * df * t)
            if mode == "NFM":
                carrier = np.exp(2j * np.pi * df * t
                                 + 1j * (3000 / 600) * np.sin(2 * np.pi * 600 * t))
            elif mode == "AM":
                carrier = carrier * (1 + 0.6 * np.sin(2 * np.pi * 600 * t))
            elif mode == "LSB":                      # a 1 kHz tone on lower sideband
                carrier = np.exp(2j * np.pi * (df - 1000) * t)
            elif mode == "NOISE":
                u = (t * self._noise_fs) % len(self._noise)
                i = np.floor(u).astype(np.int64)
                w = u - i
                z = self._noise[i] * (1 - w) + self._noise[(i + 1) % len(self._noise)] * w
                carrier = carrier * z
            elif mode == "P25":
                T, P = 1 / 4800, len(self._p25)
                k = np.floor(t / T).astype(np.int64)
                tau = t - k * T
                j = k % P
                v0, v1 = self._p25[j], self._p25[(j + 1) % P]
                ph = ((k // P) * self._p25_ph[-1] + self._p25_ph[j]
                      + 2 * np.pi * (v0 * tau + (v1 - v0) * tau ** 2 / (2 * T)))
                carrier = carrier * np.exp(1j * ph)
            elif mode == "WFM":                      # 1 kHz tone at 50 kHz deviation
                carrier = np.exp(2j * np.pi * df * t
                                 + 1j * (50_000 / 1000) * np.sin(2 * np.pi * 1000 * t))
            x = x + level * keyed * carrier
        self._advance(n)
        return x.astype(np.complex64)

    def close(self):
        pass



def added_positions(enabled):
    """{group id: tuner positions it adds to a sweep of the other checked
    groups}, for the Bands tab. Overlapping and neighboring groups share
    positions, so a group's own count overstates what it costs."""
    enabled = set(enabled)
    cur = len(plan_windows(channel_map(enabled), 0))
    return {i: (cur - len(plan_windows(channel_map(enabled - {i}), 0)) if i in enabled
                else len(plan_windows(channel_map(enabled | {i}), 0)) - cur) for i in BY_ID}

def channel_snr_db(psd, freqs, chans, half_hz):
    """Mean power at each channel against the median bin, in dB."""
    floor = float(np.median(psd)) + 1e-30
    cs = np.concatenate(([0.0], np.cumsum(psd)))
    lo = np.searchsorted(freqs, np.asarray(chans) - half_hz)
    hi = np.searchsorted(freqs, np.asarray(chans) + half_hz)
    hi = np.maximum(hi, lo + 1)
    mean = (cs[hi] - cs[lo]) / (hi - lo)
    return 10 * np.log10((mean + 1e-30) / (floor + 1e-30)), floor


def am_carrier(x, center, f, fs=SWEEP_FS):
    """True if the IQ block x, tuned to center, holds a full AM carrier at f:
    a line within 150 Hz of f well above its audio, with matching audio on
    both sides. x is mixed so f sits at 0 Hz, averaged down by 64 and
    transformed, 122 Hz per bin at 8 MS/s."""
    n = len(x) // 64 * 64
    y = x[:n] * np.exp(-2j * np.pi * (f - center) * np.arange(n) / fs)
    y = y.reshape(-1, 64).mean(axis=1)
    p = np.abs(np.fft.fftshift(np.fft.fft(y * np.hanning(len(y))))) ** 2
    fr = np.fft.fftshift(np.fft.fftfreq(len(y), 64 / fs))
    lo, hi = p[(fr >= -3000) & (fr <= -300)], p[(fr >= 300) & (fr <= 3000)]
    carrier = p[np.abs(fr) <= 150].max()
    audio = np.median(np.concatenate((lo, hi))) + 1e-30
    sym = abs(10 * np.log10((lo.mean() + 1e-30) / (hi.mean() + 1e-30)))
    return 10 * np.log10(carrier / audio) >= AM_CARRIER_DB and sym <= AM_SYMMETRY_DB


def block_psd(x, fs, nfft):
    """Welch power spectral density: Hann-windowed segments of nfft points,
    no overlap, averaged. Returns (offset from the tuned center in Hz, PSD),
    both ordered from the lowest frequency up."""
    f, p = signal.welch(x, fs=fs, window="hann", nperseg=nfft, noverlap=0,
                        detrend=False, return_onesided=False, scaling="density")
    return np.fft.fftshift(f), np.fft.fftshift(p)


class Scanner:
    def __init__(self, radio, on_status=None, on_audio=None, on_log=None,
                 enabled=None, lockout_path=None, powered=True, settings_path=None,
                 tap=None, heard_path=None):
        self.radio = radio
        self.on_status = on_status or (lambda m: None)
        self.on_audio = on_audio or (lambda a: None)
        self.on_log = on_log or (lambda m: None)
        self.tap = tap                      # experimental classifier/recorder, or None
        self.holds = 0
        # Every setting the page makes is saved as it is made and read back
        # here, so a new session starts where the last one left off. The
        # values below are for a first run. An explicit `enabled` (the
        # tests) wins over the saved groups.
        self.settings_path = settings_path
        saved = self._load_settings()
        num = lambda k, d, lo, hi: min(hi, max(lo, float(saved.get(k, d))))
        self.enabled = set(enabled if enabled is not None else
                           [i for i in saved.get("enabled", []) if i in BY_ID]
                           if "enabled" in saved else
                           [b for b, v in BY_ID.items() if v["default"]])
        self.squelch_db = num("squelch", 10.0, 0, 60)   # bands may set their own
        self.band_sq = {k: v for k, v in saved.get("band_squelch", {}).items() if k in BY_ID}
        self.noise_sq = bool(saved.get("noise_squelch", True))
        self.p25_skip = bool(saved.get("p25_skip", True))
        self.use_skips = bool(saved.get("use_skips", True))
        self.hang_s = num("hang", 2.0, 0, 30)
        self.hold = saved.get("hold") if saved.get("hold") in HOLD_MODES else "timed"
        self.hold_s = num("hold_s", 10.0, 1, 600)
        self.page = saved.get("page", {}) if isinstance(saved.get("page"), dict) else {}
        if self.tap and isinstance(saved.get("experimental"), dict):
            x = saved["experimental"]
            self.tap.command("want", {"classes": x.get("want", [])})
            self.tap.command("record", {"on": x.get("recording", False)})
        self.paused = False                 # "Hold": no scanning; a lock stays put
        self.powered = powered              # Play / Stop: the radio streams or not
        self.lockout_path = lockout_path
        self.lockouts = self._load_lockouts()
        self.heard_path = heard_path
        self.heard = self._load_heard()     # newest first
        self.skips = {}                     # f -> clock time the skip ends
        self.cmds = queue.Queue()
        self.clock = 0.0                    # seconds of samples read
        self.parity = 0
        self.windows = []
        self.win_i = 0
        self.sweep_acc = 0.0                # sweep time, excluding time locked
        self.last_sweep_s = None
        self.sweeps = 0                     # completed sweeps, for timing them
        self.ovf_sweep = 0                  # driver overflows (samples dropped)
        self.ovf_listen = 0
        self.chan = {}
        self._replan()
        self.locked = None                  # dict while locked
        self.center = None                  # where the tuner is
        self.last_window = None
        # Not saved, nor are power, Hold or a seek: every start is radio off,
        # scanning upward once Play is pressed.
        self.direction = 1                  # +1 scans up, -1 down
        self.seek = False                   # True: stop at the next signal and stay
        self.look = None                    # a seek's look into a DC-mask blind spot
        self.pos = None                     # cursor in Hz; None = start of the list

    # -- lockouts ---------------------------------------------------------
    def _load_lockouts(self):
        if self.lockout_path and os.path.exists(self.lockout_path):
            with open(self.lockout_path) as fh:
                return _tag_bands(json.load(fh), "mhz", 1e6)
        return _tag_bands([dict(d) for d in DEFAULT_LOCKOUTS], "mhz", 1e6)

    def _load_heard(self):
        if self.heard_path and os.path.exists(self.heard_path):
            with open(self.heard_path) as fh:
                return _tag_bands(json.load(fh), "f", 1)
        return []

    def _save_heard(self):
        if self.heard_path:
            tmp = self.heard_path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(self.heard, fh)
            os.replace(tmp, self.heard_path)

    def _import_heard(self, entries):
        """Merge entries from a file by id; returns how many were usable."""
        have = {h["id"]: h for h in self.heard}
        n = 0
        for e in entries if isinstance(entries, list) else []:
            try:
                f = int(round(float(e["f"])))
                h = dict(id=str(e.get("id") or f"{e.get('utc', '')}-{f}"), f=f,
                         utc=str(e.get("utc", "")), time=str(e.get("time", "")),
                         group=str(e.get("group", "")), demod=str(e.get("demod", "")),
                         seconds=float(e.get("seconds", 0)), peak=float(e.get("peak", 0)),
                         why=str(e.get("why", "")), rejected=bool(e.get("rejected", False)),
                         note=str(e.get("note", ""))[:NOTE_MAX], type="log")
            except (KeyError, TypeError, ValueError):
                continue
            if h["id"] in have and not h["note"]:
                h["note"] = have[h["id"]].get("note", "")   # keep a note made here
            have[h["id"]] = h
            n += 1
        self.heard = _tag_bands(sorted(have.values(), key=lambda h: (h.get("utc", ""), h["id"]),
                                       reverse=True)[:HEARD_MAX], "f", 1)
        self._save_heard()
        return n

    def _import_lockouts(self, entries):
        """Merge skip-list entries from a file; returns how many were usable."""
        n = 0
        lo_, hi_ = FREQ_RANGE_MHZ
        for e in entries if isinstance(entries, list) else []:
            try:
                mhz = round(float(e["mhz"]), 4)
            except (KeyError, TypeError, ValueError):
                continue
            if not lo_ <= mhz <= hi_:
                continue
            why = str(e.get("why", "Imported"))[:NOTE_MAX]
            note = str(e.get("note", ""))[:NOTE_MAX]
            cur = next((x for x in self.lockouts
                        if abs(x["mhz"] - mhz) * 1e6 <= LOCKOUT_TOL_HZ), None)
            if cur:
                cur["why"] = why or cur["why"]
                if note:
                    cur["note"] = note
            else:
                self.lockouts.append(dict(mhz=mhz, why=why, **({"note": note} if note else {})))
            n += 1
        self.lockouts.sort(key=lambda d: d["mhz"])
        self._save_lockouts()
        return n

    def _load_settings(self):
        if self.settings_path and os.path.exists(self.settings_path):
            try:
                with open(self.settings_path) as fh:
                    d = json.load(fh)
                return d if isinstance(d, dict) else {}
            except (OSError, ValueError):
                return {}                   # a damaged file: start from defaults
        return {}

    def _save_settings(self):
        if self.settings_path:
            d = dict(enabled=sorted(self.enabled), squelch=self.squelch_db, hang=self.hang_s,
                     hold=self.hold, hold_s=self.hold_s,
                     band_squelch=self.band_sq, noise_squelch=self.noise_sq,
                     p25_skip=self.p25_skip, use_skips=self.use_skips, page=self.page)
            if self.tap:
                x = self.tap.state()
                d["experimental"] = dict(want=x["want"], recording=x["recording"])
            tmp = self.settings_path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(d, fh, indent=1)
            os.replace(tmp, self.settings_path)

    def squelch_for(self, band):
        """The band's own squelch if it has one, else the default."""
        return self.band_sq.get(band.get("id"), self.squelch_db)

    def _save_lockouts(self):
        _tag_bands(self.lockouts, "mhz", 1e6)
        if self.lockout_path:
            with open(self.lockout_path, "w") as fh:
                json.dump(self.lockouts, fh, indent=1)

    def is_locked_out(self, f, skips=True):
        """On the skip list (while it is in use), or skipped for a while."""
        if self.use_skips and any(abs(f - lo["mhz"] * 1e6) <= LOCKOUT_TOL_HZ
                                  for lo in self.lockouts):
            return True
        if not skips:
            return False
        return any(abs(f - s) <= LOCKOUT_TOL_HZ and self.clock < end
                   for s, end in self.skips.items())

    # -- commands from the web page, applied in the radio thread ------------
    def command(self, name, **kw):
        self.cmds.put((name, kw))

    # Commands that change a saved setting.
    SAVED = ("bands", "squelch", "band_squelch", "hang", "noise_squelch", "p25_skip",
             "use_skips", "hold", "page", "want", "record")

    def _apply(self, name, kw):
        self._apply_one(name, kw)
        if name in self.SAVED:
            self._save_settings()

    def _apply_one(self, name, kw):
        if name == "bands":
            self.enabled = set(i for i in kw["ids"] if i in BY_ID)
            self._replan()
        elif name == "squelch":
            self.squelch_db = min(60.0, max(0.0, float(kw["db"])))
        elif name == "page":
            # The page's own preferences (volume, tuning step, ...), kept
            # with the rest so they survive a new browser or a cleared cache.
            prefs = kw.get("prefs")
            if isinstance(prefs, dict) and len(json.dumps(prefs)) < 4000:
                self.page.update(prefs)
        elif name == "band_squelch":
            bid = kw.get("id")
            if bid in BY_ID:
                if kw.get("db") is None:
                    self.band_sq.pop(bid, None)          # back to the default
                else:
                    self.band_sq[bid] = min(60.0, max(0.0, float(kw["db"])))
        elif name == "hang":
            self.hang_s = min(30.0, max(0.0, float(kw["s"])))
        elif name in ("noise_squelch", "p25_skip", "use_skips"):
            setattr(self, {"noise_squelch": "noise_sq", "p25_skip": "p25_skip",
                           "use_skips": "use_skips"}[name], bool(kw["on"]))
        elif name == "hold":
            if kw.get("mode") in HOLD_MODES:
                self.hold = kw["mode"]
            if "s" in kw:
                self.hold_s = min(600.0, max(1.0, float(kw["s"])))
            # Takes effect at once: the signal playing now follows the new
            # rule, even one tuned by hand or found with < or >. Only the
            # Hold button keeps a channel regardless.
            self.seek = False
            if self.locked:
                self.locked["park"] = False
        elif self.tap and name in self.tap.COMMANDS:
            self.tap.command(name, kw)
        elif name == "power":
            self.powered = bool(kw["on"])
            if not self.powered and hasattr(self.radio, "stop_stream"):
                self.radio.stop_stream()
        elif name == "pause":                   # the page's Hold button
            self.paused = bool(kw["on"])
            if not self.paused and self.locked and not self.locked["manual"]:
                self._release("scan")           # un-hold: carry on scanning
        elif name == "skip" and self.locked:
            self.skips[self.locked["f"]] = self.clock + SKIP_S
            self._release("skipped")
        elif name == "scan":
            # < and > find the next signal and stay; << and >> keep scanning.
            self.direction = 1 if int(kw.get("dir", 1)) >= 0 else -1
            self.seek = not kw.get("cont", True)
            self.paused = False
            if self.locked:
                self._release("scan")
        elif name == "tune":
            f = round(float(kw["mhz"]) * 1e6)
            lo, hi = FREQ_RANGE_MHZ
            if lo * 1e6 <= f <= hi * 1e6:
                if self.locked:
                    self._release("tuned away")
                self._lock(f, 0.0, band=band_for(f), manual=True)
        elif name == "lockout" and self.locked:
            b = self.locked["band"]
            self.lockouts.append(dict(mhz=self.locked["f"] / 1e6,
                                      why=f"Locked out from the page ({b['group']})"))
            self._save_lockouts()
            self._release("locked out")
        elif name == "lockout_add":
            mhz = round(float(kw["mhz"]), 4)
            lo, hi = FREQ_RANGE_MHZ
            listed = any(abs(mhz * 1e6 - lo_["mhz"] * 1e6) <= LOCKOUT_TOL_HZ for lo_ in self.lockouts)
            if lo <= mhz <= hi and not listed:
                self.lockouts.append(dict(mhz=mhz, why="Added by hand on the page"))
                self.lockouts.sort(key=lambda d: d["mhz"])
                self._save_lockouts()
                if self.locked and self.is_locked_out(self.locked["f"], skips=False):
                    self._release("locked out")
        elif name == "lockout_note":
            for lo in self.lockouts:
                if abs(lo["mhz"] - float(kw["mhz"])) < 1e-6:
                    lo["note"] = str(kw.get("note", ""))[:NOTE_MAX]
            self._save_lockouts()
        elif name == "lockout_import":
            n = self._import_lockouts(kw.get("entries"))
            self.on_log(dict(type="notice", text=f"Skip list: imported {n} of "
                                                 f"{len(kw.get('entries') or [])} entries"))
        elif name == "heard_note":
            for h in self.heard:
                if h["id"] == kw.get("id"):
                    h["note"] = str(kw.get("note", ""))[:NOTE_MAX]
                    self.on_log(dict(type="heard_note", id=h["id"], note=h["note"]))
            self._save_heard()
        elif name == "heard_import":
            n = self._import_heard(kw.get("entries"))
            self.on_log(dict(type="heard", entries=self.heard))
            self.on_log(dict(type="notice", text=f"Heard: imported {n} of "
                                                 f"{len(kw.get('entries') or [])} entries"))
        elif name == "unlockout":
            self.lockouts = [lo for lo in self.lockouts
                             if abs(lo["mhz"] - float(kw["mhz"])) > 1e-6]
            self._save_lockouts()
        self.status()

    def _known_in(self, c):
        """Indexes into KNOWN_F of every group's channels within one window
        of center c, outside the DC mask."""
        lo, hi = np.searchsorted(KNOWN_F, [c - USABLE_HZ, c + USABLE_HZ], side="right")
        idx = np.arange(lo, hi)
        return idx[np.abs(KNOWN_F[lo:hi] - c) > DC_MASK_HZ]

    def _replan(self):
        self.chan = channel_map(self.enabled)
        self.windows = plan_windows(self.chan, self.parity)
        self.added = added_positions(self.enabled)
        self.win_i = 0
        if hasattr(self, "pos"):                    # not during __init__
            self._seat()

    # -- status -----------------------------------------------------------
    def state(self):
        st = dict(type="state", enabled=sorted(self.enabled), squelch=self.squelch_db,
                    band_squelch=self.band_sq,
                    hang=self.hang_s, hold=self.hold, hold_s=self.hold_s,
                    noise_squelch=self.noise_sq, p25_skip=self.p25_skip, use_skips=self.use_skips,
                    hold_modes=HOLD_MODES, paused=self.paused, powered=self.powered,
                    direction=self.direction, seek=self.seek, lockouts=self.lockouts,
                    windows=len(self.windows), added=self.added, radio=self.radio.name,
                    page=self.page)
        if self.tap:                            # only with --experimental-classify
            st["experimental"] = self.tap.state()
        return st

    def status(self):
        m = dict(type="status", paused=self.paused, powered=self.powered, sweep_s=self.last_sweep_s, sweeps=self.sweeps,
                 ovf_sweep=self.ovf_sweep, ovf_listen=self.ovf_listen,
                 windows=len(self.windows), squelch=self.squelch_db, hang=self.hang_s,
                 band_squelch=self.band_sq,
                 hold=self.hold, hold_s=self.hold_s,
                 direction=self.direction, seek=self.seek,
                 lockouts=self.lockouts, enabled=sorted(self.enabled))
        if self.locked:
            L = self.locked
            m.update(mode="locked", f=L["f"], group=L["band"]["group"],
                     band=L["band"]["id"], demod=L["band"]["mode"], snr=L["snr"],
                     open=L["open"], held=round(self.clock - L["start"], 1),
                     manual=L["manual"], parked=L["park"], checking=not L["admitted"],
                     noisy=L["noisy"])
        else:
            m.update(mode="scanning", window=self.last_window, pos=self.pos)
        if self.tap:
            m["experimental"] = self.tap.status(self.locked)
        self.on_status(m)

    # -- the loop -----------------------------------------------------------
    def step(self):
        """One window of sweep, or one 50 ms block while locked."""
        while not self.cmds.empty():
            self._apply(*self.cmds.get())
        if not self.powered:
            time.sleep(0.05)
            now = time.monotonic()
            if now - getattr(self, "_idle_status", 0) > 1.0:   # keep the page current
                self._idle_status = now
                self.status()
        elif self.locked:
            self._locked_step()
        elif self.paused or not self.windows:
            time.sleep(0.05)
        else:
            self._sweep_step()

    def _read(self, n):
        x = self.radio.read(n)
        self.clock += n / self.radio.fs
        # Drops since the last read, whenever they happened. A pause of more
        # than a second between reads is the radio off or held with nothing
        # playing; drops then are not gaps in anything.
        if hasattr(self.radio, "drop_counts"):
            parts = self.radio.drop_counts()
        else:
            parts = (self.radio.overflows() if hasattr(self.radio, "overflows") else 0, 0)
        now = time.monotonic()
        seen = getattr(self, "_ovf_seen", parts)
        drv, que = parts[0] - seen[0], parts[1] - seen[1]
        gap = now - getattr(self, "_read_at", now)        # the loop's time away
        if gap > 1.0:
            drv = que = 0
        elif self.locked:
            self._worst_gap = max(getattr(self, "_worst_gap", 0.0), gap)
        self._ovf_seen, self._read_at = parts, now
        if drv or que:
            # While sweeping a drop only costs a stale look at one position;
            # while listening it is a gap in the audio, so say so, and say
            # whose: the driver (host or USB) or the queue (this loop stalled).
            if self.locked:
                self.ovf_listen += drv + que
                print(f"radio: audio gap on {self.locked['f'] / 1e6:.4f} MHz: "
                      f"{drv} driver overflow(s), {que} queue drop(s); "
                      f"longest pause between reads {self._worst_gap * 1e3:.0f} ms",
                      flush=True)
                self._worst_gap = 0.0
            else:
                self.ovf_sweep += drv + que
        return x

    def _skip(self, n):
        self.radio.skip(n)
        self.clock += n / self.radio.fs

    def _sweep_step(self):
        t0 = self.clock
        c, ant, chans = self.windows[self.win_i]
        self.center = c
        self.radio.configure(SWEEP_FS, SWEEP_BW, ant)
        self.radio.tune(c)
        self._skip(int(SETTLE_S * SWEEP_FS))
        x = self._read(NFFT * FRAMES)
        # Retune to the next position now, so it settles while this one is
        # analyzed; on a hit here the radio comes back. Only within a sweep
        # and on the same antenna (a new plan or antenna means a fresh start).
        ahead = None
        nxt = self.win_i + self.direction
        if 0 <= nxt < len(self.windows) and self.windows[nxt][1] == ant:
            ahead = self.windows[nxt][0]
            self.radio.tune(ahead)
            self.center = ahead
        off, psd = block_psd(x, SWEEP_FS, NFFT)
        freqs = c + off
        # Measure every known channel in view, checked or not, so a signal
        # on an unchecked group's channel is seen where it peaks and does
        # not make a checked neighbor a few kHz away look like a hit.
        known = self._known_in(c)
        fa, ma = KNOWN_F[known], KNOWN_MODE[known]
        sa = np.full(len(known), -np.inf)
        for mode in DET_HALF_HZ:
            sel = ma == mode
            if sel.any():
                sa[sel], _ = channel_snr_db(psd, freqs, fa[sel] + DET_CENTER_HZ.get(mode, 0),
                                            DET_HALF_HZ[mode])
        # Only checked channels in this window can be stopped on.
        mine = set(chans)
        bands = [KNOWN_BAND[k] for k in known]
        sq = np.array([self.squelch_for(b) if b["id"] in self.enabled and int(f) in mine
                       else np.inf for f, b in zip(fa, bands)])
        # AM windows checked here: a sideband hit near one of their carriers
        # is that AM station's sideband, and is left to the AM channel.
        am_on = [b for b in BANDS if b["overlay"] and b["id"] in self.enabled]
        d = self.direction
        best = None
        for i in np.where(sa >= sq)[0]:
            f, s, md, b = int(fa[i]), float(sa[i]), ma[i], bands[i]
            # A strong signal spills into the channels beside it. Count a hit
            # only where it peaks, among channels measured the same way, so a
            # locked-out carrier does not light up its neighbors.
            same = ma == md
            near = same & (np.abs(fa - f) <= PEAK_MODE_HZ.get(md, PEAK_HZ))
            if s < sa[near].max() or self.is_locked_out(f):
                continue
            if sa[same & (np.abs(fa - f) <= SPILL_MODE_HZ.get(md, SPILL_HZ))].max() - s >= SPILL_DB:
                continue                            # a stronger neighbor's spill
            if self.pos is not None and (f - self.pos) * d <= 0:
                continue                            # behind the cursor
            if b["overlay"] and b["mode"] == "AM" and not am_carrier(x, c, f):
                continue                            # no carrier: sideband, not AM
            if md in ("LSB", "USB") and any(
                    o["lo"] * 1e6 - 6_000 <= f <= o["hi"] * 1e6 + 6_000 for o in am_on):
                g = [h for h, o in OVERLAY_CHANNELS if o in am_on and abs(h - f) <= 6_000]
                if any(am_carrier(x, c, h) for h in g):
                    continue                        # an AM station's sideband
            # The next signal in the scan direction, not the strongest.
            if best is None or (f - best[0]) * d < 0:
                best = (f, s, b)
        self.last_window = c
        self.sweep_acc += self.clock - t0
        # A seek means the next signal, but channels in this position's DC
        # mask are only measured from the other parity's center, a sweep
        # later. Those between the cursor and the next hit (or the end of
        # this position) are looked at first, from the shifted center; then
        # this position is read again. A look is never itself looked past.
        looking = self.windows[self.win_i] is self.look
        blind = [] if not self.seek or looking else sorted(
            f for f, b in self.chan.items()
            if b["antenna"] == ant and abs(f - c) <= DC_MASK_HZ
            and (self.pos is None or (f - self.pos) * d > 0)
            and (best is None or (f - best[0]) * d < 0)
            and not self.is_locked_out(f))
        if blind:
            self.look = (c + SHIFT_HZ if self.parity == 0 else c - SHIFT_HZ, ant, blind)
            if d > 0:
                self.windows.insert(self.win_i, self.look)      # this one follows it
            else:
                self.windows.insert(self.win_i + 1, self.look)
                self.win_i += 1
            best = None
        elif not best:
            # Nothing ahead in this window: move the cursor past it.
            pos = max(chans) if d > 0 else min(chans)
            if self.pos is not None:                # after a look, never back
                pos = max(pos, self.pos) if d > 0 else min(pos, self.pos)
            self.pos = pos
            self.win_i += d
            if not 0 <= self.win_i < len(self.windows):
                self.last_sweep_s = round(self.sweep_acc, 2)
                self.sweeps += 1
                self.sweep_acc = 0.0
                self.parity ^= 1
                self.windows = plan_windows(self.chan, self.parity)
                self.pos = None
                self._seat()
        if best:
            if ahead is not None:                   # back to where the hit was
                self.radio.tune(c)
                self.center = c
                self._skip(int(SETTLE_S * SWEEP_FS))
            self._lock(*best)
        self.status()

    def _lock(self, f, snr, band=None, manual=False):
        band = band or self.chan[f]
        self.pos = f
        fs, off = LOCK[band["mode"]]
        if manual:
            # A typed or stepped frequency. If it is already inside the
            # 8 MHz the radio covers, and clear of the DC spike, take it from
            # there: stepping through channels then costs no API update.
            same_ant = getattr(self.radio, "antenna", band["antenna"]) == band["antenna"]
            if (self.center is None or not same_ant
                    or not DC_MASK_HZ < abs(f - self.center) <= USABLE_HZ):
                self.center = f - MANUAL_SHIFT_HZ
                self.radio.configure(SWEEP_FS, SWEEP_BW, band["antenna"])
                self.radio.tune(self.center)
                self._skip(int(SETTLE_S * SWEEP_FS))
        # Otherwise the channel is already in the 8 MHz just swept; the radio
        # is left exactly as it is.
        self.locked = dict(f=f, band=band, snr=snr, peak=snr, open=True, fs=fs, off=off,
                           chan=Channelizer(SWEEP_FS, fs, f - self.center, off),
                           hold=self.holds + 1,
                           start=self.clock, last_open=self.clock, last_audio=self.clock,
                           wall=time.strftime("%H:%M:%S"), manual=manual,
                           utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           park=manual or self.seek,
                           demod=ChannelDemod(fs, off, band["mode"]))
        check = not manual and band["mode"] == "NFM" and (self.noise_sq or self.p25_skip)
        self.locked.update(q=Quality() if check else None, admitted=not check,
                           pending=[], noisy=False, p25_hits=0)
        self.blocks = 0
        self.holds += 1
        if self.tap:
            self.tap.start(self.locked)

    def _locked_step(self):
        L = self.locked
        x = L["chan"].process(self._read(LOCK_READ))       # 50 ms, at L["fs"]
        freqs, psd = block_psd(x, L["fs"], 1024 * (L["fs"] // LOCK_FS))
        md = L["band"]["mode"]
        snr, _ = channel_snr_db(psd, freqs, [L["off"] + DET_CENTER_HZ.get(md, 0)], DET_HALF_HZ[md])
        L["snr"] = float(snr[0])
        audio = L["demod"].process(x)
        if L["q"] is not None and self._check_quality(L):
            return                                         # released
        L["open"] = L["snr"] >= self.squelch_for(L["band"]) - 3 and not L["noisy"]
        if L["open"] and not L["admitted"]:
            L["last_open"] = self.clock
            L["peak"] = max(L["peak"], L["snr"])
            L["pending"].append(audio)                     # played once it passes
        elif L["open"]:
            L["last_open"] = self.clock
            k = NOISE_K.get(L["band"]["mode"])            # none measured for WFM
            if (k is None or L["snr"] < DEAD_MIN_SNR
                    or np.sqrt(np.mean(audio ** 2)) > DEAD_MARGIN * k * 10 ** (-L["snr"] / 20)):
                L["last_audio"] = self.clock
            L["peak"] = max(L["peak"], L["snr"])
            self.on_audio(audio)
            if self.tap:
                self.tap.audio(L, audio)
        elif L["admitted"]:
            self.on_audio(np.zeros_like(audio))
        self.blocks += 1
        if self.blocks % 4 == 0:
            self.status()
        if self.tap and not self.paused:
            v = self.tap.verdict(L)
            if v is not None and not v[0]:
                self.skips[L["f"]] = self.clock + getattr(self.tap, "SKIP_S", SKIP_S)
                self._release(v[1])
                return
        held = self.clock - L["start"]
        hold = "park" if (L["park"] or self.paused) else self.hold
        if hold == "park":
            pass
        elif hold in ("timed", "until_quiet_or_timed") and held >= self.hold_s:
            # Let every other channel have a look before this one again.
            self.skips[L["f"]] = self.clock + max(self.hold_s, 2 * (self.last_sweep_s or 0.5))
            self._release("time up")
        elif hold in ("until_quiet", "until_quiet_or_timed"):
            if self.clock - L["last_open"] > self.hang_s:
                self._release("quiet")
            elif self.clock - L["last_audio"] > DEAD_S:
                self.skips[L["f"]] = self.clock + SKIP_S
                self._release("steady carrier, no audio")

    def _check_quality(self, L):
        """Noise squelch and P25 detection; True if the channel was released.

        Until the first verdict (half a second) the audio is held back. Then
        every 100 ms: no FM quieting mutes the channel (the hang time then
        releases it), and P25 twice in a row releases it."""
        q = L["q"]
        q.push(L["demod"].bb)
        if not q.ready() or (L["admitted"] and self.blocks % 2):
            return False
        m = q.measure()
        L["quality"] = m
        L["p25_hits"] = L["p25_hits"] + 1 if (m["p25"] and self.p25_skip) else 0
        if L["p25_hits"] >= (2 if L["admitted"] else 1):
            self.skips[L["f"]] = self.clock + DIGITAL_SKIP_S
            self._release("P25 digital")
            return True
        L["noisy"] = bool(m["noise"] and self.noise_sq)
        if L["noisy"] and not L["admitted"]:
            # Noise is not channelized: the channels beside it carry the same
            # burst at the same level, so leave them too, or the scanner
            # stops on each in turn (5 kHz steps on 2 m).
            lo, hi = np.searchsorted(KNOWN_F, [L["f"] - PEAK_HZ, L["f"] + PEAK_HZ + 1])
            for g in set(KNOWN_F[lo:hi]):
                self.skips[int(g)] = self.clock + NOISE_SKIP_S
            self._release("no FM quieting (noise or digital)")
            return True
        if not L["admitted"] and not L["noisy"]:
            L["admitted"] = True
            for a in L["pending"]:
                self.on_audio(a)
            L["pending"] = []
        return False

    def _release(self, why):
        L = self.locked
        log = dict(type="log", time=L["wall"], f=L["f"], group=L["band"]["group"],
                   band=L["band"]["id"],
                   demod=L["band"]["mode"],
                   seconds=round(L["last_open"] - L["start"], 1),
                   peak=round(L["peak"], 1), why=why,
                   utc=L["utc"], id=f"{L['utc']}-{L['f']}-{L['hold']}",
                   # Released by the noise or P25 check before it was heard.
                   rejected=L["q"] is not None and not L["admitted"], note="")
        if self.tap:
            self.tap.end(L, log)
        self.heard.insert(0, log)
        del self.heard[HEARD_MAX:]
        self._save_heard()
        self.on_log(log)
        self.locked = None
        self.pos = L["f"]
        self._seat()

    def _seat(self):
        """Point win_i at the first window, in the scan direction, holding a
        channel beyond the cursor; wrap to the far end if there is none."""
        if not self.windows:
            return
        d = self.direction
        order = range(len(self.windows)) if d > 0 else range(len(self.windows) - 1, -1, -1)
        if self.pos is not None:
            for i in order:
                if any((f - self.pos) * d > 0 for f in self.windows[i][2]):
                    self.win_i = i
                    return
        self.pos = None
        self.win_i = order[0]

    def run(self, stop):
        errors = 0
        while not stop.is_set():
            try:
                self.step()
                errors = 0
            except Exception as e:                # keep the page alive; say what broke
                errors += 1
                print(f"radio error ({errors}): {e}", flush=True)
                self.on_status(dict(type="error", text=f"Radio error: {e}. Retrying."))
                self.locked = None
                time.sleep(min(10, 2 * errors))
                try:
                    if hasattr(self.radio, "recover"):
                        self.radio.recover()
                except Exception as e2:
                    print(f"recover failed: {e2}", flush=True)
        self.radio.close()


def lock_events(scanner, seconds):
    """Run a scanner on a non-realtime source for `seconds` of radio time and
    return the log entries; used by the tests."""
    logs = []
    scanner.on_log = logs.append
    while scanner.clock < seconds:
        scanner.step()
    return logs


if __name__ == "__main__":                    # quick look at the simulator
    s = Scanner(SimRadio(), on_log=print)
    print(len(s.windows), "windows per sweep")
    lock_events(s, 60)
    print("sweep takes", s.last_sweep_s, "s of radio time (plus retune latency on a real radio)")
