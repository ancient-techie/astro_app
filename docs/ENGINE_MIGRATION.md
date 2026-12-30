# Kerykeion → quick_astro_engine

Branch `quick-astro-engine-migration`, cut from `main` (the repository has no
`master`). December 2026.

The app no longer uses Kerykeion or Swiss Ephemeris (`pyswisseph`). Every
planetary position, Lagna, ayanamsa, sunrise and moonrise now comes from
[quick_astro_engine](https://github.com/ancient-techie/quick_astro_engine)
(JPL DE440 through Skyfield, Apache-2.0), reached only through
`astro_engine.py` - and so do the nakshatra, varga, Vimshottari, dignity and
panchang tables the app used to keep its own copies of (phase 3). The speed-
ups the app first built for itself now live in the engine (phase 4, engine
branch `batch-api`), and the app is pinned to that branch's commit until it
is tagged.

| Phase | Status |
|---|---|
| 1. Swap the ephemeris | Done (app branch `quick-astro-engine-migration`) |
| 2. Prove it in production | Done: merged to `main` and live (30 Dec 2026); previous `main` kept as `backup/main-before-engine-migration-2026-12-30` |
| 3. Engine tables and rules replace the app's copies | Done, except porutham (rules differ; owner decision, §6) |
| 4. Speed-ups moved into the engine | Done (engine branch `batch-api`, 1,389 tests); needs merge + tag `v1.1.0`, then repin |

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
| `swe.calc_ut(SATURN)` in a scan + Newton | `_saturn_crossings` (Sade Sati, every `/generate`) | Every rasi change of Saturn over 100 years | `astro_engine.sign_changes` → the engine's `find_ingresses`, cached per 50 years |
| `swe.calc_ut(SUN/MOON)` in bisections | `panchang.py` (tithi, nakshatra, yoga, karana, Moon rasi, Tamil month) | Limb start/end times | `astro_engine.lon` on cached Hermite tracks |
| `swe.rise_trans` (default and `BIT_HINDU_RISING`) | `panchang.py` | Sunrise, sunset, moonrise, moonset | `astro_engine.next_event` → the engine's `sun_events` / `moon_events` (Hindu moonrise as the Moon's ecliptic point) |
| `swe.get_ayanamsa_ut` | `/sky-positions`, `panchang.py` | Lahiri ayanamsa | `astro_engine.ayanamsa` (engine's true Lahiri) |
| A full subject per sample | `/transit-positions` timeline (366 samples) | Strength-tab transit signs | `astro_engine.signs_many` (one vectorised call) |
| `SWE_LOCK` | 7 sites | Guarding Swiss Ephemeris' process-wide sidereal mode, which Kerykeion reset after each subject | Removed - the engine has no such state |
| `kerykeion<5.13`, `pyswisseph` | `requirements.txt` | — | `quick-astro-engine[ephemeris] @ https://github.com/…/archive/<batch-api commit>.tar.gz` (the tag's archive once `v1.1.0` is released) |

Untouched: `jyotichart` (drawing), `porutham.py`, `muhurtham.py`, the
combustion orbs, every template and page script except the dasha constants
the results page's JS now receives from the server. Response shapes of every
route are unchanged. (`vargas.py`, `jathagam.py` and the nakshatra/dasha
code in `app.py` now take the engine's rules - phase 3.)

## 2. In: `astro_engine.py`

| Function | For | From the engine | Cost |
|---|---|---|---|
| `build_subject(...)` | One full chart | `chart.rasi.rasi_chart` | ~15 ms (Kerykeion: ~2.5 ms) |
| `sidereal(jds, bodies)` | Many instants | `chart.batch.sidereal_positions` | one call per graha; a 720-frame window ~70 ms |
| `ascendants`, `signs_many`, `heliocentric` | Lagna / signs / Surya view at many instants | `chart.batch` | same |
| `lon_speed(body, jd)`, `lon(...)` | Searches that bisect (panchang limbs, palan) | Hermite tracks over `sidereal` (app-level cache) | ~15 µs warm |
| `sign_changes(body, jd0, jd1)` | Every rasi change incl. vakri | `transit.search.find_ingresses`, cached by 50 years | Saturn's 100 years ~0.7 s the first time, then free |
| `next_event(...)` | Sun/Moon rise and set | backend `sun_events` / `moon_events`, cached by month and place | a month per search |
| `nakshatra`, `varga_sign_index`, `vimshottari`, `sub_lords`, `dignity_tables`, the name tables | Phase 3 | `sidereal.nakshatra`, `vargas.rules`, `dasha`, `chart.dignity_tables`, `panchang.names` | — |

The app no longer imports Skyfield or reads any private engine field.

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

### Speed (median ms, same machine, after phase 4)

| Route | main (Kerykeion) | branch |
|---|---|---|
| `build_chart_context` (all of `/generate`'s maths) | 92 | 20 |
| `/generate` | 150 | 80 |
| `/transit-positions` (366-day timeline) | 795 | 57 |
| `/sky-positions` (720 frames + helio) | 244 | 100 |
| `/muhurtham-data` (92 days) | 1,071 | 495 |
| `/download-pdf` | 286 | 208 |
| `/panchang-data`, first time for a place and month | 12 | ~70 |
| `/panchang-data`, warm | 12 | ~2 |
| single-chart routes (`/varga`, `/dasha-seed.json`, `/muhurtham` …) | 2-4 | 13-16 |
| `rasi_palan.facts` (warm) | 28 | 13 |
| Cold process: import + first `/generate` | 1,170 + 163 | 630 + 720 |

### Deployment

* Clean install of the new `requirements.txt`: 305 MB of site-packages
  (DE440 is 115 MB of it). Vercel's limit for Python functions is 500 MB
  uncompressed. If it ever gets tight, set `QAE_EPHEMERIS` to DE440s
  (32 MB, 1849-2150) and narrow `_SKY_MIN_YEAR` / `_SKY_MAX_YEAR` to match.
* The engine needs **Python 3.11+**. Vercel's default runtime is newer; the
  local `/opt/anaconda3` interpreter must be 3.11+ too.
* The engine is installed from GitHub's archive of an exact commit (a tag's
  archive once `batch-api` is released), **not** with `git+`: its repository
  uses SHA-256 object IDs and the git fetch run by Vercel's installer (uv)
  speaks only SHA-1, so every `git+` build failed with "mismatched
  algorithms". Python is pinned to 3.12 in `.python-version`. Moving the pin changes numbers, so re-run
  `tools/engine_parity.py` first. A clean install from the pin measured 308 MB.

## 5. Risks

| Risk | Status |
|---|---|
| Per-chart speed (6× slower) in loops | Handled: every loop moved to vectorised or cached paths. A new loop over `build_vedic_subject` would reintroduce it - CLAUDE.md now says so. |
| First request on a cold instance pays for caches | First `/generate` ~0.7 s (Saturn's century from the engine's exact search, then cached), import 0.6 s: 1.35 s in all, the same as `main` (1.33 s). |
| Reading engine internals | Gone: phase 4 gave the engine a public batch API. |
| Pinned to an unmerged engine branch | The app pins `batch-api`'s exact commit; merge it, tag `v1.1.0`, repin the tag (and re-run `tools/engine_parity.py`). |
| NumPy scalars leaking into app data | Found during the migration (`np.True_` combust flags would break `jsonify`); `_point` now casts. The capture checks for any leak. |
| Users noticing seconds in sunrise or a dasha date a day off | Expected and listed above; inherent to changing ephemeris. |
| Far-future charts (after ~2040) | Lagna differs by arc-minutes from what Kerykeion gave; the engine's is the better-founded forecast. |

## 6. Plan

**Phase 1 - swap the ephemeris (this branch, done).** `astro_engine.py`;
`app.py`, `panchang.py`, `rasi_palan.py` moved over; Kerykeion and
pyswisseph removed; `tools/engine_parity.py`; CLAUDE.md updated.

**Phase 2 - prove it in production (done).**

Every preview built from this branch failed until the engine was installed
from GitHub's archive instead of `git+` (§4, Deployment). The preview of
commit `1430562` then built on Python 3.12 at 281.6 MB (Vercel "optimizes"
bundles above its standard size; it ran without error). Checked there:

| Check | Result |
|---|---|
| 38 requests over every route (3 charts incl. a 2031 London one, PDF, gochar, D9/D60, Varga Chakra, transit timeline, two sky windows, snapshot, two panchang days, two muhurtham searches, porutham full and quick, dasha seed, sky day, palan feed) | All 200. Every engine answer **byte-identical** to the same request run locally in a fresh Python 3.12 install of the pinned requirements |
| Home page | Identical apart from Vercel's own preview feedback script |
| Results page, all seven tabs, English and Tamil, at 369 px | No JS errors, no raw i18n keys, nothing scrolls sideways; charts draw |
| Strength tab | Dasha-row tap narrows the slider to the period; the breadcrumb walks dasa > bhukti > antara |
| Dasha Clock | Ticks, scrubs, scope list in Tamil |
| `/sky` | All nine grahas move and stop on pause; Sun, Chandra, Sevvai have no vakri path and Rahu/Ketu no margi one; toggles, jumps, reverse, Tamil, 369 px |
| Muhurtham, Varga Chakra, Porutham (full), Panchangam, Rasi Palan, Glossary, Playground | Work; no errors |
| Runtime logs | No errors or warnings; app import ~10 s on a cold instance, as on production |

Found on the preview **and the same on production (`main`)**, so not from
this migration: `/generate` takes ~5 s and the database routes 2-4 s (the
shared Postgres); the Tamil PDF prints in English on Vercel because
`chart_pdf.TAMIL_FONT_CANDIDATES` lists only system font paths and Vercel
has none; the palan page shows a tithi end one minute before the home card
(one truncates, the other rounds). Preview deployments share production's
database (`ASTRO_*` settings target both).

Merged to `main` on 30 Dec 2026 (merge `6742dc8`); the `main` before it is
kept as the branch `backup/main-before-engine-migration-2026-12-30`
(`8e71b63`), and its Vercel deployment stays available for an instant
rollback. On the live site the same 38 requests gave 34 answers
byte-identical to a local run; the other four were the two PDFs (they
embed their creation time) and the two database status routes. The
results page, Strength tab and sky page were driven again there with no
errors, and Vercel reported no runtime errors.

**Phase 3 - the engine's tables and rules replace the app's copies (done).**
Each was compared exhaustively first, switched only where the engine gave
the same answers, and a full capture of every route afterwards was
unchanged (float last digits aside - the engine's dasha arithmetic is exact):

| App code (before) | Now from the engine | Comparison |
|---|---|---|
| `nakshatra_details` (name, pada, lord) | `sidereal.nakshatra.placement` | 200,000 random longitudes: 0 differ. On exact boundaries (never hit by real positions) the engine is right and the old `floor(lon / span)` was not |
| `vargas.py`, 16 hand-written rules | `vargas.rules.varga_sign` (BPHS default) | 48,000 longitudes × 16 vargas: 0 differ (D2 classical Hora in both) |
| `build_dasha_table`, `dasha_clock_seed` | `dasha.vimshottari`, Gregorian 365.2425-day year | 27,000 mahadasha rows: dates identical, balances to 1e-14 |
| `build_sub_periods` (all levels) | `VIMSHOTTARI.sub_sequence` / `sub_fraction` | 324,000 sub-periods: 0 differ beyond 1 s |
| `DASHA_ORDER`, `DASHA_YEARS`, `NAKSHATRA_NAMES/LORDS`, the page JS constants | `constants`, `dasha.parameters` (the results page's JS now gets them from the server) | identical |
| `jathagam.py` own / exaltation / debilitation | `chart.dignity_tables` | 7 × 12 cells identical |
| `panchang.py` tithi / yoga / karana / Tamil month / vara names | `panchang.names` | identical but two tithi spellings, kept as the app's i18n keys (`Dvitiya`, `Dvadashi`) |
| Dignity tables and Dasha Clock constants in the JS pages | stay JS (served verbatim) | `tools/engine_parity.py` now checks them against the engine |

**Not switched: porutham.** The engine's `transit.matching.porutham` is
pass/fail per check (no "medium"), and four rules differ from `porutham.py`.
Over all 108 × 108 nakshatra-pada couples:

| Check | App vs engine | Couples that differ |
|---|---|---|
| Rasi | App passes the 8th and 12th sign from the bride's; engine fails them (6/8, 2/12) and passes 1, 7, 9, 10, 11 only | 2,316 (incl. 264 app "medium") |
| Vasya | Engine adds Virgo as vashya to Scorpio | 1,134 |
| Mahendra | App passes count 19; engine's default does not (19 is an option) | 432 |
| Vedha | Engine also counts Chitra-Mrigashira and Chitra-Dhanishta (the three as one group); app only Mrigashira-Dhanishta | 64 - and Vedha blocks a match on its own |
| Gana, Yoni, Stree Deergha, Rasi Athipathi | Same pass/fail where the app is definite; the app's "medium" has no engine equivalent | 3,888 / 9,984 / 3,024 / 1,296 "medium" |
| Dina, Rajju | identical | 0 |

The engine's v1.0.0 changelog says its Mahendra list and Scorpio's Vasya were
checked against published tables. Which tradition the app should follow is
the owner's call; switching changes match verdicts users see.

Also not done, by design: Shadbala/Ashtakavarga and the 75 yoga/dosha rules
are new features (UI, i18n), not replacements.

**Phase 4 - the speed-ups moved into the engine (done, engine branch
`batch-api`).**

| Engine change | Effect |
|---|---|
| Public batch API: `SkyfieldBackend.bodies_at`, `lunar_nodes_at`, `heliocentric_at`, `earth_orientation_at`, `jd_tt_from_utc_jd`; `chart.batch.sidereal_positions`, `ascendants`, `heliocentric_positions` | One vectorised call per body; equals the scalar API to a few mas |
| Fast nutation for arrays (interpolated IAU 2000A / IAU 2000B) | < 0.001″ on dense arrays |
| `moon_events` (apparent, or ecliptic-point "Hindu") | The engine had no moonrise |
| Transit search narrows brackets in vectorised passes | Saturn's century of ingresses 10.7 s → 0.4 s; true-node decade 32 s → 1.5 s |
| `panchang.sky.InterpolatedSky` | `panchangam()` ~500 → ~110 ms a day; every field identical, instants within 0.03 s |
| 19 new tests (`tests/test_batch.py`) | 1,389 pass; the suite runs in 45 s instead of 88 s |

The app then dropped its own copies of all of it (`astro_engine.py` no
longer imports Skyfield), and a full capture of every route was
byte-identical - apart from two palan peyarchi minutes that are now right
(the old bisection worked in whole minutes; the exact Saturn and Sun
ingresses fall at 21:45:08 and 15:28:22, not a minute later).

To release: review and merge `batch-api` in the engine, tag `v1.1.0`, point
`requirements.txt` at the tag, run `tools/engine_parity.py`.

## 7. Re-running the checks

* `tools/engine_parity.py` - in the repo; engine-only, ~1 minute.
* The main-versus-branch comparison above was a capture of every route's
  output for a fixed corpus (no real birth data), run once with Kerykeion on
  `main` and once on this branch, then diffed. It needs the old stack
  installed, so it is not part of the repository; the numbers above are its
  result.
