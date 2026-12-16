# Writing the daily rasi palan

`/rasi-palan` shows all twelve rasis for one day. The gochar under each
rasi is worked out live by `rasi_palan.facts()`; the words are one file a
day, `palan/YYYY-MM-DD.json`, written each morning from those facts and
committed to `main` (Vercel redeploys on the push). This is the guide for
whoever writes that file - person or scheduled task.

## The day's steps

```bash
pip install -r requirements.txt                       # once
python rasi_palan.py facts 2026-12-16 > /tmp/facts.json   # the day, in India
# write palan/2026-12-16.json from the facts (below)
python rasi_palan.py check palan/2026-12-16.json      # must print OK
git add palan/2026-12-16.json
git commit -m "Rasi palan: 2026-12-16"
git push origin main
```

The date is the calendar date in India (`Asia/Kolkata`). Write only that
file: never touch code, other days' palans or `local.db`. If `check` does not
print `OK`, fix the file until it does; never push a file that fails, since
the page then shows the gochar alone for that day.

## The file

```json
{
  "date": "2026-12-16",
  "rasis": {
    "Aries":  { "en": { "summary": "...", "work": "...", "money": "...", "health": "...", "family": "..." },
                "ta": { "summary": "...", "work": "...", "money": "...", "health": "...", "family": "..." } },
    "Taurus": { ... },
    ...all twelve, keyed by the English names in SIGNS (Sagittarius spelled correctly)
  }
}
```

- `summary`: 2 to 3 sentences, 60 to 420 characters, on the day's tone.
- `work`, `money`, `health`, `family`: one sentence each, 20 to 220 characters.
- `ta` is natural Tamil in Tamil script, written for a Tamil reader, not a
  word-for-word translation of `en`. Use the usual words: கோசாரம்,
  சந்திராஷ்டமம், ஏழரைச் சனி, அஷ்டம சனி, அர்த்தாஷ்டம சனி, பெயர்ச்சி.
- `en` has no Tamil script. Use the same terms the app does: gochar,
  chandrashtamam, Sade Sati, Ashtama Sani, Ardhashtama Sani, peyarchi.

## Reading the facts

Each entry of `rasis` in the facts is one Moon sign:

- `houses`: where each graha stands, counted from this rasi (1 = in it).
- `favourable` / `unfavourable`: the classical gochara reckoning of those
  houses (Phaladeepika). It is a weighing, not a verdict.
- `moon_houses`: the Moon's house from this rasi; two values when the Moon
  changes rasi during the day (`moon` gives the times).
- `chandrashtamam`: windows when the Moon is 8th from this rasi. Empty for
  most rasis. **When it is not empty, say so** in `summary` (with its
  time: all day, until 09:13, from 09:13), in both languages, and keep the
  advice practical: postpone new beginnings, travel carefully, keep calm in
  talk. When it is empty, do not mention chandrashtamam at all. `check`
  enforces both.
- `sani`: `rising` / `peak` / `setting` (Sade Sati), `ardhashtama`, `ashtama`
  or null. It is a long background condition: mention it lightly, not as the
  day's news, and not every day in the same words.
- `peyarchi` (top level): a graha changing rasi during the day. A Sun,
  Mars, Mercury or Venus peyarchi is worth a line for the rasis it moves
  into a strong or weak house; Jupiter, Saturn, Rahu and Ketu peyarchis are
  big news for every rasi.

What the day is mostly about is the **Moon's house** from the rasi, which
changes every two and a quarter days. The faster grahas (Sun, Mercury,
Venus, Mars) colour it; Jupiter, Saturn, Rahu and Ketu are the season it
sits in. The Moon's houses, read classically:

| House | Moon there brings |
|---|---|
| 1 | a fresh, emotional day; attention on self and body |
| 2 | family, speech, food, money in hand |
| 3 | initiative, short trips, siblings, courage |
| 4 | home, mother, comforts; restlessness if afflicted |
| 5 | children, ideas, study, romance; some worry |
| 6 | winning over rivals and arrears; health routines |
| 7 | partner, partnerships, travel, dealings with others |
| 8 | obstacles, fatigue, delays (chandrashtamam) |
| 9 | fortune, elders, teachers, dharma |
| 10 | work, recognition, responsibility |
| 11 | gains, friends, wishes fulfilled |
| 12 | expenses, rest, distant places, sleep |

## Tone

- Grounded in the facts: every claim should trace to a house in the
  facts. Different rasis should read differently, because their houses are.
- Warm and practical, never fearful. A hard day gets a sensible way through
  it, not a threat.
- No specific medical, legal or financial instructions (no "buy shares",
  "stop medicine"): say "be careful with lending", "rest well".
- No lucky numbers or colours, no remedies that cost money, no names of
  people, no gods' names as promises.
- Do not copy yesterday's sentences. Read `palan/` for the last two days
  and say things freshly.
