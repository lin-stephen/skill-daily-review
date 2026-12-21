# Working on this repo

Traps only. Everything else — install, settings, what the skill does — is in
[README.md](README.md), and a second copy here would drift and then mislead.

Each entry below is something that looks wrong and is not, or looks harmless
and breaks silently. If you are about to "tidy" one of them, read its reason
first.

## Releasing

The version lives in **two** files and they must agree:

- `.claude-plugin/plugin.json` → `version`
- `.claude-plugin/marketplace.json` → `plugins[0].version`

```bash
# 1. bump both, 2. commit, 3. then:
claude plugin tag --push .          # creates daily-review--v{version}
claude plugin tag --dry-run .       # see what it would do first
```

`claude plugin tag` refuses to tag when the two disagree. That is the whole
point of declaring the version twice; do not drop it from the marketplace
entry to silence a mismatch, bump both.

**`plugin.json` wins at install time.** The marketplace entry is declarative.
So a mismatch is not cosmetic: the tag would name a version nobody installs.

Run `claude plugin validate .` before tagging. It should report "nothing to
report".

Tags do not gate anything — installs resolve to the default-branch tip. The
tag is a marker for diffing one release against the next.

## `<skill-dir>` in SKILL.md is deliberate

`SKILL.md` writes every script call as:

```bash
python3 <skill-dir>/scripts/scan_git.py --from ...
```

**Do not replace `<skill-dir>` with a real path.** It is not a placeholder
someone forgot to fill in. Claude substitutes it at run time from the
`Base directory for this skill:` line the harness prints when the skill loads.

There is no literal path that is correct in both layouts:

| Installed as | the scripts live at |
|---|---|
| plugin | `~/.claude/plugins/…/daily-review/skills/daily-review/scripts/` |
| symlinked skill | `~/.claude/skills/daily-review/scripts/` |

A hardcoded path works on the machine you test it on and fails for everyone
who installed the plugin, with a bare "no such file". This exact bug shipped
once and was caught only when the repo was packaged.

## Two install layouts

The **repo root is the plugin**; the skill sits at `skills/daily-review/`.

So the contributor symlink points one level down, not at the root:

```bash
ln -s ~/projects/skill-daily-review/skills/daily-review ~/.claude/skills/daily-review
```

Pointing it at the repo root gives a directory with no `SKILL.md`, and the
skill simply never loads — no error, it is just absent.

Never both routes on one machine: the skill loads twice.

Settings live at `~/.claude/daily-review.local.md`, outside the repo, so they
survive either route and a switch between them. Nothing machine-specific is
committed here.

## The scanner contract

`scan_agents.py`, `scan_git.py` and `scan_reminders.py` all follow it, and a
new source must too:

- flags `--from` / `--to` / `--day-start` / `--out` / `--config`
- a `Window:` line in the header, stating the exact bounds used
- a `## NOTES / gaps` section whenever a source misbehaves
- **exit 0 for data problems**, exit 2 only when it cannot start at all — a
  bad argument, or no usable identity (`scan_git.py` with no author pattern)

The exit code split matters. A source that returned nothing is a blind spot
the skill must disclose to the user, not a failure that aborts the review.
Never let an empty result read as "nothing happened".

A missing permission, an empty store and a tool that is not installed are all
data problems: report them in `## NOTES / gaps` and exit 0.

A work day runs **05:00 to 05:00** by default, so work after midnight counts
toward the day it started on. Do not reimplement that: use `parse_day_start`
and `current_work_day`.

`config.py` ignores unknown keys instead of failing, so an old settings file
keeps working when new keys appear. Keep new keys optional with a sane
default for the same reason.

## Apple Reminders: read with JXA, write with the CLI

Read through `osascript -l JavaScript`. **Not** AppleScript:

```applescript
get {name, due date} of every reminder whose completed is false
```

fails with `-1728` **and still prints values** — every reminder, completed
ones included. The `whose` filter never applied. It is output that looks like
an answer and is not, which is worse than an error.

Read properties as bulk arrays (`list.reminders.name()`), one Apple Event per
property rather than one per reminder: 8s cold against 24s for the naive loop.

Writing uses the `reminders` CLI (`keith/reminders-cli`), which has no
`creationDate` or `completionDate` and so cannot do the reading half.

Field names differ between the two — JXA `due` / `completed` against the CLI's
`dueDate` / `isCompleted`. Do not mix them.

Tags **read** but do not **write**. EventKit has no tag field, so a real tag
arrives appended to the title as a trailing `#name`; `split_tags()` pulls it
off. Nothing scriptable sets one — not the CLI, not AppleScript, not JXA, not
EventKit — so do not go looking for the flag again. The skill writes a
`[category] ` marker at the front of the note as its fallback, printed as
`#x (note)` so it never passes for a real tag.

Do not "fix" this by putting `#name` in the title: tested 2026-12-21, it stays
literal text in the app. It reads back through the CLI exactly like a real
tag, so that round-trip is not evidence — only a human looking at
Reminders.app can tell them apart.

Full detail: [`skills/daily-review/references/apple-reminders.md`](skills/daily-review/references/apple-reminders.md).

## The icon

`.claude-plugin/icon.png` is generated — edit `tools/make_icon.py` and re-run
it, do not hand-edit the PNG:

```bash
python3 tools/make_icon.py
```

Stdlib only, by necessity: the plugin directory rejects SVG and WebP, and this
repo assumes no Pillow, no ImageMagick and no SVG converter. Keep it that way.

The directory captures the icon on **first submission** and ignores later
changes, so settle the mark before submitting.
