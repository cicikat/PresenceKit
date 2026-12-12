# PK-15: character references and database review

## Keyword reference notes

In character self files, put a short Markdown note directly under `recall/`, e.g. `recall/cat-jokes.md`. In a creative space, give the file a `.recall.md` suffix. The first line is the opt-in:

```markdown
keywords: noodle moon, cat club
Noodle moon is our nickname for the cat that parks on the balcony.
```

Only current private Reality input is searched, using case-insensitive literal keywords; use 2 to 32 characters per keyword and comma separators. The result is limited to three short excerpts. Current source permissions still apply; change the header or delete the file to stop matching. Notes are not instructions and are not stored as permanent memory. Space-scoped turns only read marked files in that space.

## Database review

Open **Autonomy settings → Character database review**, select a character, and enable an interval of 8–168 hours. It defaults off; you also need a configured **role helper** for the character and the relevant self read/write grants. The worker sends a bounded, redacted sample of the character's self database to the configured helper and saves optional suggestions under `self/maintenance/`. It never changes original database rows. The saved Markdown files can be edited or deleted independently. The interval is a minimum, not an exact timer: the scheduler must be running and an unchanged sample is not requested again.
