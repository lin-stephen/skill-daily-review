# daily-review

A `/daily-review` skill for Claude Code: scans a day's local AI agent sessions,
git commits, Slack activity and Apple Reminders, interviews you about it in
繁體中文, appends a 做得好的 / 可以更好的 / 有感 / 感謝 entry to your Heptabase
journal, then plans the day ahead from what is still open.

## Install

### As a plugin (recommended)

```
/plugin marketplace add lin-stephen/skill-daily-review
/plugin install daily-review@skill-daily-review
```

Or from a shell:

```bash
claude plugin marketplace add lin-stephen/skill-daily-review
claude plugin install daily-review@skill-daily-review
```

Update later with `/plugin update daily-review`.

### As a symlinked skill (for hacking on it)

Use this if you want your edits to take effect the moment you save, with no
reinstall step:

```bash
git clone https://github.com/lin-stephen/skill-daily-review.git ~/projects/skill-daily-review
ln -s ~/projects/skill-daily-review/skills/daily-review ~/.claude/skills/daily-review
```

Note the symlink points at `skills/daily-review`, **not** the repo root — the
root is the plugin, and the skill lives one level down.

Pick one route, not both: two copies of the same skill will both load.

## Configure

Settings live in `~/.claude/daily-review.local.md` — YAML frontmatter, the same
shape as the Claude Code plugin-settings convention, but at user level because a
daily review spans the whole machine rather than one project.

```bash
python3 skills/daily-review/scripts/config.py --init   # create it, detecting values from this machine
python3 skills/daily-review/scripts/config.py --show   # effective settings, and where each came from
```

Settings live outside the repo, so they survive both install routes and a
switch between them.

| Key | Default | Meaning |
|---|---|---|
| `day_start` | `"05:00"` | local time a work day begins |
| `repo_roots` | `~/projects`, `~/src`, `~/code`, `~/work` | where to sweep for git repos |
| `repo_depth` | `6` | how deep under each root to look for `.git` |
| `git_authors` | *(empty)* | commit authors; empty falls back to your global git identity |
| `slack_user_id` | *(empty)* | empty reads your ID from the Slack tool description |
| `journal_lookback` | `7` | how many recent journal entries to read |
| `sources` | all three | which agent session stores to scan |
| `reminders_enabled` | `true` | scan Apple Reminders; `false` skips it entirely |
| `reminders_lists` | *(empty)* | which Reminders lists to read; empty means every list |
| `reminders_forecast_days` | `7` | how far ahead the start-of-day forecast looks |

Edit it whenever you like — it is read at run time, so changes apply on the next
run. **No Claude Code restart**, because none of this is a hook. A command-line
flag still beats the file, and the file beats the defaults.

The file is outside this repo and is yours alone; nothing machine-specific is
committed here.

## Use

```
/daily-review                        # yesterday
/daily-review today
/daily-review 2026-11-10
/daily-review 2026-11-10..2026-11-12 # one combined entry, filed on 11-12
/daily-review last week
```

## What it does

0. Resolve the range (default yesterday). A **work day runs 05:00–05:00**, so
   work done after midnight counts toward the day it started on.
1. Scan Claude Code, Codex CLI and Antigravity session history, then git
   commits — session repos first, then a sweep of all repos under your working
   directories — then Apple Reminders: what you created that day, what you
   completed, and what is still open.
2. Scan Slack: your messages in channels and DMs, their threads, in-channel
   follow-ups, `@`-mentions, and emoji reactions others left on your messages.
3. Read the last ~7 days of Heptabase journals for your voice, and for the
   可以更好的 items you have not closed yet.
4. Rank the 7 most significant topics — by friction, by decisions, and by
   collaboration signal. Not by hours spent.
5. Interview you in 繁體中文, **asking what you remember before showing what it
   found**, so its summary does not overwrite your memory.
6. Draft in your voice, from what survived the interview — in the house
   format taken from your own journals, provenance tags and all.
7. Show the draft, and append it to that day's journal only after you say OK.
8. Plan the day ahead: show the overdue and due-today reminders, and offer to
   turn the open 可以更好的 items into new ones. Nothing is created without
   your OK.

## Layout

```
.claude-plugin/plugin.json      plugin manifest
.claude-plugin/marketplace.json makes this repo its own one-plugin marketplace
.claude-plugin/icon.png         listing icon, 1024x1024
tools/make_icon.py              redraws that icon; stdlib only
skills/daily-review/
  SKILL.md                      the workflow
  scripts/scan_agents.py        Claude Code + Codex + Antigravity -> digest
  scripts/scan_git.py           authored commits across local repos
  scripts/scan_reminders.py     Apple Reminders: created / completed / forecast
  scripts/config.py             settings loader; --init / --show
  references/slack-scan.md      Slack query recipe and scope
  references/data-sources.md    storage formats, caps, known limitations
  references/apple-reminders.md JXA reads, CLI writes, and the AppleScript trap
  references/heptabase-journal.md CLI commands + the house journal format
```

`SKILL.md` never hardcodes its own path. It uses `<skill-dir>`, which Claude
substitutes from the base directory the harness states when the skill loads, so
the same file works under both install routes.

The icon is drawn by `tools/make_icon.py` rather than committed as an opaque
binary, so it can be changed later without a design tool:

```bash
python3 tools/make_icon.py              # -> .claude-plugin/icon.png, 1024px
python3 tools/make_icon.py --size 512 --out /tmp/preview.png
```

Shapes are signed distance fields with analytic antialiasing — no Pillow, no
ImageMagick, no SVG converter. The plugin directory accepts PNG and JPEG only,
and captures the icon the first time a plugin is submitted, so settle on it
before submitting.

The scripts are standalone — run them directly to inspect a day:

```bash
cd skills/daily-review
python3 scripts/scan_agents.py    --from 2026-11-12 --to 2026-11-12
python3 scripts/scan_git.py       --from 2026-11-12 --to 2026-11-12
python3 scripts/scan_reminders.py --from 2026-11-12 --to 2026-11-12

# plain calendar day instead of the 05:00 work day
python3 scripts/scan_agents.py --from 2026-11-12 --day-start 00:00

# just the forward look, no window report
python3 scripts/scan_reminders.py --forecast-days 14
```

All three default to `--day-start 05:00` and print the exact window they used.

## Requirements

- Python 3.9+ (stdlib only)
- The Heptabase desktop app **open**, with its CLI enabled (Settings > AI
  Features). Verified against CLI 0.11.0. Without it step 7 cannot write, and
  the skill hands you the draft as text instead.
- The Slack MCP plugin, signed in.
- macOS, for the Reminders scan. It reads through JXA and needs Reminders
  access for your terminal (System Settings > Privacy & Security > Reminders).
  Writing new reminders also needs
  [`keith/reminders-cli`](https://github.com/keith/reminders-cli):
  `brew install keith/formulae/reminders-cli`. Set `reminders_enabled: false`
  to skip all of it; the rest of the skill does not depend on it.

## Known gaps

- **Antigravity** stores transcripts in `implicit/*.pb`, which are binary. Only
  a conversation title and preview are recoverable. The skill reports this as a
  gap rather than implying the tool went unused.
- Slack `after:` / `before:` exclude the named day — the recipe uses `on:` for
  single days for this reason.
- A **deleted** reminder leaves no trace, so an empty Reminders result is not
  proof that nothing was deferred. The skill reports it as a gap.
- The Reminders forecast reads the clock at run time, not the reviewed day, so
  re-running a review later in the day shifts the 逾期 / 今天 split.
- The journal format in `skills/daily-review/references/heptabase-journal.md`
  was reverse-engineered
  from entries dated 2026-10-28 .. 2026-11-06. Its worked example is synthetic,
  so the file is safe to share; the skill reads your actual recent entries at
  run time for the real voice. If the house style drifts, update that file.

## Contributing

[AGENTS.md](AGENTS.md) lists the traps — the things that look wrong and are
not, or look harmless and break quietly. Read it before changing `SKILL.md`,
adding a scan source, or cutting a release. Claude Code and Codex both pick it
up on their own.

## License

MIT — see [LICENSE](LICENSE). Use it, fork it, adapt it; just keep the
copyright notice.
