"""The prediction engine: what a chart promises, and when.

Two kinds of reading, kept apart on purpose:

* KARAKAM works all life. The karaka graha of a matter (Sukran for marriage)
  is judged on its own condition - its strength (sthana bala, dig bala, where
  it sits from lagna and from Chandra) and its subathuvam (the subha and papa
  grahas that join or aspect it, and its navamsa sign). That says how good
  the matter is, whatever dasha is running.
* ATHIPATHIYAM works only in dashas. The lords of the matter's houses (the
  7th for marriage, with the 2nd and 11th behind it), counted from lagna and
  from Chandra, bring it about when their dasha or bhukti runs - more surely
  when Guru's gochar falls on the house too.

Pure: no ephemeris here. app.build_prediction_input() turns a chart into the
plain data this module reads, and passes the gochar of Guru and Sani in.

The scoring of a graha (subha / papa, sthana, neecha bhanga, dig bala, the
Moon's light) is chart_playground.html's, ported line for line in its short
codes, so the engine and the Play with Chart page always agree. Everything
this module adds of its own - the navamsa subathuvam, the categories, the
verdict thresholds, the window weights - is a table at the top: change a
tradition there, not in the logic.

Every finding carries its reasons as {key, tone, terms, params}, the same
shape as muhurtham.py's, so the page writes them in either language.
"""

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
         "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
GRAHAS = ["Sun", "Mon", "Mar", "Mer", "Jup", "Ven", "Sat", "Rahu", "Ketu"]
FULL = {"Sun": "Sun", "Mon": "Moon", "Mar": "Mars", "Mer": "Mercury", "Jup": "Jupiter",
        "Ven": "Venus", "Sat": "Saturn", "Rahu": "Rahu", "Ketu": "Ketu"}

# ---------------------------------------------------------------------------
# The playground's tables (chart_playground.html, grep STANA BALA TABLES)
# ---------------------------------------------------------------------------
EXALTATION = {"Sun": "Aries", "Mon": "Taurus", "Mar": "Capricorn", "Jup": "Cancer", "Sat": "Libra",
              "Ven": "Pisces", "Mer": "Virgo", "Rahu": "Gemini", "Ketu": "Sagittarius"}
DEBILITATION = {"Sun": "Libra", "Mon": "Scorpio", "Mar": "Cancer", "Jup": "Capricorn", "Sat": "Aries",
                "Ven": "Virgo", "Mer": "Pisces", "Rahu": "Sagittarius", "Ketu": "Gemini"}
MOOLA_TRIKONA = {"Sun": "Leo", "Mon": "Taurus", "Mar": "Aries", "Jup": "Sagittarius",
                 "Sat": "Aquarius", "Ven": "Libra", "Mer": "Virgo"}
OWN_SIGN = {"Sun": ["Leo"], "Mon": ["Cancer"], "Mar": ["Aries", "Scorpio"], "Jup": ["Sagittarius", "Pisces"],
            "Sat": ["Capricorn", "Aquarius"], "Ven": ["Taurus", "Libra"], "Mer": ["Gemini", "Virgo"],
            "Rahu": ["Gemini"], "Ketu": ["Sagittarius"]}
FRIENDS = {
    "Sun": {"friends": ["Mon", "Mar", "Jup"], "enemies": ["Ven", "Sat"]},
    "Mon": {"friends": ["Sun", "Mer"], "enemies": []},
    "Mar": {"friends": ["Sun", "Mon", "Jup"], "enemies": ["Mer"]},
    "Jup": {"friends": ["Sun", "Mon", "Mar"], "enemies": ["Mer", "Ven"]},
    "Sat": {"friends": ["Mer", "Ven"], "enemies": ["Sun", "Mon", "Mar"]},
    "Ven": {"friends": ["Mer", "Sat"], "enemies": ["Sun", "Mon"]},
    "Mer": {"friends": ["Sun", "Ven"], "enemies": ["Mon"]},
}
SIGN_LORD = {"Aries": "Mar", "Taurus": "Ven", "Gemini": "Mer", "Cancer": "Mon", "Leo": "Sun",
             "Virgo": "Mer", "Libra": "Ven", "Scorpio": "Mar", "Sagittarius": "Jup",
             "Capricorn": "Sat", "Aquarius": "Sat", "Pisces": "Jup"}
DIG_BALA_HOUSE = {"Mon": 4, "Ven": 4, "Jup": 1, "Mer": 1, "Sat": 7, "Mar": 10, "Sun": 10}
PLANET_GOOD_MULT = {"Jup": 1.0, "Ven": 0.8, "Mer": 0.7}
PLANET_BAD_MULT = {"Sat": 0.70, "Mar": 0.60, "Rahu": 0.80, "Ketu": 0.30}
MOON_KENDRA_OFFSETS = [1, 4, 7, 10]
MOON_KENDRA_BENEFICIARIES = ["Mer", "Ven", "Sun", "Jup"]
MOON_KENDRA_POINTS = 30

# ---------------------------------------------------------------------------
# This engine's own tables
# ---------------------------------------------------------------------------

# Navamsa (D9) adds to a graha's SUBATHUVAM only, never to its strength.
# Good signs, best first: Dhanus, Meenam, Thulam, Rishabam, Kanni, Mithunam,
# Kadagam (as good as Chandra is bright), Simmam. Bad signs, mildest first:
# Mesham, Viruchigam, Makaram, Kumbam. The points are on the same scale as
# an aspect's (Guru's is 100), so a graha in Dhanus navamsa gains most of
# what Guru's own aspect would give.
D9_SUBATHUVAM = {
    "Sagittarius": 80, "Pisces": 70, "Libra": 60, "Taurus": 50,
    "Virgo": 40, "Gemini": 30, "Cancer": "moon", "Leo": 10,
    "Aries": -20, "Scorpio": -40, "Capricorn": -60, "Aquarius": -80,
}
D9_CANCER_FULL = 25          # Kadagam with a full Chandra; scaled down to 0 at amavasai

# A matter: its karaka grahas (judged for life) and its houses (whose lords
# bring it about in their dashas), each with a weight. Counted from lagna
# and from Chandra.
CATEGORIES = {
    "marriage": {"karaka": ["Ven"], "houses": {7: 3, 2: 1, 11: 1}},
}
FRAMES = {"lagna": 1.0, "moon": 0.75}    # Chandra lagna counts, a little less

# Marriage delay (dosham): Rahu, Ketu, Sevvai and Sani joining or aspecting
# the 2nd, 7th or 8th house, from lagna and from Chandra. Each graha on each
# house in each frame counts once, with the aspects the rest of the engine
# uses. Few of them and the 3-7-11 and dasha windows work from the start;
# the more there are, the later they begin to work.
DOSHA = {"marriage": {"grahas": ["Rahu", "Ketu", "Mar", "Sat"], "houses": [2, 7, 8]}}
# (fewest counts, level, the age before which no window is taken)
# A good graha joining or aspecting the house eases each dosha there, to a
# degree: Guru by half, Sukran, Budhan and a bright Chandra by a quarter
# each, together never more than DOSHA_EASE_MAX.
DOSHA_EASE = {"Jup": 0.5, "Ven": 0.25, "Mer": 0.25, "Mon": 0.25}
DOSHA_EASE_MAX = 0.75
# A dosha graha running the bhukti takes this much off the window's score
# for each (eased) dosha it causes; running the dasha, half of it.
DOSHA_WINDOW = 1.0
# Bands set on 800 real charts, counted after easing (see the shares below).
DOSHA_LEVELS = [(0, "none", 18), (2, "mild", 21), (3, "moderate", 24),
                (4.5, "strong", 27), (5.5, "severe", 30)]

# Verdict thresholds.
STRENGTH_GOOD = 60          # sthana: own sign and above
STRENGTH_WEAK = 20          # sthana: enemy's sign and below (neecha bhanga lifts to 35)
SUBATHUVAM_GOOD = 50
SUBATHUVAM_BAD = -50
KENDRA_KONA = {1, 4, 5, 7, 9, 10}
DUSTHANA = {6, 8, 12}

# Dasha windows: the ages to look at, and how much the dasha lord counts
# against the bhukti lord (the bhukti decides the event within a dasha).
# Guru's gochar on the house counts half a point - counted from lagna and
# Chandra with all three of his aspects, it touches about two months in
# three, so on its own it says little; Guru and Sani on the same house
# (the double transit) says more.
WINDOW_AGES = (18, 50)
MAHA_WEIGHT = 0.5
GURU_GOCHAR = 0.5
DOUBLE_GOCHAR = 1.0
STRONG_WINDOW = 4.5
MODERATE_WINDOW = 2.5


def _reason(key, tone, terms=None, **params):
    return {"key": key, "tone": tone, "terms": terms or {}, "params": params}


def _signed(n):
    """+80 / −40 / 0, with a true minus sign, for reading aloud in either language."""
    return f"+{n}" if n > 0 else f"\u2212{-n}" if n < 0 else "0"


def _si(sign):
    return SIGNS.index(sign)


def _house(si, from_si):
    return (si - from_si) % 12 + 1


# ---------------------------------------------------------------------------
# The playground's scoring, ported
# ---------------------------------------------------------------------------

def moon_brightness(moon_si, sun_si):
    dist = (moon_si - sun_si) % 12 + 1
    if dist == 1:
        return 0.0
    if dist == 7:
        return 1.0
    if 2 <= dist <= 6:
        return (dist - 1) / 6
    return (13 - dist) / 6


def moon_bad_factor(moon_si, sun_si):
    dist = (moon_si - sun_si) % 12 + 1
    if dist == 1:
        return 1.0
    if dist in (2, 12):
        return 0.35
    return 0.0


def moon_planet_good_mult(moon_si, sun_si):
    dist = (moon_si - sun_si) % 12 + 1
    if dist == 7:
        return 1.8
    if dist in (6, 8):
        return 1.2
    return moon_brightness(moon_si, sun_si)


def aspect_offsets(code, si, sun_si):
    if code in ("Rahu", "Ketu"):
        return [1]
    if code == "Mon":
        if moon_brightness(si, sun_si) <= 0:
            return [1]
        if (si - sun_si) % 12 + 1 in (6, 7, 8):
            return [1, 6, 7, 8]
        return [1, 7]
    if code == "Sat":
        return [1, 3, 7, 10]
    if code == "Jup":
        return [1, 5, 7, 9]
    if code == "Mar":
        return [1, 4, 7, 8]
    return [1, 7]


def reach(code, si, sun_si):
    """The signs a graha joins (offset 1) or aspects."""
    return [(si + off - 1) % 12 for off in aspect_offsets(code, si, sun_si)]


def sthana_bala(code, sign):
    """(score, label) - the playground's getStanaBala."""
    if sign == EXALTATION.get(code):
        return 100, "Exaltation"
    if sign == DEBILITATION.get(code):
        return 0, "Debilitation"
    if MOOLA_TRIKONA.get(code) == sign:
        return 80, "Moola Trikona"
    if sign in OWN_SIGN.get(code, []):
        return 60, "Own Sign"
    if code in ("Rahu", "Ketu") or code not in FRIENDS:
        return 30, "Neutral"
    lord = SIGN_LORD[sign]
    if {code, lord} == {"Jup", "Sat"}:
        return 30, "Neutral (Jup/Sat)"
    if lord in FRIENDS[code]["friends"]:
        return 40, "Friend's House"
    if lord in FRIENDS[code]["enemies"]:
        return 20, "Enemy House"
    return 30, "Neutral"


def neecha_bhanga(code, si, sign_to_grahas):
    deb = DEBILITATION.get(code)
    if not deb or si != _si(deb):
        return False
    deb_lord = SIGN_LORD[deb]
    for s, grahas in sign_to_grahas.items():
        if deb_lord in grahas and _house(s, si) in (1, 4, 7, 10):
            return True
    return SIGN_LORD[EXALTATION[code]] in sign_to_grahas.get(si, [])


def dig_bala(code, si, asc_si):
    best = DIG_BALA_HOUSE.get(code)
    if not best:
        return 0
    h = _house(si, asc_si)
    dist = min(abs(h - best), 12 - abs(h - best))
    return round((1 - dist / 6) * 100)


def subha_papa(signs):
    """{code: {goodness, badness, sources}} - the playground's
    computePlanetScores. `sources` names each contribution, for reasons:
    (src, "subha"|"papa", points, "conj"|"aspect", mitigated)."""
    sun_si, moon_si = signs["Sun"], signs["Mon"]
    bright = moon_brightness(moon_si, sun_si)
    bad_factor = moon_bad_factor(moon_si, sun_si)
    sign_to = {i: [] for i in range(12)}
    for code in GRAHAS:
        sign_to[signs[code]].append(code)
    kendra_pts = round(MOON_KENDRA_POINTS * bright)
    kendra_signs = {(moon_si + off - 1) % 12 for off in MOON_KENDRA_OFFSETS}

    def other_malefic_on(target_si, exclude):
        for src in ("Sat", "Mar", "Rahu", "Mon"):
            if src in exclude or (src == "Mon" and bad_factor <= 0):
                continue
            if target_si in reach(src, signs[src], sun_si):
                return True
        return False

    scores = {}
    for target in GRAHAS:
        t_si = signs[target]
        s = scores[target] = {"goodness": 0.0, "badness": 0.0, "sources": []}
        for src in GRAHAS:
            if src == target:
                continue
            src_si = signs[src]
            if t_si not in reach(src, src_si, sun_si):
                continue
            conj = src_si == t_si
            how = "conj" if conj else "aspect"
            if src == "Mar" and target == "Jup" and not conj:
                continue          # Sevvai cannot harm Guru by aspect
            if src == "Mar" and target == "Mon" and bright > 0.5:
                continue          # nor a bright Chandra at all
            if src in PLANET_GOOD_MULT:
                pts = 100 * PLANET_GOOD_MULT[src]
                s["goodness"] += pts
                s["sources"].append((src, "subha", pts, how, False))
            if src == "Mon" and bright > 0:
                pts = 100 * moon_planet_good_mult(moon_si, sun_si)
                s["goodness"] += pts
                s["sources"].append((src, "subha", pts, how, False))
            if src in ("Sat", "Mar"):
                pts = 100 if src == "Sat" else 75
                mitigated = "Ketu" in sign_to[src_si] and not other_malefic_on(src_si, ["Ketu", src])
                if mitigated:
                    pts = round(pts * 0.4)          # Ketu with them, and nothing else on them
                s["badness"] += pts
                s["sources"].append((src, "papa", pts, how, mitigated))
            if src == "Rahu" and conj:
                pts = 80 * PLANET_BAD_MULT["Rahu"]
                s["badness"] += pts
                s["sources"].append((src, "papa", pts, how, False))
            if src == "Sun" and conj:
                s["badness"] += 50
                s["sources"].append((src, "papa", 50, how, False))
            if src == "Ketu" and conj:
                pts = 40 * PLANET_BAD_MULT["Ketu"]
                s["badness"] += pts
                s["sources"].append((src, "papa", pts, how, False))
            if src == "Mon" and bad_factor > 0 and conj:
                pts = 100 * bad_factor
                s["badness"] += pts
                s["sources"].append((src, "papa", pts, how, False))
        if target == "Mon" and bright > 0:
            s["goodness"] += 100 * moon_planet_good_mult(moon_si, sun_si)
        if target == "Mon" and bad_factor > 0:
            s["badness"] += 100 * bad_factor
        if kendra_pts > 0 and target in MOON_KENDRA_BENEFICIARIES and t_si in kendra_signs:
            s["goodness"] += kendra_pts
            s["sources"].insert(0, ("Mon", "subha", kendra_pts, "kendra", False))
    for s in scores.values():
        s["wellness"] = s["goodness"] - s["badness"]
    return scores


# ---------------------------------------------------------------------------
# This engine's own judgements
# ---------------------------------------------------------------------------

def d9_points(sign, bright):
    pts = D9_SUBATHUVAM[sign]
    if pts == "moon":
        return round(D9_CANCER_FULL * bright)
    return pts


def graha_profiles(chart):
    """Everything known about each graha: where it is, how strong, how
    subha. `chart` is app.build_prediction_input()'s dict."""
    signs, d9 = chart["signs"], chart["d9"]
    asc_si, moon_si, sun_si = signs["Asc"], signs["Mon"], signs["Sun"]
    bright = moon_brightness(moon_si, sun_si)
    sign_to = {i: [] for i in range(12)}
    for code in GRAHAS:
        sign_to[signs[code]].append(code)
    sp = subha_papa(signs)
    out = {}
    for code in GRAHAS:
        si = signs[code]
        score, label = sthana_bala(code, SIGNS[si])
        nb = score == 0 and neecha_bhanga(code, si, sign_to)
        if nb:
            score, label = 35, "Debilitation (Neecha Bhanga)"
        d9_sign = SIGNS[d9[code]]
        d9_pts = d9_points(d9_sign, bright)
        out[code] = {
            "graha": code, "sign": SIGNS[si], "si": si,
            "house_lagna": _house(si, asc_si), "house_moon": _house(si, moon_si),
            "sthana": score, "sthana_label": label, "neecha_bhanga": nb,
            "dig": dig_bala(code, si, asc_si),
            "goodness": round(sp[code]["goodness"]), "badness": round(sp[code]["badness"]),
            "sources": sp[code]["sources"],
            "d9_sign": d9_sign, "d9_points": d9_pts,
            "subathuvam": round(sp[code]["wellness"] + d9_pts),
            "combust": bool(chart["combust"].get(code)), "retro": bool(chart["retro"].get(code)),
        }
    return out


def _strength_tone(p):
    if p["sthana"] >= STRENGTH_GOOD:
        return "good"
    if p["sthana"] <= STRENGTH_WEAK:
        return "bad"
    return "info"


def _subathuvam_tone(p):
    if p["subathuvam"] >= SUBATHUVAM_GOOD:
        return "good"
    if p["subathuvam"] <= SUBATHUVAM_BAD:
        return "bad"
    return "info"


def _house_tone(h):
    return "good" if h in KENDRA_KONA else "bad" if h in DUSTHANA else "info"


def _graha_reasons(p):
    """Why a graha reads as it does: strength first, then subathuvam."""
    g = {"graha": ["planet", FULL[p["graha"]]]}
    rs = [
        _reason("pr.r.sthana", _strength_tone(p), dict(g, sign=["sign", p["sign"]],
                label=["stana_label", p["sthana_label"]])),
        _reason("pr.r.house_lagna", _house_tone(p["house_lagna"]), n=p["house_lagna"]),
        _reason("pr.r.house_moon", _house_tone(p["house_moon"]), n=p["house_moon"]),
    ]
    if p["combust"]:
        rs.append(_reason("pr.r.combust", "bad"))
    if p["retro"]:
        rs.append(_reason("pr.r.retro", "info"))
    for src, kind, pts, how, mitigated in p["sources"]:
        key = {("subha", "conj"): "pr.r.subha_conj", ("subha", "aspect"): "pr.r.subha_aspect",
               ("subha", "kendra"): "pr.r.moon_kendra", ("papa", "conj"): "pr.r.papa_conj",
               ("papa", "aspect"): "pr.r.papa_aspect"}[(kind, how)]
        if mitigated:
            key = "pr.r.papa_ketu"
        rs.append(_reason(key, "good" if kind == "subha" else "bad",
                          {"src": ["planet", FULL[src]]}, pts=round(pts)))
    d9_key = "pr.r.d9_cancer" if p["d9_sign"] == "Cancer" else "pr.r.d9"
    rs.append(_reason(d9_key, "good" if p["d9_points"] > 0 else "bad" if p["d9_points"] < 0 else "info",
                      {"sign": ["sign", p["d9_sign"]]}, pts=_signed(p["d9_points"])))
    return rs


def _verdict(p):
    s, b = _strength_tone(p), _subathuvam_tone(p)
    weak_seat = p["house_lagna"] in DUSTHANA or p["combust"]
    if b == "good" and s != "bad" and not weak_seat:
        return "good"
    if b == "bad" and (s == "bad" or weak_seat):
        return "weak"
    return "mixed"


def karakam(profiles, category):
    out = []
    for code in CATEGORIES[category]["karaka"]:
        p = profiles[code]
        out.append({"graha": FULL[code], "verdict": _verdict(p),
                    "strength": p["sthana"], "strength_tone": _strength_tone(p),
                    "subathuvam": p["subathuvam"], "subathuvam_tone": _subathuvam_tone(p),
                    "dig": p["dig"], "reasons": _graha_reasons(p)})
    return out


def bhava(chart, profiles, house, frame):
    """A house, counted from lagna or from Chandra: its sign and lord, who
    sits in it, and who aspects it (subha or papa)."""
    signs = chart["signs"]
    base = signs["Asc"] if frame == "lagna" else signs["Mon"]
    si = (base + house - 1) % 12
    lord = SIGN_LORD[SIGNS[si]]
    bright = moon_brightness(signs["Mon"], signs["Sun"])
    occupants, subha, papa = [], [], []
    for code in GRAHAS:
        if signs[code] == si:
            occupants.append(FULL[code])
        elif si in reach(code, signs[code], signs["Sun"]):
            if code in ("Jup", "Ven", "Mer") or (code == "Mon" and bright > 0):
                subha.append(FULL[code])
            elif code in ("Sat", "Mar"):
                papa.append(FULL[code])
    lp = profiles[lord]
    return {"house": house, "frame": frame, "sign": SIGNS[si], "lord": FULL[lord],
            "lord_verdict": _verdict(lp), "lord_house": _house(lp["si"], base),
            "occupants": occupants, "subha": subha, "papa": papa}


def dosha(chart, category):
    """The delay grahas on the matter's dosha houses: every (graha, house,
    frame) where one joins or aspects it, the count, its level, and the
    age before which the matter is held back."""
    spec = DOSHA.get(category)
    if not spec:
        return None
    signs = chart["signs"]
    bright = moon_brightness(signs["Mon"], signs["Sun"])
    hits, by_graha = [], {}
    for frame in FRAMES:
        base = signs["Asc"] if frame == "lagna" else signs["Mon"]
        for house in spec["houses"]:
            si = (base + house - 1) % 12
            easers = [c for c in DOSHA_EASE
                      if si in reach(c, signs[c], signs["Sun"]) and (c != "Mon" or bright > 0)]
            ease = min(DOSHA_EASE_MAX, sum(DOSHA_EASE[c] for c in easers))
            for code in spec["grahas"]:
                if signs[code] == si:
                    how = "joins"
                elif si in reach(code, signs[code], signs["Sun"]):
                    how = "aspects"
                else:
                    continue
                weight = round(1 - ease, 2)
                hits.append({"graha": FULL[code], "house": house, "frame": frame, "how": how,
                             "eased_by": [FULL[c] for c in easers], "weight": weight})
                by_graha[code] = by_graha.get(code, 0) + weight
    n = round(sum(h["weight"] for h in hits), 2)
    _, level, age = [lv for lv in DOSHA_LEVELS if n >= lv[0]][-1]
    return {"count": n, "raw": len(hits), "max": 2 * len(spec["houses"]) * len(spec["grahas"]),
            "level": level, "from_age": age, "hits": hits,
            "by_graha": {FULL[c]: round(v, 2) for c, v in by_graha.items()}}


def _roles(chart, category):
    """{code: [(house, frame, weight)]} - which grahas own the matter's
    houses, from lagna and from Chandra."""
    signs = chart["signs"]
    roles = {}
    for frame, fw in FRAMES.items():
        base = signs["Asc"] if frame == "lagna" else signs["Mon"]
        for house, hw in CATEGORIES[category]["houses"].items():
            lord = SIGN_LORD[SIGNS[(base + house - 1) % 12]]
            roles.setdefault(lord, []).append((house, frame, hw * fw))
    return roles


# Can a dasha or bhukti lord give the matter? Its own verdict (good 2,
# mixed 1, weak 0), +1 if it owns one of the matter's houses (athipathiyam),
# +1 if it is linked to the karaka (is it, joins it, aspects it or is
# aspected by it) - unless the karaka itself is weak, when the link adds
# nothing. 3 or more: it can; 2: partly; less: it is too weak to.
LORD_VERDICT_POINTS = {"good": 2, "mixed": 1, "weak": 0}
LORD_CAN, LORD_PARTLY = 3, 2


def lord_capability(chart, profiles, category):
    """{full name: {verdict, owns [{house, frame}], karaka {graha, link}, can}}
    for all nine grahas, so any period's lords can be judged."""
    signs = chart["signs"]
    roles = _roles(chart, category)
    out = {}
    for code in GRAHAS:
        p = profiles[code]
        verdict = _verdict(p)
        pts = LORD_VERDICT_POINTS[verdict]
        owns = [{"house": h, "frame": f} for h, f, _ in roles.get(code, [])]
        if code in ("Rahu", "Ketu"):
            # Rahu and Ketu own no house: they act for the house they sit in
            # and for the houses their sign lord rules, as the 3-7-11 box
            # already counts them.
            for frame in FRAMES:
                base = signs["Asc"] if frame == "lagna" else signs["Mon"]
                h = _house(signs[code], base)
                if h in CATEGORIES[category]["houses"]:
                    owns.append({"house": h, "frame": frame, "via": "sits"})
            owns += [{"house": h, "frame": f, "via": "dispositor"}
                     for h, f, _ in roles.get(SIGN_LORD[SIGNS[signs[code]]], [])]
            owns = list({(o["house"], o["frame"]): o for o in reversed(owns)}.values())[::-1]
        pts += 1 if owns else 0
        link = None
        for k in CATEGORIES[category]["karaka"]:
            if code == k:
                link = "is"
            elif signs[code] == signs[k]:
                link = "joins"
            elif signs[k] in reach(code, signs[code], signs["Sun"]):
                link = "aspects"
            elif signs[code] in reach(k, signs[k], signs["Sun"]):
                link = "aspected"
            if link:
                kg = FULL[k]
                if _verdict(profiles[k]) != "weak":
                    pts += 1
                break
        out[FULL[code]] = {
            "verdict": verdict, "owns": owns,
            "karaka": {"graha": kg, "link": link} if link else None,
            "points": pts,
            "can": "yes" if pts >= LORD_CAN else "partly" if pts >= LORD_PARTLY else "no",
        }
    return out


def _gochar_support(chart, category, start, end, gochar):
    """The first month inside [start, end) when Guru joins or aspects the
    main house (from lagna or Chandra), and the first when Sani does too."""
    signs = chart["signs"]
    main = max(CATEGORIES[category]["houses"], key=CATEGORIES[category]["houses"].get)
    targets = {(signs["Asc"] + main - 1) % 12, (signs["Mon"] + main - 1) % 12}
    guru = double = None
    for month, jup_si, sat_si in gochar:
        if month < start or month >= end:
            continue
        by_guru = targets & {(jup_si + o - 1) % 12 for o in (1, 5, 7, 9)}
        by_sani = targets & {(sat_si + o - 1) % 12 for o in (1, 3, 7, 10)}
        if by_guru and guru is None:
            guru = month
        # The double transit: Guru and Sani on the same house, not one each.
        if by_guru & by_sani and double is None:
            double = month
        if guru and double:
            break
    return guru, double


def _at_age(birth, age):
    y = int(birth[:4]) + age
    md = birth[4:]
    return f"{y:04d}{'-02-28' if md == '-02-29' else md}"


def athipathiyam(chart, profiles, category, periods, gochar, birth, open_age=None, dosha_by=None):
    """Dasha windows: every bhukti in WINDOW_AGES whose bhukti lord (or,
    counting less, dasha lord) owns one of the matter's houses. Those that
    end before `open_age` (the dosha's) are kept but marked held back; one
    running across it counts from that birthday. A dosha graha running the
    bhukti (or, half as much, the dasha) weakens the window: `dosha_by` is
    {full name: eased dosha count}."""
    dosha_by = dosha_by or {}
    roles = _roles(chart, category)
    lo, hi = (_at_age(birth, a) for a in WINDOW_AGES)
    opens = max(lo, _at_age(birth, open_age)) if open_age else lo
    windows = []
    for per in periods:
        if per["end"] <= lo or per["start"] >= hi:
            continue
        maha, antar = per["maha"], per["antar"]
        w = sum(r[2] for r in roles.get(antar, [])) + MAHA_WEIGHT * sum(r[2] for r in roles.get(maha, []))
        if not roles.get(antar) and not roles.get(maha):
            continue
        dl = [{"graha": FULL[g], "level": lvl, "weight": dosha_by[FULL[g]]}
              for g, lvl in dict.fromkeys(((antar, "antar"), (maha, "maha")))
              if dosha_by.get(FULL[g])]
        if maha == antar:
            dl = dl[:1]
        penalty = sum(DOSHA_WINDOW * d["weight"] * (1 if d["level"] == "antar" else 0.5) for d in dl)
        # A bhukti already running at the youngest age counts from that
        # birthday, not from its own start years before.
        start = max(per["start"], lo)
        held = per["end"] <= opens
        if not held:
            start = max(start, opens)
        guru, double = _gochar_support(chart, category, start, per["end"], gochar)
        w += (GURU_GOCHAR if guru else 0) + (DOUBLE_GOCHAR if double else 0) - penalty
        lord = antar if roles.get(antar) else maha
        windows.append({
            "maha": FULL[maha], "antar": FULL[antar], "start": start, "end": per["end"],
            "score": round(w, 2),
            "strength": "strong" if w >= STRONG_WINDOW else "moderate" if w >= MODERATE_WINDOW else "mild",
            "roles": [{"graha": FULL[g], "house": h, "frame": f}
                      for g in dict.fromkeys((antar, maha)) for h, f, _ in roles.get(g, [])],
            "lord_verdict": _verdict(profiles[lord]),
            "guru_from": guru, "double_from": double, "held": held,
            "dosha_lords": dl, "dosha_penalty": round(penalty, 2),
        })
    return windows


def predict(chart, category, periods, gochar, birth):
    """The whole reading of one matter. `periods` are the bhuktis
    ({maha, antar, start, end}, ISO dates, codes), `gochar` is
    [(month ISO, Guru sign index, Sani sign index)], `birth` an ISO date.

    Read from birth, never from today: the chart says when the matter can
    happen, whoever is looking and whatever has happened already, so every
    window is given in order, and the earliest ones are named."""
    profiles = graha_profiles(chart)
    main = max(CATEGORIES[category]["houses"], key=CATEGORIES[category]["houses"].get)
    d = dosha(chart, category)
    if d:
        d["from_date"] = _at_age(birth, d["from_age"])
    windows = athipathiyam(chart, profiles, category, periods, gochar, birth,
                           d and d["from_age"], d and d["by_graha"])
    first = next((i for i, w in enumerate(windows) if not w["held"]), None)
    first_strong = next((i for i, w in enumerate(windows) if not w["held"] and w["strength"] == "strong"), None)
    return {
        "category": category,
        "karakam": karakam(profiles, category),
        "bhava": [bhava(chart, profiles, main, f) for f in FRAMES],
        "dosha": d,
        "lords": lord_capability(chart, profiles, category),
        "windows": windows,
        "first": first,
        "first_strong": first_strong,
        "ages": list(WINDOW_AGES),
    }
