#!/usr/bin/env python3
"""Web page for the band scanner: http://127.0.0.1:8074/

    python scanner_server.py                 # the RSPduo
    python scanner_server.py --source sim    # simulated stations, no radio

One thread runs the scanner against the radio. The page gets JSON status
over a WebSocket, plus the audio as 16-bit samples at 25 kHz in binary
messages, and sends back the band checkboxes and button presses.

It listens on localhost only. The page controls the radio and has no
login, so --host 0.0.0.0 exposes that to the network.

Close SDR++ first: only one program can hold the radio.
"""

import argparse
import asyncio
import json
import os
import threading

import numpy as np
from aiohttp import WSCloseCode, WSMsgType, web

from bands import BANDS, CATEGORIES
from demod import AUDIO_RATE
from scanner import Scanner, SimRadio, SoapyRadio, plan_windows

HERE = os.path.dirname(os.path.abspath(__file__))


def step_hz(b):
    """The band's channel spacing, for the page's Auto tuning step. Bands
    given as a channel list use their closest spacing."""
    if b.get("step_khz"):
        return round(b["step_khz"] * 1000)
    ch = sorted(b["channels"])
    d = [round((y - x) * 1e6) for x, y in zip(ch, ch[1:]) if y > x]
    return min(d) if d else 12_500


def band_table():
    """The bands as the page shows them, with windows per band for the
    "Positions" column."""
    from bands import category, inner_groups, overlays_on, own_channels
    rows = []
    for b in BANDS:
        n = len(plan_windows({f: b for f in own_channels(b)}, 0))
        rows.append(dict(id=b["id"], group=b["group"], cat=category(b),
                         range=f"{b['lo']:g} to {b['hi']:g}", who=b["who"],
                         notes=b["notes"], mode=b["mode"], default=b["default"],
                         step=(f"{b['step_khz']:g} kHz" if b.get("step_khz")
                               else f"{len(b['channels'])} channels"),
                         tuner="Tuner 1" if b["antenna"].startswith("Tuner 1") else "Tuner 2",
                         lo=b["lo"], hi=b["hi"], step_hz=step_hz(b), grid=bool(b.get("step_khz")),
                         windows=n, excludes=[i["group"] for i in inner_groups(b)],
                         overlays=[o["group"] for o in overlays_on(b)],
                         overlay_of=[o["group"] for o in BANDS
                                     if b["overlay"] and o is not b and not o["overlay"]
                                     and o["lo"] <= b["lo"] and b["hi"] <= o["hi"]]))
    return rows


class Hub:
    def __init__(self):
        self.clients = set()
        self.loop = None

    def send(self, msg):
        if self.loop:
            self.loop.call_soon_threadsafe(self._broadcast, msg)

    def _broadcast(self, msg):
        data = msg if isinstance(msg, bytes) else json.dumps(msg)
        for ws in list(self.clients):
            if ws.closed:
                self.clients.discard(ws)
            else:
                asyncio.ensure_future(self._send(ws, data))

    async def _send(self, ws, data):
        try:
            if isinstance(data, bytes):
                await ws.send_bytes(data)
            else:
                await ws.send_str(data)
        except (ConnectionError, RuntimeError):
            self.clients.discard(ws)          # the page closed mid-send


async def index(request):
    return web.FileResponse(os.path.join(HERE, "scanner.html"))


async def ws_handler(request):
    app = request.app
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    hub, scanner = app["hub"], app["scanner"]
    hello = scanner.state()
    hello.update(type="hello", bands=band_table(), audio_rate=AUDIO_RATE,
                 cats=[dict(id=c, name=n) for c, n, _ in CATEGORIES],
                 heard=list(scanner.heard))
    await ws.send_str(json.dumps(hello))
    hub.clients.add(ws)
    async for msg in ws:
        if msg.type == WSMsgType.TEXT:
            try:
                cmd = json.loads(msg.data)
                scanner.command(cmd.pop("cmd"), **cmd)
            except (ValueError, KeyError, TypeError) as e:
                await ws.send_str(json.dumps(dict(type="error", text=str(e))))
    hub.clients.discard(ws)
    return ws


def main():
    ap = argparse.ArgumentParser(description="RSPduo band scanner with a web page")
    ap.add_argument("--source", choices=["soapy", "sim"], default="soapy")
    ap.add_argument("--args", default="driver=sdrplay,mode=ST", help="SoapySDR device string")
    ap.add_argument("--rfgr", type=int, default=4, help="RSPduo LNA state, 0 = most gain")
    ap.add_argument("--experimental-classify", action="store_true",
                    help="experimental: voice/music detection (YAMNet) and recording of held "
                         "audio; needs ./fetch_yamnet.sh and ai-edge-litert")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8074)
    opt = ap.parse_args()

    radio = SimRadio(realtime=True) if opt.source == "sim" else SoapyRadio(opt.args, opt.rfgr)
    hub = Hub()

    def audio(a):
        pcm = (np.clip(a * 0.5, -1, 1) * 32767).astype("<i2")
        hub.send(pcm.tobytes())

    tap = None
    if opt.experimental_classify:
        # Imported only here: without the flag no model, runtime or thread exists.
        if not os.path.exists(os.path.join(HERE, "models", "yamnet.tflite")):
            raise SystemExit("--experimental-classify needs the model: run ./fetch_yamnet.sh")
        import classify
        tap = classify.Experiment()
        print("experimental: voice/music detection on; recordings go to python-scanner/recordings/")

    # The radio starts off, as in SDR++: Play on the page turns it on.
    scanner = Scanner(radio, on_status=hub.send, on_audio=audio, on_log=hub.send, powered=False,
                      # The simulator keeps its skip list in memory, so trying
                      # the page never edits the radio's saved list.
                      lockout_path=(None if opt.source == "sim"
                                    else os.path.join(HERE, "scanner_lockouts.json")),
                      settings_path=(None if opt.source == "sim"
                                     else os.path.join(HERE, "scanner_settings.json")),
                      heard_path=(None if opt.source == "sim"
                                  else os.path.join(HERE, "scanner_heard.json")),
                      tap=tap)
    stop = threading.Event()

    async def start(app):
        hub.loop = asyncio.get_running_loop()
        app["thread"] = threading.Thread(target=scanner.run, args=(stop,), daemon=True)
        app["thread"].start()

    async def shutdown(app):
        # Close the pages' sockets first; aiohttp otherwise cancels their
        # handlers mid-read on Ctrl-C and prints a page of tracebacks.
        for ws in list(hub.clients):
            await ws.close(code=WSCloseCode.GOING_AWAY, message=b"server stopping")

    async def cleanup(app):
        stop.set()
        app["thread"].join(timeout=3)

    app = web.Application()
    app["hub"], app["scanner"] = hub, scanner
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.on_startup.append(start)
    app.on_shutdown.append(shutdown)
    app.on_cleanup.append(cleanup)
    print(f"radio: {radio.name}; open http://{opt.host}:{opt.port}/")
    web.run_app(app, host=opt.host, port=opt.port, print=None)


if __name__ == "__main__":
    main()
