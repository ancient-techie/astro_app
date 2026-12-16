"""Daily rasi palan: the day's gochar for all twelve rasis, and the written
palan that a daily job adds on top of it.

Two halves, kept apart on purpose:

- `facts(day)` is astronomy. It is worked out on every request from the
  ephemeris, so a chandrashtamam window or a peyarchi is never stale and
  never depends on whether the day's text was written.
- `palan/YYYY-MM-DD.json` is prose, written once a day from those facts
  (PALAN.md says how) and committed to the repo. `check()` is the gate that
  file must pass, and the same gate the page trusts.

The Hindu day runs sunrise to sunrise, so a "day" here is the panchangam's
day at PLACE: the Moon's rasi changes are read from `panchang.compute`, the
slower grahas at sunrise and at the next sunrise.

    python rasi_palan.py facts [YYYY-MM-DD]     # the day's facts, as JSON
    python rasi_palan.py check palan/YYYY-MM-DD.json
"""

import datetime as _dt
import json
import os
import re
import sys
from zoneinfo import ZoneInfo

TZ = "Asia/Kolkata"
# Grahas are geocentric, so the place only fixes sunrise and the clock the
# times are read in. Chennai, as the rest of the app defaults to.
PLACE = {"city": "Chennai", "lat": 13.0827, "lng": 80.2707}

PALAN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "palan")

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
         "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
GRAHAS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
AREAS = ["work", "money", "health", "family"]
FIELDS = ["summary"] + AREAS

# Classical gochara (Phaladeepika): the houses, counted from the Moon's
# rasi, where each graha's transit is reckoned favourable. Everything else
# is not - the writer weighs them, this only marks them.
GOOD_HOUSES = {
    "Sun": {3, 6, 10, 11},
    "Moon": {1, 3, 6, 7, 10, 11},
    "Mars": {3, 6, 11},
    "Mercury": {2, 4, 6, 8, 10, 11},
    "Jupiter": {2, 5, 7, 9, 11},
    "Venus": {1, 2, 3, 4, 5, 8, 9, 11, 12},
    "Saturn": {3, 6, 11},
    "Rahu": {3, 6, 11},
    "Ketu": {3, 6, 11},
}

# Saturn from the Moon's rasi: the keys are the ss.ph_* labels the chart
# page already uses, so the two pages name a phase the same way.
SANI_PHASE = {12: "rising", 1: "peak", 2: "setting", 4: "ardhashtama", 8: "ashtama"}

_KERYKEION_ATTR = {"Sun": "sun", "Mars": "mars", "Mercury": "mercury",
                   "Jupiter": "jupiter", "Venus": "venus", "Saturn": "saturn"}


def today(now=None):
    """The calendar date in India - the date the palan is written for."""
    now = now or _dt.datetime.now(ZoneInfo(TZ))
    return now.astimezone(ZoneInfo(TZ)).date()


def _house(sign, from_sign):
    return (SIGNS.index(sign) - SIGNS.index(from_sign)) % 12 + 1


def _signs_at(when):
    """Rasi of every graha but the Moon at a local datetime."""
    import app  # late: app imports this module
    s = app.build_vedic_subject("Gochar", when.year, when.month, when.day, when.hour,
                                when.minute, PLACE["lat"], PLACE["lng"], TZ, PLACE["city"])
    out = {g: app.SIGN_NAME_FULL[getattr(s, a)["sign"]] for g, a in _KERYKEION_ATTR.items()}
    rahu = app.SIGN_NAME_FULL[app.get_rahu_data(s)["sign"]]
    out["Rahu"] = rahu
    out["Ketu"] = SIGNS[(SIGNS.index(rahu) + 6) % 12]
    return out


def _entry_time(graha, sign, lo, hi):
    """When `graha` enters `sign` between two local datetimes, to the minute."""
    while (hi - lo) > _dt.timedelta(minutes=1):
        mid = lo + (hi - lo) / 2
        if _signs_at(mid)[graha] == sign:
            hi = mid
        else:
            lo = mid
    return hi.replace(second=0, microsecond=0)


def _hm(iso):
    return iso[11:16]


def facts(day):
    """Everything the palan for `day` stands on, for all twelve rasis."""
    import app
    import panchang
    zone = ZoneInfo(TZ)
    with app.SWE_LOCK:
        p = panchang.compute(day, PLACE["lat"], PLACE["lng"], TZ)
    rise = _dt.datetime.fromisoformat(p["sunrise"])
    next_rise = _dt.datetime.fromisoformat(p["next_sunrise"])

    # The Moon's rasi(s) across the day, clipped to sunrise..sunrise.
    moon = []
    for seg in p["moon_rasi"]:
        a = max(_dt.datetime.fromisoformat(seg["start"]), rise)
        b = min(_dt.datetime.fromisoformat(seg["end"]), next_rise)
        if b > a:
            moon.append({"sign": seg["sign"], "start": a.isoformat(), "end": b.isoformat()})

    at_rise, at_next = _signs_at(rise.astimezone(zone)), _signs_at(next_rise.astimezone(zone))
    grahas = {"Moon": {"sign": moon[0]["sign"]}}
    peyarchi = []
    for g in GRAHAS:
        if g == "Moon":
            continue
        grahas[g] = {"sign": at_rise[g]}
        if at_next[g] != at_rise[g]:
            when = _entry_time(g, at_next[g], rise.astimezone(zone), next_rise.astimezone(zone))
            peyarchi.append({"graha": g, "from": at_rise[g], "to": at_next[g], "at": when.isoformat()})
    for seg in moon[1:]:
        peyarchi.append({"graha": "Moon", "from": moon[0]["sign"], "to": seg["sign"], "at": seg["start"]})

    rasis = []
    for r in SIGNS:
        houses = {g: _house(grahas[g]["sign"], r) for g in GRAHAS}
        # Chandrashtamam: the Moon in the 8th from this rasi, for whatever
        # part of the day it is there.
        ashtama = SIGNS[(SIGNS.index(r) + 7) % 12]
        chandrashtamam = [{"start": m["start"], "end": m["end"]} for m in moon if m["sign"] == ashtama]
        rasis.append({
            "sign": r,
            "houses": houses,
            "favourable": [g for g in GRAHAS if houses[g] in GOOD_HOUSES[g]],
            "unfavourable": [g for g in GRAHAS if houses[g] not in GOOD_HOUSES[g]],
            "moon_houses": [_house(m["sign"], r) for m in moon],
            "chandrashtamam": chandrashtamam,
            "sani": SANI_PHASE.get(houses["Saturn"]),
        })

    return {
        "date": day.isoformat(),
        "place": PLACE["city"],
        "tz": TZ,
        "vara": p["vara"],
        "sunrise": p["sunrise"],
        "next_sunrise": p["next_sunrise"],
        "tamil": p["tamil"],
        "tithi": [{"paksha": t["paksha"], "name": t["name"], "end": t["end"]} for t in p["tithi"]],
        "nakshatra": [{"name": app.NAKSHATRA_NAMES[n["index"]], "end": n["end"]} for n in p["nakshatra"]],
        "moon": moon,
        "grahas": grahas,
        "peyarchi": peyarchi,
        "rasis": rasis,
    }


# ---------------------------------------------------------------------------
# The written palan
# ---------------------------------------------------------------------------

def palan_path(day):
    return os.path.join(PALAN_DIR, day.isoformat() + ".json")


def load_palan(day):
    """The day's written palan, or None if it has not been written."""
    try:
        with open(palan_path(day), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def written_days():
    """Every date that has a palan file, newest first."""
    try:
        names = os.listdir(PALAN_DIR)
    except OSError:
        return []
    return sorted((n[:-5] for n in names if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", n)), reverse=True)


_TAMIL = re.compile(r"[஀-௿]")
_LIMITS = {"summary": (60, 420), "work": (20, 220), "money": (20, 220),
           "health": (20, 220), "family": (20, 220)}
_CS_WORDS = {"en": "chandrashtamam", "ta": "சந்திராஷ்டம"}


def check(palan, day_facts):
    """Problems with a written palan, as a list of strings; [] means fit to publish."""
    errs = []
    if not isinstance(palan, dict):
        return ["not a JSON object"]
    if palan.get("date") != day_facts["date"]:
        errs.append("date is %r, expected %r" % (palan.get("date"), day_facts["date"]))
    rasis = palan.get("rasis")
    if not isinstance(rasis, dict) or set(rasis) != set(SIGNS):
        return errs + ["rasis must have exactly the twelve keys: " + ", ".join(SIGNS)]
    by_sign = {r["sign"]: r for r in day_facts["rasis"]}
    for sign in SIGNS:
        entry = rasis[sign]
        for lang in ("en", "ta"):
            block = entry.get(lang) if isinstance(entry, dict) else None
            if not isinstance(block, dict) or set(block) != set(FIELDS):
                errs.append("%s.%s must have exactly: %s" % (sign, lang, ", ".join(FIELDS)))
                continue
            for k in FIELDS:
                v = block[k]
                lo, hi = _LIMITS[k]
                if not isinstance(v, str) or not (lo <= len(v.strip()) <= hi):
                    errs.append("%s.%s.%s must be text of %d-%d characters" % (sign, lang, k, lo, hi))
                elif lang == "ta" and len(_TAMIL.findall(v)) < len(v) * 0.4:
                    errs.append("%s.ta.%s is not written in Tamil" % (sign, k))
                elif lang == "en" and _TAMIL.search(v):
                    errs.append("%s.en.%s has Tamil script in it" % (sign, k))
            text = " ".join(str(block.get(k, "")) for k in FIELDS).lower()
            if by_sign[sign]["chandrashtamam"] and _CS_WORDS[lang] not in text:
                errs.append("%s.%s must mention chandrashtamam (%s)" % (sign, lang, _CS_WORDS[lang]))
            if not by_sign[sign]["chandrashtamam"] and _CS_WORDS[lang] in text:
                errs.append("%s.%s mentions chandrashtamam, but it is not that rasi's day" % (sign, lang))
    return errs


def feed(day):
    """The day as the page and the widget read it: the facts, with the
    written palan folded into each rasi (null where not written)."""
    f = facts(day)
    p = load_palan(day)
    ok = p is not None and not check(p, f)
    for r in f["rasis"]:
        r["palan"] = p["rasis"][r["sign"]] if ok else None
    f["written"] = ok
    return f


if __name__ == "__main__":
    # app.py prints its start-up warnings to stdout; keep stdout pure JSON.
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):
        import app  # noqa: F401
    args = sys.argv[1:]
    if args[:1] == ["facts"]:
        day = _dt.date.fromisoformat(args[1]) if len(args) > 1 else today()
        print(json.dumps(facts(day), ensure_ascii=False, indent=1))
    elif args[:1] == ["check"] and len(args) == 2:
        with open(args[1], encoding="utf-8") as fh:
            data = json.load(fh)
        problems = check(data, facts(_dt.date.fromisoformat(data.get("date", ""))))
        print("\n".join(problems) if problems else "OK")
        sys.exit(1 if problems else 0)
    else:
        print(__doc__)
        sys.exit(2)
