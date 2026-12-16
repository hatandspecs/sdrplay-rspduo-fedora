"""Signal processing for the spectrum viewer.

Everything here is block-based and keeps state between blocks, so a stream
cut into blocks of any length produces the same output as one long block.
`test_dsp.py` checks that, and checks each demodulator on synthetic signals.

Chain for every mode:

    IQ at fs --mix VFO to 0 Hz--> lowpass, decimate to ~256 kHz (the IF)
       WFM:  FM discriminator at the IF, 75 us de-emphasis, decimate to audio
       NFM:  channel filter +/-8 kHz, decimate to audio, discriminator
       AM:   channel filter +/-5 kHz, decimate to audio, envelope, AGC
       USB:  channel filter, decimate to audio, complex band-pass +300..+3000 Hz,
             real part, AGC
       LSB:  as USB with the band-pass mirrored to -3000..-300 Hz

The audio rate is the IF divided by an integer, ~32 kHz (32 kHz exactly at
fs = 2.048 MS/s).
"""
from __future__ import annotations

import numpy as np
from scipy import signal

MODES = ("WFM", "NFM", "AM", "USB", "LSB")

# Occupied band relative to the VFO, in Hz, for drawing the passband.
PASSBANDS = {
    "WFM": (-100e3, 100e3),
    "NFM": (-8e3, 8e3),
    "AM": (-5e3, 5e3),
    "USB": (300.0, 3000.0),
    "LSB": (-3000.0, -300.0),
}

DB_MIN, DB_MAX = -160.0, 0.0   # range of the uint8 spectrum encoding


class FirDecim:
    """Stateful FIR filter followed by decimation by an integer factor."""

    def __init__(self, taps, decim: int = 1):
        self.h = np.asarray(taps)
        self.decim = int(decim)
        self.hist = None
        self.phase = 0  # index of the next output within the next block

    def process(self, x: np.ndarray) -> np.ndarray:
        ntaps = len(self.h)
        if self.hist is None:
            self.hist = np.zeros(ntaps - 1, dtype=np.result_type(x, self.h))
        buf = np.concatenate([self.hist, x])
        # y[i] uses buf[i : i + ntaps]; len(y) == len(x)
        y = signal.oaconvolve(buf, self.h, mode="valid")
        out = y[self.phase :: self.decim]
        self.phase += len(out) * self.decim - len(x)
        self.hist = buf[len(buf) - (ntaps - 1) :]
        return out


class Iir:
    """Stateful IIR filter (b, a)."""

    def __init__(self, b, a):
        self.b, self.a = b, a
        self.zi = np.zeros(max(len(a), len(b)) - 1)

    def process(self, x):
        y, self.zi = signal.lfilter(self.b, self.a, x, zi=self.zi)
        return y


class Mixer:
    """Shift a frequency offset to 0 Hz with a phase-continuous oscillator."""

    def __init__(self):
        self.phase = 0.0

    def process(self, x: np.ndarray, offset_hz: float, fs: float) -> np.ndarray:
        w = -2.0 * np.pi * offset_hz / fs
        ph = self.phase + w * np.arange(len(x))
        self.phase = float((self.phase + w * len(x)) % (2.0 * np.pi))
        return x * np.exp(1j * ph).astype(np.complex64)


class Discriminator:
    """FM discriminator: phase change per sample, in radians."""

    def __init__(self):
        self.last = np.complex64(1.0)

    def process(self, z):
        prev = np.concatenate([[self.last], z[:-1]])
        self.last = z[-1] if len(z) else self.last
        return np.angle(z * np.conj(prev))


class Agc:
    """Peak-tracking AGC: fast attack, slow decay, gain interpolated per sample."""

    def __init__(self, rate: float, target: float = 0.3, decay_s: float = 0.6,
                 max_gain: float = 1e5, sub: int = 64):
        self.target, self.max_gain, self.sub = target, max_gain, sub
        self.decay = np.exp(-sub / (rate * decay_s))
        self.env = 1e-4
        self.last_gain = target / self.env

    def process(self, x: np.ndarray) -> np.ndarray:
        n = len(x)
        if n == 0:
            return x
        nsub = -(-n // self.sub)
        pad = np.zeros(nsub * self.sub)
        pad[:n] = np.abs(x)
        peaks = pad.reshape(nsub, self.sub).max(axis=1)
        gains = np.empty(nsub)
        env = self.env
        for i, p in enumerate(peaks):
            env = p if p > env else env * self.decay
            gains[i] = min(self.target / max(env, 1e-12), self.max_gain)
        self.env = env
        # Interpolate from the previous block's last gain to avoid steps.
        knots = np.concatenate([[0], (np.arange(nsub) + 1) * self.sub])
        g = np.interp(np.arange(n) + 1, knots, np.concatenate([[self.last_gain], gains]))
        self.last_gain = gains[-1]
        return x * g


class Spectrum:
    """Averaged power spectrum in dBFS: a full-scale complex tone reads 0 dB."""

    def __init__(self, nfft: int):
        self.nfft = nfft
        w = signal.windows.blackmanharris(nfft)
        self.win = (w / w.sum()).astype(np.float32)

    def row_db(self, x: np.ndarray) -> np.ndarray:
        k = len(x) // self.nfft
        seg = x[: k * self.nfft].reshape(k, self.nfft) * self.win
        p = np.mean(np.abs(np.fft.fft(seg, axis=1)) ** 2, axis=0)
        return np.fft.fftshift(10.0 * np.log10(p + 1e-30))

    @staticmethod
    def encode(db: np.ndarray) -> np.ndarray:
        q = (db - DB_MIN) * (255.0 / (DB_MAX - DB_MIN))
        return np.clip(q, 0, 255).astype(np.uint8)


class Demodulator:
    def __init__(self, fs: float, mode: str = "WFM"):
        self.fs = float(fs)
        self.d1 = max(1, int(round(self.fs / 256e3)))
        self.if_rate = self.fs / self.d1
        self.d2 = max(1, int(round(self.if_rate / 32e3)))
        self.audio_rate = self.if_rate / self.d2
        self.mixer = Mixer()
        cutoff1 = min(110e3, 0.42 * self.if_rate)
        self.stage1 = FirDecim(signal.firwin(129, cutoff1, fs=self.fs).astype(np.float32),
                               self.d1)
        self.set_mode(mode)

    def set_mode(self, mode: str):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        self.mode = mode
        ifr, ar = self.if_rate, self.audio_rate
        self.disc = Discriminator()
        self.dc = Iir([1.0, -1.0], [1.0, -0.995])
        self.agc = Agc(ar)
        if mode == "WFM":
            a = np.exp(-1.0 / (ifr * 75e-6))
            self.deemph = Iir([1.0 - a], [1.0, -a])
            self.audio = FirDecim(signal.firwin(127, min(15e3, 0.45 * ar), fs=ifr), self.d2)
        elif mode == "NFM":
            self.chan = FirDecim(signal.firwin(127, 8e3, fs=ifr), self.d2)
            b, a = signal.butter(4, min(3.5e3, 0.45 * ar), fs=ar)
            self.post = Iir(b, a)
        elif mode == "AM":
            self.chan = FirDecim(signal.firwin(127, 5e3, fs=ifr), self.d2)
        else:  # USB / LSB
            self.chan = FirDecim(signal.firwin(127, 4e3, fs=ifr), self.d2)
            lo, hi = PASSBANDS["USB"]
            n = np.arange(255) - 127
            proto = signal.firwin(255, (hi - lo) / 2, fs=ar)
            bp = proto * np.exp(2j * np.pi * ((hi + lo) / 2) * n / ar)
            self.ssb = FirDecim(bp if mode == "USB" else np.conj(bp), 1)

    def process(self, x: np.ndarray, offset_hz: float) -> np.ndarray:
        """IQ block at fs -> float32 audio at audio_rate, roughly within +/-1."""
        z = self.stage1.process(self.mixer.process(x, offset_hz, self.fs))
        m = self.mode
        if m == "WFM":
            d = self.disc.process(z) * (self.if_rate / (2 * np.pi * 75e3))
            y = self.audio.process(self.deemph.process(d))
        elif m == "NFM":
            c = self.chan.process(z)
            d = self.disc.process(c) * (self.audio_rate / (2 * np.pi * 5e3))
            y = self.post.process(self.dc.process(d))
        elif m == "AM":
            c = self.chan.process(z)
            y = self.agc.process(self.dc.process(np.abs(c)))
        else:
            c = self.chan.process(z)
            y = self.agc.process(np.real(self.ssb.process(c)))
        return np.clip(y, -1.0, 1.0).astype(np.float32)
