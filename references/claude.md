# Running this from Claude

The scripts are the same. Two things differ from Hermes: where the picture lives,
and who reads the calendar and the mail.

## Pick one home for the picture

A Claude session's own disk is thrown away, and a week of memory goes with it.
Keep the picture in one place that lasts and that every session can reach:

- **A computer that stays on**, reached over ssh or through a connector that runs
  commands. claude.ai and scheduled runs need this one. Clone this repo there and
  run its scripts there, not the copy inside the session.
- **Your own computer**, if you only use Claude Code on it.
- **A project's shared folder**, if only that project needs it.

Set these where the scripts run, in a small wrapper so no session has to remember
them:

```text
OCAS_CONTEXT_DIR=/path/that/lasts/usercontext
OCAS_TZ=America/Chicago
```

The folder holds the owner's schedule. Give it mode 700, and keep it out of any
repo, page, or project other people can open. Without a Hermes profile the block
is written to `daily-context.md` in the same folder.

If the owner has a memory or rules file that every session loads, put one line in
it that says how to run `read`. Otherwise most sessions will never look.

## Read it

Run `daily.py read` before an answer that depends on their day: planning,
rescheduling, drafting a message in their name, or deciding whether something is
worth raising now. Once per session is enough unless it runs into another day.
The Gaps line says what is old or missing. Look those things up before you rely on
them.

Never paste the picture to anyone else, and do not recite the mood back to them.
Use it to choose what to say and when.

## Write it

One run a day is enough, and it can be a step in something that already reads the
calendar and mail each morning. A second job that pulls the same data is waste.

1. `daily.py start --no-calendar --no-mail` prints what is known, how far back to
   read, and the words it accepts.
2. Read yesterday through 7 days ahead from each calendar with the connector, then
   the mail and messages. List every calendar you tried, `ok` or `failed`.
3. Send one JSON file as SKILL.md describes, with the events in `calendar`. A
   heredoc into `--input -` leaves no file behind.

What a calendar connector gives you needs some judgment first:

- **Whose event is it?** On a shared calendar, an event the owner made or accepted
  is `own`. Someone else's goes under that calendar's name.
- **One plan, one event.** The same plan is often on two calendars. Send it once.
- **Leave out travel blocks and holds** that only pad another event. They crowd out
  the plans.
- **Keep the id** the connector gave. It is how a moved event is told from a new one.

When one calendar fails, mark it `failed` and send the others. Marked `ok` with no
events, it would read as an empty day.

## Unattended runs

Reading is all a scheduled run does here. It asks for no new access, sends
nothing, and posts nothing. If it fails, the last picture stays and says how old it
is.
