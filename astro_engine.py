"""
The app's one door to quick_astro_engine.

Every planetary position, Lagna, ayanamsa, sunrise and moonrise the app
shows comes through this module, and so do the engine's tables and rules
the app uses (nakshatras, vargas, Vimshottari, dignities, panchang names).
It replaced Kerykeion (a chart builder over Swiss Ephemeris) and the direct
`swisseph` calls in panchang.py and the sky pages. Nothing else in the app
imports the engine or numpy for astronomy, and nothing here imports
Skyfield - only the engine does - so change a convention here and every
page follows.

The ways in, by how many instants a caller needs:

  build_subject(...)      one full chart: grahas, Lagna, houses. A
                          Kerykeion-shaped object (`subject.moon["abs_pos"]`,
                          `subject.first_house["sign"]` ...) so the rest of
                          app.py reads it exactly as it read Kerykeion's; the
                          engine's own RasiChart rides along as `.chart`.

  sidereal(jds, bodies)   many instants at once - the engine's batch API
  ascendants, signs_many, (chart.batch), one vectorised call per body:
  heliocentric            a 720-frame sky window costs what ~10 single
                          charts would.

  lon_speed(body, jd)     one instant, for searches that bisect (tithi ends,
                          the palan's ingresses). Read off cached cubic
                          Hermite tracks built with `sidereal`, so a search
                          that asks a thousand times pays for a few dozen
                          samples (tools/engine_parity.py checks them).

  sign_changes, next_event  the engine's ingress search and Sun/Moon rise
                          and set, each cached (by 50 years, by month and
                          place), since they do not change.

The conventions (all but the node matching what the app showed under
Kerykeion 5.12):

  - Lahiri ayanamsa (the engine's IAE value, true = mean + nutation).
  - The MEAN node (NODE below). app.py always asked Kerykeion for the mean
    node first, but Kerykeion 5 left that attribute None unless asked for,
    so until December 2026 every chart silently showed the true node. The
    mean node is the intended one; it moves Rahu/Ketu by up to ~1.7 deg
    against the old charts (docs/ENGINE_MIGRATION.md has the count).
  - Geocentric, apparent positions; speeds in degrees a day.
  - Civil time through tzdata (zoneinfo). A clock time skipped or repeated
    by a DST change is refused with ValueError, as Kerykeion refused it.
  - Julian days here are civil (UT/UTC) days, as `swe.julday` gave them.
    Before 1972 they are read as UT1 and after as UTC - the engine's rule.

There is no process-wide state any more (Swiss Ephemeris kept its sidereal
mode in one, which is what SWE_LOCK in app.py used to guard). The caches
below are only ever added to, under their own lock.
"""

from __future__ import annotations

import bisect
import math
import threading
from datetime import UTC, datetime, timedelta

import numpy as np

from quick_astro_engine.astronomy.skyfield_backend import get_backend
from quick_astro_engine.chart import batch as _batch
from quick_astro_engine.chart.ayanamsa import resolve as _resolve
from quick_astro_engine.chart.birth import BirthData
from quick_astro_engine.chart.rasi import rasi_chart
from quick_astro_engine.constants import Body
from quick_astro_engine.settings import HouseSystem, NodeType, Settings
from quick_astro_engine.sidereal.ayanamsa import Ayanamsa
from quick_astro_engine.sidereal.nakshatra import placement
from quick_astro_engine.transit.search import find_ingresses

# Rahu/Ketu. One setting for the charts and the vectorised path alike.
NODE = NodeType.MEAN

SETTINGS = Settings(
    ayanamsa=Ayanamsa.LAHIRI,
    node_type=NODE,
    house_system=HouseSystem.WHOLE_SIGN,
)

# The three-letter sign codes app.py keys everything by (Kerykeion's).
SIGN_ABBR = ("Ari", "Tau", "Gem", "Can", "Leo", "Vir",
             "Lib", "Sco", "Sag", "Cap", "Aqu", "Pis")

GRAHAS = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu")
_BODY = {b.value: b for b in Body}
# Kerykeion attribute name for each graha, which app.py's tables still use.
_ATTR = {"Sun": "sun", "Moon": "moon", "Mars": "mars", "Mercury": "mercury",
         "Jupiter": "jupiter", "Venus": "venus", "Saturn": "saturn"}

_DEG = 180.0 / math.pi
J2000 = 2451545.0
_EPOCH = datetime(2000, 1, 1, 12, tzinfo=UTC)
_UTC_START_JD = 2441317.5  # 1972-01-01 00:00


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------

def jd_from_utc(moment):
    """Civil Julian day of an aware datetime (naive is taken as UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return J2000 + (moment - _EPOCH).total_seconds() / 86400.0


def utc_from_jd(jd):
    return _EPOCH + timedelta(days=float(jd) - J2000)


def julday(year, month, day, hours=0.0):
    """What `swe.julday` gave: the civil JD of a UTC calendar date and hour."""
    return jd_from_utc(datetime(year, month, day, tzinfo=UTC) + timedelta(hours=hours))


# ---------------------------------------------------------------------------
# One full chart
# ---------------------------------------------------------------------------

def _point(name, placement, speed=None, retrograde=None):
    """A Kerykeion-shaped point: a plain dict, so `p["sign"]` and
    `p.get("retrograde")` read as they always did."""
    # Plain Python numbers: the engine's arrive as numpy scalars, which
    # turn every comparison downstream into a numpy bool that jsonify and
    # the PDF cannot serialise.
    return {
        "name": name,
        "sign": SIGN_ABBR[placement.sign_index],
        "sign_num": int(placement.sign_index),
        "position": float(placement.degree_in_sign),
        "abs_pos": float(placement.longitude),
        "retrograde": None if retrograde is None else bool(retrograde),
        "speed": None if speed is None else float(speed),
        "nakshatra": placement.nakshatra,
        "nakshatra_index": int(placement.nakshatra_index),
        "pada": int(placement.pada),
    }


class VedicSubject:
    """One sidereal chart, read the way app.py read a Kerykeion subject.

    `sun` .. `saturn`, `rahu` and
    `first_house` (the Lagna) are point dicts; `julian_day` is the civil JD
    of the birth instant and `iso_formatted_utc_datetime` that instant as
    ISO 8601. `chart` is the engine's RasiChart, for anything new.
    """

    def __init__(self, name, city, lat, lng, tz_str, chart):
        self.name, self.city, self.lat, self.lng, self.tz_str = name, city, lat, lng, tz_str
        self.chart = chart
        utc = chart.moment_utc
        self.utc = utc
        self.julian_day = float(jd_from_utc(utc))
        self.iso_formatted_utc_datetime = utc.replace(microsecond=0).isoformat()
        for label, attr in _ATTR.items():
            g = chart.grahas[_BODY[label]]
            setattr(self, attr, _point(label, g.sidereal, g.speed, g.retrograde))
        r = chart.grahas[Body.RAHU]
        self.rahu = _point("Rahu", r.sidereal, r.speed, r.retrograde)
        self.first_house = _point("Ascendant", chart.lagna)


def build_subject(name, year, month, day, hour, minute, lat, lng, tz_str, city="Unknown"):
    """A sidereal (Lahiri, mean node) chart for a local clock time."""
    birth = BirthData(datetime(year, month, day, hour, minute), float(lat), float(lng),
                      timezone=tz_str, name=name or "")
    return VedicSubject(name, city, float(lat), float(lng), tz_str, rasi_chart(birth, SETTINGS))


# ---------------------------------------------------------------------------
# The engine's tables and rules (phase 3 of docs/ENGINE_MIGRATION.md)
# ---------------------------------------------------------------------------
# The app used to keep its own copies of all of these. Each was compared with
# the engine before the switch and agreed everywhere (nakshatra and pada on
# 200,000 longitudes, all sixteen vargas on 48,000, every mahadasha row and
# 324,000 sub-periods to the second, the dignity table cell for cell); the
# copies are gone, and these hand the engine's own answers over in the shapes
# the app's code already reads. Porutham was compared too and is NOT here:
# the engine follows different rules (docs/ENGINE_MIGRATION.md, phase 3).

from quick_astro_engine.chart import dignity_tables as _dignity
from quick_astro_engine.constants import NAKSHATRAS, SIGNS, VIMSHOTTARI_ORDER
from quick_astro_engine.dasha.base import DashaSettings, YearLength
from quick_astro_engine.dasha.parameters import VIMSHOTTARI_PARAMETERS
from quick_astro_engine.dasha.vimshottari import VIMSHOTTARI, vimshottari_from_moon
from quick_astro_engine.panchang import names as _names
from quick_astro_engine.vargas.rules import varga_sign as _varga_sign

#: The twelve rasis' English names, Aries first.
SIGN_NAMES = tuple(SIGNS)
#: The 27 nakshatras, Ashwini first - also the app's i18n keys.
NAKSHATRA_NAMES = tuple(NAKSHATRAS)
#: Vimshottari lords in order, and their years.
DASHA_ORDER = tuple(b.value for b in VIMSHOTTARI_ORDER)
DASHA_YEARS = {b.value: int(VIMSHOTTARI_PARAMETERS.years[b]) for b in VIMSHOTTARI_ORDER}
#: Each nakshatra's lord.
NAKSHATRA_LORDS = tuple(DASHA_ORDER[i % 9] for i in range(27))

#: (T) The app's dasha year: 365.2425 days (the engine's default is 365.25).
DASHA_SETTINGS = DashaSettings(year_length=YearLength.GREGORIAN_365_2425)
DAYS_PER_YEAR = float(DASHA_SETTINGS.year_days)


def nakshatra(lon):
    """{index, name, pada, lord, degree} of a sidereal longitude. Exact
    boundaries fall the way the engine counts them (multiply before divide),
    which the app's old floor(lon / span) got wrong at 0, 13 deg 20' ..."""
    p = placement(float(lon) % 360.0)
    return {"index": int(p.nakshatra_index), "name": p.nakshatra, "pada": int(p.pada),
            "lord": p.nakshatra_lord.value,
            "degree": float(p.fraction_traversed) * 360.0 / 27.0}


def varga_sign_index(lon, n):
    """Sign index (0 = Mesha) of a sidereal longitude in the Dn chart, by the
    engine's default (BPHS) rule for that varga."""
    lon = float(lon) % 360.0
    sign = min(int(lon * 12.0 / 360.0), 11)
    return int(_varga_sign(sign, lon - sign * 30.0, n)[0])


def vimshottari(moon_lon, birth_utc):
    """The engine's Vimshottari timeline (DASHA_SETTINGS) for a sidereal Moon
    and the UTC birth instant."""
    return vimshottari_from_moon(float(moon_lon), birth_utc, DASHA_SETTINGS)


def sub_lords(lord):
    """[(sub-lord, its share of the parent)] for the nine sub-periods of a
    period ruled by `lord`, in order - the engine's sequence and proportions."""
    parent = _BODY[lord]
    return [(b.value, float(VIMSHOTTARI.sub_fraction(parent, b)))
            for b in VIMSHOTTARI.sub_sequence(parent)]


def dignity_tables():
    """(own, exaltation, debilitation) in the app's sign codes:
    {graha: [codes]}, {graha: code}, {graha: code}, for the seven grahas."""
    own, exalt, debil = {}, {}, {}
    for name in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        b = _BODY[name]
        own[name] = [SIGN_ABBR[i] for i in _dignity.OWN_SIGNS[b]]
        exalt[name] = SIGN_ABBR[_dignity.EXALTATION[b].sign]
        debil[name] = SIGN_ABBR[_dignity.DEBILITATION[b].sign]
    return own, exalt, debil


# The app's tithi names are its i18n keys; the engine spells two of them
# "Dwitiya" and "Dwadashi". Everything else is the engine's list as it is.
_TITHI_KEYS = {"Dwitiya": "Dvitiya", "Dwadashi": "Dvadashi"}
TITHI_NAMES = tuple(_TITHI_KEYS.get(n, n) for n in _names.TITHI_NAMES[:14])
YOGA_NAMES = tuple(_names.YOGA_NAMES)
MOVABLE_KARANAS = tuple(_names.MOVABLE_KARANAS)
FIXED_KARANAS = {0: _names.KIMSTUGHNA[0], 57: _names.SHAKUNI[0],
                 58: _names.CHATUSHPADA[0], 59: _names.NAGA[0]}
TAMIL_MONTHS = tuple(_names.TAMIL_MONTHS)
VARA_NAMES = tuple(_names.VARA_NAMES)


# ---------------------------------------------------------------------------
# Many instants: the engine's batch API
# ---------------------------------------------------------------------------
# One vectorised call per graha for a whole array of instants
# (quick_astro_engine.chart.batch), with the same kernel, ayanamsa and node
# as a chart - element i equals the chart for instant i to a few
# milliarcseconds. A 720-frame sky window costs what ~10 single charts would.


def sidereal(jds, bodies=GRAHAS):
    """{body: (sidereal longitudes, degrees a day)} at an array of civil JDs.
    "Ketu" may be asked for: Rahu + 180 deg, at Rahu's rate."""
    jds = np.atleast_1d(np.asarray(jds, dtype=float))
    out = _batch.sidereal_positions(jds, tuple(_BODY[n] for n in bodies), SETTINGS)
    return {n: (out[_BODY[n]].longitude, out[_BODY[n]].speed) for n in bodies}


def ayanamsa(jd):
    """True Lahiri ayanamsa (degrees) at a civil JD."""
    be = get_backend()
    eo = be.earth_orientation_at(be.jd_tt_from_utc_jd([jd]), fast_nutation=False)
    return float(np.asarray(_resolve(SETTINGS.ayanamsa, be).true(eo.jd_tt, eo.nutation_longitude))[0])


def heliocentric(jds, bodies=("Mercury", "Venus", "Mars", "Jupiter", "Saturn")):
    """({body: (sidereal lon, deg/day, AU from the Sun, AU/day)}, (the Sun's
    geocentric distance, its rate)) at an array of civil JDs - the planets
    seen from the Sun (light-time from the Sun, no aberration)."""
    jds = np.atleast_1d(np.asarray(jds, dtype=float))
    helio = _batch.heliocentric_positions(jds, tuple(_BODY[n] for n in bodies), SETTINGS)
    out = {n: (helio[_BODY[n]].longitude, helio[_BODY[n]].longitude_speed,
               helio[_BODY[n]].distance_au, helio[_BODY[n]].distance_speed_au) for n in bodies}
    be = get_backend()
    sun = be.bodies_at(be.jd_tt_from_utc_jd(jds), Body.SUN)
    return out, (sun.distance_au, sun.distance_speed_au)


def ascendants(jds, lat, lng):
    """Sidereal Lagna at an array of civil JDs for one place."""
    jds = np.atleast_1d(np.asarray(jds, dtype=float))
    return _batch.ascendants(jds, float(lat), float(lng), SETTINGS)


def signs_many(local_times, lat, lng, tz_str):
    """[{"Sun": "Leo", ..., "Rahu": ..., "Asc": ...}] - three-letter sign
    codes of the grahas and the Lagna at naive local clock times at one
    place. The same signs a full chart per instant would give, for the cost
    of one vectorised call; a DST-skipped time raises ValueError, as a chart
    would."""
    jds = [jd_from_utc(BirthData(t, float(lat), float(lng), timezone=tz_str).to_utc())
           for t in local_times]
    if not jds:
        return []
    sky = sidereal(jds)
    asc = ascendants(jds, float(lat), float(lng))
    out = []
    for i in range(len(jds)):
        row = {name: SIGN_ABBR[placement(float(sky[name][0][i])).sign_index] for name in GRAHAS}
        row["Asc"] = SIGN_ABBR[placement(float(asc[i])).sign_index]
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# One instant, many times: cached Hermite tracks for searches
# ---------------------------------------------------------------------------
# A block is `samples` evenly spaced exact positions with their rates; any
# instant inside it is the cubic Hermite through the two samples around it.
# Blocks are keyed by an absolute index, so a muhurtham search over three
# months, or a second visitor asking about the same week, reuses them.
# Spacing per body keeps the error below a hundredth of an arcsecond;
# tools/engine_parity.py measures it.

_TRACK_SPEC = {          # (sample spacing in days, samples per block)
    "Sun": (0.25, 128),
    "Moon": (1.0 / 24.0, 48),
    "Mercury": (0.25, 128),
    "Venus": (0.5, 128),
    # Not coarser: near conjunction with the Sun its gravity bends their
    # light by an arcsecond or two over a few hours, which a wider spacing
    # would smooth away.
    "Mars": (0.25, 256),
    "Jupiter": (0.25, 256),
    "Saturn": (0.25, 256),
    "Rahu": (0.125, 128),
}
_TRACK_CACHE = {}
_TRACK_ORDER = []
_TRACK_MAX_BLOCKS = 6000
_TRACK_LOCK = threading.Lock()


def _block(name, k):
    key = (name, k)
    hit = _TRACK_CACHE.get(key)
    if hit is not None:
        return hit
    step, n = _TRACK_SPEC[name]
    jd0 = J2000 + k * step * n
    # Two extra samples each side, so every slope is a five-point central
    # difference of the sidereal longitudes themselves. The rate Skyfield
    # reports is the geometric one: it leaves out the change in aberration
    # and the ayanamsa's own drift, ~0.36"/day for the slow grahas, which a
    # Hermite would carry into every value between samples.
    jds = jd0 + step * np.arange(-2, n + 3)
    lon = sidereal(jds, (name,))[name][0]
    lon = np.degrees(np.unwrap(np.radians(lon)))
    rate = (lon[:-4] - 8.0 * lon[1:-3] + 8.0 * lon[3:-1] - lon[4:]) / (12.0 * step)
    block = (jd0, step, lon[2:-2], rate)
    with _TRACK_LOCK:
        if key not in _TRACK_CACHE:
            _TRACK_CACHE[key] = block
            _TRACK_ORDER.append(key)
            while len(_TRACK_ORDER) > _TRACK_MAX_BLOCKS:
                _TRACK_CACHE.pop(_TRACK_ORDER.pop(0), None)
    return block


def lon_speed(name, jd):
    """(sidereal longitude, degrees a day) of one graha at a civil JD,
    from the cached tracks. "Ketu" is Rahu + 180."""
    if name == "Ketu":
        lon, rate = lon_speed("Rahu", jd)
        return (lon + 180.0) % 360.0, rate
    step, n = _TRACK_SPEC[name]
    k = math.floor((jd - J2000) / (step * n))
    jd0, step, lon, rate = _block(name, k)
    i = min(int((jd - jd0) // step), n - 1)
    s = (jd - (jd0 + i * step)) / step
    p0, p1 = lon[i], lon[i + 1]
    m0, m1 = rate[i] * step, rate[i + 1] * step
    s2, s3 = s * s, s * s * s
    value = ((2 * s3 - 3 * s2 + 1) * p0 + (s3 - 2 * s2 + s) * m0
             + (-2 * s3 + 3 * s2) * p1 + (s3 - s2) * m1)
    slope = ((6 * s2 - 6 * s) * p0 + (3 * s2 - 4 * s + 1) * m0
             + (-6 * s2 + 6 * s) * p1 + (3 * s2 - 2 * s) * m1) / step
    return float(value % 360.0), float(slope)


def lon(name, jd):
    return lon_speed(name, jd)[0]


# ---------------------------------------------------------------------------
# Rasi changes (ingresses, including every vakri back-and-forth)
# ---------------------------------------------------------------------------
# The engine's transit search (find_ingresses: every station bracketed and
# refined, every crossing to 0.5 s), asked for fifty years at a time and kept
# for good: rasi changes do not depend on the place, so after the first chart
# that needs a stretch of Saturn's life, every other chart reads it for free.

_CHANGE_BLOCK_DAYS = 18262.5
_CHANGE_CACHE = {}


def _sign_changes_block(name, k):
    key = (name, k)
    hit = _CHANGE_CACHE.get(key)
    if hit is not None:
        return hit
    a = J2000 + k * _CHANGE_BLOCK_DAYS
    found = find_ingresses(_BODY[name], utc_from_jd(a), utc_from_jd(a + _CHANGE_BLOCK_DAYS),
                           settings=SETTINGS)
    out = [(float(jd_from_utc(i.moment_utc)), int(i.to_index)) for i in found]
    with _TRACK_LOCK:
        _CHANGE_CACHE[key] = out
    return out


def sign_changes(name, jd0, jd1):
    """[(civil JD, rasi index entered)] for every rasi change of a graha in
    [jd0, jd1], in order - a vakri graha can cross the same edge three times."""
    k0 = math.floor((jd0 - J2000) / _CHANGE_BLOCK_DAYS)
    k1 = math.floor((jd1 - J2000) / _CHANGE_BLOCK_DAYS)
    out = []
    for k in range(k0, k1 + 1):
        for c in _sign_changes_block(name, k):
            # two blocks share their edge instant; keep a crossing once
            if jd0 <= c[0] <= jd1 and not (out and abs(out[-1][0] - c[0]) < 1e-6):
                out.append(c)
    return out


# ---------------------------------------------------------------------------
# Rising and setting
# ---------------------------------------------------------------------------
# "drik": the upper limb on a sea-level horizon with standard refraction
#         (the Sun's centre at -50', the USNO standard; the Moon's from its
#         own distance) - what almanacs print.
# "hindu": the centre of the disc on the true horizon, no refraction; for
#         the Moon, the rising of its point on the ecliptic (its latitude and
#         parallax left out), as siddhantic reckoning has it.
# Both from the engine (sun_events, moon_events). Events are found a month at
# a time per place and kept, so the 92 days of a muhurtham search cost three
# searches, not five hundred.

HORIZONS = {"drik": None, "hindu": 0.0}
_EVENT_WINDOW_DAYS = 32.0
_EVENT_CACHE = {}
_EVENT_ORDER = []
_EVENT_MAX = 4000


def _events(body, rising, lat, lng, w):
    key = (body, rising, round(lat, 6), round(lng, 6), w)
    hit = _EVENT_CACHE.get(key)
    if hit is not None:
        return hit
    be = get_backend()
    start = utc_from_jd(J2000 + w * _EVENT_WINDOW_DAYS)
    end = utc_from_jd(J2000 + (w + 1) * _EVENT_WINDOW_DAYS)
    if body == "Sun":
        found = be.sun_events(start, end, lat, lng, horizon_degrees=HORIZONS[rising])
    else:
        found = be.moon_events(start, end, lat, lng, ecliptic_point=(rising == "hindu"))
    by_kind = {"rise": sorted(jd_from_utc(t) for t, up in found if up),
               "set": sorted(jd_from_utc(t) for t, up in found if not up)}
    with _TRACK_LOCK:
        _EVENT_CACHE[key] = by_kind
        _EVENT_ORDER.append(key)
        while len(_EVENT_ORDER) > _EVENT_MAX:
            _EVENT_CACHE.pop(_EVENT_ORDER.pop(0), None)
    return by_kind


def next_event(body, kind, jd, lat, lng, rising="drik", within_days=2.0):
    """The first rise (kind="rise") or set of the Sun or Moon after civil JD
    `jd` at a place, or None if there is none within `within_days` (a polar
    day or night, or a Moon that skips a date)."""
    w = math.floor((jd - J2000) / _EVENT_WINDOW_DAYS)
    limit = jd + within_days
    while J2000 + w * _EVENT_WINDOW_DAYS <= limit:
        jds = _events(body, rising, lat, lng, w)[kind]
        i = bisect.bisect_right(jds, jd)
        if i < len(jds):
            return jds[i] if jds[i] <= limit else None
        w += 1
    return None
