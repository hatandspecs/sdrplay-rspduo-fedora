"""Scanner tests on the simulator; no radio needed.

    python -m pytest -q test_scanner.py      (or: python test_scanner.py)
"""

import time

import numpy as np

from bands import BANDS, BY_ID, band_channels, channel_map
from demod import AUDIO_RATE, ChannelDemod
from scanner import (DC_MASK_HZ, LOCK_FS, LOCK_OFFSET_HZ, USABLE_HZ, Scanner, SimRadio,
                     lock_events, plan_windows)


def tone_peak_hz(audio):
    a = audio[len(audio) // 4:]
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    f = np.fft.rfftfreq(len(a), 1 / AUDIO_RATE)
    return f[np.argmax(spec)], spec


def synth(mode, seconds=0.5, fs=LOCK_FS):
    t = np.arange(int(fs * seconds)) / fs
    if mode == "NFM":
        x = np.exp(2j * np.pi * LOCK_OFFSET_HZ * t + 1j * 5 * np.sin(2 * np.pi * 600 * t))
    else:
        x = (1 + 0.6 * np.sin(2 * np.pi * 600 * t)) * np.exp(2j * np.pi * LOCK_OFFSET_HZ * t)
    return (x + 0.3).astype(np.complex64)          # 0.3: a DC offset like the radio's


def test_demod_recovers_tone():
    for mode in ("NFM", "AM"):
        d = ChannelDemod(LOCK_FS, LOCK_OFFSET_HZ, mode)
        x = synth(mode)
        audio = np.concatenate([d.process(x[i:i + 12_500]) for i in range(0, len(x), 12_500)])
        f, _ = tone_peak_hz(audio)
        assert abs(f - 600) < 10, (mode, f)


def test_every_channel_covered_by_one_of_two_sweeps():
    chan = channel_map({b["id"] for b in BANDS})
    seen = set()
    for parity in (0, 1):
        for c, ant, fs in plan_windows(chan, parity):
            for f in fs:
                d = abs(f - c)
                assert DC_MASK_HZ < d <= USABLE_HZ
                assert chan[f]["antenna"] == ant
            seen.update(fs)
    assert seen == set(chan)


def test_each_frequency_belongs_to_one_group():
    from bands import OWNER
    chan = channel_map({"vhf_high", "murs", "noaa"})
    assert chan[154_570_000]["id"] == "murs"
    assert chan[162_400_000]["id"] == "noaa"
    assert chan[150_000_000]["id"] == "vhf_high"
    # No two groups keep channels closer than either group's own spacing
    # (Railroad's 15 kHz grid against VHF high's 12.5 kHz one used to leave
    # 37 such pairs). Sideband groups meeting on a 1 kHz grid are 1 kHz apart.
    step = lambda b: b["step_khz"] * 1000 if b.get("step_khz") else 5_000
    f = np.array(sorted(OWNER))
    assert not [(a, b) for a, b in zip(f[:-1], f[1:]) if OWNER[a]["id"] != OWNER[b]["id"]
                and b - a < min(5_000, step(OWNER[a]), step(OWNER[b]))]


def test_unchecked_inner_group_is_not_heard_through_outer():
    vhf = channel_map({"vhf_high"})
    assert not [f for f in vhf if 156_000_000 <= f <= 157_425_000]        # Marine
    assert not [f for f in vhf if 160_210_000 <= f <= 161_570_000]        # Railroad
    assert not [f for f in vhf if 162_390_000 <= f <= 162_560_000]        # NOAA
    assert 154_570_000 not in vhf and 151_812_500 in vhf                  # MURS channels only
    assert 27_385_000 not in channel_map({"cb"})                          # CB sideband
    assert 462_562_500 not in channel_map({"uhf"})                        # FRS
    assert 463_000_000 in channel_map({"uhf"})                            # business, kept


def test_unchecked_station_does_not_leak_into_a_checked_neighbor():
    # NOAA and a railroad channel, both always on, with only VHF high
    # checked: their spill into 162.3875 or 160.2125 must not stop the scan.
    # Strong enough to read 14 dB on 162.3875 without that measurement.
    tx = [(162_400_000, "NFM", 1.0, 0.0, 0.0, 0.3),
          (160_215_000, "NFM", 1.0, 0.0, 0.0, 0.3)]
    s = Scanner(SimRadio(tx=tx), enabled={"vhf_high"})
    assert lock_events(s, 8) == [] and s.locked is None
    s = Scanner(SimRadio(tx=tx), enabled={"vhf_high", "noaa"})
    lock_events(s, 8)
    assert s.locked and s.locked["f"] == 162_400_000


def test_adjacent_stations_of_similar_strength_are_both_heard():
    # The spill rule must not hide a real station 12.5 kHz from another.
    tx = [(150_000_000, "NFM", 1.0, 0.0, 0.0, 0.3),
          (150_012_500, "NFM", 1.0, 0.0, 0.0, 0.2)]
    s = Scanner(SimRadio(tx=tx), enabled={"vhf_high"})
    s.command("hold", mode="timed", s=2)
    assert {l["f"] for l in lock_events(s, 12)} == {150_000_000, 150_012_500}


def test_typed_frequency_takes_its_owner():
    from scanner import band_for
    assert band_for(162_400_000)["id"] == "noaa"
    assert band_for(151_820_000)["id"] == "murs"
    assert band_for(151_812_500)["id"] == "vhf_high"
    assert band_for(151_830_000)["id"] == "vhf_high"     # between MURS channels
    assert band_for(27_385_000)["id"] == "cb_ssb"


def test_locks_plays_and_releases():
    tx = [(146_940_000, "NFM", 3.0, 7.0, 1.0, 0.05)]
    audio = []
    s = Scanner(SimRadio(tx=tx), on_audio=audio.append, enabled={"2m"})
    s.command("hold", mode="until_quiet")
    logs = lock_events(s, 25)
    assert [l["f"] for l in logs] == [146_940_000, 146_940_000]
    for l in logs:
        assert l["why"] == "quiet"
        assert 2.0 < l["seconds"] <= 3.1, l      # caught within one sweep of keying up
    f, _ = tone_peak_hz(np.concatenate(audio))
    assert abs(f - 600) < 10


def test_default_lockouts_and_neighbors():
    # A steady carrier on the locked-out 144.000 MHz must not stop the scan,
    # nor light up 144.005 beside it.
    tx = [(144_000_000, "CW", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    assert lock_events(s, 10) == []
    assert s.locked is None


def test_steady_carrier_is_released_and_modulation_is_not():
    # A bare carrier off the harmonic list (first live run: 120.000 MHz held
    # the scanner) goes after DEAD_S of silence and is skipped; a station
    # that never stops but carries audio stays.
    tx = [(146_700_000, "CW", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="until_quiet")
    logs = lock_events(s, 15)
    assert len(logs) == 1 and logs[0]["why"] == "steady carrier, no audio", logs
    assert 10.0 <= logs[0]["seconds"] <= 11.0
    assert lock_events(s, 40) == [] and s.locked is None     # skipped, not relocked
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="until_quiet")
    assert lock_events(s, 30) == [] and s.locked["f"] == 146_940_000


def test_skip_and_lockout():
    tx = [(127_000_000, "AM", 1.0, 0.0, 0.0, 0.03)]       # ATIS: never stops
    s = Scanner(SimRadio(tx=tx), enabled={"air"})
    s.command("hold", mode="until_quiet")
    lock_events(s, 2)
    assert s.locked and s.locked["f"] == 127_000_000
    s.command("skip")
    logs = lock_events(s, 10)
    assert logs[0]["why"] == "skipped" and s.locked is None
    lock_events(s, 75)                                     # skip expires after 60 s
    assert s.locked and s.locked["f"] == 127_000_000
    s.command("lockout")
    lock_events(s, 90)
    assert s.locked is None
    assert any(abs(lo["mhz"] - 127.0) < 1e-6 for lo in s.lockouts)


def test_unchecked_band_is_not_scanned():
    tx = [(462_562_500, "NFM", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    assert lock_events(s, 5) == [] and s.locked is None
    s.command("bands", ids=["2m", "frs_gmrs"])
    lock_events(s, s.clock + 5)                  # lock_events runs to an absolute time
    assert s.locked and s.locked["band"]["id"] == "frs_gmrs"


def test_every_band_has_channels_and_text():
    for b in BANDS:
        assert band_channels(b), b["id"]
        assert b["group"] and b["who"] and b["mode"] in ("NFM", "AM", "WFM", "LSB", "USB")
        assert BY_ID[b["id"]] is b


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_hold_modes():
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]            # never stops
    # Play for s seconds, then move on, and leave it alone for a while.
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="timed", s=4)
    logs = lock_events(s, 6)
    assert len(logs) == 1 and logs[0]["why"] == "time up" and 3.9 <= logs[0]["seconds"] <= 4.1
    assert s.locked is None
    # Stay until the signal stops or s seconds pass: the time limit wins here.
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="until_quiet_or_timed", s=3)
    assert lock_events(s, 5)[0]["why"] == "time up"
    # Stay parked: through a silence, until Skip.
    tx = [(146_940_000, "NFM", 2.0, 6.0, 0.5, 0.05)]            # 2 s on, 6 s off
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="park")
    assert lock_events(s, 12) == [] and s.locked["f"] == 146_940_000
    s.command("skip")
    assert lock_events(s, 13)[0]["why"] == "skipped"
    # Stay until the signal stops: released after the hang time.
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    assert s.hold == "timed"                                   # the default
    s.command("hold", mode="until_quiet")
    assert lock_events(s, 6)[0]["why"] == "quiet"


def test_skip_list_button_resumes_scanning():
    tx = [(146_700_000, "CW", 1.0, 0.0, 0.0, 0.05),
          (146_940_000, "NFM", 2.0, 3.0, 4.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="park")                 # would otherwise stay forever
    lock_events(s, 2)
    assert s.locked["f"] == 146_700_000
    s.command("lockout")                           # "Add to skip list"
    logs = lock_events(s, 8)
    assert logs[0]["why"] == "locked out"
    assert any(abs(lo["mhz"] - 146.7) < 1e-6 for lo in s.lockouts)
    assert s.locked and s.locked["f"] == 146_940_000   # scanning resumed and found the next


def test_typed_skip_list_entries():
    s = Scanner(SimRadio(tx=[]), enabled={"2m"})
    n = len(s.lockouts)
    s.command("lockout_add", mhz=146.52)
    s.command("lockout_add", mhz=146.52)           # duplicate ignored
    s.command("lockout_add", mhz=5000)             # out of range ignored
    lock_events(s, 0.5)
    assert len(s.lockouts) == n + 1 and s.is_locked_out(146_520_000)
    s.command("unlockout", mhz=146.52)
    lock_events(s, 1.0)
    assert not s.is_locked_out(146_520_000)


def test_broadcast_fm_locks_and_plays():
    audio = []
    s = Scanner(SimRadio(tx=[(99_100_000, "WFM", 1.0, 0.0, 0.0, 0.05)]),
                on_audio=audio.append, enabled={"bcast_fm"})
    s.command("hold", mode="timed", s=3)
    logs = lock_events(s, 5)
    assert logs and logs[0]["f"] == 99_100_000 and logs[0]["group"] == "FM broadcast"
    f, _ = tone_peak_hz(np.concatenate(audio))
    assert abs(f - 1000) < 10


def test_seek_up_and_down_stop_on_the_next_signal():
    # Three stations always on; < and > step between them and stay.
    tx = [(145_100_000, "NFM", 1.0, 0.0, 0.0, 0.05),
          (146_000_000, "NFM", 1.0, 0.0, 0.0, 0.01),     # weakest, but in the middle
          (147_300_000, "NFM", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("tune", mhz=144.5)                         # start below all three
    s.command("scan", dir=1, cont=False)
    lock_events(s, 2)
    assert s.locked["f"] == 145_100_000 and s.locked["park"]
    s.command("scan", dir=1, cont=False)
    lock_events(s, 4)
    assert s.locked["f"] == 146_000_000                  # next up, not the strongest
    lock_events(s, 20)
    assert s.locked["f"] == 146_000_000                  # stays: seek parks
    s.command("scan", dir=-1, cont=False)
    lock_events(s, 22)
    assert s.locked["f"] == 145_100_000
    s.command("scan", dir=-1, cont=False)                # wraps to the top
    lock_events(s, 25)
    assert s.locked["f"] == 147_300_000


def test_continuous_scan_moves_on_in_its_direction():
    # Two stations taking turns; >> visits them in order going up.
    tx = [(145_100_000, "NFM", 2.0, 4.0, 0.0, 0.05),     # gaps longer than the hang
          (147_300_000, "NFM", 2.0, 4.0, 3.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("hold", mode="until_quiet")
    s.command("scan", dir=1, cont=True)
    logs = lock_events(s, 20)
    seq = [l["f"] for l in logs]
    assert seq[:4] == [145_100_000, 147_300_000, 145_100_000, 147_300_000], seq


def test_tune_finds_group_and_mode():
    s = Scanner(SimRadio(tx=[(99_100_000, "WFM", 1.0, 0.0, 0.0, 0.05)]), enabled={"2m"})
    s.command("tune", mhz=99.1)                          # band not checked: still tunes
    lock_events(s, 1)
    L = s.locked
    assert L["band"]["id"] == "bcast_fm" and L["band"]["mode"] == "WFM" and L["manual"]
    s.command("tune", mhz=121.9)
    lock_events(s, 2)
    assert s.locked["band"]["mode"] == "AM" and s.locked["f"] == 121_900_000
    s.command("tune", mhz=162.55)
    lock_events(s, 3)
    assert s.locked["band"]["id"] == "noaa"              # the owner of the channel
    lock_events(s, 30)
    assert s.locked["f"] == 162_550_000                  # direct tuning stays put
    s.command("tune", mhz=200.0)
    lock_events(s, 31)
    assert s.locked["band"]["group"] == "Outside the band list"


def test_power_and_hold():
    tx = [(146_940_000, "NFM", 2.0, 6.0, 0.5, 0.05)]            # 2 s on, 6 s off
    s = Scanner(SimRadio(tx=tx), enabled={"2m"}, powered=False)
    lock_events(s, 0)
    for _ in range(5):
        s.step()
    assert s.clock == 0 and s.locked is None                    # off: nothing read
    s.command("power", on=True)
    lock_events(s, 1.5)
    assert s.locked and s.locked["f"] == 146_940_000
    s.command("pause", on=True)                                  # Hold
    assert lock_events(s, 12) == [] and s.locked                 # held through the silence
    s.command("pause", on=False)                                 # un-hold: scanning again
    logs = lock_events(s, 13)
    assert logs and logs[0]["why"] == "scan"


class FakeDev:
    """Just enough of a SoapySDR device to drive SoapyRadio's reader thread:
    it streams a counter whose value says which frequency it was read at."""

    def __init__(self, fs=8_000_000):
        self.fs, self.freq, self.on, self.t = fs, 0.0, False, time.monotonic()

    def activateStream(self, st): self.on, self.t = True, time.monotonic()
    def deactivateStream(self, st): self.on = False
    def setFrequency(self, rx, ch, hz): self.freq = hz
    def setAntenna(self, *a): pass
    def setSampleRate(self, rx, ch, fs): self.fs = fs
    def setBandwidth(self, *a): pass

    def readStream(self, st, bufs, n, timeoutUs=0):
        class R: pass
        r = R()
        self.t += n / self.fs                         # real-time pacing, against the
        time.sleep(max(0.0, self.t - time.monotonic()))   # clock so short reads keep up
        bufs[0][:n] = self.freq / 1e6                 # every sample carries its frequency
        r.ret = n
        return r


def fake_radio():
    import collections, threading
    from scanner import SoapyRadio
    r = SoapyRadio.__new__(SoapyRadio)
    r.dev, r.stream, r.RX, r.fs, r.antenna, r.freq = FakeDev(), None, 0, 8_000_000, "x", None
    r.active, r.cv, r.q, r.qn, r.gen, r.err = False, threading.Condition(), collections.deque(), 0, 0, None
    r.sw_drops, r.last_read, r._run, r._thr = 0, 0.0, False, None
    r.tune_ms, r.first_ms, r._t_tuned = collections.deque(), collections.deque(), None
    return r


def test_reader_thread_keeps_up_and_drops_samples_from_before_a_retune():
    r = fake_radio()
    try:
        r.tune(100e6)
        x = r.read(400_000)
        assert np.all(x.real == 100)
        r.tune(200e6)
        x = r.read(400_000)                           # nothing from 100 MHz survives
        assert np.all(x.real == 200)
        # The DSP stalls for 0.3 s (shorter than the half-second queue):
        # nothing is dropped, and the samples are all still there.
        time.sleep(0.3)
        assert r.qn >= 0.25 * 8_000_000 and r.sw_drops == 0
        r.read(int(0.3 * 8_000_000))
        # A stall longer than the queue drops the oldest samples, and says so.
        time.sleep(0.8)
        r.read(1000)
        assert r.sw_drops > 0
        assert r.qn <= 0.5 * 8_000_000
    finally:
        r._pause()


def test_group_squelch_overrides_the_master():
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.002)]           # always on, about 35 dB
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("band_squelch", id="2m", db=50)                   # 2 m alone: nothing passes
    assert lock_events(s, 2) == [] and s.locked is None
    s.command("squelch", db=4)                                  # master moves; 2 m keeps its own
    lock_events(s, 3)
    assert s.locked is None
    s.command("band_squelch", id="2m", db=None)                 # back to the master
    lock_events(s, 4)
    assert s.locked and s.locked["f"] == 146_940_000


def test_hold_setting_applies_to_the_signal_playing_now():
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("tune", mhz=146.94)                               # by hand: held
    lock_events(s, 5)
    assert s.locked and s.locked["manual"]
    s.command("hold", mode="timed", s=2)                        # held 5 s already: goes now
    logs = lock_events(s, 5.5)
    assert logs and logs[0]["why"] == "time up"


def test_cb_sideband_plays_in_lsb():
    # A 1 kHz tone on LSB at channel 38: the scanner finds it on the
    # sideband, labels it CB sideband, and the audio is the 1 kHz tone.
    audio = []
    s = Scanner(SimRadio(tx=[(27_385_000, "LSB", 1.0, 0.0, 0.0, 0.02)]),
                on_audio=audio.append, enabled={"cb", "cb_ssb"})
    s.command("hold", mode="timed", s=2)
    logs = lock_events(s, 4)
    assert logs and logs[0]["f"] == 27_385_000 and logs[0]["group"] == "CB sideband"
    assert logs[0]["demod"] == "LSB"
    f, _ = tone_peak_hz(np.concatenate(audio))
    assert abs(f - 1000) < 10
    # The same channel with only CB checked is AM.
    from bands import channel_map
    assert 27_385_000 not in channel_map({"cb"})          # no AM on 36-40
    assert channel_map({"cb", "cb_ssb"})[27_385_000]["mode"] == "LSB"


# -- noise squelch, P25 detection, skip-list toggle ---------------------------

def test_noise_is_released_before_it_is_heard():
    tx = [(146_520_000, "NOISE", 1.0, 0.0, 0.0, 0.05)]
    audio = []
    s = Scanner(SimRadio(tx=tx), on_audio=audio.append, enabled={"2m"})
    logs = lock_events(s, 6)
    assert logs and all(l["why"] == "no FM quieting (noise or digital)" for l in logs)
    assert len(logs) == 1                                 # then skipped for a minute
    assert not any(np.any(a) for a in audio)              # not one block of static played
    # With the noise squelch off, it plays like any signal.
    audio = []
    s = Scanner(SimRadio(tx=tx), on_audio=audio.append, enabled={"2m"})
    s.command("noise_squelch", on=False)
    lock_events(s, 4)
    assert s.locked and s.locked["f"] == 146_520_000 and any(np.any(a) for a in audio)


def test_p25_is_released_and_skipped():
    tx = [(154_000_000, "P25", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"vhf_high"})
    logs = lock_events(s, 8)
    assert [l["why"] for l in logs] == ["P25 digital"]
    assert s.is_locked_out(154_000_000)                   # skipped, for 10 minutes
    s = Scanner(SimRadio(tx=tx), enabled={"vhf_high"})
    s.command("p25_skip", on=False)
    lock_events(s, 4)
    assert s.locked and s.locked["f"] == 154_000_000


def test_voice_waits_half_a_second_then_plays_in_full():
    # A real signal is checked first: its audio arrives late, none of it lost.
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]
    audio = []
    s = Scanner(SimRadio(tx=tx), on_audio=audio.append, enabled={"2m"})
    lock_events(s, 3)
    assert s.locked and s.locked["admitted"]
    f, _ = tone_peak_hz(np.concatenate(audio))
    assert abs(f - 600) < 10


def test_typed_frequency_is_never_checked():
    tx = [(146_520_000, "NOISE", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("pause", on=True)
    s.command("tune", mhz=146.52)
    lock_events(s, 3)
    assert s.locked and s.locked["f"] == 146_520_000 and s.locked["q"] is None


def test_skip_list_can_be_ignored():
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"})
    s.command("lockout_add", mhz=146.94)
    assert lock_events(s, 4) == [] and s.locked is None
    s.command("use_skips", on=False)
    lock_events(s, s.clock + 3)                           # lock_events runs to an absolute time
    assert s.locked and s.locked["f"] == 146_940_000
    s.command("use_skips", on=True)
    s.step()
    assert s.is_locked_out(146_940_000)


# -- Heard list and skip-list notes, export and import ------------------------

def test_heard_is_kept_saved_noted_and_marks_checked_out_stops(tmp_path):
    path = tmp_path / "heard.json"
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05),
          (146_520_000, "NOISE", 1.0, 0.0, 0.0, 0.05)]
    s = Scanner(SimRadio(tx=tx), enabled={"2m"}, heard_path=str(path))
    s.command("hold", mode="timed", s=1)
    lock_events(s, 8)
    assert s.heard and all(h["id"] and h["utc"].endswith("Z") for h in s.heard)
    assert {h["rejected"] for h in s.heard if h["f"] == 146_520_000} == {True}
    assert {h["rejected"] for h in s.heard if h["f"] == 146_940_000} == {False}
    hid = s.heard[0]["id"]
    s.command("heard_note", id=hid, note="net control")
    s.step()
    again = Scanner(SimRadio(tx=[]), enabled={"2m"}, heard_path=str(path))
    assert next(h for h in again.heard if h["id"] == hid)["note"] == "net control"


def test_heard_import_merges_and_skips_bad_entries():
    s = Scanner(SimRadio(tx=[]), enabled={"2m"})
    n = s._import_heard([{"id": "a", "f": 146_940_000, "utc": "2026-12-18T10:00:00Z", "note": "x"},
                         {"id": "b", "f": 162_400_000, "utc": "2026-12-19T10:00:00Z"},
                         {"f": "not a number"}, "junk"])
    assert n == 2 and [h["id"] for h in s.heard] == ["b", "a"]          # newest first
    s._import_heard([{"id": "a", "f": 146_940_000, "utc": "2026-12-18T10:00:00Z"}])
    assert next(h for h in s.heard if h["id"] == "a")["note"] == "x"  # a note made here stays


def test_skip_list_notes_and_import(tmp_path):
    path = tmp_path / "skip.json"
    s = Scanner(SimRadio(tx=[]), enabled={"2m"}, lockout_path=str(path))
    n = s._import_lockouts([{"mhz": 146.52, "why": "simplex", "note": "calling"},
                            {"mhz": 144.39, "note": "APRS digi"},       # already listed
                            {"mhz": 5000}, {"mhz": "x"}])
    assert n == 2
    s.command("lockout_note", mhz=146.52, note="national calling")
    s.step()
    again = Scanner(SimRadio(tx=[]), enabled={"2m"}, lockout_path=str(path))
    by = {lo["mhz"]: lo for lo in again.lockouts}
    assert by[146.52]["note"] == "national calling" and by[144.39]["note"] == "APRS digi"
    assert sum(1 for lo in again.lockouts if lo["mhz"] == 144.39) == 1


# -- HF groups, filter edges, trees -------------------------------------------

def test_hf_groups_take_the_right_frequencies_and_modes():
    from bands import category
    from scanner import band_for
    for hz, gid, mode in [(7_258_000, "40m_ph", "LSB"), (7_290_000, "40m_am", "AM"),
                          (3_916_000, "80m_ph", "LSB"), (3_885_000, "75m_am", "AM"),
                          (14_230_000, "20m_ph", "USB"), (14_074_000, "20m_cw", "USB"),
                          (10_136_000, "30m_cw", "USB"), (5_357_000, "60m", "USB"),
                          (29_100_000, "10m_am", "AM"), (29_600_000, "10m_fm", "NFM"),
                          (144_200_000, "2m_ssb", "USB"), (432_100_000, "70cm_ssb", "USB")]:
        b = band_for(hz)
        assert (b["id"], b["mode"]) == (gid, mode), hz
    # The AM windows overlay the phone groups: phone keeps them in sideband.
    assert channel_map({"40m_ph"})[7_290_000]["mode"] == "LSB"
    assert channel_map({"40m_am"})[7_290_000]["mode"] == "AM"
    assert 7_280_000 not in channel_map({"40m_am"})
    assert {category(BY_ID[i]) for i in ("cb", "cb_ssb", "10m_fm")} == {"hf"}
    assert {category(BY_ID[i]) for i in ("bcast_am", "bcast_fm")} == {"broadcast"}
    assert category(BY_ID["6m"]) == "vhf" and category(BY_ID["mil_air"]) == "uhf"
    assert [b["lo"] for b in BANDS] == sorted(b["lo"] for b in BANDS)


def test_tuner_positions_stay_inside_the_hf_filters():
    # The RSPduo picks a front-end filter by the tuned center; a position
    # must not reach across 2, 12 or 30 MHz to channels on the other side.
    from scanner import FILTER_EDGES_HZ
    side = lambda hz: int(np.searchsorted(FILTER_EDGES_HZ, hz, side="right"))
    chan = channel_map({b["id"] for b in BANDS})
    for parity in (0, 1):
        w = plan_windows(chan, parity)
        assert len(w) < 200                          # and the planner ends
        for c, ant, fs in w:
            assert {side(f) for f in fs} == {side(c)}, (c, parity)


def test_two_sideband_stations_4_khz_apart_are_both_heard():
    # Sideband stations sit a few kHz apart; the 10 kHz peak rule for FM
    # channels would hide the weaker one.
    tx = [(7_200_000, "LSB", 1.0, 0.0, 0.0, 0.02),
          (7_204_000, "LSB", 1.0, 0.0, 0.0, 0.01)]
    s = Scanner(SimRadio(tx=tx), enabled={"40m_ph"})
    s.command("hold", mode="timed", s=2)
    found = {l["f"] for l in lock_events(s, 12)}
    # The sweep's 977 Hz bins place a sideband station to about 1 kHz.
    for f in (7_200_000, 7_204_000):
        assert any(abs(g - f) <= 1_000 for g in found), (f, found)


def test_skip_list_and_heard_entries_carry_their_group():
    s = Scanner(SimRadio(tx=[]), enabled={"2m"})
    assert next(lo for lo in s.lockouts if lo["mhz"] == 144.0)["band"] == "2m_cw"
    s._apply("lockout_add", {"mhz": 7.29})
    assert next(lo for lo in s.lockouts if lo["mhz"] == 7.29)["band"] == "40m_am"
    s._import_heard([dict(f=146_850_000, utc="2026-12-20T01:00:00Z", id="a"),
                     dict(f=2_000_000_000, utc="2026-12-20T01:01:00Z", id="b")])
    assert {h["id"]: h["band"] for h in s.heard} == {"a": "2m", "b": None}


def test_am_window_overlays_the_phone_band():
    # An AM station on 7.295 and a sideband one on 7.287, inside the AM
    # window. Phone alone hears both in sideband; AM alone only the AM
    # station; both checked, each in its own mode.
    am = (7_295_000, "AM", 1.0, 0.0, 0.0, 0.02)
    ssb = (7_287_000, "LSB", 1.0, 0.0, 0.0, 0.02)

    def stops(enabled, tx):
        s = Scanner(SimRadio(tx=tx), enabled=enabled)
        s.command("hold", mode="timed", s=1)
        return {(l["f"], l["demod"]) for l in lock_events(s, 10)}

    got = stops({"40m_am"}, [am, ssb])
    assert got == {(7_295_000, "AM")}, got
    got = stops({"40m_ph", "40m_am"}, [am, ssb])
    assert (7_295_000, "AM") in got, got
    assert any(m == "LSB" and abs(f - 7_287_000) <= 1_000 for f, m in got), got
    assert not [f for f, m in got if m == "LSB" and 7_294_000 <= f <= 7_301_000], got
    got = stops({"40m_ph"}, [ssb])
    assert got and all(m == "LSB" for f, m in got), got


def test_an_alternative_band_plan_loads_from_scanner_bands(tmp_path):
    # Another country's plan, in a file of its own: the scanner uses it.
    import json, os, subprocess, sys
    plan = {"antennas": {"main": "Tuner 2 50 ohm"}, "default_antenna": "main",
            "categories": [{"id": "vhf", "name": "VHF", "below_mhz": 1000}],
            "groups": [{"id": "pmr", "group": "PMR446", "lo": 446.00625, "hi": 446.19375,
                        "mode": "NFM", "channels": [446.00625, 446.01875, 446.03125],
                        "default": True},
                       {"id": "2m", "group": "2 m", "lo": 144.0, "hi": 146.0, "mode": "NFM",
                        "step_khz": 12.5}]}
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan))
    code = ("from bands import BANDS, BY_ID, category; from scanner import band_for; "
            "print(len(BANDS), BY_ID['pmr']['antenna'], category(BY_ID['2m']), "
            "band_for(446_018_750)['group'])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.abspath(__file__)),
                         env=dict(os.environ, SCANNER_BANDS=str(p)))
    assert out.stdout.split() == ["2", "Tuner", "2", "50", "ohm", "vhf", "PMR446"], out.stderr
    plan["groups"][0]["mode"] = "FM"
    p.write_text(json.dumps(plan))
    out = subprocess.run([sys.executable, "-c", "import bands"], capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.abspath(__file__)),
                         env=dict(os.environ, SCANNER_BANDS=str(p)))
    assert "group pmr: mode must be one of" in out.stderr


def test_settings_are_saved_as_made_and_restored_at_startup(tmp_path):
    path = str(tmp_path / "settings.json")
    first = Scanner(SimRadio(), settings_path=path, powered=False)
    assert first.hold == "timed"                     # the first-run default
    for name, kw in [("bands", dict(ids=["2m", "70cm", "no_such_group"])),
                     ("squelch", dict(db=14)), ("hang", dict(s=4)),
                     ("hold", dict(mode="until_quiet_or_timed", s=25)),
                     ("band_squelch", dict(id="2m", db=20)),
                     ("noise_squelch", dict(on=False)),
                     ("page", dict(prefs=dict(vol=0.4, tstep="auto")))]:
        first.command(name, **kw)
    first.command("power", on=True)
    first.command("scan", dir=-1)
    first.command("pause", on=True)
    first.step()                                     # commands apply in the radio thread
    again = Scanner(SimRadio(), settings_path=path, powered=False)
    assert again.enabled == {"2m", "70cm"}
    assert (again.squelch_db, again.hang_s) == (14, 4)
    assert (again.hold, again.hold_s) == ("until_quiet_or_timed", 25)
    assert again.band_sq == {"2m": 20} and again.noise_sq is False
    assert again.page == dict(vol=0.4, tstep="auto")
    # Running, held and scanning down at shutdown: none of it comes back.
    assert (again.powered, again.paused, again.direction) == (False, False, 1)
    # An explicit choice wins over the file; a damaged file means defaults.
    assert Scanner(SimRadio(), settings_path=path, enabled={"noaa"}, powered=False).enabled == {"noaa"}
    open(path, "w").write("{not json")
    assert Scanner(SimRadio(), settings_path=path, powered=False).hold == "timed"
