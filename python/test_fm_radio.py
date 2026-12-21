"""Checks the FM demodulator on a synthetic station; no radio needed.

    cd ~/git_repos/sdrplay-rspduo-fedora/python && ~/.conda/envs/sdrplay_rspduo/bin/python -m pytest -q test_fm_radio.py
"""

import numpy as np

from fm_radio import AUDIO_RATE, DEVIATION_HZ, OFFSET_HZ, FMReceiver

FS = 1_000_000


def fm_station(tone_hz, seconds, dev_hz=DEVIATION_HZ / 2, noise=0.0, seed=0):
    """IQ for a station OFFSET_HZ above the tuner, modulated by one tone,
    plus a DC offset standing in for the radio's center spike."""
    t = np.arange(int(FS * seconds)) / FS
    phase = 2 * np.pi * OFFSET_HZ * t + dev_hz / tone_hz * np.sin(2 * np.pi * tone_hz * t)
    iq = 0.5 * np.exp(1j * phase) + 0.2
    if noise:
        rng = np.random.default_rng(seed)
        iq = iq + noise * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
    return iq.astype(np.complex64)


def demod(iq, block):
    rx = FMReceiver(FS)
    return np.concatenate([rx.process(iq[i:i + block]) for i in range(0, len(iq), block)])


def tone_purity_db(audio, tone_hz):
    """Peak at the tone against the strongest other bin, 100 Hz to 10 kHz."""
    a = audio[len(audio) // 4:]                       # skip filter start-up
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    f = np.fft.rfftfreq(len(a), 1 / AUDIO_RATE)
    peak = spec[np.argmin(np.abs(f - tone_hz))]
    band = (f > 100) & (f < 10_000) & (np.abs(f - tone_hz) > 50)
    return 20 * np.log10(peak / spec[band].max()), f[np.argmax(spec * (f > 100))]


def test_recovers_tone():
    audio = demod(fm_station(1000, 0.5), 50_000)
    purity, f_peak = tone_purity_db(audio, 1000)
    assert abs(f_peak - 1000) < 5
    assert purity > 30, purity


def test_block_size_does_not_matter():
    iq = fm_station(1000, 0.2)
    a = demod(iq, 50_000)
    b = demod(iq, 7_919)                              # odd size, not a multiple of the decimation
    assert len(a) == len(b)
    assert np.max(np.abs(a - b)) < 1e-4


def test_level_follows_deviation():
    lo = demod(fm_station(1000, 0.3, dev_hz=15_000), 50_000)
    hi = demod(fm_station(1000, 0.3, dev_hz=60_000), 50_000)
    ratio = np.std(hi[len(hi) // 4:]) / np.std(lo[len(lo) // 4:])
    assert 3.5 < ratio < 4.5, ratio                   # 4x the deviation, 4x the audio


def test_survives_noise():
    audio = demod(fm_station(1000, 0.5, noise=0.05), 50_000)
    purity, _ = tone_purity_db(audio, 1000)
    assert purity > 15, purity


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
