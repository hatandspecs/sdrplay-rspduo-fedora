#!/usr/bin/env python3
"""FM broadcast radio in Python, reading IQ samples straight from the RSPduo.

The point is direct I/O: SoapySDR hands raw complex samples to this
program, numpy and scipy demodulate them, and the audio goes to the
speakers through `aplay`. No SDR++ and no GNU Radio in between.

    cd ~/git_repos/sdrplay-rspduo-fedora/python && ~/.conda/envs/sdrplay_rspduo/bin/python fm_radio.py 93.7
    cd ~/git_repos/sdrplay-rspduo-fedora/python && ~/.conda/envs/sdrplay_rspduo/bin/python fm_radio.py 93.7 --antenna "Tuner 1 50 ohm"

While it plays, type a frequency in MHz and press Enter to retune, or
q to quit. Close SDR++ first: only one program can hold the radio.

Signal chain:

    RSPduo IQ at FS_IN, tuned OFFSET_HZ below the station
      -> mix the station to 0 Hz
      -> low-pass 100 kHz, decimate to 250 kHz
      -> FM discriminator (phase change per sample)
      -> 75 us de-emphasis (US broadcast standard)
      -> low-pass 15 kHz, decimate by 5 to 50 kHz mono audio

The tuner sits OFFSET_HZ away from the station so the radio's own DC
spike at the tuned center (seen in SDR++ as a line at the center
frequency) falls outside the station's 200 kHz.
"""

import argparse
import shutil
import subprocess
import sys
import threading

import numpy as np
from scipy import signal

IF_RATE = 250_000          # rate after the first decimation
AUDIO_DECIM = 5            # 250 kHz -> 50 kHz audio
AUDIO_RATE = IF_RATE // AUDIO_DECIM
OFFSET_HZ = 150_000        # tuner center below the station
DEVIATION_HZ = 75_000      # FM broadcast peak deviation
DEEMPHASIS_S = 75e-6


class FMReceiver:
    """Streaming WFM demodulator. Feed blocks of complex IQ, get audio.

    All filters keep their state between blocks, so the output does not
    depend on how the input is cut into blocks.
    """

    def __init__(self, fs_in, offset_hz=OFFSET_HZ):
        if fs_in % IF_RATE:
            raise ValueError(f"input rate {fs_in} is not a multiple of {IF_RATE}")
        self.fs_in = fs_in
        self.decim = fs_in // IF_RATE
        self.offset_hz = offset_hz
        self.phase = 0.0
        # Channel filter: keep +-100 kHz around the station.
        self.chan_taps = signal.firwin(8 * self.decim + 1, 100_000, fs=fs_in)
        self.chan_zi = np.zeros(len(self.chan_taps) - 1, complex)
        self.chan_skip = 0                      # decimation phase carried over
        self.prev = 1 + 0j                      # last IF sample, for the discriminator
        a = np.exp(-1.0 / (IF_RATE * DEEMPHASIS_S))
        self.de_b, self.de_a = [1 - a], [1, -a]
        self.de_zi = np.zeros(1)
        self.aud_taps = signal.firwin(63, 15_000, fs=IF_RATE)
        self.aud_zi = np.zeros(len(self.aud_taps) - 1)
        self.aud_skip = 0
        self.scale = 1.0 / (2 * np.pi * DEVIATION_HZ / IF_RATE)

    def process(self, iq):
        n = np.arange(len(iq))
        # The station is offset_hz above the tuner, so shift it down to 0 Hz.
        step = -2 * np.pi * self.offset_hz / self.fs_in
        x = iq * np.exp(1j * (self.phase + step * n))
        self.phase = (self.phase + step * len(iq)) % (2 * np.pi)
        x, self.chan_zi = signal.lfilter(self.chan_taps, 1, x, zi=self.chan_zi)
        x = x[self.chan_skip::self.decim]
        self.chan_skip = (self.chan_skip - len(iq)) % self.decim
        # Discriminator: the phase step between samples is the frequency.
        y = np.concatenate(([self.prev], x))
        self.prev = x[-1] if len(x) else self.prev
        fm = np.angle(y[1:] * np.conj(y[:-1])) * self.scale
        fm, self.de_zi = signal.lfilter(self.de_b, self.de_a, fm, zi=self.de_zi)
        fm, self.aud_zi = signal.lfilter(self.aud_taps, 1, fm, zi=self.aud_zi)
        out = fm[self.aud_skip::AUDIO_DECIM]
        self.aud_skip = (self.aud_skip - len(fm)) % AUDIO_DECIM
        return out


def level_dbfs(iq):
    """Mean power of a block relative to a full-scale tone (1.0 amplitude)."""
    return 10 * np.log10(np.mean(np.abs(iq) ** 2) + 1e-20)


def pick_rate(rates):
    """Lowest offered sample rate that is a multiple of 250 kHz and >= 500 kHz."""
    ok = sorted(int(r) for r in rates if r >= 500_000 and int(r) % IF_RATE == 0)
    if not ok:
        raise SystemExit(f"no usable sample rate in {sorted(rates)}")
    return ok[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mhz", type=float, help="station frequency in MHz, e.g. 93.7")
    ap.add_argument("--antenna", default="Tuner 2 50 ohm")
    ap.add_argument("--args", default="driver=sdrplay,mode=ST",
                    help="SoapySDR device string")
    ap.add_argument("--volume", type=float, default=0.5)
    opt = ap.parse_args()

    import soapy_env  # noqa: F401  (before SoapySDR)
    import SoapySDR
    from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_CF32

    player = shutil.which("aplay")
    if not player:
        raise SystemExit("aplay not found (dnf install alsa-utils)")

    sdr = SoapySDR.Device(opt.args)
    print("radio:", sdr.getHardwareKey(), "| antennas:",
          ", ".join(sdr.listAntennas(SOAPY_SDR_RX, 0)))
    fs = pick_rate([r for r in sdr.listSampleRates(SOAPY_SDR_RX, 0)])
    sdr.setSampleRate(SOAPY_SDR_RX, 0, fs)
    sdr.setAntenna(SOAPY_SDR_RX, 0, opt.antenna)
    sdr.setGainMode(SOAPY_SDR_RX, 0, True)        # IF AGC on
    if "RFGR" in sdr.listGains(SOAPY_SDR_RX, 0):
        sdr.setGain(SOAPY_SDR_RX, 0, "RFGR", 4)   # moderate LNA gain, as in SDR++

    station = {"hz": opt.mhz * 1e6}

    def tune(hz):
        station["hz"] = hz
        sdr.setFrequency(SOAPY_SDR_RX, 0, hz - OFFSET_HZ)

    tune(station["hz"])
    rx = FMReceiver(fs)
    audio = subprocess.Popen(
        [player, "-q", "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", str(AUDIO_RATE)],
        stdin=subprocess.PIPE)

    stop = threading.Event()

    def keyboard():
        for line in sys.stdin:
            line = line.strip().lower()
            if line in ("q", "quit", "exit"):
                break
            try:
                tune(float(line) * 1e6)
                print(f"tuned {float(line):.3f} MHz")
            except ValueError:
                print("type a frequency in MHz, or q")
        stop.set()

    threading.Thread(target=keyboard, daemon=True).start()

    stream = sdr.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32)
    sdr.activateStream(stream)
    block = np.zeros(fs // 20, np.complex64)      # 50 ms per read
    print(f"{fs / 1e6:g} MS/s, playing {station['hz'] / 1e6:.3f} MHz on {opt.antenna}."
          " Type a frequency and Enter to retune, q to quit.")
    reads = 0
    try:
        while not stop.is_set():
            sr = sdr.readStream(stream, [block], len(block), timeoutUs=1_000_000)
            if sr.ret <= 0:
                print(f"readStream returned {sr.ret}", file=sys.stderr)
                continue
            iq = block[:sr.ret]
            pcm = np.clip(rx.process(iq) * opt.volume, -1, 1)
            audio.stdin.write((pcm * 32767).astype("<i2").tobytes())
            reads += 1
            if reads % 40 == 0:                   # every 2 s
                print(f"  {station['hz'] / 1e6:.3f} MHz  level {level_dbfs(iq):6.1f} dBFS")
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        sdr.deactivateStream(stream)
        sdr.closeStream(stream)
        audio.stdin.close()
        audio.wait()


if __name__ == "__main__":
    main()
