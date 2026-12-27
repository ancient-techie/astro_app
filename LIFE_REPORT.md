# Writing a life report

The results page's **Life** tab shows one written reading of the whole
chart: a summary, then self, health, love, marriage, career, money and fame,
in English and Tamil. A chart with no report shows "Not written yet".

Today a report is written by hand. The plan is a paid feature that writes
one on request through the Claude API; this guide is meant to be that call's
instructions too, so keep it accurate.

**A report never goes into the repository.** It is a reading of a real
person's birth, so it lives only in the database (`life_reports` table).
Examples here use the project's test chart, never a real person's.

## The steps

```bash
python life_report.py facts 1990-05-12 10:30 19.0760 72.8777 Asia/Kolkata Mumbai > /tmp/facts.json
# write the report (below) outside the repository, then
python life_report.py check /tmp/report.json              # must print OK
# pack it - one report or a JSON list of them
python -c "import gzip,base64,sys; print(base64.b64encode(gzip.compress(open(sys.argv[1],'rb').read())).decode())" /tmp/report.json
```

Put that text in the Vercel setting `LIFE_REPORT_IMPORT` (Sensitive,
Production) and redeploy: at start-up `life_report.import_from_env` checks
each report and stores it with source `import`. Confirm at
`/life-report-status` (counts only), then set the setting to `done`.

`life_reports/*.json` is git-ignored; a file there still seeds a local
database, which is handy for trying a report out.

## The file

```json
{
  "birth": {"date": "1990-05-12", "time": "10:30", "lat": 19.076, "lng": 72.8777,
            "tz": "Asia/Kolkata", "city": "Mumbai"},
  "written": "2026-12-28",
  "en": {"summary": "...",
         "sections": {"self": {"paras": ["...", "..."], "basis": "..."}, "health": {...},
                      "love": {...}, "marriage": {...}, "career": {...}, "money": {...}, "fame": {...}}},
  "ta": { same shape, in Tamil }
}
```

- `summary`: the whole chart in 3 to 5 sentences (150 to 1200 characters).
- Each section: 1 to 4 `paras` (80 to 1000 characters each) and a `basis`
  line (20 to 600) naming the placements the section is read from, so a
  reader can check it against the chart tab.
- `ta` is natural Tamil in Tamil script, using the app's own words (லக்னம்,
  ஆட்சி, நீசம், வக்கிரம், அஸ்தங்கம், வர்கோத்தமம், மகா தசை, புக்தி,
  ஏழரைச் சனி). `en` has no Tamil script.

A report is found by the birth's date and clock time, and a place within
0.25 degrees (`PLACE_TOLERANCE`, about 28 km), because two geocoders never
give a town the same coordinates.

## Reading the facts

`facts` holds the lagna, each graha's sign, house, lordship, aspects,
dignity, navamsa, vargottama, combustion and retrogression, the Jathagam
checks (sevvai dosham, 7th house, Venus, Jupiter), the 3-7-11 links, every
Mahadasha with its bhuktis, and the Sade Sati cycles. The Strength tab's
bala is worked out in the browser and is not in the facts; quote it only if
you read it off the page.

## Tone

- Every claim traces to a placement in the facts, and the `basis` line says
  which. Two charts should read differently because their placements do.
- Warm and practical, never fearful; a weak placement gets a sensible way
  through it, not a threat.
- Nothing about death, accidents with dates, or disease by name. Health is
  areas to look after, not diagnoses; no medicines, no financial or legal
  instructions ("be careful with lending" is fine, "buy gold" is not).
- No remedies that cost money, no lucky numbers or colours, no gods' names
  as promises.
- Dates come from the dasha and Sade Sati tables, as month and year.

## The dasha report (the Dasa tab)

A second report for the same chart: a reading of each Maha Dasha, stored in
its own table (`dasha_reports`) and sent through the same
`LIFE_REPORT_IMPORT` setting - a report with `"kind": "dasha"` goes to that
table, anything else is a life report. `python life_report.py check` checks
either kind.

```json
{"kind": "dasha",
 "birth": {"date": "1990-05-12", "time": "10:30", "lat": 19.076, "lng": 72.8777,
           "tz": "Asia/Kolkata", "city": "Mumbai"},
 "written": "YYYY-MM-DD",
 "periods": [{"lord": "Saturn", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD",
              "en": {"theme": "one line", "paras": ["..."],
                     "highlights": [{"lord": "Venus", "note": "Mon YYYY to Mon YYYY. ..."}],
                     "basis": "..."},
              "ta": {same, in Tamil}}]}
```

- `periods` copy the chart's own Maha Dasha dates from `facts` exactly, in
  order (1 to 9; stop around age 80).
- `theme` 20-200 characters; 1-3 `paras` of 80-1000; up to 4 `highlights`,
  each a bhukti of that dasa with its dates written into the `note`
  (40-400); `basis` 20-600, naming the dasa lord's placement, lordship and
  aspects, plus any Sade Sati inside the dasa.
- Read a Rahu or Ketu dasa through the graha it sits with and its sign lord.
- The page marks the dasa running today; the text should not.
- The tone rules above apply in full.
