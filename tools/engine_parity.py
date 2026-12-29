"""
Check astro_engine.py against quick_astro_engine itself, and the app's
routes against astro_engine. Run after touching astro_engine.py, moving the
engine's version pin, or changing anything that reads positions:

    python tools/engine_parity.py          # ~1 minute; exits 1 on any failure

What it checks, and why each matters:

  1. sidereal()      vs a full chart (build_subject) at the same instants -
                     the fast path must not disagree with the chart path.
  2. lon_speed()     the cached Hermite tracks vs exact positions.
  3. sign_changes()  vs a brute-force six-hour scan, Saturn and Jupiter,
                     1900-2100: every crossing, none extra, under a minute.
  4. signs_many()    vs a full chart per date (the transit timeline).
  5. /sky-positions  vs _sky_frame_reference, and the nakshatra it implies vs
                     the star table (the check CLAUDE.md asks for).
  6. Sunrise/sunset  vs the engine's own panchangam for the same convention.
  7. JS tables       the dignity tables and Dasha Clock constants that the
                     pages keep as JavaScript, vs the engine's.
  8. Route smoke     every ephemeris route answers 200.

The comparison against Kerykeion/Swiss Ephemeris that justified the
migration is in docs/ENGINE_MIGRATION.md; it needs the old stack installed,
so it is not repeated here.
"""

import os
import random
import sys
import time
import warnings
from datetime import date, datetime, timedelta

import numpy as np

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault("SECRET_KEY", "parity")
os.environ.setdefault("ADMIN_PASSWORD", "parity")

import astro_engine as E  # noqa: E402

FAILURES = []


def check(name, ok, detail):
    print(f"[{'ok' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        FAILURES.append(name)


def arcsec(a, b):
    return np.abs((np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0) * 3600.0


rnd = random.Random(20261230)
PLACES = [(13.0827, 80.2707, "Asia/Kolkata"), (19.076, 72.8777, "Asia/Kolkata"),
          (51.5074, -0.1278, "Europe/London"), (40.7128, -74.006, "America/New_York"),
          (-33.8688, 151.2093, "Australia/Sydney"), (59.91, 10.75, "Europe/Oslo")]

# 1 -------------------------------------------------------------------------
t0 = time.perf_counter()
subjects = []
while len(subjects) < 120:
    lat, lng, tz = rnd.choice(PLACES)
    try:
        subjects.append(E.build_subject("P", rnd.randint(1800, 2399), rnd.randint(1, 12),
                                        rnd.randint(1, 28), rnd.randint(0, 23),
                                        rnd.randint(0, 59), lat, lng, tz))
    except ValueError:  # a DST gap or overlap
        pass
jds = np.array([s.julian_day for s in subjects])
fast = E.sidereal(jds)
worst = {}
for i, s in enumerate(subjects):
    for name in E.GRAHAS:
        point = s.rahu if name == "Rahu" else getattr(s, E._ATTR[name])
        worst[name] = max(worst.get(name, 0.0), float(arcsec(point["abs_pos"], fast[name][0][i])))
lagna = max(float(arcsec(s.first_house["abs_pos"], E.ascendants([s.julian_day], s.lat, s.lng)[0]))
            for s in subjects)
check("sidereal() == full chart", max(worst.values()) < 0.05 and lagna < 0.05,
      f"max {max(worst.values()):.5f}\" (grahas), Lagna {lagna:.5f}\", 120 charts 1800-2399")

# 2 -------------------------------------------------------------------------
track_worst = {}
for name in E.GRAHAS:
    jd = E.J2000 + np.array([rnd.uniform(-73000, 146000) for _ in range(800)])
    exact = E.sidereal(jd, (name,))[name][0]
    track_worst[name] = float(max(arcsec(E.lon(name, j), exact[k]) for k, j in enumerate(jd)))
check("Hermite tracks", max(track_worst.values()) < 0.5,
      ", ".join(f"{k} {v:.3f}\"" for k, v in track_worst.items()))

# 3 -------------------------------------------------------------------------
for name in ("Saturn", "Jupiter"):
    a, b = E.julday(1900, 1, 1), E.julday(2100, 1, 1)
    brute, prev = [], None
    for c0 in np.arange(a, b, 4000.0):
        grid = np.arange(c0, min(c0 + 4000.0, b), 0.25)
        sign = np.floor(E.sidereal(grid, (name,))[name][0] / 30.0).astype(int) % 12
        if prev is not None and prev[1] != sign[0]:
            brute.append((prev[0], sign[0]))
        brute += [(grid[i], sign[i + 1]) for i in np.nonzero(sign[:-1] != sign[1:])[0]]
        prev = (grid[-1], sign[-1])
    found = E.sign_changes(name, a, b)
    same = len(brute) == len(found) and all(
        f[1] == br[1] and br[0] - 1e-6 <= f[0] <= br[0] + 0.25 + 1e-6 for f, br in zip(found, brute))
    lon, rate = E.sidereal(np.array([f[0] for f in found]), (name,))[name]
    minutes = float(np.max(np.abs((lon + 15.0) % 30.0 - 15.0) / np.maximum(np.abs(rate), 1e-6)) * 1440)
    check(f"sign_changes({name})", same and minutes < 1.0,
          f"{len(found)} crossings vs {len(brute)} by brute force, worst {minutes:.3f} min")

# 4 -------------------------------------------------------------------------
lat, lng, tz = PLACES[0]
days = [datetime(2026, 1, 1, 9, 0) + timedelta(days=7 * i) for i in range(53)]
rows = E.signs_many(days, lat, lng, tz)
bad = 0
for d, row in zip(days, rows):
    s = E.build_subject("T", d.year, d.month, d.day, d.hour, d.minute, lat, lng, tz)
    full = {n: (s.rahu if n == "Rahu" else getattr(s, E._ATTR[n]))["sign"] for n in E.GRAHAS}
    full["Asc"] = s.first_house["sign"]
    bad += full != row
check("signs_many() == full chart", bad == 0, f"{len(days)} dates, {bad} differ")

# 5 -------------------------------------------------------------------------
import app as A  # noqa: E402

c = A.app.test_client()
frame = c.post("/sky-positions", json={"start": "2026-10-10T12:00", "step_minutes": 60,
                                       "count": 1}).get_json()["frames"][0]
ref = A._sky_frame_reference(datetime(2026, 10, 10, 12, 0))
sky_worst = max(float(arcsec(frame[g][0], ref[g][0])) for g in ref)
subj = A.build_vedic_subject("X", 2026, 10, 10, 17, 30, 19.076, 72.8777, "Asia/Kolkata", "Mumbai")
star = {r["planet"]: r for r in A.build_star_table(subj)}
same_nak = all(star[g]["nakshatra"] == A.nakshatra_details(frame[g][0])["name"]
               for g in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"))
check("/sky-positions == full chart", sky_worst < 0.5 and same_nak,
      f"max {sky_worst:.3f}\" (rounded to 0.0001 deg), nakshatras agree: {same_nak}")

# 6 -------------------------------------------------------------------------
try:
    from quick_astro_engine.panchang.core import panchangam
    from quick_astro_engine.panchang.settings import PanchangSettings, SunriseDefinition

    import panchang as P
    worst_rise = {}
    for rising, definition in (("drik", SunriseDefinition.UPPER_LIMB_REFRACTED),
                               ("hindu", SunriseDefinition.DISC_CENTRE_NO_REFRACTION)):
        for lat, lng, tz in PLACES[:4]:
            day = date(2026, 1, 1) + timedelta(days=rnd.randint(0, 3000))
            ours = P.compute(day, lat, lng, tz, rising)
            theirs = panchangam(day, lat, lng, tz, settings=PanchangSettings(sunrise=definition))
            for key, value in (("sunrise", theirs.sunrise), ("sunset", theirs.sunset)):
                delta = abs((datetime.fromisoformat(ours[key]) - value).total_seconds())
                worst_rise[rising] = max(worst_rise.get(rising, 0.0), delta)
    check("sunrise/sunset vs engine panchangam", max(worst_rise.values()) < 5.0,
          ", ".join(f"{k} max {v:.1f} s" for k, v in worst_rise.items()))
except ImportError as e:  # an engine without the panchang module
    check("sunrise/sunset vs engine panchangam", False, f"cannot import: {e}")

# 7 -------------------------------------------------------------------------
# The JS copies the pages keep: dignity tables (playground, strength panel,
# sky page) and the Dasha Clock's Vimshottari constants. Python reads the
# engine directly; these files are served verbatim, so they are checked.
import re  # noqa: E402

from quick_astro_engine.chart.dignity_tables import NODE_EXALTATION_SIGN, NodeDignity  # noqa: E402

JS_CODE = {"Sun": "Sun", "Moon": "Mon", "Mars": "Mar", "Mercury": "Mer", "Jupiter": "Jup",
           "Venus": "Ven", "Saturn": "Sat"}
own, exalt, debil = E.dignity_tables()
full = dict(zip(E.SIGN_ABBR, E.SIGN_NAMES))
nodes = NODE_EXALTATION_SIGN[NodeDignity.GEMINI_SAGITTARIUS]
want_exalt = {JS_CODE[g]: full[s] for g, s in exalt.items()}
want_exalt.update(Rahu=E.SIGN_NAMES[nodes[E._BODY["Rahu"]]], Ketu=E.SIGN_NAMES[nodes[E._BODY["Ketu"]]])
want_debil = {JS_CODE[g]: full[s] for g, s in debil.items()}
want_debil.update(Rahu=want_exalt["Ketu"], Ketu=want_exalt["Rahu"])
want_own = {JS_CODE[g]: [full[s] for s in v] for g, v in own.items()}
root = os.path.dirname(HERE)


def js_table(text, name):
    m = re.search(name + r"\s*=\s*(\{[^;]*\})", text)
    body = m.group(1).replace("'", '"')
    return json.loads(re.sub(r"([{,])\s*([A-Za-z]+)\s*:", r'\1"\2":', body))


import json  # noqa: E402

bad = []
for page in ("chart_playground.html", "strength_panel.html", "sky_simulation.html"):
    text = open(os.path.join(root, page), encoding="utf-8").read()
    if js_table(text, "EXALTATION") != want_exalt:
        bad.append(f"{page} EXALTATION")
    if js_table(text, "DEBILITATION") != want_debil:
        bad.append(f"{page} DEBILITATION")
    got_own = js_table(text, "OWN_SIGN")
    if {k: v for k, v in got_own.items() if k in want_own} != want_own:
        bad.append(f"{page} OWN_SIGN")
clock = open(os.path.join(root, "dasha_clock.html"), encoding="utf-8").read()
order = json.loads(re.search(r"var ORDER = (\[[^\]]*\])", clock).group(1))
years = js_table(clock, "var YEARS")
year_ms = float(re.search(r"var YEAR_MS = ([0-9.]+) \* 86400000", clock).group(1))
if order != list(E.DASHA_ORDER) or years != E.DASHA_YEARS or year_ms != E.DAYS_PER_YEAR:
    bad.append("dasha_clock.html constants")
check("JS tables agree with the engine", not bad,
      "dignity (7 grahas + nodes as Gemini/Sagittarius) in 3 pages, Dasha Clock constants"
      + (f"; differ: {bad}" if bad else ""))

# 8 -------------------------------------------------------------------------
form = {"name": "T", "city": "Mumbai", "date": "1990-05-12", "time": "10:30",
        "lat": "19.0760", "lng": "72.8777", "tz": "Asia/Kolkata", "style": "both"}
routes = [
    ("/generate", lambda: c.post("/generate", data=form)),
    ("/download-pdf", lambda: c.post("/download-pdf", data=dict(form, lang="ta"))),
    ("/gochar", lambda: c.post("/gochar", json=dict(form, gochar_date="2026-06-15", gochar_time="09:00"))),
    ("/varga", lambda: c.post("/varga", json=dict(form, d=9))),
    ("/varga-chakra", lambda: c.post("/varga-chakra", data=form)),
    ("/transit-positions", lambda: c.post("/transit-positions", json=dict(
        form, period_start="2026-01-01", period_end="2026-12-31", exact_date="2026-06-15", timeline=True))),
    ("/sky-positions helio", lambda: c.post("/sky-positions", json={
        "start": "2026-10-10T12:00", "step_minutes": 60, "count": 720, "helio": True})),
    ("/sky-snapshot", lambda: c.post("/sky-snapshot", json={
        "date": "2026-12-30", "time": "06:00", "lat": 13.08, "lng": 80.27, "tz": "Asia/Kolkata"})),
    ("/panchang-data drik", lambda: c.post("/panchang-data", json={"lat": 13.08, "lng": 80.27, "tz": "Asia/Kolkata"})),
    ("/panchang-data hindu", lambda: c.post("/panchang-data", json={
        "lat": 51.5, "lng": -0.12, "tz": "Europe/London", "date": "2026-06-21", "rising": "hindu"})),
    ("/muhurtham-data", lambda: c.post("/muhurtham-data", json={
        "event": "vivaham", "start": "2027-01-01", "end": "2027-04-02", "lat": 13.08, "lng": 80.27,
        "tz": "Asia/Kolkata", "janma": {"nakshatra": 3, "rasi": 1}})),
    ("/dasha-seed.json", lambda: c.get("/dasha-seed.json?date=1990-05-12&time=10:30&lat=19.076&lng=72.8777&tz=Asia/Kolkata")),
    ("/sky-day.json", lambda: c.get("/sky-day.json?start=2026-12-30T00:00")),
    ("/rasi-palan.json", lambda: c.get("/rasi-palan.json")),
]
statuses = []
for name, call in routes:
    t = time.perf_counter()
    r = call()
    statuses.append((name, r.status_code, round((time.perf_counter() - t) * 1000)))
check("routes answer", all(s == 200 for _, s, _ in statuses),
      ", ".join(f"{n} {s} ({ms} ms)" for n, s, ms in statuses))

print(f"\n{len(FAILURES)} failure(s) in {time.perf_counter() - t0:.0f} s")
sys.exit(1 if FAILURES else 0)
