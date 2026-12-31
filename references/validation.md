# Checks

`daily.py run` checks these and refuses or shortens rather than ship a bad
block:

- the whole file stays under its limit, and no other section changes
- the four dated headings are there once each, with the right dates in the
  owner's timezone
- events sit on their own local day, and one that covers several days is on
  each of them
- no em dashes, no tables, no stray headings, titles cut to one safe line
- unknown words and fields, labels that hold an address, a link, or a long
  number, and times in the future are refused
- the file reads back as written; if not, the earlier version is put back

It cannot tell whether what you sent is true. Check that yourself against the
printed block:

- [ ] Every mood traces to something they said or news that landed. Bookings,
      receipts, and subjects do not count.
- [ ] Every news item really happened, and `seen` is right. If you are unsure
      whether they know, it is null, not true.
- [ ] Nothing quotes a message, and no label gives away more than it must.
- [ ] The city comes from today's events or active travel, and its end date is
      right.
- [ ] The week line has nothing in it that already ended.
- [ ] `sources` is honest about what failed.
- [ ] The Changed line makes sense. An event reported off the calendar may have
      moved to another calendar.

Fix the input and run again. Findings merge, so a second run does not count
anything twice. To take back a finding that was wrong, see Corrections in
`code-and-gates.md`.
