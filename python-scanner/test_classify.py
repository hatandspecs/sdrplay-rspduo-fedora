"""Tests for the experimental voice/music detection (classify.py) and for
keeping it out of the program unless --experimental-classify is given.
No radio needed. The YAMNet test is skipped if ./fetch_yamnet.sh has not run.
"""
import json
import os
import subprocess
import sys
import time
import wave

import numpy as np
import pytest

from scanner import Scanner, SimRadio, lock_events

HERE = os.path.dirname(os.path.abspath(__file__))
HAVE_MODEL = os.path.exists(os.path.join(HERE, "models", "yamnet.tflite"))


class FakeModel:
    """Stands in for YAMNet: returns the scores it is told to."""
    def __init__(self, voice, music, top):
        self.r = (voice, music, top)

    def scores(self, x16):
        assert len(x16) == 15_600
        return self.r


def scanner_with(model, tmp_path, want=()):
    import classify
    exp = classify.Experiment(model=model, rec_dir=str(tmp_path), sync=True)
    exp.command("want", dict(classes=list(want)))
    tx = [(146_940_000, "NFM", 1.0, 0.0, 0.0, 0.05)]           # always on
    return Scanner(SimRadio(tx=tx), enabled={"2m"}, tap=exp), exp


def test_not_voice_is_released_and_skipped(tmp_path):
    s, _ = scanner_with(FakeModel(0.05, 0.9, "Music"), tmp_path, want=["voice"])
    logs = lock_events(s, 4)
    assert logs and logs[0]["why"].startswith("not voice"), logs
    assert logs[0]["seconds"] < 2.0                              # one window, then gone
    assert lock_events(s, 20) == []                              # skipped, not retried


def test_voice_is_kept(tmp_path):
    s, _ = scanner_with(FakeModel(0.8, 0.0, "Speech"), tmp_path, want=["voice"])
    assert lock_events(s, 8) == [] and s.locked is not None


def test_either_class_when_both_are_wanted(tmp_path):
    s, _ = scanner_with(FakeModel(0.0, 0.7, "Music"), tmp_path, want=["voice", "music"])
    assert lock_events(s, 6) == [] and s.locked is not None


def test_no_filter_stops_on_anything_but_still_scores(tmp_path):
    s, exp = scanner_with(FakeModel(0.0, 0.0, "Static"), tmp_path)
    lock_events(s, 4)
    assert s.locked is not None
    assert exp.status(s.locked)["top"] == "Static"


def test_hand_tuned_is_never_filtered(tmp_path):
    s, _ = scanner_with(FakeModel(0.0, 0.0, "Static"), tmp_path, want=["voice"])
    s.command("tune", mhz=146.94)
    lock_events(s, 6)
    assert s.locked and s.locked["manual"]


def test_recording_writes_wav_and_index(tmp_path):
    s, exp = scanner_with(FakeModel(0.8, 0.1, "Speech"), tmp_path)
    exp.command("record", dict(on=True))
    s.command("hold", mode="timed", s=2)
    logs = lock_events(s, 3)
    assert logs and logs[0]["why"] == "time up"
    wavs = [f for f in os.listdir(tmp_path) if f.endswith(".wav")]
    assert len(wavs) == 1 and "146.9400MHz_NFM" in wavs[0]
    with wave.open(str(tmp_path / wavs[0])) as w:
        assert w.getframerate() == 25_000 and w.getnframes() > 25_000
    rows = (tmp_path / "index.csv").read_text().splitlines()
    assert rows[0].startswith("file,mhz,group") and "Speech" in rows[1]


@pytest.mark.skipif(not HAVE_MODEL, reason="run ./fetch_yamnet.sh")
def test_yamnet_calls_a_tone_neither_voice_nor_music():
    import classify
    m = classify.Yamnet(os.path.join(HERE, "models"))
    t = np.arange(15_600) / 16_000
    v, mu, top = m.scores(0.3 * np.sin(2 * np.pi * 1000 * t))
    assert v < classify.THRESHOLD and mu < classify.THRESHOLD, (v, mu, top)
    v, mu, top = m.scores(np.zeros(15_600))
    assert v < classify.THRESHOLD and mu < classify.THRESHOLD, (v, mu, top)


def _server(port, *flags):
    p = subprocess.Popen([sys.executable, "scanner_server.py", "--source", "sim",
                          "--port", str(port), *flags], cwd=HERE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    import asyncio
    import aiohttp

    async def hello():
        for _ in range(50):
            try:
                async with aiohttp.ClientSession() as s:
                    async with s.ws_connect(f"http://127.0.0.1:{port}/ws") as ws:
                        return json.loads((await ws.receive()).data)
            except aiohttp.ClientError:
                await asyncio.sleep(0.2)
    h = asyncio.run(hello())
    with open(f"/proc/{p.pid}/maps") as fh:
        maps = fh.read()
    p.terminate()
    out = p.communicate(timeout=10)[0]
    return h, maps, out


def test_without_the_flag_nothing_of_it_exists():
    h, maps, out = _server(8091)
    assert h and "experimental" not in h
    assert "litert" not in maps.lower() and "tensorflow" not in maps.lower()
    assert "experimental" not in out


@pytest.mark.skipif(not HAVE_MODEL, reason="run ./fetch_yamnet.sh")
def test_with_the_flag_it_is_offered():
    h, maps, out = _server(8092, "--experimental-classify")
    assert h["experimental"]["want"] == [] and h["experimental"]["recording"] is False
    assert "litert" in maps.lower()
