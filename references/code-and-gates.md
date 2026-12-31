# UserContext as code: state, forecast, gates

The skill prose in SKILL.md is policy. The parts that must not depend
on an agent remembering to read prose live in `scripts/usercontext.py`:
structured state, a deterministic forecast, and gates enforced in
code. The agent keeps classification judgment only. It reads its
sources, emits derived signals, and the code validates, aggregates,
decays, abstains, and decides posture.

For the daily run, use `scripts/daily.py`. It turns everyday input into the
signals described here, calls this engine, and writes the block. This page is
for changing the engine or calling it from something else.

## Three depths

- **Week, light.** Last 7 days happened, next 7 days ahead. Cached
  rollups and a week forecast with a 72 hour half life. Ordinary
  replies read this.
- **Day, medium.** Last 48 hours happened, next 48 hours ahead. Day
  forecast of mood and mindset. Planning, briefings, debriefs, and
  the proactive gate read this.
- **Now, heavy.** Last hours, current moment, next hours. Computed
  on demand from Week and Day state plus a Now snapshot of derived
  flags the agent supplies from live reads. Where, what, and
  leave-by questions read this.

Pick the lightest depth that can carry the answer. Escalate when the
lighter read is stale, thin, contradicted, or the stakes are a
decision, a conflict, or an interruption.

## Inputs: derived categories only

Signals are objects with allowlisted fields: `id`, `ts`, `kind`,
`channel`, `topic`, `mood`, `strength`, `confidence`, `engaged`,
`affective`, `outcome`, `matter`. Kinds are `interaction`, `outcome`, `schedule`,
`location`, `standing`.

Unknown fields refuse the whole batch. Content, names, coordinates,
addresses, and health fields have no field to land in, so they
cannot enter state or logs. Schedule and location signals cannot
carry a mood: calendar and location size a dimension raised by tone
or outcome, they never create one. A busy day is schedule, not
feelings. Email counts only with `affective` or a named `outcome`, so
receipts and alerts never do. The same outcome seen on two channels
dedups by `id` and counts once.

`outcome` names what landed (`OUTCOME_MOODS` lists the choices) and the
code picks the mood. `engaged` is true when the owner has seen it, false
when not, null when unknown; an unseen outcome moves nothing. `matter` is
an opaque token, `m` plus eight hex digits, that ties signals about one
thing together. It cannot spell a word, by design.

State slugs, `closes_when`, and `place_category` come from fixed lists
in the script (`STATE_SLUGS`, `CLOSE_CONDITIONS`, `PLACE_CATEGORIES`),
never free text, because a free slug can spell out a diagnosis or
someone's address. A slug stored by an older version prints as `unlisted`, and
closing it removes it.

`update` adds to what is remembered and keeps a week of it. The same `id`
replaces the earlier signal, and a signal with no id is recognised by its
fields, so sending it twice is harmless. A batch with schedule or location
signals replaces the remembered ones of that kind, since a cancelled event
sends no signal. `update --replace` starts over. Upcoming schedule and
location signals are counted under `ahead`. A tone or outcome dated in the
future is skipped.

## Forecast

Aggregation is deterministic: recency decay with a 24 hour signal
half life (72 hours in the week view), noisy-or per mood, topic, and
matter, half weight and a penalty for a signal that a later one on the
same matter turned around (both sides pay when neither came last),
confidence caps of 0.50 for a single
signal, 0.60 with no interaction signal, 0.70 overall. Below 0.35
a dimension does not exist. Grief is never turned around, and friends
getting in touch does not turn serious news: they write because of it.
Both come first when only three dimensions fit. Thin signal abstains,
and abstaining is correct, not failure.

Mindset axes, each 0 to 1: `energy`, `focus`, `social_appetite`,
`stress_load`, `initiative_tolerance`, `warmth_need`. Computed by
table from dimensions, never freeform agent numbers. Guidance tokens
come from an allowlist and shape register and initiative. They are
never narrated to the owner. Play needs the strongest mood to be a good
one. Warmth and play guidance are hard off
during grief, serious bad news, and corrections.

`now` records `serious_bad_news` and `correction_in_progress` in state:
true sets, false clears, absent leaves as is. While one is live,
`narrate`, `summary`, `show`, and the proactive gate all honor it, even
with no forecast. Bad news expires after 18 hours, a correction after 1.

Posture decays with a 6 hour half life and shapes nothing after
18 hours. A stale forecast is no forecast, never a finding.

## Underlying states

Slow states beneath daily mood, tracked at every depth as structured
records: slug, source, since, confirmed, status, register effects,
closes-when. A state joins only from the owner's own words or a
landed life change, never inferred from signals. States interpret a
same-day signal; they never create a mood dimension alone. What the
owner asked for while the state lasts (say costs first, ask less) holds
on quiet days too, because it rests on their words and not on a mood.
`presence_only` is the exception and still needs a same-day signal. The owner's correction updates or closes a
state at once through the `state` command.

## Gates

- **Depth gate.** Ordinary turn Week, planning Day, where or what
  or leave-by Now.
- **Staleness gate.** Expired forecast shapes nothing.
- **Confidence gate.** Below the floor, abstain.
- **Source gate.** Schedule and location kinds cannot create mood,
  enforced at validation.
- **Ownership gate.** Another person's event with the owner nearby
  reads as waiting or driving, never as the owner's activity.
- **Vehicle key gate.** Key absent in a scan that ran skips vehicle
  fields. Key unknown is not absent. Asking about the vehicle, or
  phone movement at driving speed, allows the read.
- **Timestamp gate.** Stale driving or destination fields cannot
  support driving now or heading there now.
- **Destination gate.** A trusted vehicle destination suppresses
  calendar destination inference. Already at the destination
  suppresses traffic and leave-by computation.
- **Proactive gate.** Hold on a state file that can't be read, a live
  moment flag, presence-only guidance, low initiative tolerance, high
  stress with low tolerance, or place implications. Holds defer discretionary outreach only. Replies
  are never gated. Real conflicts, cancellations, hazards, and
  hard deadlines are the caller's standing rule, not this gate.
- **Walls gate.** Input validation refuses contents, names,
  coordinates, and health fields, whole batch, nothing written.

A gate skip is a decision based on a signal that ran, never a
silent omission. Unknown never counts as absent.

## Delivery

A file the agent must remember to read has the same failure as a
skill it must remember to read. Delivery is the point:

1. `daily.py read` prints the dated picture for this minute.
2. `narrate` emits one compact token line for the agent prompt,
   meant to ride whatever standing narration the runtime already
   runs at the start of a substantive turn.
3. `summary` emits a dated, expiring markdown block between markers
   for an always-loaded file such as USER.md. The writer verifies
   the block after writing.
4. The skill remains policy: depths, walls, when to run Now, and
   that code output governs.

## Commands

```text
usercontext.py --state context_state.json update --signals-file s.json [--replace]
usercontext.py --state context_state.json show --depth week|day|now
usercontext.py --state context_state.json narrate
usercontext.py --state context_state.json now --snapshot-file n.json
usercontext.py --state context_state.json gate --kind proactive|reply
usercontext.py --state context_state.json state set|correct|close SLUG
usercontext.py --state context_state.json summary
```

State is one JSON file, written atomically, mode 600, derived
categories only. Gate hold exits 3. Refused input exits 2 and
writes nothing. A state file that does not parse is refused here, except by
`gate`, which holds. `daily.py` sets it aside and starts fresh.

An agent that gathers through the day can use `world.py` on top of this.
It keeps grief and serious news in holds of their own and knows places:
`references/world.md`.

## Corrections

When the owner says a line is wrong, fix it at once:

```text
daily.py forget "the Kestrel role"      drop that thing and rewrite the block
usercontext.py ... state correct SLUG   fix a standing state
usercontext.py ... state close SLUG     end one
```

After changing a standing state, `daily.py run` with `{}` as the input rewrites
the block.

## Tests

```text
python3 -m unittest discover tests
```

Coverage includes whole-batch refusal, context kinds carrying no
mood, abstention, caps, dedup, transactional mail, conflict
penalty, states creating nothing alone, warmth hard off, vehicle
key and timestamp gates, ownership, leave-by suppression, proactive
hold, stale forecast, state file mode, moment flags, fixed vocabularies,
and the week view. `tests/test_daily.py` runs the daily commands on
invented days. `tests/test_helpers.py` runs the calendar and email
helpers against a fake Google module.
