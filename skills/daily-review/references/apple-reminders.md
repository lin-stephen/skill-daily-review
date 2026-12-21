# Apple Reminders

Verified on macOS 27.3 on 2026-12-16. Reading uses JXA; writing uses the
`reminders` CLI. Two different tools, for the reasons below.

## Why two tools

| Need | `reminders` CLI | JXA | AppleScript |
|---|---|---|---|
| Created on date X | no such field | yes | yes |
| Completed on date X | no such field | yes | yes |
| Machine-readable output | yes | yes, native JSON | no |
| Create a reminder | yes | awkward | awkward |

So: **read with JXA, write with the CLI.** Neither alone does the job.

## Reading — `scan_reminders.py`

`scripts/scan_reminders.py` wraps the JXA below. Prefer the script; reach for
raw JXA only when debugging it.

```bash
scan_reminders.py --from 2026-12-15 --to 2026-12-15 --out <scratch>/reminders.md
scan_reminders.py --from 2026-12-15 --no-forecast      # window only
scan_reminders.py --from 2026-12-15 --lists Reminders,Work
scan_reminders.py --from 2026-12-15 --force            # ignore reminders_enabled
```

Like the other scanners it always exits 0 for data problems, prints its
`Window:` line, and carries a `## NOTES / gaps` section. Exit 2 means a bad
argument, not a bad day.

Sections it writes:

- `## Created in window` — what was deferred that day.
- `## Completed in window` — work that often leaves no commit and no Slack
  message, so no other scanner can see it.
- `## Open -- forecast` — bucketed 逾期 / 今天 / 接下來 N 天 / 沒有日期.
  **As of now, not as of the reviewed day** — it is for planning the day the
  review runs in.

### The JXA it runs

Read properties as **bulk arrays**, one Apple Event per property, not one per
reminder. Measured on 11 reminders: bulk 8s cold and 5s warm, against 24s for
the naive per-reminder loop. The gap widens with list size.

```javascript
var app = Application("Reminders");
for (var l of app.lists()) {
  var rs = l.reminders;
  var name = [].concat(rs.name());          // one Apple Event
  var done = [].concat(rs.completed());
  var cd   = [].concat(rs.creationDate());
  var xd   = [].concat(rs.completionDate());
  var dd   = [].concat(rs.dueDate());
  // ... then zip by index
}
```

`[].concat(...)` matters: a list holding a single reminder returns a bare
value rather than a one-element array.

Dates come back as JavaScript `Date`, so `.toISOString()` gives UTC ISO 8601.
Convert to local before bucketing — the work-day window is local time.

### Fields

| Field | Notes |
|---|---|
| `title` | the reminder name |
| `list` | list name |
| `completed` | boolean |
| `created` | ISO 8601 UTC |
| `completedAt` | ISO 8601 UTC, null when open |
| `due` | ISO 8601 UTC, null when undated |
| `priority` | 0 none, 1 high, 5 medium, 9 low |
| `notes` | the body text; survives Chinese round-trip |
| `id` | stable `x-apple-reminder://UUID` |

## Writing — the `reminders` CLI

`brew install keith/formulae/reminders-cli`. Binary is `reminders`, v2.5.1 as
tested.

```bash
reminders show-lists -f json
reminders show <list> -f json                      # open items
reminders show <list> --include-completed -f json
reminders add <list> "<title>" -d "2026-12-16 10:00" -n "<notes>" -p high
reminders complete <list> <index>
```

`-f/--format json` exists **only** on `show`, `show-all`, `show-lists` and
`add`. Not on `complete`, `delete`, `edit`. The README documents none of it;
the flag is declared in `Sources/RemindersLibrary/CLI.swift`.

Its JSON field names are a curated camelCase set — `dueDate externalId
isCompleted list notes priority title` — not a raw `EKReminder` dump, so they
are stable enough to script against. They differ from the JXA names above:
`dueDate` vs `due`, `isCompleted` vs `completed`.

No `search` subcommand and no recurrence support in 2.5.1.

## Tags — readable from the title, not writable

Verified on macOS 27.3 on 2026-12-21.

**Reading works.** EventKit has no tag field, so a real Reminders tag comes
back appended to the **title** as a trailing `#name` token:

```
'LogPose：Forseti 註冊 + swagger 打 endpoint 401 #titansoft'
```

`scan_reminders.py` splits that with `split_tags()` and prints the tags in the
metadata, so the title stays clean. Several tags concatenate: `title #a #b`.

The limit of reading them this way: a `#` that is **not** a tag but sits at
the end of a title is indistinguishable — `fixed issue #1234` reads as a tag
named `1234`. A `#` anywhere but the end is safe, so `C# interop` and
`issue #1234 fixed` both parse correctly.

**Writing does not.** No scriptable interface sets a tag:

| Route | Tag support |
|---|---|
| `reminders` CLI 2.5.1 | none — `add` takes only `-d`, `-p`, `-n`, `-f` |
| AppleScript / JXA | none — the `reminder` class has no tag property |
| EventKit public API | none |
| Shortcuts.app "Add New Reminder" | **has** a Tags field |
| Typing `#name` in Reminders.app | **works**, this is the real route |

Confirm the dictionary yourself rather than trusting this table to stay true:

```bash
sdef /System/Applications/Reminders.app | grep -A20 'class name="reminder"'
```

It lists `name body completed completion date due date allday due date
remind me date priority flagged` — and nothing else.

Shortcuts is the one scriptable route, through `shortcuts run <name>`, but the
shortcut has to be built by hand in the Shortcuts editor first and it can only
create new reminders, never tag existing ones. Not worth the dependency.

Putting `#name` in the title you pass to `reminders add` **does not make a
tag**. Tested 2026-12-21: `reminders add Reminders "ZZ tag write test
#side-project"` round-trips through the CLI identically to a real tag, but in
Reminders.app it stays grey literal text, not a blue tag. The CLI cannot tell
the two apart, so the round-trip proves nothing — do not re-test it this way
and do not conclude from a clean read that it worked.

So the skill writes a **category marker at the front of the note** as the
fallback it can guarantee:

```bash
reminders add Reminders "回 Erwin：rate limit" -n "[work] 12/16 11:40 #ch-sg-tw-support ..."
```

`split_category()` parses it back, and `describe()` prints it as `#work
(note)` — the `(note)` says plainly this is not a real tag. A real tag on the
title always wins and suppresses the marker. The marker vocabulary is the
`reminder_categories` setting, shipping as `["work", "personal"]`.

Be straight with the user. A marker is greppable and the scan groups by it; it
is **not** a tag and the Reminders app will not filter on it. For a real tag,
they type `#name` in the app.

## The AppleScript trap — do not use `osascript` for this

```applescript
tell application "Reminders" to tell list "Reminders" ¬
  to get {name, due date} of every reminder whose completed is false
```

This fails with `-1728` **and still prints values** — every reminder, the
completed ones included. The `whose` filter never applied. Output that looks
like an answer and is not.

Asking for one property at a time does filter correctly:

```applescript
get name of every reminder whose completed is false
```

Still, AppleScript returns locale-formatted date strings with no timezone, so
parsing them is fragile. JXA has neither problem. Use JXA.

## Permissions

Reminders access for the terminal that runs the command, in System Settings >
Privacy & Security > Reminders. No Full Disk Access, no network, no account.

A refusal shows as `-1743` or "not allowed"; `scan_reminders.py` turns that
into a gap line naming the setting to change, rather than an empty report.

## Limits to disclose

- A **deleted** reminder leaves no trace. The scan cannot see it, so "nothing
  created" is not proof nothing happened.
- For a **recurring** reminder, completing one occurrence creates the next, so
  `created` carries noise. The `reminders` CLI cannot create recurring items,
  so this only appears for reminders made in the Reminders app itself.
- `completedAt` is set when the item is completed, so re-opening and
  re-completing an item moves it into a later window.
- The forecast reads the clock at run time. Re-running the review later in the
  day gives a different 逾期 / 今天 split.
