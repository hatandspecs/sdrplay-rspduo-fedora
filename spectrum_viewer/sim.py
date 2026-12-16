"""Simulated radio: a few stations at fixed frequencies plus noise.

Lets the viewer and its tests run without hardware. Stations sit at
absolute frequencies, so retuning moves them across the display the way a
real band would. The modulation is test tones, not program audio.
"""
from __future__ import annotations

import time

import numpy as np

# (frequency Hz, kind, audio tones Hz, level dBFS)
STATIONS = [
    (97.300e6, "AM", (600.0,), -45),
    (97.500e6, "WFM", (1000.0, 400.0), -35),
    (97.700e6, "USB", (700.0, 1900.0), -55),
    (98.100e6, "WFM", (440.0,), -30),
    (98.400e6, "LSB", (1000.0, 1500.0), -55),
    (98.550e6, "NFM", (1000.0,), -50),
    (14.230e6, "USB", (700.0, 1900.0), -60),
    (7.200e6, "LSB", (900.0,), -55),
    (146.520e6, "NFM", (1000.0,), -50),
]


def synth_station(kind: str, t: np.ndarray, tones=(1000.0,)) -> np.ndarray:
    """Unit-amplitude complex baseband for one station, carrier at 0 Hz."""
    tones = np.asarray(tones, dtype=float)
    amp = 1.0 / len(tones)
    if kind in ("WFM", "NFM"):
        dev = 75e3 if kind == "WFM" else 3e3
        # phase = 2*pi*dev * integral of sum(amp*sin(2*pi*f*t)) dt
        ph = sum(-amp * dev * np.cos(2 * np.pi * f * t) / f for f in tones)
        return np.exp(1j * ph)
    if kind == "AM":
        m = sum(amp * np.sin(2 * np.pi * f * t) for f in tones)
        return (1.0 + 0.6 * m) / 1.6 + 0j
    sign = 1.0 if kind == "USB" else -1.0
    return sum(amp * np.exp(sign * 2j * np.pi * f * t) for f in tones)


class SimSource:
    def __init__(self, fs: float, center: float, noise_dbfs: float = -100.0):
        self.fs = float(fs)
        self.center = float(center)
        self.n0 = 0
        self.t_start = None
        self.noise = 10 ** (noise_dbfs / 20)
        self.rng = np.random.default_rng()
        self.loop = None  # one second of the stations, rebuilt on retune

    def info(self) -> dict:
        return {"source": "sim", "hardware": "simulated stations",
                "gains": {}, "antennas": [], "antenna": None, "agc": None}

    def set_center(self, hz: float):
        self.center = float(round(hz))
        self.loop = None

    def set_gain(self, name, value):
        pass

    def set_agc(self, on):
        pass

    def set_antenna(self, name):
        pass

    def _build_loop(self):
        # Integer-Hz tones and offsets repeat every second exactly, so one
        # second of stations can be looped without a seam.
        n = int(round(self.fs))
        t = np.arange(n) / self.fs
        x = np.zeros(n, np.complex64)
        for f, kind, tones, level in STATIONS:
            off = f - self.center
            if abs(off) < 0.5 * self.fs:
                x += (10 ** (level / 20) * synth_station(kind, t, tones)
                      * np.exp(2j * np.pi * off * t)).astype(np.complex64)
        self.loop = x

    def read(self, n: int) -> np.ndarray:
        if self.loop is None:
            self._build_loop()
            # Restart the pacing clock so the build time is not "caught up" in a burst.
            self.t_start = time.monotonic() - self.n0 / self.fs
        L = len(self.loop)
        idx = (self.n0 + np.arange(n)) % L
        noise = (self.rng.standard_normal(n, np.float32)
                 + 1j * self.rng.standard_normal(n, np.float32)) * (self.noise / np.sqrt(2))
        x = self.loop[idx] + noise
        self.n0 += n
        # Pace to real time, like a radio would.
        if self.t_start is None:
            self.t_start = time.monotonic()
        lag = self.n0 / self.fs - (time.monotonic() - self.t_start)
        if lag > 0:
            time.sleep(lag)
        return x.astype(np.complex64)

    def close(self):
        pass
