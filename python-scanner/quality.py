"""Is a held NFM channel a signal worth hearing? Noise squelch and P25 detection.

Both work on the FM discriminator output (instantaneous frequency, in Hz)
of the channel at 25 kHz, measured over the last half second:

    channel IQ at 25 kHz -> low-pass 6 kHz -> phase change per sample (Hz)

Noise squelch. A carrier quiets the discriminator: the noise above the
voice band (5 to 10 kHz) falls as the signal rises, whether or not anyone
is talking. With no signal the discriminator output is pure noise at a
fixed level set by the channel filter, 67.6 dB re 1 Hz rms, measured on
the radio and in the simulator alike. A channel is noise unless that band
is at least ~10 dB below it (NOISE_DB): measured on the radio 2026-12-19,
real FM voice sat at 33 to 43 dB, weak or noise-like stops at 58 to 63,
and pure noise at 67.1 to 68.3. Measuring the absolute level, not the
ratio to the voice band, keeps pauses in a conversation open.

P25. A P25 Phase 1 (C4FM) channel is four-level FSK at 4800 symbols/s,
+/-600 and +/-1800 Hz. Its discriminator output is a flat band that ends
sharply at 2.4 kHz, steady in level, about 1.1 to 1.5 kHz rms, with the
low kurtosis of four equally likely levels. Every rule must hold
(P25_RULES). On the radio, 2026-12-19, it marked seven control channels
(161.8125, 161.8875, 454.075, 454.9, 461.3, 463.975, 464.75 MHz) in 91 to
100 % of half-second windows and never marked voice or a test tone.
"""

import numpy as np
from scipy import signal

FS = 25_000
WINDOW = FS // 2                    # half a second
CHUNK = FS // 10                    # 100 ms, for level steadiness
NOISE_DB = 58.0                     # 5-10 kHz discriminator noise, dB re 1 Hz rms
P25_RULES = dict(flat=0.85, cut_db=10.0, steady=0.10, sd_lo=900.0, sd_hi=2000.0, kurt=2.6)

_LP = signal.firwin(129, 6_000, fs=FS)
_HP = signal.firwin(129, [5_000, 10_000], fs=FS, pass_zero=False)
_AUD = signal.firwin(101, 2_600, fs=FS)


class Quality:
    """Feed it the channel at 25 kHz block by block; ask it for a verdict."""

    def __init__(self):
        self.zi = np.zeros(len(_LP) - 1, complex)
        self.prev = 1 + 0j
        self.d = np.zeros(0)                       # discriminator output, Hz
        self.n = 0                                 # samples seen

    def push(self, bb):
        if not len(bb):
            return
        x, self.zi = signal.lfilter(_LP, 1, bb, zi=self.zi)
        y = np.concatenate(([self.prev], x))
        self.prev = x[-1]
        d = np.angle(y[1:] * np.conj(y[:-1])) * FS / (2 * np.pi)
        self.d = np.concatenate((self.d, d))[-(WINDOW + 400):]
        self.n += len(d)

    def ready(self):
        return self.n >= WINDOW + 400              # the filters have settled

    def measure(self):
        d = self.d
        hf = signal.lfilter(_HP, 1, d)[200:]
        k = len(hf) // CHUNK * CHUNK
        chunks = 20 * np.log10(np.sqrt(np.mean(hf[-k:].reshape(-1, CHUNK) ** 2, axis=1)) + 1e-9)
        noise_db = float(np.median(chunks))
        f, p = signal.welch(d, fs=FS, nperseg=512)
        band = lambda a, b: p[(f >= a) & (f <= b)]
        pb = band(300, 2300)
        flat = float(np.exp(np.mean(np.log(pb + 1e-12))) / (pb.mean() + 1e-12))
        cut = float(10 * np.log10((pb.mean() + 1e-12) / (band(2900, 4500).mean() + 1e-12)))
        a = signal.lfilter(_AUD, 1, d)[100:]
        a = a - a.mean()
        k = len(a) // CHUNK * CHUNK
        r = np.sqrt(np.mean(a[-k:].reshape(-1, CHUNK) ** 2, axis=1))
        steady = float(r.std() / (r.mean() + 1e-9))
        sd = float(a.std())
        kurt = float(np.mean(a ** 4) / (np.mean(a ** 2) ** 2 + 1e-12))
        R = P25_RULES
        noise = noise_db >= NOISE_DB
        p25 = (not noise and flat >= R["flat"] and cut >= R["cut_db"] and steady <= R["steady"]
               and R["sd_lo"] <= sd <= R["sd_hi"] and kurt <= R["kurt"])
        return dict(noise=noise, p25=p25, noise_db=round(noise_db, 1), flat=round(flat, 2),
                    cut_db=round(cut, 1), steady=round(steady, 2), sd_hz=round(sd), kurt=round(kurt, 2))
