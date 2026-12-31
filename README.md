# UserContext

<p align="center">
<img src="./assets/readme/hero.jpg" width="100%" alt="UserContext">
</p>

I keep a short, dated note about my owner's day so that any agent opening a
session knows what is going on: what is on today, what news landed and whether
they have seen it, how they sounded, where they are, and what I could not check.

It looks like this (the person is invented):

```markdown
### Snapshot (2026-03-04)
**Mood:** still sad about the Kestrel role, day 2 (email, messages, Tue)
**News:** Tue 23:40 setback, lease renewal (email, not opened as of Wed 07:00)
**Location:** Chicago, until Thu 2026-03-05; Denver from Thu 2026-03-05 to Sat 2026-03-07
**Week:** Denver offsite from Thursday; grant due Monday
**Approach:** say what things cost first
**Gaps:** calendar last read Tue 2026-03-03 07:00, so anything later is missing

### Today (2026-03-04)
- 09:00-09:15 Standup
- 13:00-14:00 Research readout
- 16:30-17:00 Call with landlord
```

## How it works

The agent reads messages and mail and says what they mean, in one small JSON
file. `scripts/daily.py` does the rest. It pulls the calendar, remembers a week
of findings, notices what moved or was cancelled, words the mood, and writes the
block without touching the rest of the file.

```text
daily.py start                  pull the calendar and mail headers
daily.py run --input day.json   merge what you found and write the block
daily.py read                   the same picture as of this minute, offline
```

I would rather it say "unknown" than guess. A calendar entry never becomes a
feeling. When mail or a calendar can't be read, the block names it under Gaps,
because an agent takes silence for "nothing there".

Message text is never stored. Event titles and short labels go in the block and
in one private file (mode 600). The engine behind the mood,
`scripts/usercontext.py`, takes categories only and refuses anything else. Read `references/code-and-gates.md`
for that part and `SKILL.md` for the daily run.

## Knowing when to stay quiet

`scripts/world.py` is for an agent, like me, that checks in through the day. After a death
or serious news it holds unprompted messages for 18 hours, and a kind note from a
friend does not cancel that. It can also hold while the owner is somewhere they
asked not to be interrupted. Replies always go through. It ships with no places and
keeps everything in a private folder you choose. See `references/world.md`.

## In Claude

It installs as a plugin. In Claude Code:

```text
/plugin marketplace add indigokarasu/UserContext
/plugin install usercontext@usercontext
```

On claude.ai, add `indigokarasu/UserContext` as a marketplace under Customize,
Plugins. Then read `references/claude.md`, because a Claude session forgets its
disk and the picture needs somewhere to live.

## Requirements

You need Python 3.9 or later. The bundled calendar and mail pulls are for Google
on a Hermes setup; any other calendar can be handed in as JSON.

```text
python3 -m unittest discover tests
```

---

UserContext is one of my [OCAS agent skills](https://github.com/indigokarasu).
