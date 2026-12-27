"""Life report: one written reading of a whole chart - self, health, love,
marriage, career, money and fame - shown in the results page's Life tab.

Two halves, kept apart the way rasi_palan.py keeps them:

- `facts(form)` is the chart, worked out by the app's own code: lagna,
  every graha's house, lordship, aspects, dignity and navamsa, the
  Jathagam checks, the dasha run and Sade Sati. It is what a report is
  written from - by hand today, by an API call later - and it is all the
  writer is meant to use. (The Strength tab's bala is computed in the
  browser, so it is not in here; a writer who quotes it reads it off the
  page.)
- The report is prose, written once per chart (LIFE_REPORT.md says how).
  `check()` is the gate it must pass before it is stored or shown.

Reports live in the database (db.LifeReport), found by the birth details
with a little give in the place (see `find`). A report reaches it through
the LIFE_REPORT_IMPORT setting (`import_from_env`), never as a file in the
repository: it is a reading of a real person's birth. Files in
life_reports/ (git-ignored) still seed a local database.

    python life_report.py facts 1990-05-12 10:30 19.0760 72.8777 Asia/Kolkata
    python life_report.py check life_reports/<file>.json
"""

import json
import logging
import os
import re
import sys

SECTIONS = ["self", "health", "love", "marriage", "career", "money", "fame"]
LANGS = ["en", "ta"]

REPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "life_reports")

# How far apart two places may be and still be one birth: 0.25 deg is about
# 28 km, so a geocoder's point for the town and one for its district both
# match. It moves the lagna by one minute of clock time at most - the same
# chart. (0.1 was too tight: a town picked in the place search missed its report.)
PLACE_TOLERANCE = 0.25

_LIMITS = {"summary": (150, 1200), "para": (80, 1000), "basis": (20, 600)}
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The chart, as the app computes it
# ---------------------------------------------------------------------------

def facts(form):
    """Everything a life report is written from, for one set of birth details
    (the same dict the birth form posts: date, time, lat, lng, tz, city)."""
    import datetime as _dt
    import app as A
    import jathagam

    year, month, day = (int(x) for x in form["date"].split("-"))
    hour, minute = (int(x) for x in form["time"].split(":"))
    subject = A.build_vedic_subject(
        name="Chart", year=year, month=month, day=day, hour=hour, minute=minute,
        lat=float(form["lat"]), lng=float(form["lng"]), tz_str=form["tz"],
        city=form.get("city") or "Unknown")

    star = {r["planet"]: r for r in A.build_star_table(subject)}
    houses = A.build_dasha_house_map(subject, subject.first_house["sign"])
    d9 = A.build_navamsa_positions(subject)
    positions, ascendant = A.chart_positions(subject)
    full = A.SIGN_NAME_FULL   # "Lib" -> "Libra", Sagittarius spelled right

    grahas = {}
    for g in jathagam.GRAHAS:
        row = star.get(g, {})
        h = houses.get(g, {})
        attr = {"Rahu": "true_node"}.get(g, g.lower())
        body = getattr(subject, attr, None) if g != "Ketu" else None
        entry = {
            "sign": row.get("sign"), "degree": row.get("degree"),
            "nakshatra": row.get("nakshatra"), "pada": row.get("pada"),
            "house": h.get("placement"),
            "navamsa": full.get(d9.get(g), d9.get(g)),
            "vargottama": positions.get(g) == d9.get(g),
            "combust": bool(row.get("combust")),
        }
        if g not in ("Rahu", "Ketu"):
            entry.update(lord_of=h.get("lordship", []), aspects=h.get("aspects", []),
                         dignity=jathagam.dignity(g, positions[g]),
                         retrograde=bool(body and body.get("retrograde")))
        else:
            entry["retrograde"] = True
            entry["connections"] = h.get("connections", [])
        grahas[g] = entry

    birth = _dt.datetime(year, month, day, hour, minute)
    dashas = A.build_dasha_table(subject, birth)
    bhuktis = {}
    for row in dashas:
        start = _dt.datetime.strptime(row["start"], "%Y-%m-%d")
        bhuktis[row["lord"]] = [
            {"lord": b["antar"], "start": b["start"].strftime("%Y-%m-%d"),
             "end": b["end"].strftime("%Y-%m-%d")}
            for b in A.build_antardashas(row["lord"], start, row["years_exact"])]

    sade = A.build_sade_sati(subject, form["tz"])
    return {
        "birth": {k: form.get(k) for k in ("date", "time", "lat", "lng", "tz", "city")},
        "lagna": {"sign": star["Ascendant (Lagna)"]["sign"], "degree": star["Ascendant (Lagna)"]["degree"],
                  "nakshatra": star["Ascendant (Lagna)"]["nakshatra"], "pada": star["Ascendant (Lagna)"]["pada"],
                  "navamsa": full.get(d9["Ascendant"], d9["Ascendant"])},
        "grahas": grahas,
        "conjunctions": A.build_sign_conjunctions(subject),
        "jathagam": jathagam.analyse(positions, ascendant),
        "marriage_links": A.build_marriage_links(subject, houses),
        "dashas": [{"lord": r["lord"], "start": r["start"], "end": r["end"]} for r in dashas],
        "bhuktis": bhuktis,
        "sade_sati": [{"start": c["start"], "end": c["end"], "start_age": c.get("start_age"),
                       "end_age": c.get("end_age")} for c in sade["cycles"]],
    }


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------

def check(report):
    """Problems with a written report, as a list of strings; [] means fit to
    store and show."""
    errs = []
    if not isinstance(report, dict):
        return ["not a JSON object"]
    birth = report.get("birth")
    if not isinstance(birth, dict):
        errs.append("birth must hold date, time, lat, lng, tz")
    else:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(birth.get("date", ""))):
            errs.append("birth.date must be YYYY-MM-DD")
        if not re.fullmatch(r"\d{2}:\d{2}", str(birth.get("time", ""))):
            errs.append("birth.time must be HH:MM")
        for k in ("lat", "lng"):
            try:
                float(birth.get(k))
            except (TypeError, ValueError):
                errs.append("birth.%s must be a number" % k)
        if not birth.get("tz"):
            errs.append("birth.tz is missing")
    for lang in LANGS:
        block = report.get(lang)
        if not isinstance(block, dict):
            errs.append("%s is missing" % lang)
            continue
        texts = []
        summary = block.get("summary")
        if not isinstance(summary, str) or not _fits(summary, "summary"):
            errs.append("%s.summary must be text of %d-%d characters" % ((lang,) + _LIMITS["summary"]))
        else:
            texts.append(("summary", summary))
        sections = block.get("sections")
        if not isinstance(sections, dict) or set(sections) != set(SECTIONS):
            errs.append("%s.sections must have exactly: %s" % (lang, ", ".join(SECTIONS)))
            continue
        for key in SECTIONS:
            sec = sections[key]
            paras = sec.get("paras") if isinstance(sec, dict) else None
            if not isinstance(paras, list) or not 1 <= len(paras) <= 4:
                errs.append("%s.%s.paras must be a list of 1-4 paragraphs" % (lang, key))
                continue
            for i, p in enumerate(paras):
                if not isinstance(p, str) or not _fits(p, "para"):
                    errs.append("%s.%s.paras[%d] must be text of %d-%d characters"
                                % ((lang, key, i) + _LIMITS["para"]))
                else:
                    texts.append(("%s.paras[%d]" % (key, i), p))
            basis = sec.get("basis")
            if not isinstance(basis, str) or not _fits(basis, "basis"):
                errs.append("%s.%s.basis must be text of %d-%d characters" % ((lang, key) + _LIMITS["basis"]))
            else:
                texts.append(("%s.basis" % key, basis))
        for where, text in texts:
            if lang == "ta" and len(_TAMIL.findall(text)) < len(text) * 0.4:
                errs.append("ta.%s is not written in Tamil" % where)
            elif lang == "en" and _TAMIL.search(text):
                errs.append("en.%s has Tamil script in it" % where)
    return errs


# ---------------------------------------------------------------------------
# The dasha report (the Dasa tab): a reading of each Maha Dasha
# ---------------------------------------------------------------------------
#   {"kind": "dasha", "birth": {...}, "written": "...",
#    "periods": [{"lord": "Saturn", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD",
#                 "en": {"theme": "...", "paras": ["..."],
#                        "highlights": [{"lord": "Venus", "note": "..."}], "basis": "..."},
#                 "ta": {same, in Tamil}}, ...]}
# Periods follow the chart's own dasha table, in order; a highlight is one
# bhukti worth naming, its dates written into the note.

GRAHAS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
_DASHA_LIMITS = {"theme": (20, 200), "para": (80, 1000), "note": (40, 400), "basis": (20, 600)}


def _lang_ok(text, lang):
    if lang == "ta":
        return len(_TAMIL.findall(text)) >= len(text) * 0.4
    return not _TAMIL.search(text)


def check_dasha(report):
    """Problems with a dasha report, as a list of strings; [] means fit."""
    errs = []
    if not isinstance(report, dict) or report.get("kind") != "dasha":
        return ['not a dasha report (kind must be "dasha")']
    birth = report.get("birth")
    if not isinstance(birth, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(birth.get("date", ""))) \
            or not re.fullmatch(r"\d{2}:\d{2}", str(birth.get("time", ""))) or not birth.get("tz"):
        errs.append("birth must hold date, time, lat, lng, tz")
    periods = report.get("periods")
    if not isinstance(periods, list) or not 1 <= len(periods) <= 9:
        return errs + ["periods must be a list of 1-9 Maha Dashas"]
    fit = lambda t, k: isinstance(t, str) and _DASHA_LIMITS[k][0] <= len(t.strip()) <= _DASHA_LIMITS[k][1]
    for i, p in enumerate(periods):
        where = "periods[%d]" % i
        if p.get("lord") not in GRAHAS:
            errs.append(where + ".lord must be a graha")
        for k in ("start", "end"):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(p.get(k, ""))):
                errs.append("%s.%s must be YYYY-MM-DD" % (where, k))
        for lang in LANGS:
            b = p.get(lang)
            if not isinstance(b, dict):
                errs.append("%s.%s is missing" % (where, lang))
                continue
            texts = []
            for k in ("theme", "basis"):
                if not fit(b.get(k), k):
                    errs.append("%s.%s.%s must be %d-%d characters" % ((where, lang, k) + _DASHA_LIMITS[k]))
                else:
                    texts.append(b[k])
            paras = b.get("paras")
            if not isinstance(paras, list) or not 1 <= len(paras) <= 3 or not all(fit(x, "para") for x in paras):
                errs.append("%s.%s.paras must be 1-3 paragraphs of %d-%d characters" % ((where, lang) + _DASHA_LIMITS["para"]))
            else:
                texts += paras
            hl = b.get("highlights", [])
            if not isinstance(hl, list) or len(hl) > 4:
                errs.append("%s.%s.highlights must be a list of at most 4" % (where, lang))
            else:
                for h in hl:
                    if not isinstance(h, dict) or h.get("lord") not in GRAHAS or not fit(h.get("note"), "note"):
                        errs.append("%s.%s.highlights: each needs a graha lord and a note of %d-%d characters"
                                    % ((where, lang) + _DASHA_LIMITS["note"]))
                        break
                    texts.append(h["note"])
            if not all(_lang_ok(t, lang) for t in texts):
                errs.append("%s.%s is not all in %s" % (where, lang, "Tamil" if lang == "ta" else "English"))
    return errs


def find_dasha(form):
    """The dasha report for these birth details, or None. Never raises."""
    try:
        import db
        return db.find_life_report(form, PLACE_TOLERANCE, db.DashaReport)
    except Exception:   # noqa: BLE001
        _log.exception("dasha report lookup failed")
        return None


def _fits(text, kind):
    lo, hi = _LIMITS[kind]
    return lo <= len(text.strip()) <= hi


# ---------------------------------------------------------------------------
# Finding a chart's report
# ---------------------------------------------------------------------------

def _files():
    if not os.path.isdir(REPORT_DIR):
        return []
    out = []
    for name in sorted(os.listdir(REPORT_DIR)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(REPORT_DIR, name), encoding="utf-8") as fh:
                report = json.load(fh)
        except (OSError, ValueError) as exc:
            _log.warning("life report %s unreadable: %s", name, exc)
            continue
        problems = check(report)
        if problems:
            _log.warning("life report %s fails check: %s", name, "; ".join(problems[:3]))
            continue
        out.append(report)
    return out


def same_birth(birth, form):
    """One birth: the same date and clock time, a place within PLACE_TOLERANCE."""
    try:
        return (birth["date"] == form["date"] and birth["time"] == form["time"]
                and abs(float(birth["lat"]) - float(form["lat"])) <= PLACE_TOLERANCE
                and abs(float(birth["lng"]) - float(form["lng"])) <= PLACE_TOLERANCE)
    except (KeyError, TypeError, ValueError):
        return False


def find(form):
    """The written report for these birth details, or None. The database
    first; the shipped files if it has none or cannot be reached. Never raises - a chart
    must render whatever the report store is doing."""
    try:
        import db
        found = db.find_life_report(form, PLACE_TOLERANCE)
        if found:
            return found
    except Exception:   # noqa: BLE001 - any database failure
        _log.exception("life report lookup failed; reading the shipped files")
    # Not in the database (or no database): the shipped files too, so a
    # seed that never ran cannot hide a report that ships with the code.
    for report in _files():
        if same_birth(report["birth"], form):
            return report
    return None


def seed():
    """Copy the shipped reports into the database: insert one that is not
    there, refresh one the files wrote earlier if its text has changed, and
    leave alone any row that came from somewhere else. Then one row per
    birth, however many instances seeded at once."""
    import db
    for report in _files():
        db.save_life_report(report, source="seed", replace_source="seed")
    db.dedupe_life_reports()


def import_from_env(value):
    """Reports handed over in the LIFE_REPORT_IMPORT setting - base64 of
    gzipped JSON, one report or a list - stored as source "import". This is
    how a report reaches the database without a file in the repository: a
    report is someone's reading of their own birth. Returns (stored, refused)."""
    import base64
    import gzip
    import db
    reports = json.loads(gzip.decompress(base64.b64decode(value)).decode("utf-8"))
    if isinstance(reports, dict):
        reports = [reports]
    stored = refused = 0
    for report in reports:
        # A dasha report says so ("kind": "dasha"); anything else is a life report.
        dasha = isinstance(report, dict) and report.get("kind") == "dasha"
        problems = check_dasha(report) if dasha else check(report)
        if problems:
            _log.warning("LIFE_REPORT_IMPORT: a report fails check: %s", "; ".join(problems[:3]))
            refused += 1
            continue
        model = db.DashaReport if dasha else db.LifeReport
        if db.save_life_report(report, source="import", replace_source="import", model=model):
            stored += 1
    db.dedupe_life_reports()
    db.dedupe_life_reports(db.DashaReport)
    return stored, refused


if __name__ == "__main__":
    import contextlib
    args = sys.argv[1:]
    if args[:1] == ["facts"] and len(args) >= 6:
        with contextlib.redirect_stdout(sys.stderr):
            import app  # noqa: F401 - start-up chatter off stdout
        form = dict(zip(("date", "time", "lat", "lng", "tz"), args[1:6]), city=" ".join(args[6:]) or None)
        print(json.dumps(facts(form), ensure_ascii=False, indent=1, default=str))
    elif args[:1] == ["check"] and len(args) == 2:
        with open(args[1], encoding="utf-8") as fh:
            data = json.load(fh)
            problems = check_dasha(data) if isinstance(data, dict) and data.get("kind") == "dasha" else check(data)
        print("\n".join(problems) if problems else "OK")
        sys.exit(1 if problems else 0)
    else:
        print(__doc__)
        sys.exit(2)
