"""Tier 2: tests that run the RSPduo and the scanner app, receive only.

Skipped unless RSPDUO_LIVE=1. Close SDR++ and any running scanner first;
the tests refuse to start while another program holds the radio.

    cd python-scanner && RSPDUO_LIVE=1 ~/.conda/envs/sdrplay_rspduo/bin/python -m pytest -v -s test_live.py

Nothing here transmits: the RSPduo has no transmitter, and the tests check
that the driver reports no TX channels and that the bias-T is off. Each
test also reads the sdrplay API service journal for the time it ran and
fails on errors there (ServiceNotResponding and the like). The radio's
serial number must not appear in any output; it is compared, never printed.

Measured values (retune time, sweep time, CPU) print with -s.
"""
import asyncio
import json
import os
import re
import signal as sig
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

LIVE = os.environ.get("RSPDUO_LIVE") == "1"
pytestmark = pytest.mark.skipif(not LIVE, reason="set RSPDUO_LIVE=1 to run against the radio")

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8077
FOUND = {}                          # results passed from one test to a later one


# -- helpers ---------------------------------------------------------------
def holders():
    """Programs that would hold the radio: SDR++, our own programs. Read from
    /proc so this process and its shell never match themselves."""
    out, me = [], os.getpid()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) in (me, os.getppid()):
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                argv = fh.read().split(b"\0")
        except OSError:
            continue
        names = [os.path.basename(a.decode(errors="replace")) for a in argv if a]
        if names and (names[0] == "sdrpp" or any(n in ("scanner_server.py", "fm_radio.py")
                                                 for n in names[1:2])):
            out.append((int(pid), " ".join(names[:2])))
    return out


def journal_since(t0):
    r = subprocess.run(["journalctl", "-u", "sdrplay", "-o", "cat", "--no-pager",
                        "--since", f"@{int(t0)}"], capture_output=True, text=True)
    return r.stdout


BAD = re.compile(r"error|notresponding|fail|timeout", re.I)


def radio_serial():
    import soapy_env  # noqa: F401
    import SoapySDR
    devs = SoapySDR.Device.enumerate("driver=sdrplay")
    return next((str(d["serial"]) for d in devs if "serial" in d.keys()), None)


def proc_cpu_s(pid):
    with open(f"/proc/{pid}/stat") as fh:
        f = fh.read().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def proc_rss_mb(pid):
    with open(f"/proc/{pid}/status") as fh:
        for line in fh:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return 0.0


@pytest.fixture(scope="session", autouse=True)
def radio_is_free():
    busy = holders()
    if busy:
        pytest.exit(f"close these first, they hold the radio: {busy}", returncode=2)
    r = subprocess.run(["systemctl", "is-active", "sdrplay"], capture_output=True, text=True)
    if r.stdout.strip() != "active":
        pytest.exit("the sdrplay API service is not running "
                    "(sudo systemctl restart sdrplay)", returncode=2)


@pytest.fixture(autouse=True)
def service_journal_clean():
    t0 = time.time() - 1
    yield
    bad = [l for l in journal_since(t0).splitlines() if BAD.search(l)]
    assert not bad, "sdrplay service logged problems:\n" + "\n".join(bad[:20])


@pytest.fixture
def radio():
    from scanner import SoapyRadio
    r = SoapyRadio()
    yield r
    r.close()


# -- the radio through the same wrapper the scanner uses -------------------
def test_open_is_quiet_receive_only_and_bias_t_off(capfd):
    from scanner import SoapyRadio
    from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_TX
    serial = radio_serial()
    r = SoapyRadio()
    try:
        assert r.name == "RSPduo"
        assert r.dev.getNumChannels(SOAPY_SDR_TX) == 0, "driver reports a TX channel"
        assert r.dev.getNumChannels(SOAPY_SDR_RX) >= 1
        keys = [s.key for s in r.dev.getSettingInfo()]
        if "biasT_ctrl" in keys:
            assert r.dev.readSetting("biasT_ctrl") in ("false", "0")
        for k in ("rfnotch_ctrl", "dabnotch_ctrl"):
            if k in keys:
                assert r.dev.readSetting(k) in ("false", "0"), f"{k} is on"
    finally:
        r.close()
    out = capfd.readouterr()
    text = out.out + out.err
    leaked = bool(serial) and serial in text
    assert not leaked, "the radio's serial number appeared in the driver output"
    assert "SerNo" not in text


def test_stream_delivers_8_msps(radio):
    from scanner import SWEEP_BW, SWEEP_FS
    from bands import TUNER2
    radio.configure(SWEEP_FS, SWEEP_BW, TUNER2)
    radio.tune(100_000_000)
    radio.read(SWEEP_FS // 10)                        # let the stream start
    t0 = time.monotonic()
    x = radio.read(SWEEP_FS * 2)
    dt = time.monotonic() - t0
    rate = len(x) / dt
    # I and Q are each limited to +/-1, so |x| of a clean sample can reach
    # 1.41; clipping is either component at full scale.
    peak = float(max(np.max(np.abs(x.real)), np.max(np.abs(x.imag))))
    print(f"\n  read {len(x)} samples in {dt:.2f} s = {rate / 1e6:.2f} MS/s; "
          f"peak I/Q {peak:.3f}, peak |x| {float(np.max(np.abs(x))):.3f}")
    assert 0.85 * SWEEP_FS < rate < 1.15 * SWEEP_FS
    assert 1e-5 < peak < 0.999, "samples all zero or clipping"


def test_clock_harmonic_is_seen_through_the_channelizer(radio):
    """144.000 MHz (6 x 24 MHz) is the radio's own carrier: a signal that is
    always there, so the receive chain can be checked with no antenna luck."""
    from scanner import LOCK_FS, LOCK_OFFSET_HZ, SWEEP_BW, SWEEP_FS, block_psd, channel_snr_db
    from demod import Channelizer
    from bands import TUNER2
    radio.configure(SWEEP_FS, SWEEP_BW, TUNER2)
    radio.tune(143_000_000)
    radio.read(SWEEP_FS // 10)
    ch = Channelizer(SWEEP_FS, LOCK_FS, 1_000_000, LOCK_OFFSET_HZ)
    y = np.concatenate([ch.process(radio.read(SWEEP_FS // 20)) for _ in range(6)])
    freqs, psd = block_psd(y, LOCK_FS, 1024)
    snr, _ = channel_snr_db(psd, freqs, [LOCK_OFFSET_HZ], 3_000)
    print(f"\n  144.000 MHz harmonic: {snr[0]:.1f} dB above the floor")
    assert snr[0] > 6


def test_retune_storm_like_a_real_sweep(radio):
    """Three sweeps of the default bands, exactly as the scanner does them,
    timed. The first live run died here (ServiceNotResponding)."""
    from bands import BY_ID
    from scanner import FRAMES, NFFT, SETTLE_S, SWEEP_BW, SWEEP_FS, channel_map, plan_windows
    chan = channel_map({b for b, v in BY_ID.items() if v["default"]})
    per, sweeps = [], []
    for parity in (0, 1, 0):
        t_sweep = time.monotonic()
        for c, ant, _ in plan_windows(chan, parity):
            t0 = time.monotonic()
            radio.configure(SWEEP_FS, SWEEP_BW, ant)
            radio.tune(c)
            radio.skip(int(SETTLE_S * SWEEP_FS))
            radio.read(NFFT * FRAMES)
            per.append(time.monotonic() - t0)
        sweeps.append(time.monotonic() - t_sweep)
    per = np.array(per)
    sample_s = (int(SETTLE_S * SWEEP_FS) + NFFT * FRAMES) / SWEEP_FS
    print(f"\n  {len(per)} positions: median {np.median(per) * 1e3:.0f} ms, "
          f"max {per.max() * 1e3:.0f} ms ({sample_s * 1e3:.0f} ms of that is sampling); "
          f"sweeps {', '.join(f'{s:.2f}' for s in sweeps)} s")
    t, first = np.array(radio.tune_ms), np.array(radio.first_ms)
    print(f"  setFrequency blocks median {np.median(t):.1f} ms, max {t.max():.1f} ms; "
          f"first new block after it median {np.median(first):.1f} ms, max {first.max():.1f} ms")
    FOUND["sweep_s"] = float(np.median(sweeps))
    assert per.max() < 2.0


def test_fm_broadcast_station_plays(radio):
    from scanner import (LOCK, SWEEP_BW, SWEEP_FS, block_psd, channel_snr_db, plan_windows,
                         NFFT, FRAMES, SETTLE_S)
    from bands import BY_ID, band_channels
    from demod import ChannelDemod, Channelizer
    b = BY_ID["bcast_fm"]
    best = (None, -99, None)
    for c, ant, chans in plan_windows({f: b for f in band_channels(b)}, 0):
        radio.configure(SWEEP_FS, SWEEP_BW, ant)
        radio.tune(c)
        radio.skip(int(SETTLE_S * SWEEP_FS))
        off, psd = block_psd(radio.read(NFFT * FRAMES), SWEEP_FS, NFFT)
        snr, _ = channel_snr_db(psd, c + off, chans, 75_000)
        i = int(np.argmax(snr))
        if snr[i] > best[1]:
            best = (chans[i], float(snr[i]), c)
    f, snr, c = best
    print(f"\n  strongest FM station {f / 1e6:.1f} MHz, {snr:.1f} dB")
    assert snr > 15, "no FM broadcast station heard; is an antenna on tuner 2?"
    FOUND["fm_hz"] = f
    fs, o = LOCK["WFM"]
    radio.tune(c)
    ch, dm = Channelizer(SWEEP_FS, fs, f - c, o), ChannelDemod(fs, o, "WFM")
    a = np.concatenate([dm.process(ch.process(radio.read(SWEEP_FS // 20))) for _ in range(40)])
    a = a[len(a) // 4:]
    rms = float(np.sqrt(np.mean(a ** 2)))
    print(f"  2 s of audio, rms {rms:.3f} (75 kHz deviation = 1.0)")
    assert rms > 0.02, "station found but the audio is silent"


def test_settle_after_retune(radio):
    """How long after setFrequency returns before the samples are the new
    frequency's. SETTLE_S discards that much after every retune; measured
    here, by hopping between a position holding the strongest FM station
    and one without it and watching the station's power appear."""
    from scanner import SETTLE_S, SWEEP_BW, SWEEP_FS
    f = FOUND.get("fm_hz")
    if f is None:
        pytest.skip("needs the FM station from test_fm_broadcast_station_plays")
    on, off = f - 1_000_000, f + 5_000_000           # station at +1 MHz; far outside
    radio.configure(SWEEP_FS, SWEEP_BW, "Tuner 2 50 ohm")
    # AGC off for this test: it re-adjusts the gain 11 to 39 ms after 3 of 4
    # retunes, 3 to 9 dB (2026-12-20; 0 of 200 with it off), which this
    # measurement would read as the tuner settling late.
    radio.dev.setGainMode(radio.RX, 0, False)
    slice_n = SWEEP_FS // 1000                       # 1 ms
    win = np.hanning(slice_n)
    k = int(round(1_000_000 / SWEEP_FS * slice_n))   # the station's FFT bin, 1 kHz bins
    settle = []
    for _ in range(12):
        radio.tune(off)
        radio.read(SWEEP_FS // 50)
        radio.tune(on)
        x = radio.read(SWEEP_FS // 25).reshape(-1, slice_n)          # 40 ms, by the ms
        spec = np.abs(np.fft.fft(x * win, axis=1)) ** 2
        p = 10 * np.log10(spec[:, k - 100:k + 101].sum(axis=1) + 1e-20)   # +/-100 kHz
        steady = np.median(p[-10:])
        ok = np.where(p >= steady - 3)[0]
        # The first millisecond from which the station stays within 3 dB.
        first = next((int(i) for i in ok if np.all(p[i:] >= steady - 3)), len(p))
        settle.append(first)
    settle = np.array(settle)
    print(f"\n  settle after setFrequency returns: median {np.median(settle):.0f} ms, "
          f"max {settle.max()} ms (SETTLE_S is {SETTLE_S * 1e3:.0f} ms); "
          f"by trial {settle.tolist()}")
    radio.dev.setGainMode(radio.RX, 0, True)         # as the scanner runs it
    FOUND["settle_ms"] = int(settle.max())
    assert settle.max() < 40, "the station never appeared; is the antenna on tuner 2?"


# -- the app, as a separate process, watched from outside -------------------
class App:
    def __init__(self):
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        self.p = subprocess.Popen([sys.executable, "scanner_server.py", "--port", str(PORT)],
                                  cwd=HERE, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
        self.lines = []
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.p.stdout:
            self.lines.append(line.rstrip("\n"))

    def text(self):
        return "\n".join(self.lines)

    def wait_line(self, pat, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if any(re.search(pat, l) for l in self.lines):
                return True
            if self.p.poll() is not None:
                return False
            time.sleep(0.1)
        return False


async def _drive(found):
    import aiohttp
    res = {}
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(f"http://127.0.0.1:{PORT}/ws") as ws:
            hello = json.loads((await ws.receive()).data)
            res["radio"] = hello.get("radio")

            async def until(pred, timeout):
                """Read messages until pred(status) is true; collect audio."""
                end = time.monotonic() + timeout
                audio = []
                while time.monotonic() < end:
                    try:
                        m = await asyncio.wait_for(ws.receive(), max(0.1, end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if m.type == aiohttp.WSMsgType.BINARY:
                        audio.append(np.frombuffer(m.data, "<i2"))
                        continue
                    if m.type != aiohttp.WSMsgType.TEXT:
                        break
                    d = json.loads(m.data)
                    if d.get("type") == "error":
                        res.setdefault("errors", []).append(d["text"])
                    if d.get("type") == "status" and pred(d):
                        return d, audio
                return None, audio

            async def cmd(**kw):
                await ws.send_str(json.dumps(kw))

            # The server starts with the radio off, as the page's Play expects.
            assert hello.get("powered") is False
            await cmd(cmd="power", on=True)

            # Tune by hand to the radio's own 168.000 MHz carrier (7 x 24 MHz),
            # in VHF high band, so it plays in NFM. 144.000 is in the 2 m CW
            # group since 2026-12-20, and USB listens above the dial, so a
            # carrier exactly on it reads near zero there.
            await cmd(cmd="tune", mhz=168.0)
            d, _ = await until(lambda d: d.get("mode") == "locked" and d.get("f") == 168_000_000
                               and d.get("snr", 0) > 6, 5)
            res["harmonic"] = d and round(d["snr"], 1)

            # Tune to the FM station and listen.
            f = found.get("fm_hz", 93_700_000)
            await cmd(cmd="tune", mhz=f / 1e6)
            await until(lambda d: d.get("f") == f, 3)
            t0 = time.monotonic()
            d, audio = await until(lambda d: time.monotonic() - t0 > 3, 4)
            pcm = np.concatenate(audio) if audio else np.zeros(1)
            res["fm"] = (f, d and d.get("demod"), float(np.sqrt(np.mean((pcm / 32768.0) ** 2))),
                         len(pcm))

            # Scan with a squelch nothing beats, and time whole sweeps.
            await cmd(cmd="squelch", db=60)
            await cmd(cmd="scan", dir=1, cont=True)
            d, _ = await until(lambda d: d.get("mode") == "scanning" and d.get("sweeps", 0) >= 1, 30)
            n0, t0 = (d or {}).get("sweeps"), time.monotonic()
            d, _ = await until(lambda d: d.get("sweeps", 0) >= (n0 or 0) + 3, 60)
            res["sweep_wall_s"] = d and (time.monotonic() - t0) / 3
            res["sweep_sample_s"] = d and d.get("sweep_s")
            res["ovf"] = d and (d.get("ovf_listen"), d.get("ovf_sweep"))

            # Back to a normal squelch, scan down, and let it run a while.
            await cmd(cmd="squelch", db=10)
            await cmd(cmd="hold", mode="timed", s=3)
            await cmd(cmd="scan", dir=-1, cont=True)
            d, _ = await until(lambda d: False, 20)
    return res


def test_app_end_to_end():
    serial = radio_serial()
    app = App()
    try:
        assert app.wait_line(r"open http://", 30), "server did not start:\n" + app.text()[-2000:]
        cpu0, t0 = proc_cpu_s(app.p.pid), time.monotonic()
        res = asyncio.run(_drive(FOUND))
        cpu = (proc_cpu_s(app.p.pid) - cpu0) / (time.monotonic() - t0)
        rss = proc_rss_mb(app.p.pid)
        assert app.p.poll() is None, "server exited during the test:\n" + app.text()[-2000:]
        print(f"\n  hello from {res['radio']}; 168.000 MHz locked at {res['harmonic']} dB")
        f, demod, rms, n = res["fm"]
        print(f"  {f / 1e6:.1f} MHz in {demod}: {n / 25000:.1f} s of audio sent, rms {rms:.3f}")
        print(f"  sweep: {res['sweep_wall_s'] and round(res['sweep_wall_s'], 2)} s wall, "
              f"{res['sweep_sample_s']} s of sampling")
        print(f"  server CPU {cpu * 100:.0f}% of one core, RSS {rss:.0f} MB")
        print(f"  overflows (listening, sweeping): {res.get('ovf')}")
        assert res["radio"] == "RSPduo"
        assert res["harmonic"], "manual tune to 168.000 never locked"
        assert demod == "WFM" and n > 25000 * 2 and rms > 0.005
        assert res["sweep_wall_s"], "no three full sweeps within 60 s"
        assert not res.get("errors"), res.get("errors")
        assert cpu < 1.5 and rss < 1500
    finally:
        if app.p.poll() is None:
            app.p.send_signal(sig.SIGINT)
            try:
                app.p.wait(15)
            except subprocess.TimeoutExpired:
                app.p.kill()
                app.p.wait()
        time.sleep(0.5)
    text = app.text()
    leaked = bool(serial) and serial in text
    assert not leaked, "the radio's serial number appeared in the server output"
    # soapy_env counts the driver's overflow marks instead of printing them.
    assert not any(l.strip() and set(l.strip()) <= {"O"} for l in text.splitlines()), \
        "raw overflow marks reached the terminal"
    for bad in ("Traceback", "radio error", "SerNo", "[ERROR]"):
        assert bad not in text, f"{bad!r} in server output:\n{text[-3000:]}"
    # The radio is released: it opens again straight away.
    from scanner import SoapyRadio
    r = SoapyRadio()
    r.close()
