# UserContext

<p align="center">
<img src="./assets/readme/hero.jpg" width="100%" alt="Daily context generator for owner's USER.md">
</p>

UserContext — Daily context generator for owner's USER.md


> Operational skill for the OCAS family.

## Code and gates

Prose an agent must remember to read is the weak point of any context
skill. `scripts/usercontext.py` carries the parts that should not
depend on memory: Week, Day, and Now state, a deterministic mood and
mindset forecast with confidence caps, decay, and abstention,
underlying states as dated records, and gates enforced in code for
staleness, source kind, event ownership, vehicle key, timestamps,
destination, and proactive outreach. Inputs are derived categories
only; unknown fields, contents, names, coordinates, and health
fields refuse the whole batch. See `references/code-and-gates.md`.
Tests: `python3 -m unittest discover tests`.

---

*UserContext is part of the [OCAS Agent Suite](https://github.com/<agent-handle>).*