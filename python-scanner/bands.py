"""US VHF and UHF analog voice segments the scanner can sweep.

One entry per segment. Ranges are in MHz. `channels` lists the exact
frequencies where a service has fixed channels; otherwise the scanner
checks every `step_khz` from `lo` to `hi`.

Every frequency belongs to exactly one group, so a group's checkbox alone
decides whether it is heard. Where a group lies inside a wider one, the
wider group gives it up (`owner_map`):

- A gridded group inside another (Marine and Railroad in VHF high), and
  NOAA, take their whole range: the outer group drops every channel in it
  and any within half its own spacing of the edges.
- A group of scattered fixed channels (MURS in VHF high, FRS and GMRS in
  UHF land mobile, CB sideband in CB) takes only its channels: the outer
  group drops its channels within half its spacing of them, and keeps the
  business and public-safety channels in between.

Unchecking the inner group then silences it; it does not fall back to the
outer group. Groups that only touch at an edge (2 m and VHF high at 148
MHz) keep one copy of the shared channel, in the narrower group.

Sources: FCC Parts 87 (aviation), 80 (marine), 90 (land mobile), 95
(FRS, GMRS, MURS) and 97 (amateur), and the ARRL band plans. Activity
and notes describe the US in general; what a given location hears
varies a lot.
"""

TUNER2 = "Tuner 2 50 ohm"   # Signal Stick, 2 m and 70 cm
TUNER1 = "Tuner 1 50 ohm"   # 915 MHz whip


def _grid(lo, hi, step_khz):
    n = int(round((hi - lo) * 1000 / step_khz))
    return [round(lo + k * step_khz / 1000, 6) for k in range(n + 1)]


BANDS = [
    dict(id="bcast_am", group="AM broadcast", lo=0.53, hi=1.70, mode="AM", step_khz=10,
         who="Commercial and public AM radio: news, talk, sports, religious and "
             "foreign-language stations. Ground wave by day; at night the signal also "
             "bounces off the ionosphere and stations from hundreds of miles away come in.",
         notes="Stations never stop; use \"Play for s seconds\" to tour the dial. A 2 m whip "
               "is a poor antenna here; only strong locals come through. The scanner's AM "
               "filter is voice width, so music sounds thin.",
         default=False, antenna=TUNER2),
    dict(id="cb", group="CB radio", lo=26.965, hi=27.405, mode="AM", step_khz=None,
         channels=[26.965, 26.975, 26.985, 27.005, 27.015, 27.025, 27.035, 27.055,
                   27.065, 27.075, 27.085, 27.105, 27.115, 27.125, 27.135, 27.155,
                   27.165, 27.175, 27.185, 27.205, 27.215, 27.225, 27.255, 27.235,
                   27.245, 27.265, 27.275, 27.285, 27.295, 27.305, 27.315, 27.325,
                   27.335, 27.345, 27.355, 27.365, 27.375, 27.385, 27.395, 27.405],
         who="Citizens Band: 40 license-free channels, 4 W AM. Truckers on channel 19, "
             "channel 9 kept for emergencies, plus farm, hobby and local chatter. When the "
             "11 m band opens, stations from across the country and beyond come in.",
         notes="Channels 1 to 35 in AM. Channels 36 to 40 are sideband and belong to CB "
               "sideband. Weak on the Signal Stick, which is cut for 2 m and 70 cm.",
         default=False, antenna=TUNER2),
    dict(id="cb_ssb", group="CB sideband", lo=27.365, hi=27.405, mode="LSB", step_khz=None,
         channels=[27.365, 27.375, 27.385, 27.395, 27.405],
         who="Single-sideband CB on channels 36 to 40, lower sideband by convention, with "
             "38 LSB the calling channel. Sideband puts all the power into the voice, so it "
             "carries further than AM.",
         notes="Unchecked, these five channels are not scanned. A station slightly off "
               "frequency sounds high or low pitched; it is still the right station.",
         default=False, antenna=TUNER2),
    dict(id="vhf_low", group="VHF low band", lo=30.0, hi=50.0, mode="NFM", step_khz=20,
         who="Public safety, highway departments, utilities and businesses. Long range, "
             "but noisy and being vacated as agencies move up to VHF high and digital.",
         notes="Weak on the Signal Stick, which is cut for 2 m and 70 cm.",
         default=False, antenna=TUNER2),
    dict(id="6m", group="6 m amateur", lo=51.0, hi=54.0, mode="NFM", step_khz=20,
         who="Licensed hams on FM repeaters and simplex. 6 m is the \"magic band\": "
             "usually quiet, sometimes open across the country in summer.",
         notes="", default=False, antenna=TUNER2),
    dict(id="bcast_fm", group="FM broadcast", lo=88.1, hi=107.9, mode="WFM", step_khz=200,
         who="Commercial and public FM radio. Channels sit every 200 kHz on odd tenths "
             "(88.1, 88.3, ...); 88 to 92 MHz is reserved for noncommercial stations "
             "such as NPR affiliates and college radio.",
         notes="Stations never stop; use \"Play for s seconds\" to tour the dial. Played "
               "in mono, wideband FM.", default=False, antenna=TUNER2),
    dict(id="air", group="Civil airband", lo=118.0, hi=137.0, mode="AM", step_khz=25,
         who="Air traffic control towers, approach, ground and pilots. Aviation still "
             "uses AM so that two stations transmitting at once are both heard.",
         notes="ATIS (recorded airport weather) and some AWOS broadcasts never stop; "
               "add them to the skip list.", default=True, antenna=TUNER2),
    dict(id="2m", group="2 m amateur", lo=144.0, hi=148.0, mode="NFM", step_khz=5,
         who="Licensed hams: repeaters (145.1 to 145.5 and 146.6 to 147.4 MHz outputs), "
             "simplex around 146.52 MHz, and data such as APRS on 144.39 MHz.",
         notes="144.390 MHz APRS is data, not voice, and is on the skip list by default.",
         default=True, antenna=TUNER2),
    dict(id="vhf_high", group="VHF high band", lo=148.0, hi=174.0, mode="NFM", step_khz=12.5,
         who="The busiest analog band: businesses, schools, towing, public works, fire "
             "and EMS in many counties, plus federal users. The services inside it have "
             "their own rows; uncheck one to leave it out.",
         notes="Much public safety here is now digital (P25), which sounds like a buzz "
               "on FM.", default=True, antenna=TUNER2),
    dict(id="murs", group="MURS", lo=151.82, hi=154.60, mode="NFM", step_khz=None,
         channels=[151.820, 151.880, 151.940, 154.570, 154.600],
         who="Multi-Use Radio Service: five license-free channels at up to 2 W. Farms, "
             "stores, drive-throughs, wireless driveway alarms.",
         notes="", default=True, antenna=TUNER2),
    dict(id="marine", group="Marine VHF", lo=156.0, hi=157.425, mode="NFM", step_khz=25,
         who="Boats, the Coast Guard, bridges and locks. Channel 16 (156.800 MHz) is the "
             "calling and distress channel.",
         notes="Mostly heard near water.", default=True, antenna=TUNER2),
    dict(id="rail", group="Railroad", lo=160.215, hi=161.565, mode="NFM", step_khz=15,
         who="Railroads on the AAR channels: dispatchers, train crews, defect detectors "
             "that announce axle counts and temperatures as a train passes.",
         notes="", default=True, antenna=TUNER2),
    dict(id="noaa", group="NOAA Weather Radio", lo=162.400, hi=162.550, mode="NFM",
         step_khz=None,
         channels=[162.400, 162.425, 162.450, 162.475, 162.500, 162.525, 162.550],
         who="National Weather Service forecasts and warnings, a synthesized voice on one "
             "of seven channels.",
         notes="Continuous; use \"Play for s seconds\" or tune straight to a channel. Off by default.",
         default=False, antenna=TUNER2),
    dict(id="125cm", group="1.25 m amateur", lo=222.0, hi=225.0, mode="NFM", step_khz=20,
         who="Licensed hams: a quieter band with repeaters and linked systems.",
         notes="", default=True, antenna=TUNER2),
    dict(id="mil_air", group="Military airband", lo=225.0, hi=400.0, mode="AM", step_khz=25,
         who="Military aircraft, tankers, ranges and some federal users, in AM like "
             "civil aviation.",
         notes="175 MHz wide and very sparse: it alone takes about 25 tuner positions per "
               "sweep. Off by default.", default=False, antenna=TUNER2),
    dict(id="70cm", group="70 cm amateur", lo=420.0, hi=450.0, mode="NFM", step_khz=12.5,
         who="Licensed hams: repeaters (442 to 445 and 447 to 450 MHz outputs), simplex "
             "around 446.0 MHz, and linked systems.",
         notes="", default=True, antenna=TUNER2),
    dict(id="uhf", group="UHF land mobile", lo=450.0, hi=470.0, mode="NFM", step_khz=12.5,
         who="Businesses, hotels, hospitals, construction, schools and some public "
             "safety. FRS and GMRS sit inside it.",
         notes="", default=True, antenna=TUNER2),
    dict(id="frs_gmrs", group="FRS and GMRS", lo=462.55, hi=467.725, mode="NFM",
         step_khz=None,
         channels=(_grid(462.5625, 462.7125, 25) + _grid(462.5500, 462.7250, 25)
                   + _grid(467.5625, 467.7125, 25) + _grid(467.5500, 467.7250, 25)),
         who="Family Radio Service (license-free handhelds) and General Mobile Radio "
             "Service (licensed, with repeaters). The 467.550 to 467.725 MHz channels "
             "are GMRS repeater inputs.",
         notes="Busiest on weekends, at parks and events.", default=True, antenna=TUNER2),
    dict(id="t_band", group="UHF T-band", lo=470.0, hi=512.0, mode="NFM", step_khz=12.5,
         who="Public safety and business in about a dozen large metro areas, on spectrum "
             "shared with TV channels 14 to 20.",
         notes="Empty outside those metro areas. Off by default.", default=False,
         antenna=TUNER2),
    dict(id="33cm", group="33 cm amateur", lo=902.0, hi=928.0, mode="NFM", step_khz=25,
         who="Licensed hams, sharing the band with ISM devices: meters, sensors, LoRa and "
             "MeshCore.",
         notes="On tuner 1 (the 915 MHz whip). ISM bursts trigger the squelch often.",
         default=False, antenna=TUNER1),
    dict(id="23cm", group="23 cm amateur", lo=1240.0, hi=1300.0, mode="NFM", step_khz=25,
         who="Licensed hams: a few FM repeaters and amateur TV.",
         notes="On tuner 1. Very sparse.", default=False, antenna=TUNER1),
]

# Channels never to stop on. Reasons are shown in the web page.
CLOCK_MHZ = 24.0   # RSPduo reference; its harmonics show as steady carriers


def clock_harmonics():
    """Multiples of the 24 MHz reference that land inside a band.

    The radio makes these itself (144.000 = 6 x 24 and 912.000 = 38 x 24
    seen in SDR++; 120.000 = 5 x 24 held the scanner on its first live run,
    2026-12-19). A steady carrier never drops, so the scanner would sit on
    one for good.
    """
    out = []
    chans = {round(f * 1000) for b in BANDS
             for f in (b.get("channels") or _grid(b["lo"], b["hi"], b["step_khz"]))}
    for n in range(1, 60):
        mhz = n * CLOCK_MHZ
        if round(mhz * 1000) in chans:                 # only where it is a channel
            out.append(dict(mhz=mhz, why=f"RSPduo clock harmonic ({n} x 24 MHz), not a signal"))
    return out


DEFAULT_LOCKOUTS = clock_harmonics() + [
    dict(mhz=144.385, why="Steady carrier at 144.3842 MHz heard at this station"),
    dict(mhz=144.390, why="APRS, data not voice"),
]


def band_channels(band):
    """List of channel frequencies in Hz for one band."""
    mhz = band["channels"] if band.get("channels") else _grid(band["lo"], band["hi"],
                                                               band["step_khz"])
    return [round(f * 1e6) for f in mhz]


# Inner groups that take their whole range, though their channels are a
# list. Gridded inner groups always do.
OWNS_RANGE = {"noaa"}


def _span(b):
    return b["hi"] - b["lo"]


def _tol_hz(b):
    """Half the group's channel spacing: closer than this is the same channel."""
    return b["step_khz"] * 500 if b.get("step_khz") else 5_000


def contains(outer, inner):
    return (outer is not inner and outer["lo"] <= inner["lo"] and inner["hi"] <= outer["hi"]
            and _span(inner) < _span(outer))


def owns_range(b):
    return bool(b.get("step_khz")) or b["id"] in OWNS_RANGE


def inner_groups(outer):
    """The groups lying inside `outer`, which it gives its channels up to."""
    return [b for b in BANDS if contains(outer, b)]


def _given_up(f, outer, inner):
    tol = _tol_hz(outer)
    if owns_range(inner):
        return inner["lo"] * 1e6 - tol < f < inner["hi"] * 1e6 + tol
    return any(abs(f - g) < tol for g in band_channels(inner))


def own_channels(b):
    """The channels group b keeps after giving up those of groups inside it."""
    inner = inner_groups(b)
    return [f for f in band_channels(b) if not any(_given_up(f, b, i) for i in inner)]


def owner_map():
    """{freq_hz: band} for every group, checked or not: each frequency once."""
    out = {}
    for b in BANDS:
        for f in own_channels(b):
            cur = out.get(f)
            if cur is None or _span(b) < _span(cur):      # shared edge channel
                out[f] = b
    return out


OWNER = owner_map()


def channel_map(enabled_ids):
    """{freq_hz: band} for the checked groups only."""
    return {f: b for f, b in OWNER.items() if b["id"] in enabled_ids}


BY_ID = {b["id"]: b for b in BANDS}
