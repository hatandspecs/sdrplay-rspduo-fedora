#!/usr/bin/env python3
"""Browser spectrum viewer and receiver for the RSPduo (or any SoapySDR radio).

    python viewer.py                      # RSPduo via SoapySDR, 98.0 MHz
    python viewer.py --freq 14.2e6        # start on 20 m
    python viewer.py --source sim         # simulated stations, no hardware
    then open http://127.0.0.1:8073/

One radio thread reads IQ, computes a spectrum row per block and, when any
browser has audio on, demodulates at the VFO. Rows and audio go to every
connected browser over a WebSocket. The browser draws the spectrum and
waterfall, handles zoom and pan itself, and sends tuning commands back.

Binary messages, server to browser:
    0x01, 7 pad bytes, float64 center Hz, uint8[nfft] spectrum
          (0..255 maps to dsp.DB_MIN..dsp.DB_MAX dBFS, lowest frequency first)
    0x02, 1 pad byte, int16[] audio at the advertised audio rate
Text messages are JSON: {"type": "state", ...} from the server,
{"cmd": ...} from the browser (see Radio.apply).

Listens on 127.0.0.1 only unless --host says otherwise. It is a control
surface for a radio with no authentication.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import queue
import struct
import sys
import threading
from pathlib import Path

import numpy as np
from aiohttp import WSMsgType, web

import dsp

HERE = Path(__file__).resolve().parent

# SoapySDR from conda finds modules under the env only when the env is
# activated; point it there so plain `env/bin/python viewer.py` works too.
os.environ.setdefault(
    "SOAPY_SDR_PLUGIN_PATH",
    str(Path(sys.prefix) / "lib" / "SoapySDR" / "modules0.8"),
)


class SoapySource:
    """IQ from a SoapySDR device, channel 0."""

    def __init__(self, args: str, fs: float, center: float, antenna: str | None):
        import SoapySDR
        from SoapySDR import SOAPY_SDR_CF32, SOAPY_SDR_RX

        self.SoapySDR, self.RX = SoapySDR, SOAPY_SDR_RX
        kw = dict(kv.split("=", 1) for kv in args.split(",") if "=" in kv)
        self.dev = SoapySDR.Device(kw)
        self.hw = dict(self.dev.getHardwareInfo())
        # The bias-T puts DC on tuner 2's port, which destroys SAW filters.
        # Force it off; the viewer offers no control for it.
        keys = [s.key for s in self.dev.getSettingInfo()]
        if "biasT_ctrl" in keys:
            self.dev.writeSetting("biasT_ctrl", "false")
            if self.dev.readSetting("biasT_ctrl") not in ("false", "0"):
                raise RuntimeError("bias-T did not turn off; refusing to run")
        self.dev.setSampleRate(SOAPY_SDR_RX, 0, fs)
        self.fs = self.dev.getSampleRate(SOAPY_SDR_RX, 0)
        if antenna:
            self.dev.setAntenna(SOAPY_SDR_RX, 0, antenna)
        self.agc = False
        if self.dev.hasGainMode(SOAPY_SDR_RX, 0):
            self.dev.setGainMode(SOAPY_SDR_RX, 0, True)
            self.agc = True
        self.set_center(center)
        self.stream = self.dev.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32, [0])
        self.dev.activateStream(self.stream)
        self.buf = np.empty(16384, np.complex64)

    def info(self) -> dict:
        d, RX = self.dev, self.RX
        gains = {}
        for name in d.listGains(RX, 0):
            r = d.getGainRange(RX, 0, name)
            gains[name] = {"min": r.minimum(), "max": r.maximum(),
                           "step": r.step() or 1, "value": d.getGain(RX, 0, name)}
        return {"source": "soapy", "hardware": self.hw.get("hardware_version", "")
                or self.dev.getHardwareKey(),
                "gains": gains, "antennas": list(d.listAntennas(RX, 0)),
                "antenna": d.getAntenna(RX, 0), "agc": self.agc}

    def set_center(self, hz: float):
        self.dev.setFrequency(self.RX, 0, float(hz))
        self.center = self.dev.getFrequency(self.RX, 0)

    def set_gain(self, name: str, value: float):
        self.dev.setGain(self.RX, 0, name, float(value))

    def set_agc(self, on: bool):
        self.dev.setGainMode(self.RX, 0, bool(on))
        self.agc = bool(on)

    def set_antenna(self, name: str):
        self.dev.setAntenna(self.RX, 0, name)

    def read(self, n: int) -> np.ndarray:
        out = np.empty(n, np.complex64)
        got = 0
        while got < n:
            want = min(len(self.buf), n - got)
            sr = self.dev.readStream(self.stream, [self.buf], want, timeoutUs=1_000_000)
            if sr.ret > 0:
                out[got:got + sr.ret] = self.buf[:sr.ret]
                got += sr.ret
            elif sr.ret == self.SoapySDR.SOAPY_SDR_TIMEOUT:
                raise RuntimeError("stream timeout: is the radio still connected?")
            # overflow and other transient errors: keep reading
        return out

    def close(self):
        self.dev.deactivateStream(self.stream)
        self.dev.closeStream(self.stream)


class Radio:
    """Owns the source and the DSP; runs in its own thread."""

    def __init__(self, source, nfft: int, fps: float, loop, broadcast):
        self.src = source
        self.fs = float(source.fs)
        self.nfft = nfft
        self.block = nfft * max(1, int(round(self.fs / (nfft * fps))))
        self.spectrum = dsp.Spectrum(nfft)
        self.demod = dsp.Demodulator(self.fs, "WFM")
        self.vfo = float(source.center)
        self.audio_clients = 0
        self.cmds: queue.Queue = queue.Queue()
        self.loop, self.broadcast = loop, broadcast
        self.running = False
        self.error = None

    # -- state shared with browsers
    def state(self) -> dict:
        s = {"type": "state", "center": self.src.center, "fs": self.fs,
             "nfft": self.nfft, "vfo": self.vfo, "mode": self.demod.mode,
             "modes": list(dsp.MODES), "passband": dsp.PASSBANDS[self.demod.mode],
             "audio_rate": self.demod.audio_rate, "db_min": dsp.DB_MIN,
             "db_max": dsp.DB_MAX, "error": self.error}
        s.update(self.src.info())
        return s

    def push_state(self):
        msg = json.dumps(self.state())
        self.loop.call_soon_threadsafe(self.broadcast, msg)

    # -- commands from browsers, applied in the radio thread
    def apply(self, c: dict):
        cmd = c.get("cmd")
        half = 0.5 * self.fs
        if cmd == "vfo":
            self.vfo = float(c["freq"])
            if abs(self.vfo - self.src.center) > 0.98 * half:
                self.src.set_center(self.vfo)
        elif cmd == "center":
            self.src.set_center(float(c["freq"]))
            if abs(self.vfo - self.src.center) > 0.98 * half:
                self.vfo = self.src.center
        elif cmd == "mode":
            self.demod.set_mode(c["mode"])
        elif cmd == "gain":
            self.src.set_gain(c["name"], c["value"])
        elif cmd == "agc":
            self.src.set_agc(c["on"])
        elif cmd == "antenna":
            self.src.set_antenna(c["name"])
        elif cmd == "audio":
            pass  # counted in the WebSocket handler
        else:
            return
        self.push_state()

    def run(self):
        self.running = True
        hdr_spec = struct.Struct("<B7xd")
        while self.running:
            try:
                while True:
                    self.apply(self.cmds.get_nowait())
            except queue.Empty:
                pass
            except Exception as e:  # a bad command must not kill the radio
                self.error = f"command failed: {e}"
                self.push_state()
            try:
                x = self.src.read(self.block)
            except Exception as e:
                self.error = str(e)
                self.push_state()
                break
            row = dsp.Spectrum.encode(self.spectrum.row_db(x))
            msgs = [hdr_spec.pack(1, self.src.center) + row.tobytes()]
            if self.audio_clients > 0:
                a = self.demod.process(x, self.vfo - self.src.center)
                pcm = (a * 32000).astype("<i2")
                msgs.append(b"\x02\x00" + pcm.tobytes())
            for m in msgs:
                self.loop.call_soon_threadsafe(self.broadcast, m)
        self.src.close()


class Hub:
    """Tracks browsers; each has a bounded queue so a slow one only drops frames."""

    def __init__(self):
        self.clients: dict[web.WebSocketResponse, asyncio.Queue] = {}
        self.audio_on: set = set()

    def broadcast(self, msg):
        for q in self.clients.values():
            if q.full():
                continue
            q.put_nowait(msg)


async def index(request):
    return web.FileResponse(HERE / "index.html")


async def ws_handler(request):
    hub: Hub = request.app["hub"]
    radio: Radio = request.app["radio"]
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    q: asyncio.Queue = asyncio.Queue(maxsize=60)
    hub.clients[ws] = q
    await ws.send_str(json.dumps(radio.state()))

    async def writer():
        while True:
            m = await q.get()
            if isinstance(m, str):
                await ws.send_str(m)
            else:
                await ws.send_bytes(m)

    wtask = asyncio.create_task(writer())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                c = json.loads(msg.data)
            except ValueError:
                continue
            if c.get("cmd") == "audio":
                (hub.audio_on.add if c.get("on") else hub.audio_on.discard)(ws)
                radio.audio_clients = len(hub.audio_on)
            radio.cmds.put(c)
    finally:
        wtask.cancel()
        hub.clients.pop(ws, None)
        hub.audio_on.discard(ws)
        radio.audio_clients = len(hub.audio_on)
    return ws


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", choices=["soapy", "sim"], default="soapy")
    ap.add_argument("--args", default="driver=sdrplay",
                    help="SoapySDR device arguments (default: driver=sdrplay)")
    ap.add_argument("--rate", type=float, default=2.048e6, help="sample rate, S/s")
    ap.add_argument("--freq", type=float, default=98.0e6, help="start center, Hz")
    ap.add_argument("--antenna", help='e.g. "Tuner 1 50 ohm" (default: driver default)')
    ap.add_argument("--nfft", type=int, default=8192, help="FFT size (power of 2)")
    ap.add_argument("--fps", type=float, default=25.0, help="waterfall rows per second")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8073)
    a = ap.parse_args()

    if a.source == "sim":
        from sim import SimSource
        src = SimSource(a.rate, a.freq)
    else:
        src = SoapySource(a.args, a.rate, a.freq, a.antenna)

    async def start(app):
        loop = asyncio.get_running_loop()
        hub = Hub()
        radio = Radio(src, a.nfft, a.fps, loop, hub.broadcast)
        app["hub"], app["radio"] = hub, radio
        t = threading.Thread(target=radio.run, name="radio", daemon=True)
        t.start()
        app["thread"] = t
        print(f"{src.info()['source']}: {radio.fs / 1e6:.3f} MS/s at "
              f"{src.center / 1e6:.6f} MHz; open http://{a.host}:{a.port}/", flush=True)

    async def stop(app):
        app["radio"].running = False
        app["thread"].join(timeout=3)

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
    web.run_app(app, host=a.host, port=a.port, print=None)


if __name__ == "__main__":
    main()
