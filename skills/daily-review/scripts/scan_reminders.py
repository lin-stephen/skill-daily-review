#!/usr/bin/env python3
"""Report Apple Reminders activity for a work day, plus a forward look.

Three questions, because a daily review runs at the start of the next work
day and all three are useful then:

  1. What was created in the window?  -- what the user chose to defer.
  2. What was completed in the window? -- work that often leaves no commit
     and no Slack message, so no other scanner can see it.
  3. What is still open?               -- the forecast for the day ahead.

Reading is done with JXA (`osascript -l JavaScript`), not the `reminders`
CLI and not AppleScript:

  * The `reminders` CLI has no creationDate or completionDate field, so it
    cannot answer questions 1 and 2 at all.
  * AppleScript can read both dates, but returns locale-formatted date
    strings, and a record-shaped `whose` filter fails with error -1728 while
    still printing unfiltered values -- output that looks like an answer and
    is not. See references/apple-reminders.md.

JXA returns real JSON with ISO 8601 timestamps. Properties are read as bulk
arrays (`list.reminders.name()`), one Apple Event per property rather than
one per reminder: measured 8s cold / 5s warm, against 24s for the naive
per-reminder form.

This script never writes. Creating a reminder is a separate, explicit step
that uses the `reminders` CLI after the user approves it.

Usage
  scan_reminders.py --from 2026-12-15 --to 2026-12-15
  scan_reminders.py --from 2026-12-15 --out reminders.md --forecast-days 14
  scan_reminders.py --from 2026-12-15 --lists Reminders,Work
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

DAY_START_DEFAULT = "05:00"
FORECAST_DAYS_DEFAULT = 7
OSASCRIPT_TIMEOUT = 90
DEFAULTS_FALLBACK = {"day_start": DAY_START_DEFAULT,
                     "reminders_enabled": True,
                     "reminders_lists": [],
                     "reminders_forecast_days": FORECAST_DAYS_DEFAULT}

# config.py sits next to this script; tolerate its absence so the scanner
# still runs standalone.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import config as drconfig
except ImportError:                                    # pragma: no cover
    drconfig = None


def load_settings(explicit):
    if drconfig is None:
        return dict(DEFAULTS_FALLBACK), {}
    return drconfig.load(explicit)


# ---------------------------------------------------------------------------
# Bulk property reads: one Apple Event per property per list, not per
# reminder. Guard every property, because a list that holds no reminders
# returns a bare value rather than an array.
# ---------------------------------------------------------------------------
JXA = r"""
function run() {
  var app = Application("Reminders");
  var out = [];
  var lists;
  try { lists = app.lists(); } catch (e) { return JSON.stringify({error: String(e)}); }
  for (var li = 0; li < lists.length; li++) {
    var l = lists[li], ln;
    try { ln = l.name(); } catch (e) { continue; }
    var rs = l.reminders, name, done, cd, xd, dd, pr, bd, id;
    try {
      name = [].concat(rs.name());
      done = [].concat(rs.completed());
      cd   = [].concat(rs.creationDate());
      xd   = [].concat(rs.completionDate());
      dd   = [].concat(rs.dueDate());
      pr   = [].concat(rs.priority());
      bd   = [].concat(rs.body());
      id   = [].concat(rs.id());
    } catch (e) { continue; }
    for (var i = 0; i < name.length; i++) {
      out.push({
        list: ln,
        title: name[i],
        completed: done[i] === true,
        created:     (cd[i] && cd[i].toISOString) ? cd[i].toISOString() : null,
        completedAt: (xd[i] && xd[i].toISOString) ? xd[i].toISOString() : null,
        due:         (dd[i] && dd[i].toISOString) ? dd[i].toISOString() : null,
        priority: pr[i] || 0,
        notes: bd[i] || null,
        id: id[i]
      });
    }
  }
  return JSON.stringify(out);
}
"""


def fetch():
    """Return (reminders, problems). Never raises; an empty list is a gap."""
    try:
        p = subprocess.run(["osascript", "-l", "JavaScript", "-e", JXA],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=OSASCRIPT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [], ["osascript timed out after %ds; is Reminders able to "
                    "launch?" % OSASCRIPT_TIMEOUT]
    except OSError as exc:
        return [], ["cannot run osascript: %s" % exc]

    err = p.stderr.decode("utf-8", "replace").strip()
    raw = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0:
        hint = ""
        if "-1743" in err or "not allowed" in err.lower():
            hint = ("  -- grant Reminders access to this terminal in System "
                    "Settings > Privacy & Security > Reminders")
        return [], ["osascript failed: %s%s" % (err.splitlines()[0] if err
                                                else "rc=%d" % p.returncode,
                                                hint)]
    if not raw:
        return [], ["osascript returned nothing"]
    try:
        # Be tolerant of a leading warning line.
        start = min((i for i in (raw.find("["), raw.find("{")) if i >= 0),
                    default=-1)
        data = json.loads(raw[start:] if start >= 0 else raw)
    except ValueError as exc:
        return [], ["cannot parse osascript output: %s" % exc]

    if isinstance(data, dict) and data.get("error"):
        return [], ["Reminders returned an error: %s" % data["error"]]
    if not isinstance(data, list):
        return [], ["unexpected osascript output shape"]
    return data, []


# ---------------------------------------------------------------------------
def parse_day_start(value):
    """'5', '05', '5:30' or '05:00' -> (hour, minute)."""
    raw = str(value).strip()
    hh, _, mm = raw.partition(":")
    try:
        hour, minute = int(hh), int(mm or 0)
    except ValueError:
        raise ValueError("--day-start must look like 5 or 05:00, got %r" % value)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("--day-start out of range: %r" % value)
    return hour, minute


def current_work_day(hour, minute, now=None):
    """The work day 'now' belongs to: before the cutoff, that is yesterday."""
    now = now or datetime.now().astimezone()
    return (now - timedelta(hours=hour, minutes=minute)).date()


def to_local(iso):
    """'2026-12-15T06:05:04.000Z' -> aware datetime in this machine's zone."""
    if not iso:
        return None
    try:
        txt = iso.replace("Z", "+00:00")
        return datetime.fromisoformat(txt).astimezone()
    except ValueError:
        return None


def stamp(dt, ref_date):
    """Time only when it falls on ref_date, otherwise date and time."""
    if dt is None:
        return "no date"
    return dt.strftime("%H:%M") if dt.date() == ref_date \
        else dt.strftime("%Y-%m-%d %H:%M")


PRIORITY_NAME = {0: "", 1: "high", 5: "medium", 9: "low"}

# Real Reminders tags come back appended to the title, as trailing "#name"
# tokens -- EventKit has no separate tag field, so this suffix is the only way
# a scan can see them. A tag name holds no whitespace and no "#".
TAG_RE = re.compile(r"(?:\s+#([^\s#]+))+\s*$")
TAG_TOKEN_RE = re.compile(r"#([^\s#]+)")

# Fallback for reminders this skill created: Apple exposes no API to WRITE a
# tag, so the skill puts a "[category] " marker at the front of the note. Read
# it only when the title carries no real tag.
CATEGORY_RE = re.compile(r"^\s*\[([^\[\]\n]{1,40})\]\s*")


def split_tags(title):
    """'do thing #work #b2c' -> ('do thing', ['work', 'b2c'])."""
    title = (title or "").rstrip()
    m = TAG_RE.search(title)
    if not m:
        return title, []
    tags = TAG_TOKEN_RE.findall(title[m.start():])
    return title[:m.start()].rstrip(), tags


def split_category(notes):
    """'[work] body' -> ('work', 'body'); no marker -> (None, notes)."""
    notes = (notes or "").strip()
    m = CATEGORY_RE.match(notes)
    if not m:
        return None, notes
    return m.group(1).strip(), notes[m.end():].strip()


def describe(r, ref_date, field):
    dt = to_local(r.get(field))
    title, tags = split_tags(r.get("title"))
    bits = ["- [%s] %s" % (stamp(dt, ref_date), title or "(untitled)")]
    category, body = split_category(r.get("notes"))
    meta = []
    if tags:
        meta.extend("#" + t for t in tags)
    elif category:
        # no real tag; the skill's own note marker is the next best thing
        meta.append("#%s (note)" % category)
    if r.get("list"):
        meta.append(r["list"])
    pr = PRIORITY_NAME.get(r.get("priority") or 0, "")
    if pr:
        meta.append(pr)
    due = to_local(r.get("due"))
    if due and field != "due":
        meta.append("due " + due.strftime("%Y-%m-%d %H:%M"))
    if meta:
        bits.append("  (%s)" % ", ".join(meta))
    line = "".join(bits)
    if body:
        flat = " ".join(body.split())
        if len(flat) > 220:
            flat = flat[:217] + "..."
        line += "\n    > %s" % flat
    return line


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None, help="settings file to use")
    ap.add_argument("--from", dest="date_from", default=None,
                    help="first work day, YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--to", dest="date_to", default=None,
                    help="last work day, YYYY-MM-DD (default: same as --from)")
    ap.add_argument("--day-start", default=None,
                    help="local time a work day begins (default %s)"
                         % DAY_START_DEFAULT)
    ap.add_argument("--lists", default=None,
                    help="comma-separated list names to include "
                         "(default: every list)")
    ap.add_argument("--forecast-days", type=int, default=None,
                    help="how far ahead the forecast looks (default %d)"
                         % FORECAST_DAYS_DEFAULT)
    ap.add_argument("--no-forecast", action="store_true",
                    help="report the window only, no forward look")
    ap.add_argument("--force", action="store_true",
                    help="scan even when reminders_enabled is false")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    settings, _ = load_settings(args.config)
    if not args.force and settings.get("reminders_enabled") is False:
        msg = ("# Apple Reminders\n\n## NOTES / gaps\n"
               "- skipped: reminders_enabled is false in %s\n"
               % settings.get("_path", "the settings file"))
        if args.out:
            Path(args.out).write_text(msg, encoding="utf-8")
            sys.stderr.write("wrote %s (skipped: reminders_enabled false)\n"
                             % args.out)
        else:
            sys.stdout.write(msg)
        return 0

    day_start = args.day_start or settings.get("day_start") or DAY_START_DEFAULT
    try:
        hour, minute = parse_day_start(day_start)
    except ValueError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2

    date_from = args.date_from or str(current_work_day(hour, minute)
                                      - timedelta(days=1))
    try:
        d_from = datetime.strptime(date_from, "%Y-%m-%d").date()
        d_to = datetime.strptime(args.date_to or date_from, "%Y-%m-%d").date()
    except ValueError:
        sys.stderr.write("dates must be YYYY-MM-DD\n")
        return 2
    if d_to < d_from:
        d_from, d_to = d_to, d_from

    tz = datetime.now().astimezone().tzinfo
    start = datetime.combine(d_from, dtime(hour, minute)).replace(tzinfo=tz)
    end = (datetime.combine(d_to, dtime(hour, minute)).replace(tzinfo=tz)
           + timedelta(days=1))

    if args.lists is not None:
        wanted = [s.strip() for s in args.lists.split(",") if s.strip()]
    else:
        wanted = [str(s).strip() for s in (settings.get("reminders_lists") or [])
                  if str(s).strip()]
    try:
        horizon = int(args.forecast_days if args.forecast_days is not None
                      else settings.get("reminders_forecast_days")
                      or FORECAST_DAYS_DEFAULT)
    except (TypeError, ValueError):
        horizon = FORECAST_DAYS_DEFAULT
    horizon = max(1, min(horizon, 90))

    items, problems = fetch()
    all_lists = sorted({r.get("list") for r in items if r.get("list")})
    if wanted:
        missing = [w for w in wanted if w not in all_lists]
        problems.extend("list not found: %s" % m for m in missing)
        items = [r for r in items if r.get("list") in wanted]

    created, completed = [], []
    for r in items:
        c = to_local(r.get("created"))
        if c and start <= c < end:
            created.append(r)
        x = to_local(r.get("completedAt"))
        if x and start <= x < end:
            completed.append(r)
    created.sort(key=lambda r: r.get("created") or "")
    completed.sort(key=lambda r: r.get("completedAt") or "")

    # The forecast is about now, not about the reviewed day.
    now = datetime.now().astimezone()
    today = now.date()
    overdue, due_today, soon, undated = [], [], [], []
    for r in items:
        if r.get("completed"):
            continue
        d = to_local(r.get("due"))
        if d is None:
            undated.append(r)
        elif d < now:
            overdue.append(r)
        elif d.date() == today:
            due_today.append(r)
        elif d.date() <= today + timedelta(days=horizon):
            soon.append(r)
    for bucket in (overdue, due_today, soon):
        bucket.sort(key=lambda r: r.get("due") or "")
    undated.sort(key=lambda r: r.get("created") or "")

    span = str(d_from) if d_from == d_to else "%s .. %s" % (d_from, d_to)
    out = []
    out.append("# Apple Reminders -- work day %s" % span)
    out.append("")
    out.append("Window: %s -> %s (local)"
               % (start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M")))
    out.append("Lists: %s" % (", ".join(wanted) if wanted
                              else (", ".join(all_lists) or "none found")))
    out.append("Reminders seen: %d (%d open, %d completed)"
               % (len(items), sum(1 for r in items if not r.get("completed")),
                  sum(1 for r in items if r.get("completed"))))
    out.append("")

    if problems:
        out.append("## NOTES / gaps")
        for p in problems[:10]:
            out.append("- %s" % p)
        out.append("")
    if not items and not problems:
        out.append("## NOTES / gaps")
        out.append("- Reminders holds no items, or none in the chosen lists")
        out.append("")

    out.append("## Created in window (%d)" % len(created))
    out.append("")
    if created:
        out.extend(describe(r, d_from, "created") for r in created)
    else:
        out.append("_Nothing created in this window._")
    out.append("")

    out.append("## Completed in window (%d)" % len(completed))
    out.append("")
    if completed:
        out.extend(describe(r, d_from, "completedAt") for r in completed)
    else:
        out.append("_Nothing completed in this window._")
    out.append("")

    if not args.no_forecast:
        total = len(overdue) + len(due_today) + len(soon) + len(undated)
        out.append("## Open -- forecast as of %s (%d)"
                   % (now.strftime("%Y-%m-%d %H:%M"), total))
        out.append("")
        for label, bucket in (("逾期 overdue", overdue),
                              ("今天 due today", due_today),
                              ("接下來 %d 天 next %d days" % (horizon, horizon), soon),
                              ("沒有日期 no due date", undated)):
            if not bucket:
                continue
            out.append("### %s (%d)" % (label, len(bucket)))
            out.append("")
            out.extend(describe(r, today, "due") for r in bucket)
            out.append("")

    text = "\n".join(out).rstrip() + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        sys.stderr.write("wrote %s (%d created, %d completed, %d open)\n"
                         % (args.out, len(created), len(completed),
                            sum(1 for r in items if not r.get("completed"))))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
