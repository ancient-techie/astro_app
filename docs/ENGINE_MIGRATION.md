# Kerykeion → quick_astro_engine

Branch `quick-astro-engine-migration`, cut from `main` (the repository has no
`master`). December 2026.

The app no longer uses Kerykeion or Swiss Ephemeris (`pyswisseph`). Every
planetary position, Lagna, ayanamsa, sunrise and moonrise now comes from
[quick_astro_engine](https://github.com/ancient-techie/quick_astro_engine)
v1.0.0 (JPL DE440 through Skyfield, Apache-2.0), reached only through
`astro_engine.py`.

**Verdict: feasible, and done for the ephemeris layer (phase 1).** With the
node held as it was, on a 40-chart corpus every discrete result the app shows
is unchanged: all 80 chart drawings are byte-identical, and so is every sign,
nakshatra, pada, house, navamsa, dasha lord, Sade Sati date and transit
sample. What moves is seconds of time and fractions of an arc-minute,
measured below. One deliberate change was then made on top: Rahu/Ketu use the
**mean** node, as the app's code always intended (§3) - that alone moves
Rahu/Ketu by ~1° and is measured separately in §4. The heavy
routes are faster than before. One finding carries a condition: the engine is
~6× slower than Kerykeion *per single chart*, so the app had to stop asking for
charts one instant at a time in its loops. `astro_engine.py` does that
(vectorised calls, cached tracks), and the numbers below include it.

---

## 1. Out: what the app took from Kerykeion and Swiss Ephemeris

| Touchpoint (before) | Where | Used for | Replaced by |
|---|---|---|---|
| `AstrologicalSubject(..., zodiac_type="Sidereal", sidereal_mode="LAHIRI")` | `app.build_vedic_subject`, 11 call sites in `app.py`, `rasi_palan.py`, `life_report.py` | Every chart: 7 grahas, node, Lagna | `astro_engine.build_subject` → engine `rasi_chart`, wrapped as a Kerykeion-shaped `VedicSubject` so the call sites read it unchanged |
| Point dicts `["sign"]`, `["abs_pos"]`, `["position"]`, `["retrograde"]`, `["speed"]` | ~60 reads across `app.py`, `life_report.py`, `rasi_palan.py` | Tables, charts, dasha, conjunctions, combustion | Same keys, plain Python numbers |
| `subject.first_house` | Lagna everywhere | Lagna sign and degree | Same attribute (engine `lagna`) |
| `get_rahu_data` → `mean_north_lunar_node` / `true_north_lunar_node` | Rahu/Ketu everywhere | The node | `subject.rahu`, the **mean** node (see §3) |
| `subject.julian_day`, `iso_formatted_utc_datetime` | Sade Sati, Dasha Clock seed | The birth instant | Same attributes |
| `swe.calc_ut(..., FLG_SIDEREAL|FLG_SPEED)` per frame | `_sky_frames`, `_helio_frame` (`/sky-positions`, `/sky-day.json`) | Sky simulation windows (up to 800 frames) | `astro_engine.sidereal` / `heliocentric`: one vectorised call per graha per window |
| `swe.calc_ut(SATURN)` in a scan + Newton | `_saturn_crossings` (Sade Sati, every `/generate`) | Every rasi change of Saturn over 100 years | `astro_engine.sign_changes` (vectorised scan, station rescans, cached per 50 years) |
| `swe.calc_ut(SUN/MOON)` in bisections | `panchang.py` (tithi, nakshatra, yoga, karana, Moon rasi, Tamil month) | Limb start/end times | `astro_engine.lon` on cached Hermite tracks |
| `swe.rise_trans` (default and `BIT_HINDU_RISING`) | `panchang.py` | Sunrise, sunset, moonrise, moonset | `astro_engine.next_event` (Skyfield almanac; Hindu moonrise as the ecliptic point, as Swiss Ephemeris defined it) |
| `swe.get_ayanamsa_ut` | `/sky-positions`, `panchang.py` | Lahiri ayanamsa | `astro_engine.ayanamsa` (engine's true Lahiri) |
| A full subject per sample | `/transit-positions` timeline (366 samples) | Strength-tab transit signs | `astro_engine.signs_many` (one vectorised call) |
| `SWE_LOCK` | 7 sites | Guarding Swiss Ephemeris' process-wide sidereal mode, which Kerykeion reset after each subject | Removed - the engine has no such state |
| `kerykeion<5.13`, `pyswisseph` | `requirements.txt` | — | `quick-astro-engine[ephemeris] @ git+…@v1.0.0` |

Untouched: `jyotichart` (drawing), `vargas.py`, `porutham.py`, `jathagam.py`,
`muhurtham.py`, nakshatra/dasha/combustion maths in `app.py`, every template
and page script. Response shapes of every route are unchanged.

## 2. In: `astro_engine.py`

| Function | For | Cost |
|---|---|---|
| `build_subject(...)` | One full chart | ~15 ms (Kerykeion: ~2.5 ms) |
| `sidereal(jds, bodies)` | Many instants, exact | ~30 µs per instant per graha |
| `ascendants(jds, lat, lng)`, `signs_many(times, ...)` | Lagna / all signs at many instants | same |
| `heliocentric(jds)` | The sky page's Surya view | same |
| `lon_speed(body, jd)`, `lon(...)` | Searches that bisect | ~15 µs warm; blocks built on demand and cached |
| `sign_changes(body, jd0, jd1)` | Every rasi change incl. vakri | Saturn: ~0.14 s per 100 years the first time, then free |
| `next_event(body, kind, jd, lat, lng, rising)` | Rise/set | A month per place per search, cached |
| `ayanamsa(jd)`, `julday`, `jd_from_utc`, `utc_from_jd` | Time and ayanamsa | — |

Two speed measures inside it, both checked to cost nothing visible:
interpolated IAU 2000A nutation for dense arrays (≤0.002″), IAU 2000B for
sparse ones (≤0.02″ on the node, 0 on the grahas - nutation cancels between
the ecliptic of date and the true ayanamsa).

It reads three attributes the engine's `SkyfieldBackend` keeps private
(`_ts`, `_earth`, `_targets`) to avoid loading the kernel twice. Phase 4
proposes a public batch API in the engine so this goes away.

## 3. Conventions kept, and one finding

| Choice | Value | Note |
|---|---|---|
| Ayanamsa | Lahiri (IAE), true = mean + nutation | Engine reproduces Swiss Ephemeris' Lahiri to ≤0.002″ |
| Node | **Mean** (`astro_engine.NODE`) | **Changed, on purpose.** `get_rahu_data` asked for the *mean* node first, but Kerykeion 5 leaves `mean_north_lunar_node` as `None` unless asked, so every chart before this branch silently used the true node. The owner confirmed the mean node is intended (30 Dec 2026). Effect in §4. |
| Houses | Whole sign from the Lagna | As before (the app computed houses from signs) |
| Time zones | tzdata via `zoneinfo` | Kerykeion used `pytz`. DST-skipped or doubled clock times are still refused (both libraries raise). Two side effects, both corrections: pytz stops applying DST after 2037 (charts dated after 2037 in DST zones were an hour off), and it rounds historical local-mean-time offsets to the minute (seconds off for pre-1940 births in some zones). The panchang already used `zoneinfo`, so charts and panchang now agree. |
| Before 1972 | Civil time read as UT1 | The engine's rule (GMT followed the Earth before UTC) |
| Sunrise "drik" | Upper limb, standard refraction (centre at −50′, USNO) | Swiss Ephemeris computed refraction from a default atmosphere; ~12 s earlier sunrise. Same as the engine's own panchangam. |
| Sunrise "hindu" | Disc centre, no refraction; the Moon's ecliptic point | Matches Swiss Ephemeris `BIT_HINDU_RISING` to ~1 s |

## 4. Feasibility evidence

### Positions (1,500 random charts, 1900-2100, same UTC instant)

| | Sun | Moon | Mars-Saturn | Node (true vs true) | Lagna |
|---|---|---|---|---|---|
| max \|Δ\| | 1.0″ | 16″ (2.5″ within 1850-2026) | ≤2.1″ | 59″ | ≤10″ to 2040 |

Past ~2040 the Lagna (and later the Moon) drift apart because the two
libraries forecast the Earth's rotation differently (ΔT, UT1−UTC): 33″ in
2050, 6.6′ in 2100, 4.4′ for the Moon by 2390. Neither is "right" about the
future; the engine applies the IERS values where they exist, Swiss Ephemeris
ignores UT1−UTC.

### What the app shows (40 random charts 1925-2025, 10 cities; every route)

Captured from `main` and from this branch with the same script and diffed.

| Output | Result |
|---|---|
| Chart SVGs (South + North, en + ta, D1 + D9) | **40/40 byte-identical** |
| Signs, nakshatras, padas, lords, combustion (2,000 cells) | **0 differ** |
| Lagna, navamsa Lagna, houses involved, 3-7-11 links, playground URL | **0 charts differ** |
| Degrees as shown (0.1′) | 81 of 400 differ by 0.1-0.4′: Rahu/Ketu 64, Lagna 14, Moon 2, Saturn 1 |
| Dasha lords | identical |
| Dasha boundary dates | 33 of 720 move by ±1 day (a 1″ Moon difference moves a 16-year dasha by ~2.7 h; balance Δ median 0.7 h, max 4.2 h) |
| Sade Sati / Panoti dates | **identical** |
| Life-report facts (signs, houses, dignity, navamsa…) | **identical** |
| Transit timeline, 2,190 samples | **identical** |
| `/gochar` | only Rahu/Ketu's shown arc-minutes |
| Porutham, Varga, Varga Chakra, Muhurtham, Glossary pages | byte-identical HTML |

The table above is with the true node, to isolate the ephemeris change.
Switching Rahu/Ketu to the **mean** node then moves them by 1.0° on average
(1.9° at most) against what `main` shows:

| Output (same 40 charts) | Mean node vs `main` |
|---|---|
| Rahu/Ketu sign | 1 of 40 charts |
| Rahu/Ketu nakshatra | 4 of 40 |
| Rahu/Ketu pada | 13 of 40 |
| Chart drawings | 13 of 40 chart sets redraw (mostly D9, from the pada) |
| Houses involved, 3-7-11 links, playground URL | 1 chart (the one whose Rahu changed sign) |
| Life-report facts | Rahu/Ketu fields in the charts above |
| Transit timeline | 60 of 2,190 samples show a different Rahu sign (near its ingresses) |
| Everything not about Rahu/Ketu | unchanged from the first table |

The mean node never turns direct, so Rahu and Ketu are always vakri on the
sky page too.

### Panchang (10 cities × 4 dates × both sunrise modes = 80 days)

| | median \|Δ\| | max \|Δ\| |
|---|---|---|
| Tithi, nakshatra, yoga, karana, Moon rasi, sankranti times | 1 s | 2 s |
| Sunrise / sunset, drik | 12-14 s | 24-36 s |
| Sunrise / sunset, hindu | 1 s | 15 s |
| Moonrise / moonset, drik | 12-13 s | 38 s |
| Moonrise / moonset, hindu | 0 s | 1 s |
| Rahu kalam, yamagandam, kuligai, horai | 1-6 s | 36 s |

Sunrise shown as HH:MM differs on 9 of 80 days. Muhurtham's recommended
dates are identical for both events tested.

### Speed (median ms, same machine; branch timings warm except where noted)

| Route | main (Kerykeion) | branch |
|---|---|---|
| `build_chart_context` (all of `/generate`'s maths) | 92 | 35 |
| `/generate` | 150 | 83-117 |
| `/transit-positions` (366-day timeline) | 795 | 99 |
| `/sky-positions` (720 frames + helio) | 244 | 168 |
| `/muhurtham-data` (92 days) | 1,071 | 478 |
| `/panchang-data`, first time for a place and month | 12 | 55-90 |
| `/panchang-data`, warm | 12 | ~2 |
| single-chart routes (`/varga`, `/dasha-seed.json`, …) | 2-4 | 15-18 |
| Cold process: import + first `/generate` | 1,170 + 163 | 580 + 230 |

### Deployment

* Clean install of the new `requirements.txt`: 305 MB of site-packages
  (DE440 is 115 MB of it). Vercel's limit for Python functions is 500 MB
  uncompressed. If it ever gets tight, set `QAE_EPHEMERIS` to DE440s
  (32 MB, 1849-2150) and narrow `_SKY_MIN_YEAR` / `_SKY_MAX_YEAR` to match.
* The engine needs **Python 3.11+**. Vercel's default runtime is newer; the
  local `/opt/anaconda3` interpreter must be 3.11+ too.
* The engine is installed from its git tag. Moving the tag changes numbers,
  so re-run `tools/engine_parity.py` first.

## 5. Risks

| Risk | Status |
|---|---|
| Per-chart speed (6× slower) in loops | Handled: every loop moved to vectorised or cached paths. A new loop over `build_vedic_subject` would reintroduce it - CLAUDE.md now says so. |
| First request on a cold instance pays for caches | ~0.1-0.3 s (ephemeris mmap, Saturn's 100 years, a month of rises). Import itself is twice as fast as before. |
| Reading engine internals (`_ts`, `_earth`, `_targets`) | Pinned engine version; phase 4 replaces with a public API. |
| NumPy scalars leaking into app data | Found during the migration (`np.True_` combust flags would break `jsonify`); `_point` now casts. The capture checks for any leak. |
| Users noticing seconds in sunrise or a dasha date a day off | Expected and listed above; inherent to changing ephemeris. |
| Far-future charts (after ~2040) | Lagna differs by arc-minutes from what Kerykeion gave; the engine's is the better-founded forecast. |

## 6. Plan

**Phase 1 - swap the ephemeris (this branch, done).** `astro_engine.py`;
`app.py`, `panchang.py`, `rasi_palan.py` moved over; Kerykeion and
pyswisseph removed; `tools/engine_parity.py`; CLAUDE.md updated.

**Phase 2 - prove it in production.**
1. Deploy the branch to a Vercel preview. Check the bundle size, cold-start
   time and `/sky` playback on a phone.
2. Drive the pages with Playwright as CLAUDE.md describes (no JS changed, but
   the Strength tab, Dasha Clock and sky wheel consume these numbers).
3. Run `rasi_palan.py check` for the next scheduled palan.
4. Merge to `main`.

**Phase 3 - let the engine replace hand-written astrology** (each one a
separate change, compared like phase 1):

| App code today | Engine module | Known difference to settle first |
|---|---|---|
| `vargas.py` (16 vargas) | `vargas.rules.varga_sign` | None: all 16 agree on 48,000 random longitudes (engine default BPHS = app's classical, D2 included) |
| Nakshatra/pada (`nakshatra_details`) | `sidereal.nakshatra.placement` | None expected; already used inside `VedicSubject` |
| Vimshottari (`build_dasha_table`, `build_sub_periods`, the JS twin) | `dasha.vimshottari` | Year length: app uses 365.2425 d, engine defaults to 365.25 - pass `YearLength.GREGORIAN_365_2425` |
| Dignity tables (4 copies: playground, strength panel, sky page, `jathagam.py`) | `chart.dignity` | Compare tables; the JS copies stay JS, but can be generated from one source |
| `porutham.py` (10 Tamil poruthams) | `transit.matching` | Compare all 27×27 star pairs |
| Panchang names, Tamil month/year, kalams | `panchang` | Its `panchangam()` is ~0.5 s a day; adopt names/tables, keep the app's fast search, or speed the engine up (phase 4) |
| — | `strength` (Shadbala, Ashtakavarga), `rules` (75 yogas/doshas) | New features rather than replacements |

**Phase 4 - upstream to the engine.** What `astro_engine.py` had to build
belongs in the engine: a public vectorised positions API (no private
attributes), the fast-nutation option, `sign_changes`, cached rise/set over a
range, the Hindu (ecliptic-point) moonrise, and a faster `panchangam()` built
on them.

## 7. Re-running the checks

* `tools/engine_parity.py` - in the repo; engine-only, ~1 minute.
* The main-versus-branch comparison above was a capture of every route's
  output for a fixed corpus (no real birth data), run once with Kerykeion on
  `main` and once on this branch, then diffed. It needs the old stack
  installed, so it is not part of the repository; the numbers above are its
  result.
