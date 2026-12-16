"""Tests for dsp.py on synthetic signals. Run: python -m pytest test_dsp.py"""
import numpy as np
import pytest

import dsp
from sim import synth_station

FS = 2.048e6


def run_blocks(demod, x, offset, block=81920):
    out = [demod.process(x[i : i + block], offset) for i in range(0, len(x), block)]
    return np.concatenate(out)


def tone_report(audio, rate, settle_s=0.25):
    """(peak frequency in Hz, dB of the peak above the rest of 100-8000 Hz)."""
    a = audio[int(settle_s * rate):]
    a = a - a.mean()
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a)))) ** 2
    f = np.fft.rfftfreq(len(a), 1 / rate)
    band = (f > 100) & (f < 8000)
    k = np.argmax(np.where(band, spec, 0))
    near = np.abs(f - f[k]) < 30
    peak = spec[near].sum()
    rest = spec[band & ~near].sum()
    return f[k], 10 * np.log10(peak / rest), np.sqrt(np.mean(a ** 2))


def make(kind, offset, seconds=1.0, tones=(1000.0,), snr_db=40):
    n = int(FS * seconds)
    t = np.arange(n) / FS
    x = synth_station(kind, t, tones) * np.exp(2j * np.pi * offset * t)
    rng = np.random.default_rng(1)
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x = 0.1 * x + 0.1 * 10 ** (-snr_db / 20) * noise
    return x.astype(np.complex64)


def test_rates():
    d = dsp.Demodulator(FS)
    assert d.if_rate == 256e3 and d.audio_rate == 32e3


def test_fir_block_invariance():
    rng = np.random.default_rng(0)
    x = (rng.standard_normal(10007) + 1j * rng.standard_normal(10007)).astype(np.complex64)
    taps = np.hanning(33)
    whole = dsp.FirDecim(taps, 5).process(x)
    f = dsp.FirDecim(taps, 5)
    cuts = [0, 3, 4, 100, 101, 2048, 5000, 10007]
    parts = np.concatenate([f.process(x[a:b]) for a, b in zip(cuts[:-1], cuts[1:])])
    np.testing.assert_allclose(parts, whole, rtol=1e-5, atol=1e-5)


def test_demod_block_invariance():
    x = make("NFM", 30e3, seconds=0.3)
    a = run_blocks(dsp.Demodulator(FS, "NFM"), x, 30e3, block=81920)
    b = run_blocks(dsp.Demodulator(FS, "NFM"), x, 30e3, block=8192 * 3 + 64)
    np.testing.assert_allclose(a, b, atol=1e-4)


def test_spectrum_full_scale_tone_reads_0_dB():
    n = 8192
    k = 1000
    x = np.exp(2j * np.pi * k * np.arange(4 * n) / n).astype(np.complex64)
    db = dsp.Spectrum(n).row_db(x)
    assert db.max() == pytest.approx(0.0, abs=0.05)
    assert np.argmax(db) == n // 2 + k


@pytest.mark.parametrize("mode,offset", [
    ("WFM", 400e3), ("NFM", -250e3), ("AM", 120e3), ("USB", -600e3), ("LSB", 700e3),
])
def test_demod_recovers_tone(mode, offset):
    kind = {"WFM": "WFM", "NFM": "NFM", "AM": "AM", "USB": "USB", "LSB": "LSB"}[mode]
    x = make(kind, offset)
    d = dsp.Demodulator(FS, mode)
    f, purity, rms = tone_report(run_blocks(d, x, offset), d.audio_rate)
    assert f == pytest.approx(1000.0, abs=15), (mode, f)
    assert purity > 20, (mode, purity)
    assert rms > 0.05, (mode, rms)


def test_ssb_rejects_opposite_sideband():
    offset = 200e3
    x = make("LSB", offset, snr_db=80)
    # AGC would lift whatever leaks through, so compare levels with it bypassed.
    levels = {}
    for mode in ("USB", "LSB"):
        d = dsp.Demodulator(FS, mode)
        d.agc.process = lambda v: v
        levels[mode] = tone_report(run_blocks(d, x, offset), 32e3)[2]
    assert 20 * np.log10(levels["LSB"] / levels["USB"]) > 40


def test_two_tone_ssb_pitch():
    x = make("USB", -50e3, tones=(700.0, 1900.0))
    d = dsp.Demodulator(FS, "USB")
    a = run_blocks(d, x, -50e3)[8000:]
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    f = np.fft.rfftfreq(len(a), 1 / 32e3)
    top2 = sorted(f[np.argsort(spec)[-200:]])
    assert any(abs(v - 700) < 15 for v in top2) and any(abs(v - 1900) < 15 for v in top2)
