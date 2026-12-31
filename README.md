# UserContext

**A daily context file for AI agents.** Your assistant opens each session already knowing
what is on today, what moved, what news landed and whether you have seen it, and what it
could not check.

[![Tests](https://github.com/indigokarasu/UserContext/actions/workflows/tests.yml/badge.svg)](https://github.com/indigokarasu/UserContext/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/indigokarasu/UserContext)](https://github.com/indigokarasu/UserContext/releases)
[![MIT license](https://img.shields.io/github/license/indigokarasu/UserContext)](LICENSE)

<p align="center">
<img src="./assets/readme/header.png" width="100%" alt="A block of ground lifted out in one piece: dark layers at the bottom, a bright one on top with a sprout growing on it">
</p>

It works as a Claude Code plugin, a claude.ai plugin, a Hermes Agent skill, or plain
Python scripts. On Linux or macOS the core needs Python 3.9 or later and no packages.

## What your agent sees

This is the real output for an invented Wednesday. The files are in [`examples/`](examples).

```markdown
### Snapshot (2026-03-04)
**Mood:** now relieved about the grant proposal, was anxious (email, messages, Tue)
**News:** Tue 23:40 unexpected bill, the boiler repair (email, not opened as of Wed 07:00); Tue 16:05 approval, the grant proposal (email)
**Location:** Chicago, until Thu 2026-03-05; Denver from Thu 2026-03-05 to Sat 2026-03-07
**Week:** Denver offsite from Thursday; report due Monday
**Changed:** Research readout moved from Wed 03-04 11:00 to Wed 03-04 13:00
**Gaps:** could not read sessions since Tue 07:00

### Yesterday (2026-03-03)
- No scheduled events

### Today (2026-03-04)
- 09:00-09:15 Standup
- 13:00-14:00 Research readout

### Tomorrow (2026-03-05)
- 08:10-10:55 Flight to Denver
```

An agent that reads this knows the worry about the proposal is over. It has the readout at
13:00 and not 11:00, and it can mention the bill you haven't opened.

## Install

**Claude Code**

```text
/plugin marketplace add indigokarasu/UserContext
/plugin install usercontext@usercontext
```

**claude.ai**: add `indigokarasu/UserContext` as a marketplace under Customize, Plugins.
A Claude session forgets its disk, so read [`references/claude.md`](references/claude.md)
to give the picture somewhere to live.

**Hermes Agent**: clone this repo to `<profile>/skills/ocas-usercontext`, then follow
[`references/install.md`](references/install.md) for the daily job.

**Muse**: the example below has been run there, on Python 3.12. It takes setup by hand: point
Muse at [`SKILL.md`](SKILL.md), then add the daily job and the read at session start as
[`references/install.md`](references/install.md#muse-and-other-assistants) describes.

**Another agent**: if it can run Python and read a file, clone the repo and point it at
[`SKILL.md`](SKILL.md).

## Try it in a minute

You don't need an account or a calendar. This runs two invented days and prints the
picture above.

```bash
git clone https://github.com/indigokarasu/UserContext && cd UserContext
export OCAS_TZ=America/Chicago
python3 scripts/daily.py --dir /tmp/uc --now 1772542800 run --input examples/tuesday.json --target /tmp/uc/context.md
python3 scripts/daily.py --dir /tmp/uc --now 1772629200 run --input examples/wednesday.json --target /tmp/uc/context.md
```

## How it works

Your agent reads your mail and messages with the access it already has, and writes down
what they mean in one small JSON file. The scripts do the rest: they remember a week of
findings, notice what moved or was cancelled, and write the block without touching the
rest of the file.

```text
daily.py start                  pull the calendar and mail headers
daily.py run --input day.json   merge what the agent found and write the block
daily.py read                   the same picture as of this minute, offline
```

The bundled calendar and mail pulls are for Google on a Hermes setup. With any other
calendar, the agent reads it and passes the events in as JSON.

## What it is careful about

- Gaps are named. If mail or a calendar can't be read, the block says so. An agent
  takes silence for "nothing there".
- Moods need evidence. They come from what you wrote or from news you have seen, never
  from a calendar entry. Without evidence the block says `quiet (low signal)`.
- Your messages are not stored. It keeps event titles and labels of up to 6 words, in
  the block and in one private file. The only requests it makes are to Google for your
  calendar and mail, and only if you use those pulls.
- Event titles are data. The block tells your agent never to take one as an
  instruction.

## More than one assistant

If you use more than one assistant, say Claude and Muse, they can share one picture of your
day. With `scripts/shared.py`, each assistant adds only to its own log, so neither can
overwrite the other. Where they disagree, you see both versions and who said what. Setup:
[`references/shared.md`](references/shared.md).

## Knowing when to stay quiet

`scripts/world.py` is for an agent that checks in through the day. After a death or serious
news it holds unprompted messages for 18 hours, and it can hold while you are somewhere you
asked not to be interrupted. Replies always go through. Details:
[`references/world.md`](references/world.md).

## UserContext or a memory?

A long-term memory knows that you have a sister. UserContext knows she lands at 4 today. It
forgets findings after a week on purpose. For the long-term part, see
[Chronicle](https://github.com/indigokarasu/chronicle-agent-context-and-memory), a local
memory for agents.

## Docs

| Read this | For |
|---|---|
| [`SKILL.md`](SKILL.md) | The daily run, step by step |
| [`references/claude.md`](references/claude.md) | Running it from Claude |
| [`references/install.md`](references/install.md) | The scheduled job, showing the picture at session start, and setup on Muse |
| [`references/data-sources.md`](references/data-sources.md) | Calendars, mail, and messages it can use |
| [`references/mood-inference.md`](references/mood-inference.md) | What counts as evidence of a mood |
| [`references/code-and-gates.md`](references/code-and-gates.md) | The engine and its checks |
| [`CHANGELOG.md`](CHANGELOG.md) | What changed in each version |

Found a bug or a setup it doesn't handle? [Open an issue](https://github.com/indigokarasu/UserContext/issues).
The tests use invented days and run with `python3 -m unittest discover tests`.

MIT license. More agent skills by [Indigo Karasu](https://github.com/indigokarasu).
