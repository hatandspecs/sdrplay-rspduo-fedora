"""The scanner's groups, loaded from a band plan file.

The plan is `bands.json` beside this file, or the file named by the
SCANNER_BANDS environment variable. README.md, "Band plan file",
describes every field; this module loads it, checks it, and answers
which group a frequency belongs to.

Every frequency belongs to exactly one group, so a group's checkbox alone
decides whether it is heard. Where a group lies inside a wider one, the
wider group gives it up (`owner_map`):

- A gridded group inside another (Marine and Railroad in VHF high), and
  one marked `owns_range` (NOAA), take their whole range: the outer group
  drops every channel in it and any within half its own spacing of the
  edges.
- A group of scattered fixed channels (MURS in VHF high, FRS and GMRS in
  UHF land mobile, CB sideband in CB) takes only its channels: the outer
  group drops its channels within half its spacing of them, and keeps the
  business and public-safety channels in between.

Unchecking the inner group then silences it; it does not fall back to the
outer group. Groups that only touch at an edge (2 m and VHF high at 148
MHz) keep one copy of the shared channel, in the narrower group.

An `overlay` group is the exception: it takes nothing from the group it
lies in, and scans its own channels again in its own mode. The amateur AM
windows work this way, since sideband is heard there too: the phone group
scans the whole phone band in sideband, and the AM group rescans its
window in AM.
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN_PATH = os.environ.get("SCANNER_BANDS") or os.path.join(HERE, "bands.json")

# The RSPduo's antenna inputs, as SoapySDRPlay names them.
TUNER1 = "Tuner 1 50 ohm"
TUNER2 = "Tuner 2 50 ohm"

MODES = ("NFM", "AM", "WFM", "LSB", "USB")


class PlanError(ValueError):
    pass


def _grid(lo, hi, step_khz):
    n = int(round((hi - lo) * 1000 / step_khz))
    return [round(lo + k * step_khz / 1000, 6) for k in range(n + 1)]


def load_plan(path=PLAN_PATH):
    """Read and check a band plan file; returns (groups, categories,
    default antenna, default skip list). Raises PlanError naming the
    group and field at fault."""
    try:
        with open(path) as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as e:
        raise PlanError(f"band plan {path}: {e}") from None
    where = f"band plan {path}"
    ants = plan.get("antennas", {})
    if not isinstance(ants, dict) or not ants:
        raise PlanError(f"{where}: \"antennas\" must map names to antenna inputs")
    cats = plan.get("categories") or [{"id": "all", "name": "All", "below_mhz": 1e9}]
    for i, c in enumerate(cats):
        if not c.get("id") or not c.get("name"):
            raise PlanError(f"{where}: category {i + 1} needs an id and a name")
        if "below_mhz" in c and not isinstance(c["below_mhz"], (int, float)):
            raise PlanError(f"{where}: category {c['id']}: below_mhz must be a number")
    cat_ids = {c["id"] for c in cats}
    default_ant = ants.get(plan.get("default_antenna"), next(iter(ants.values())))
    groups, seen = [], set()
    for i, g in enumerate(plan.get("groups") or []):
        gw = f"{where}, group {g.get('id') or i + 1}"
        for k in ("id", "group", "lo", "hi", "mode"):
            if k not in g:
                raise PlanError(f"{gw}: missing \"{k}\"")
        if g["id"] in seen:
            raise PlanError(f"{gw}: id used twice")
        seen.add(g["id"])
        if g["mode"] not in MODES:
            raise PlanError(f"{gw}: mode must be one of {', '.join(MODES)}")
        if not g["lo"] < g["hi"] and not (g.get("channels") and g["lo"] <= g["hi"]):
            raise PlanError(f"{gw}: lo must be below hi")
        if bool(g.get("step_khz")) == bool(g.get("channels")):
            raise PlanError(f"{gw}: give either step_khz or channels, not both")
        if g.get("channels") and not all(g["lo"] - 1e-9 <= f <= g["hi"] + 1e-9 for f in g["channels"]):
            raise PlanError(f"{gw}: a channel lies outside lo to hi")
        if "category" in g and g["category"] not in cat_ids:
            raise PlanError(f"{gw}: category \"{g['category']}\" is not in \"categories\"")
        if "category" not in g and not any(
                "below_mhz" in c and (g["lo"] + g["hi"]) / 2 < c["below_mhz"] for c in cats):
            raise PlanError(f"{gw}: no category's below_mhz is above it; add one or name a category")
        if g.get("antenna", plan.get("default_antenna")) not in ants:
            raise PlanError(f"{gw}: antenna \"{g.get('antenna')}\" is not in \"antennas\"")
        b = dict(g)
        b["antenna"] = ants[g.get("antenna", plan.get("default_antenna"))]
        b.setdefault("step_khz", None)
        b.setdefault("channels", None)
        b.setdefault("who", "")
        b.setdefault("notes", "")
        b["default"] = bool(g.get("default", False))
        b["owns_range"] = bool(g.get("owns_range", False))
        b["overlay"] = bool(g.get("overlay", False))
        groups.append(b)
    if not groups:
        raise PlanError(f"{where}: no groups")
    groups.sort(key=lambda b: (b["lo"], -b["hi"]))        # the page's trees follow this order
    skip = [dict(mhz=float(s["mhz"]), why=str(s.get("why", "From the band plan")))
            for s in plan.get("skip", [])]
    return groups, [(c["id"], c["name"], c.get("below_mhz")) for c in cats], default_ant, skip


BANDS, CATEGORIES, DEFAULT_ANTENNA, PLAN_SKIPS = load_plan()
BY_ID = {b["id"]: b for b in BANDS}


def category(b):
    """The category id of a group: the one it names, else the first whose
    below_mhz is above the middle of its range."""
    if b.get("category"):
        return b["category"]
    mid = (b["lo"] + b["hi"]) / 2
    return next(c for c, _, top in CATEGORIES if top is not None and mid < top)


def band_channels(band):
    """List of channel frequencies in Hz for one band."""
    mhz = band["channels"] if band.get("channels") else _grid(band["lo"], band["hi"],
                                                               band["step_khz"])
    return [round(f * 1e6) for f in mhz]


# Channels never to stop on. Reasons are shown in the web page.
CLOCK_MHZ = 24.0   # RSPduo reference; its harmonics show as steady carriers


def clock_harmonics():
    """Multiples of the 24 MHz reference that land on a channel.

    The radio makes these itself (144.000 = 6 x 24 and 912.000 = 38 x 24
    seen in SDR++; 120.000 = 5 x 24 held the scanner on its first live run,
    2026-12-19). A steady carrier never drops, so the scanner would sit on
    one for good.
    """
    out = []
    chans = {f for b in BANDS for f in band_channels(b)}
    for n in range(1, 60):
        mhz = n * CLOCK_MHZ
        if round(mhz * 1e6) in chans:
            out.append(dict(mhz=mhz, why=f"RSPduo clock harmonic ({n} x 24 MHz), not a signal"))
    return out


DEFAULT_LOCKOUTS = clock_harmonics() + PLAN_SKIPS


def _span(b):
    return b["hi"] - b["lo"]


def _tol_hz(b):
    """Half the group's channel spacing: closer than this is the same channel."""
    return b["step_khz"] * 500 if b.get("step_khz") else 5_000


def contains(outer, inner):
    """inner lies inside outer and takes its channels (overlays take none)."""
    return (outer is not inner and not outer["overlay"] and not inner["overlay"]
            and outer["lo"] <= inner["lo"] and inner["hi"] <= outer["hi"]
            and _span(inner) < _span(outer))


def owns_range(b):
    return bool(b.get("step_khz")) or b["owns_range"]


def inner_groups(outer):
    """The groups lying inside `outer`, which it gives its channels up to."""
    return [b for b in BANDS if contains(outer, b)]


def overlays_on(outer):
    """Overlay groups that rescan part of `outer` in another mode."""
    return [b for b in BANDS if b["overlay"] and b is not outer and not outer["overlay"]
            and outer["lo"] <= b["lo"] and b["hi"] <= outer["hi"]]


def _given_up(f, outer, inner):
    tol = _tol_hz(outer)
    if owns_range(inner):
        return inner["lo"] * 1e6 - tol < f < inner["hi"] * 1e6 + tol
    return any(abs(f - g) < tol for g in band_channels(inner))


def own_channels(b):
    """The channels group b keeps after giving up those of groups inside it."""
    if b["overlay"]:
        return band_channels(b)
    inner = inner_groups(b)
    return [f for f in band_channels(b) if not any(_given_up(f, b, i) for i in inner)]


def owner_map():
    """{freq_hz: band} for every group but overlays, checked or not: each
    frequency once."""
    out = {}
    for b in BANDS:
        if b["overlay"]:
            continue
        for f in own_channels(b):
            cur = out.get(f)
            if cur is None or _span(b) < _span(cur):      # shared edge channel
                out[f] = b
    return out


OWNER = owner_map()
OVERLAY_CHANNELS = [(f, b) for b in BANDS if b["overlay"] for f in band_channels(b)]


def channel_map(enabled_ids):
    """{freq_hz: band} for the checked groups only. Where a checked overlay
    shares a frequency with a checked owner, the owner is listed; the sweep
    measures both (see scanner.py) and picks by the signal."""
    out = {f: b for f, b in OVERLAY_CHANNELS if b["id"] in enabled_ids}
    out.update({f: b for f, b in OWNER.items() if b["id"] in enabled_ids})
    return out
