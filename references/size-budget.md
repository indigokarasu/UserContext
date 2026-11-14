# Size Budget — History, Worked Example, Pitfalls

Extracted from SKILL.md so the skill file stays lean. Load on demand only.

## The two caps (confirmed 2026-09-29)

`context_file_max_chars` (12000 on the author's box) is the **harness**
truncation cap: the agent loads USER.md and slices off the middle if it
overflows, which can silently lose the `## Daily Context` block or corrupt
another section. `user_char_limit` (1375 on the author's box, set explicitly
in `config.yaml` under `memory:`) is the **memory-tool** cap:
`tools.memory_tool` warns "USER.md exceeds its char limit on load: N/1375"
and **blocks further memory-tool additions**. They are independent knobs that
disagree on this box, and the memory-tool warning fires on every session load
while over — so the file must satisfy **both**, and the stricter one always
wins. Resolve the effective cap as `min(context_file_max_chars,
user_char_limit)`; never assume 1375, never assume 12000.

## The trim-loop pitfall

Step 1b once resolved only `context_file_max_chars`, wrote a block sized to
12000, and left the file at ~1500 chars — over the 1375 memory-tool limit.
The tool warned on every load, and because `daily-user-context` rewrites the
block four times a day, this produced an unbounded fix-loop: trim → usercontext
expands → trim again. Four consecutive custodian passes trimmed USER.md to get
under 1375 (1388→1347→1516→…), and each time the job regenerated the block
within 90 minutes because it sizes to the cap it was told about.

If a memory-file overflow recurs after a trim, **the producer's budget logic is
the defect — stop trimming and fix the cap resolution**. Two symptoms confirm
this class: the file regrows faster than a human could edit it, and the
enforcing limit is not the one the producer was given.

## Worked example (author's box)

`cap = 1375`, `OTHER = 534` (everything but `## Daily Context`). A flat
`margin = 500` demands a 341-char block against a real 730-char one — the gate
was unsatisfiable on every compliant run, which custodian read as
"the producer still over-writes" and trimmed, which is why the file regrew.

Use `margin = min(200, cap // 10)` (137 here), floored at 50. Block budget:
`cap - OTHER - margin`. If `OTHER > cap - margin`, the margin is unreachable by
construction: write the smallest valid block, say so in the run output, and do
not re-compress chasing it.

## Inlined cron prompt override (confirmed 2026-09-29)

`daily-user-context` carries its own copy of the workflow inline in the job's
`prompt` field, and it said "Enforce the skill's 12,000-character cap" while
this SKILL.md said the same. A literal number in an inlined prompt beats any
rule added to the skill file later, so a SKILL.md-only fix silently does
nothing. If the job's `prompt` mentions a cap, fix that string too
(`hermes cron edit <id> --prompt`, or edit the prompt in the registry). When
installing this skill, do not let the installer's inlined prompt hardcode a cap
literal; have it name Step 1b and let the skill resolve the number.
