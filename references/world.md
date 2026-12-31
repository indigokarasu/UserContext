# world.py: for an agent that checks in through the day

`daily.py` writes a picture for every session to read. `world.py` answers two
smaller questions for one agent that gathers every hour or so: how should I meet
the owner right now, and is this a moment to reach out? It weighs signals with
the same engine and adds three things the daily run does not have.

- Grief and serious news hold unprompted outreach for 18 hours.
- Known places can ask for quiet while the owner is there.
- A cheap check says whether anything moved, so the agent does not gather for
  nothing.

You don't need it for the daily block.

## The folder

Everything it keeps is in one private folder. Name it with `--dir` or in
`OCAS_WORLD_DIR`. The default is `ocas-usercontext-world` beside the daily run's
folder. Keep it outside this repo; the script refuses a folder inside it. Check the
spelling: a folder nothing was ever weighed in answers `allow`.

```text
world.py --dir ~/agent/world run --signals-file s.json
world.py --dir ~/agent/world gate
world.py --dir ~/agent/world show
world.py --dir ~/agent/world clear
world.py --dir ~/agent/world changed [--begin | --commit]
world.py --dir ~/agent/world places list
```

| File | What it holds |
|---|---|
| `reading.json` | The answer, for other programs to read |
| `world.json` | What carries over between runs, mostly holds |
| `places.json` | Known places. The only file with coordinates |
| `world.jsonl` | One line a run: categories, keyed ids, reasons, counts |
| `config.json` | Yours to write. Which files `changed` watches |
| `.hash_secret` | The key for the ids. Losing it loses track of unopened news |

A folder it makes is mode 700, and its files are 600. `gate` exits 3 for hold and 0
for allow. Exit 2 means something was wrong with the command or a file, and the
message says what.

## run

Hand it one list with everything from the last 36 hours, and anything older they
have only now opened. Each run replaces the
reading before it, so sending the same signal every hour does not make it count
more. Only holds, and the ids of unopened news, carry over.

```json
[{"id": "msg-81", "category": "outcome", "channel": "email", "kind": "rejection",
  "topic": "work", "ts": 1772450000, "strength": 0.8, "confidence": 0.9, "engaged": true},
 {"id": "chat-12", "category": "interaction", "channel": "messages", "kind": "tone",
  "topic": "family", "ts": 1772461000, "mood": "anxious", "affective": true}]
```

- `category` is `outcome` (something landed), `interaction` (how they sounded),
  `standing` (background, no mood) or `schedule` (always left out).
- `kind` for an outcome is a word from `OUTCOMES` in the script. For an
  interaction it is `tone`, and `affective` must be true. For `standing` it is
  `standing_context`.
- `topic` and `channel` are words from `TOPICS` and `CHANNELS`. `CHANNELS_FOR` says
  which channels go with which category.
- `engaged` is false for something they have not opened. Leave it out when you
  can't tell.
- `id` is hashed with a key kept in the folder before anything is written. Use the
  same id when one event shows up on two channels.
- `target` is optional. `defect` means the frustration was about something the
  agent got wrong.

A signal that breaks a rule is left out and counted under a fixed reason. The
others still count. Its own words are never written or printed.

## Holds

A loss (`loss`, `bereavement`) or serious news (`serious_bad_news`,
`serious_health_news`) starts a hold at the run that first sees it. The time
starts there and not at the event, because an agent that finds out at breakfast
should still be careful at lunch.

A kind message does not end a hold. People write because of the loss, so it is no
evidence against it. Good news elsewhere and a quiet hour don't end it either. The
hold runs out after 18 hours, or the owner says it is wrong and you run `clear`.
After that the same signals can't bring it back, and neither can anything of the same
kind and topic dated before the end, since one event often turns up again under a new
id. Newer word starts the 18 hours again: if they mention the loss the next evening,
the hold is still on the morning after.

`clear` drops everything else too. An ordinary bad mood comes back with the next run
if its signals are still in the list.

News they have not opened holds nothing. An agent that goes quiet before they have
read the mail has told them something is in it. The hold starts once they open it.

A `reading.json` that is damaged or missing holds outreach until the next run writes
a good one, and so does a run that broke off halfway (`run_unfinished`). If
`world.json` is damaged or lost, the next run works the holds out again from the log.

## Places

No places come with this. Add the ones that matter:

```text
world.py --dir DIR places add city_library --kind meaning --category leisure \
    --implications low_interrupt
printf '{"lat": %s, "lon": %s}' "$LAT" "$LON" | world.py --dir DIR places confirm city_library
printf '{"lat": %s, "lon": %s}' "$LAT" "$LON" | world.py --dir DIR places observe --dwell-min 40
```

Coordinates go in on stdin. On the command line, other programs could read them,
so there they are refused, and no command or error prints them back.

`do_not_interrupt`, `protect_time`, `low_initiative` and `low_interrupt` hold
outreach while the owner is there, for 7 hours at most, and `asks_for_quiet` is true
in what `add` prints. Any other word holds nothing. `with_friends` and `errand_mode`
are passed on in `reading.json`; the rest you can read with `places show`.

`observe` counts a visit. An unknown spot becomes a candidate called `place_1`, and
`naming_ready` turns true after three visits or two hours. Ask the owner what it is;
`rename` makes it a real place. For a clinic, add `--category medical` to the same
command. `delete` keeps a marker so the spot is not learned again.

To say where the owner is in a run, send a `standing` signal on the `location`
channel with the slug as its topic. Use `location_away`, `location_traveling` or
`location_in_transit` when it is no known place. A place in the `medical` category is
written as `location_medical` in every file but the registry. The `places` commands
still print its real name, to you.

## changed

Put the files your setup already keeps in `config.json`:

```json
{"watch": {"place": "~/state/location.json", "calendar": "~/state/calendar.json",
           "mail": "~/state/mail.json", "conversation": "~/state/chat.jsonl"}}
```

All four are optional. The location file needs `lat` and `lon`. The calendar is
hashed. The mail file is a number, or an object with one under `count`,
`unread_count`, `message_count`, `total` or `inbox_count`. The conversation file is
only checked for size and time. `watched` in the output lists the ones it could read;
one it can't read never counts as moved, so gather on a timer as well.

`changed` alone compares and saves nothing. Run `changed --begin` before a gather
reads anything and `changed --commit` after it. Mail that arrives in between then
still counts as new next time.

## reading.json

```json
{"schema": 1, "as_of": 1772462000.0,
 "moods": [{"mood": "grieving", "weight": 0.5}],
 "defect": false,
 "hold": {"since": 1772462000.0, "until": 1772526800.0},
 "place": {"seen_at": 1772461900.0, "until": 1772487100.0, "rules": ["low_interrupt"]},
 "problems": []}
```

It never has a topic, a name, or a place in it. `hold` and `place` are null when
there is none. `mood` is one of the engine's words, or `angry`, `playful`, or
`serious_bad_news`. While something is held, only that is listed. Another program
that reads it should:

1. hold outreach when `problems` is not empty, when the file can't be read or lacks
   any of these keys, and when it is missing though `world.json` is there
2. hold while now is at or before `hold.until`, unless `since` is more than 18 hours
   ahead, which means a clock was wrong
3. hold while now is at or before `place.until` and `rules` has one of the four
   words above, unless `seen_at` is more than 7 hours ahead
4. let `moods` fade from `as_of`, ignore them after 18 hours, and ignore `grieving`
   and `serious_bad_news` once the hold is over

What a mood does to an agent's tone is up to the agent. `gate` goes by this repo's
own table in step 4.

Replies are never held.
