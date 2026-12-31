# UserContext as code: state, forecast, gates

The skill prose in SKILL.md is policy. The parts that must not depend
on an agent remembering to read prose live in `scripts/usercontext.py`:
structured state, a deterministic forecast, and gates enforced in
code. The agent keeps classification judgment only. It reads its
sources, emits derived signals, and the code validates, aggregates,
decays, abstains, and decides posture.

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
`affective`. Kinds are `interaction`, `outcome`, `schedule`,
`location`, `standing`.

Unknown fields refuse the whole batch. Content, names, coordinates,
addresses, and health fields have no field to land in, so they
cannot enter state or logs. Schedule and location signals cannot
carry a mood: calendar and location size a dimension raised by tone
or outcome, they never create one. A busy day is schedule, not
feelings. Transactional email without affective language is not
emotional evidence. The same outcome seen on two channels dedups
by `id` and counts once.

State slugs, `closes_when`, and `place_category` come from fixed lists
in the script (`STATE_SLUGS`, `CLOSE_CONDITIONS`, `PLACE_CATEGORIES`),
never free text, because a free slug can spell out a diagnosis or
someone's address. A slug stored by an older version prints as `unlisted`, and
closing it removes it.

`update` replaces the previous batch. To fill the week view, send every
signal from the last 7 days and the schedule for the next 7 each time.
Upcoming schedule and location signals are counted under `ahead`. A
tone or outcome dated in the future is skipped.

## Forecast

Aggregation is deterministic: recency decay with a 12 hour signal
half life (72 hours in the week view), noisy-or per mood and topic,
same-topic positive and negative conflict penalty, confidence caps of 0.50 for a single
signal, 0.60 with no interaction signal, 0.70 overall. Below 0.35
a dimension does not exist. Thin signal abstains, and abstaining is
correct, not failure.

Mindset axes, each 0 to 1: `energy`, `focus`, `social_appetite`,
`stress_load`, `initiative_tolerance`, `warmth_need`. Computed by
table from dimensions, never freeform agent numbers. Guidance tokens
come from an allowlist and shape register and initiative. They are
never narrated to the owner. Warmth and play guidance are hard off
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
same-day signal and add capped register guidance; they never create
a mood dimension alone. The owner's correction updates or closes a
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
- **Proactive gate.** Hold on a live moment flag, presence-only
  guidance, low initiative tolerance, high stress with low tolerance, or place
  implications. Holds defer discretionary outreach only. Replies
  are never gated. Real conflicts, cancellations, hazards, and
  hard deadlines are the caller's standing rule, not this gate.
- **Walls gate.** Input validation refuses contents, names,
  coordinates, and health fields, whole batch, nothing written.

A gate skip is a decision based on a signal that ran, never a
silent omission. Unknown never counts as absent.

## Delivery

A file the agent must remember to read has the same failure as a
skill it must remember to read. Delivery is the point:

1. `narrate` emits one compact token line for the agent prompt,
   meant to ride whatever standing narration the runtime already
   runs at the start of a substantive turn.
2. `summary` emits a dated, expiring markdown block between markers
   for an always-loaded file such as USER.md. The writer verifies
   the block after writing.
3. The skill remains policy: depths, walls, when to run Now, and
   that code output governs.

## Commands

```text
usercontext.py --state context_state.json update --signals-file s.json
usercontext.py --state context_state.json show --depth week|day|now
usercontext.py --state context_state.json narrate
usercontext.py --state context_state.json now --snapshot-file n.json
usercontext.py --state context_state.json gate --kind proactive|reply
usercontext.py --state context_state.json state set|correct|close SLUG
usercontext.py --state context_state.json summary
```

State is one JSON file, written atomically, mode 600, derived
categories only. Gate hold exits 3. Refused input exits 2 and
writes nothing.

## Tests

```text
python3 -m unittest discover tests
```

Coverage includes whole-batch refusal, context kinds carrying no
mood, abstention, caps, dedup, transactional mail, conflict
penalty, states creating nothing alone, warmth hard off, vehicle
key and timestamp gates, ownership, leave-by suppression, proactive
hold, stale forecast, state file mode, moment flags, fixed vocabularies,
and the week view. `tests/test_helpers.py` runs the calendar and email
helpers against a fake Google module.
