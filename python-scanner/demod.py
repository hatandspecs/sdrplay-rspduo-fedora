"""FM and AM demodulators for the scanner.

    IQ at fs_in, channel at +offset_hz
      -> mix to 0 Hz, low-pass, decimate to 25 kHz
      -> NFM: phase change per sample, scaled so 5 kHz deviation = 1.0
         AM:  envelope, divided by its running mean
         LSB/USB: complex band-pass keeping one sideband (300 Hz to 3 kHz
              below or above the channel), real part, slow AGC
      -> band-pass 300 Hz to 3 kHz (voice; also removes CTCSS tones and DC)

    WFM (broadcast FM) is wider at every stage:
      -> mix, low-pass 100 kHz, decimate to 250 kHz
      -> phase change per sample, scaled so 75 kHz deviation = 1.0
      -> 75 us de-emphasis, low-pass 11 kHz, decimate to 25 kHz

Every filter keeps its state between blocks, so output does not depend on
how the input is cut up.
"""

import numpy as np
from scipy import signal

AUDIO_RATE = 25_000
NFM_DEVIATION_HZ = 5_000
WFM_IF_RATE = 250_000
WFM_DEVIATION_HZ = 75_000
WFM_DEEMPHASIS_S = 75e-6            # US broadcast pre-emphasis


class ChannelDemod:
    def __init__(self, fs_in, offset_hz, mode):
        if fs_in % AUDIO_RATE:
            raise ValueError(f"{fs_in} is not a multiple of {AUDIO_RATE}")
        if mode not in ("NFM", "AM", "WFM", "LSB", "USB"):
            raise ValueError(mode)
        self.mode = mode
        self.fs_in = fs_in
        if mode == "WFM":
            self._init_wfm(fs_in, offset_hz)
            return
        self.decim = fs_in // AUDIO_RATE
        self.step = -2 * np.pi * offset_hz / fs_in
        self.phase = 0.0
        cutoff = 8_000 if mode == "NFM" else 5_000
        self.taps = signal.firwin(6 * self.decim + 1, cutoff, fs=fs_in)
        self.zi = np.zeros(len(self.taps) - 1, complex)
        self.skip = 0
        self.prev = 1 + 0j
        self.am_level = None
        self.sos = signal.butter(4, [300, 3000], btype="band", fs=AUDIO_RATE, output="sos")
        self.sos_zi = np.zeros((self.sos.shape[0], 2))
        self.nfm_scale = 1 / (2 * np.pi * NFM_DEVIATION_HZ / AUDIO_RATE)
        if mode in ("LSB", "USB"):
            # A low-pass 1350 Hz wide, shifted to the middle of the sideband:
            # passes -3000..-300 Hz (LSB) or +300..+3000 Hz (USB).
            mid = -1650 if mode == "LSB" else 1650
            n = np.arange(129)
            lp = signal.firwin(129, 1350, fs=AUDIO_RATE)
            self.ssb_taps = lp * np.exp(2j * np.pi * mid * (n - 64) / AUDIO_RATE)
            self.ssb_zi = np.zeros(128, complex)
            self.ssb_level = None

    def _init_wfm(self, fs_in, offset_hz):
        if fs_in % WFM_IF_RATE:
            raise ValueError(f"{fs_in} is not a multiple of {WFM_IF_RATE}")
        self.decim = fs_in // WFM_IF_RATE
        self.step = -2 * np.pi * offset_hz / fs_in
        self.phase = 0.0
        self.taps = signal.firwin(8 * self.decim + 1, 100_000, fs=fs_in)
        self.zi = np.zeros(len(self.taps) - 1, complex)
        self.skip = 0
        self.prev = 1 + 0j
        self.scale = 1 / (2 * np.pi * WFM_DEVIATION_HZ / WFM_IF_RATE)
        a = np.exp(-1.0 / (WFM_IF_RATE * WFM_DEEMPHASIS_S))
        self.de_b, self.de_a = [1 - a], [1, -a]
        self.de_zi = np.zeros(1)
        self.aud_decim = WFM_IF_RATE // AUDIO_RATE
        self.aud_taps = signal.firwin(101, 11_000, fs=WFM_IF_RATE)
        self.aud_zi = np.zeros(len(self.aud_taps) - 1)
        self.aud_skip = 0

    def _process_wfm(self, x):
        y = np.concatenate(([self.prev], x))
        self.prev = x[-1]
        a = np.angle(y[1:] * np.conj(y[:-1])) * self.scale
        a, self.de_zi = signal.lfilter(self.de_b, self.de_a, a, zi=self.de_zi)
        a, self.aud_zi = signal.lfilter(self.aud_taps, 1, a, zi=self.aud_zi)
        out = a[self.aud_skip::self.aud_decim]
        self.aud_skip = (self.aud_skip - len(a)) % self.aud_decim
        return out

    def process(self, iq):
        n = np.arange(len(iq))
        x = iq * np.exp(1j * (self.phase + self.step * n))
        self.phase = (self.phase + self.step * len(iq)) % (2 * np.pi)
        x, self.zi = signal.lfilter(self.taps, 1, x, zi=self.zi)
        x = x[self.skip::self.decim]
        self.skip = (self.skip - len(iq)) % self.decim
        self.bb = x                    # the channel at 25 kHz (250 kHz for WFM), for quality checks
        if not len(x):
            return np.zeros(0)
        if self.mode == "WFM":
            return self._process_wfm(x)
        if self.mode == "NFM":
            y = np.concatenate(([self.prev], x))
            self.prev = x[-1]
            a = np.angle(y[1:] * np.conj(y[:-1])) * self.nfm_scale
        elif self.mode in ("LSB", "USB"):
            y, self.ssb_zi = signal.lfilter(self.ssb_taps, 1, x, zi=self.ssb_zi)
            a = y.real
            # No carrier to set the level, so a slow AGC on the audio itself:
            # quick to come down on a loud station, slow to bring up noise.
            rms = float(np.sqrt(np.mean(a ** 2))) + 1e-12
            if self.ssb_level is None or rms > self.ssb_level:
                self.ssb_level = rms if self.ssb_level is None else 0.5 * self.ssb_level + 0.5 * rms
            else:
                self.ssb_level = 0.97 * self.ssb_level + 0.03 * rms
            a = a * (0.25 / self.ssb_level)
        else:
            env = np.abs(x)
            m = float(np.mean(env)) + 1e-12
            self.am_level = m if self.am_level is None else 0.8 * self.am_level + 0.2 * m
            a = env / self.am_level - 1.0
        a, self.sos_zi = signal.sosfilt(self.sos, a, zi=self.sos_zi)
        return a


class Channelizer:
    """Pull one channel out of a wide IQ stream without retuning the radio.

        IQ at fs_in (the sweep rate), channel at +shift_hz from the tuner
          -> mix so the channel lands at +offset_hz
          -> decimate to fs_out in stages of 8 and 4 (scipy.signal.upfirdn)

    The output is what the radio itself would give tuned offset_hz below
    the channel at fs_out, so ChannelDemod runs on it unchanged. Changing
    the RSPduo's sample rate for every stop overloaded the SDRplay API
    service on its first live run (2026-12-19, ServiceNotResponding).

    Blocks must be a multiple of fs_in // fs_out samples long, so every
    stage keeps its alignment from one block to the next.
    """

    def __init__(self, fs_in, fs_out, shift_hz, offset_hz):
        if fs_in % fs_out:
            raise ValueError(f"{fs_in} is not a multiple of {fs_out}")
        self.total = fs_in // fs_out
        self.step = -2 * np.pi * (shift_hz - offset_hz) / fs_in
        self.phase = 0.0
        self.osc = None
        self.stages = []
        rate, left = fs_in, self.total
        while left > 1:
            d = 8 if left % 8 == 0 and left > 8 else left
            out = rate // d
            # Keep everything a 200 kHz broadcast station needs at the output
            # rate; aliases only have to stay out of that passband.
            cutoff = min(0.4 * out, 300_000 if d == 8 else 0.45 * out)
            taps = signal.firwin(10 * d + 1, cutoff, fs=rate).astype(np.float32)
            hist = -(-(len(taps) - 1) // d) * d          # history, a multiple of d
            self.stages.append(dict(taps=taps, d=d, hist=np.zeros(hist, np.complex64)))
            rate, left = out, left // d

    def process(self, iq):
        n = len(iq)
        if n % self.total:
            raise ValueError(f"block of {n} is not a multiple of {self.total}")
        if self.osc is None or len(self.osc) != n:
            self.osc = np.exp(1j * self.step * np.arange(n)).astype(np.complex64)
        x = iq * self.osc * np.complex64(np.exp(1j * self.phase))
        self.phase = (self.phase + self.step * n) % (2 * np.pi)
        for st in self.stages:
            d, h = st["d"], st["hist"]
            buf = np.concatenate((h, x))
            y = signal.upfirdn(st["taps"], buf, down=d)
            m0 = len(h) // d
            x = y[m0:m0 + len(x) // d].astype(np.complex64)
            st["hist"] = buf[len(buf) - len(h):]
        return x
