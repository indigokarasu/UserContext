# Tone and news

The mood line is the one inferred field in the block. You supply what you saw;
`scripts/daily.py` decides whether it is enough and how to word it.

## Three rules

1. **The calendar is never a mood.** "Lunch reservation" once came out of this
   skill as "anticipation for lunch". Bookings, busy days, and flights go under
   the day they happen on.
2. **A subject is never a mood.** Someone who spends an hour on a leaking roof
   may be perfectly calm. Record tone only when the words show it: "I feel sick
   about this", a run of jokes, a flat "ok thanks" from someone who usually
   chats.
3. **Nothing seen is a fine answer.** Send empty lists. The block says
   `quiet (low signal)`, or `unknown` when no source with their tone was read.

## Tone entries

Read every channel before you decide, starting with how the owner writes to
other people. That is usually a better read than how they write to an agent.
Skim broadly first. Search for a particular subject only to confirm something
the skim turned up, or you will find drama that isn't there.

Write one entry for each feeling about each thing, stamped with when they said
it. The moods are `anxious`, `calm`, `connected`, `curious`, `energized`,
`frustrated`, `grieving`, `proud`, `relieved`, `sad`, `tense`, and `tired`.
Everyday words are accepted and mapped: worried becomes anxious, stressed and
overwhelmed become tense, dejected becomes sad, excited becomes energized,
angry becomes frustrated. The full map is `MOOD_ALIASES` in
`scripts/usercontext.py`.

Two opposite feelings about two things are both true. Send both. If the same
thing turned around during the day, send both with their times, and the block
will say `now relieved about the lease, was anxious`.

## News entries

News is something that got settled or came due. Name the event and the code
picks the mood it is weak evidence for:

| event | leans |
|---|---|
| `good_news`, `offer`, `advanced_stage` | energized |
| `opportunity` | curious |
| `recognition`, `completion` | proud |
| `friend_reached_out`, `invitation`, `support_received` | connected |
| `problem_resolved`, `approval` | relieved |
| `bad_news`, `rejection`, `serious_bad_news` | sad |
| `loss` | grieving |
| `setback`, `cancellation`, `delay`, `conflict`, `deadline_missed` | frustrated |
| `deadline_pressure` | tense |
| `unexpected_bill`, `uncertain_result` | anxious |

News with no tone behind it is worded as a guess: `probably sad about the
Kestrel role (email, from the news alone, Mon)`. News they have not opened
moves no mood at all. `serious_bad_news` and `loss` also turn play off and hold
unprompted outreach for 18 hours, once seen.

The same result in a mail and in a text is one thing. Give both the same
`about` and `event`, and they merge.

## What the code does with it

- A clear signal lasts about a day. More signals about the same thing hold
  longer. Everything is gone from the mood after 36 hours, while the news line
  keeps results for 48.
- A later signal that turns a matter around takes over from the earlier ones.
- `still ..., day 3` counts the days on which they showed the same side
  (good or bad) about the same thing, with no day skipped.
- At most three moods are shown, strongest first.

## Difficult subjects

Memory may hold a bereavement, an illness, or a relationship in trouble. Do not
bring it into the block because it exists. If something the owner said today
raised it, label it gently ("a family matter") and let the standing state carry
how to treat them. Standing states like `bereavement` and `money_stress` are
never named in the block. They only shape the Approach line.

## Worked examples

A rejection on Monday and a flat message about it:

```json
"news": [{"when": "2026-03-02 09:12", "source": "email", "event": "rejection",
          "topic": "work", "about": "the Kestrel role", "seen": true, "size": "big"}],
"tone": [{"when": "2026-03-02 10:05", "source": "messages", "mood": "dejected",
          "topic": "work", "about": "the Kestrel role", "size": "big"}]
```

Tuesday 07:00 reads `sad about the Kestrel role (email, messages, Mon)`.

An unread letter that will not be welcome:

```json
"news": [{"when": "2026-03-03 23:40", "source": "email", "event": "setback",
          "topic": "home", "about": "lease renewal", "seen": false, "size": "big"}]
```

Wednesday 07:00 has no mood about the lease. It has
`Tue 23:40 setback, lease renewal (email, not opened as of Wed 07:00)`, so
nobody mentions it as if they knew.

One short logistics chat and nothing else: send no news and no tone.
