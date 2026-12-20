"""Experimental: voice and music detection for the scanner, and recording.

Loaded only by `scanner_server.py --experimental-classify`. Without that
flag nothing here is imported, no model is loaded and no thread runs.

    held audio, 25 kHz  ->  resample_poly to 16 kHz  ->  YAMNet (TFLite)
      every 0.5 s on the last 0.975 s  ->  521 AudioSet class scores
      voice = strongest speech class, music = strongest music class

YAMNet is Google's AudioSet classifier (`fetch_yamnet.sh` downloads it).
It was trained on full-range audio; the scanner's NFM and AM audio is
300 Hz to 3 kHz, so its scores on radio traffic are unproven. The recorder
exists to check them: it saves each hold as a WAV with its scores in
`recordings/index.csv`.
"""
import csv
import os
import queue
import threading
import time
import wave

import numpy as np
from scipy import signal

from demod import AUDIO_RATE

MODEL_RATE = 16_000
FRAME = 15_600                      # 0.975 s at 16 kHz, YAMNet's window
HOP_S = 0.5                         # one verdict every half second
THRESHOLD = 0.3                     # a class counts at this score or above
FIRST_FRAME_S = FRAME / MODEL_RATE
FAILS_TO_RELEASE = 3                # later windows in a row that do not match
SKIP_S = 30.0                       # a channel that failed is left this long
VOICE = {"Speech", "Child speech, kid speaking", "Conversation", "Narration, monologue",
         "Speech synthesizer", "Shout", "Whispering"}      # synthesizer: NOAA weather
MUSIC = {"Music", "Singing", "Choir", "Rapping"}
# Plus every genre and mood class, "Pop music" through "Scary music" in the
# class map. On FM broadcast a choral station scored "Vocal music", "A
# capella" and "Gospel music" at 0.2-0.7 while "Music" sat below 0.3.
# Single instruments are left out: "Bell" or "Chime" could fire on a tone.
MUSIC_SPAN = ("Pop music", "Scary music")
HERE = os.path.dirname(os.path.abspath(__file__))


class Yamnet:
    def __init__(self, model_dir):
        from ai_edge_litert.interpreter import Interpreter
        self.it = Interpreter(model_path=os.path.join(model_dir, "yamnet.tflite"))
        self.it.allocate_tensors()
        self.inp = self.it.get_input_details()[0]["index"]
        self.out = self.it.get_output_details()[0]["index"]
        with open(os.path.join(model_dir, "yamnet_class_map.csv")) as fh:
            self.names = [r["display_name"] for r in csv.DictReader(fh)]
        self.voice = [i for i, n in enumerate(self.names) if n in VOICE]
        lo, hi = (self.names.index(n) for n in MUSIC_SPAN)
        self.music = sorted({i for i, n in enumerate(self.names) if n in MUSIC}
                            | set(range(lo, hi + 1)))

    def scores(self, x16):
        """x16: FRAME samples at 16 kHz, -1..1. Returns (voice, music, top)."""
        self.it.set_tensor(self.inp, np.clip(x16, -1, 1).astype(np.float32))
        self.it.invoke()
        s = self.it.get_tensor(self.out).reshape(-1, len(self.names)).mean(0)
        top = self.names[int(np.argmax(s))]
        return float(s[self.voice].max()), float(s[self.music].max()), top


class Experiment:
    """The scanner's audio tap: classifies and records held audio.

    The scanner calls start(L) when it stops on a channel, audio(L, a) with
    each block it plays, verdict(L) to ask whether to keep the channel, and
    end(L, log) when it moves on.
    """

    COMMANDS = ("want", "record")

    def __init__(self, model_dir=os.path.join(HERE, "models"),
                 rec_dir=os.path.join(HERE, "recordings"), model=None, sync=False):
        self.model = model or Yamnet(model_dir)
        self.rec_dir = rec_dir
        self.want = set()                   # {"voice", "music"}; empty: stop on anything
        self.recording = False
        self.q = queue.Queue(maxsize=200)
        self.lock = threading.Lock()
        self.hold = None                    # id of the hold being classified
        self.frames = []                    # (voice, music, top) for this hold
        self.wav = None
        self.sync = sync                    # tests: classify inline, no thread
        if not sync:
            threading.Thread(target=self._worker, daemon=True, name="classifier").start()

    # -- commands from the page ------------------------------------------
    def command(self, name, kw):
        if name == "want":
            self.want = {w for w in kw.get("classes", []) if w in ("voice", "music")}
        elif name == "record":
            self.recording = bool(kw.get("on"))

    def state(self):
        return dict(want=sorted(self.want), recording=self.recording, threshold=THRESHOLD)

    def status(self, L):
        with self.lock:
            last = self.frames[-1] if (L and self.hold == L.get("hold")) and self.frames else None
        d = self.state()
        if last:
            d.update(voice=round(last[0], 2), music=round(last[1], 2), top=last[2])
        return d

    # -- the scanner's hooks ------------------------------------------------
    def start(self, L):
        with self.lock:
            self.hold = L["hold"]
            self.frames = []
        self.q.put(("start", L["hold"], None))
        if self.sync:
            self._drain()
        if self.recording:
            self._open_wav(L)

    def audio(self, L, a):
        try:
            self.q.put_nowait(("audio", L["hold"], a))
        except queue.Full:                  # never stall the radio thread
            pass
        if self.sync:
            self._drain()
        if self.wav:
            self.wav.writeframes((np.clip(a * 0.5, -1, 1) * 32767).astype("<i2").tobytes())

    def verdict(self, L):
        """None while undecided or not filtering; else (keep, reason)."""
        if not self.want or L.get("manual"):
            return None
        with self.lock:
            frames = list(self.frames) if self.hold == L["hold"] else []
        if not frames:
            return None
        ok = [("voice" in self.want and v >= THRESHOLD) or ("music" in self.want and m >= THRESHOLD)
              for v, m, _ in frames]
        what = " or ".join(sorted(self.want))
        if len(ok) == 1 and not ok[0]:
            return False, f"not {what} ({frames[0][2]})"
        if len(ok) >= FAILS_TO_RELEASE and not any(ok[-FAILS_TO_RELEASE:]):
            return False, f"no longer {what} ({frames[-1][2]})"
        return True, ""

    def end(self, L, log):
        with self.lock:
            frames = list(self.frames) if self.hold == L.get("hold") else []
        if frames:
            log.update(voice=round(max(f[0] for f in frames), 2),
                       music=round(max(f[1] for f in frames), 2),
                       top=max(set(f[2] for f in frames), key=[f[2] for f in frames].count))
        if self.wav:
            self.wav.close()
            self.wav = None
            self._index(L, log)

    # -- recording ----------------------------------------------------------
    def _open_wav(self, L):
        os.makedirs(self.rec_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self.wav_name = f"{stamp}_{L['f'] / 1e6:.4f}MHz_{L['band']['mode']}.wav"
        self.wav = wave.open(os.path.join(self.rec_dir, self.wav_name), "wb")
        self.wav.setnchannels(1)
        self.wav.setsampwidth(2)
        self.wav.setframerate(AUDIO_RATE)

    def _index(self, L, log):
        path = os.path.join(self.rec_dir, "index.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["file", "mhz", "group", "mode", "seconds", "peak_db",
                            "voice", "music", "top", "ended", "label"])
            w.writerow([self.wav_name, f"{L['f'] / 1e6:.4f}", L["band"]["group"],
                        L["band"]["mode"], log.get("seconds"), log.get("peak"),
                        log.get("voice", ""), log.get("music", ""), log.get("top", ""),
                        log.get("why"), ""])

    # -- classification, on its own thread -----------------------------------
    def _worker(self):
        while True:
            self._step(self.q.get())

    def _drain(self):
        while not self.q.empty():
            self._step(self.q.get_nowait())

    _w_hold, _w_buf, _w_since = None, np.zeros(0, np.float32), 0

    def _step(self, item):
        # Keep the last 0.975 s at 25 kHz and resample a whole window at once:
        # resampling each 50 ms block alone would put filter edges in it.
        n25 = FRAME * AUDIO_RATE // MODEL_RATE              # 24375 samples
        kind, h, a = item
        if kind == "start" or h != self._w_hold:
            self._w_hold, self._w_buf, self._w_since = h, np.zeros(0, np.float32), 0
            if kind == "start":
                return
        self._w_buf = np.concatenate((self._w_buf, a.astype(np.float32)))[-n25:]
        self._w_since += len(a)
        if len(self._w_buf) == n25 and self._w_since >= HOP_S * AUDIO_RATE:
            self._w_since = 0
            x16 = signal.resample_poly(self._w_buf, MODEL_RATE, AUDIO_RATE)
            r = self.model.scores(x16[:FRAME])
            with self.lock:
                if self.hold == h:
                    self.frames.append(r)
