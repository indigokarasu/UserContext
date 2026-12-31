# Size limits

USER.md has two limits, and they can disagree. `context_file_max_chars` is the
harness limit: over it, the middle of the file is dropped on load, which can
take the block or another section with it. `memory.user_char_limit` belongs to
the memory tool: over it, the tool warns on every load and refuses to add
anything. `daily.py` reads both from the profile's `config.yaml` and uses the
smaller one. For any other target file it uses `context_file_max_chars`, or
`--cap` when the job gives a number. With nothing set, the limit is 20,000
characters.

It leaves a margin of a tenth of the limit, between 50 and 200 characters, when
there is room for one. The margin was once a flat 500, which no real file could
meet, and the job spent weeks fighting the cleanup that trimmed after it.

When the full block does not fit, it is written shorter, in steps: fewer events
from yesterday and later in the week, then no locations, then fewer events
today. A day that loses events says so with their times (`3 more: 15:00-16:00,
...`), and the Gaps line names a part that was left out. If even the shortest block does not fit, nothing is written, the exit
code is 4, and `daily.py read` still works.

If the file keeps growing back after someone trims it, the limit the job was
given is wrong. Do not put a number in the job's prompt. A number there beats
anything written here.
