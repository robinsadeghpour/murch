#!/usr/bin/env python3
"""Are repeat fixes going down? python3 scripts/trends.py [--days 7] [--json]

Compares the last completed UTC days with the equal period before them, using only the
local first-parent history of HEAD. Commit subjects are read to classify and never shown.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import sys

git_command = runpy.run_path(str(Path(__file__).resolve().with_name("shared.py")))["git_command"]

MAX_COMMITS = 20000
MIN_SAMPLE = 10  # below this a percentage or direction says more than the data does
TOP = 5
REVERT = re.compile(r'\W*revert\b(?!\W+(?:revert|reapply)\b)', re.I)
FIX = re.compile(
    r"\W*(?:bug|hot)?fix(?:es|ed)?\b(?!-)"
    r"|merge (?:pull request #\d+ from [^/\s]+/|(?:remote-tracking )?branch '(?:origin/)?)"
    r"(?:bug|hot)?fix(?:es)?[/_-]", re.I)
# Touched by most releases, so sharing one does not mean the same code was fixed twice.
ROUTINE = re.compile(
    r"(?:changelog|changes|version)(?:\.\w+)?|.*[.-]lock(?:\.\w+)?|package-lock\.json|bun\.lockb"
    r"|npm-shrinkwrap\.json|go\.sum|(?:package|plugin)\.json|pyproject\.toml|cargo\.toml", re.I)
METRICS = (
    ("Fixes", "fixes", "commits"),
    ("Reverts", "reverts", "commits"),
    ("Repeat corrections", "repeat_corrections", "corrections"),
    ("Files corrected 2+ times", "files_corrected_again", "files_corrected"),
)


class HistoryError(Exception):
    pass


def git(root, *args, stdin=""):
    command, env = git_command(*args)
    try:
        result = subprocess.run(command, cwd=root, env=env, input=stdin.encode(),
                                capture_output=True, timeout=30, check=True)
    except FileNotFoundError:
        raise HistoryError("Git is not installed.")
    except subprocess.TimeoutExpired:
        raise HistoryError("Git took over 30 seconds. Try fewer --days.")
    except subprocess.CalledProcessError:
        return None
    return result.stdout.decode("utf-8", "replace")


def read_history(root):
    """Newest first: (hash, short hash, first parent, is merge, time, kind)."""
    shallow = git(root, "rev-parse", "--is-shallow-repository")
    if shallow is None:
        raise HistoryError("No readable Git project here. Run this inside one.")
    if git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}") is None:
        raise HistoryError("This Git project has no commits yet.")
    log = git(root, "log", "--first-parent", f"--max-count={MAX_COMMITS}", "--no-color",
              "--encoding=UTF-8", "--format=%H%x00%h%x00%P%x00%ct%x00%s", "HEAD", "--")
    if log is None:
        raise HistoryError("Git could not read this project's history.")
    commits = []
    for line in log.rstrip("\n").split("\n"):
        full, short, parents, when, subject = line.split("\0", 4)
        kind = "revert" if REVERT.match(subject) else "fix" if FIX.match(subject) else None
        parents = parents.split()
        commits.append((full, short, parents[0] if parents else "", len(parents) > 1, int(when), kind))
    return commits, shallow.strip() == "true"


def changed_files(root, commits):
    """Files each commit changed against its first parent, without routine release files."""
    files = {commit[0]: set() for commit in commits}
    if not commits:
        return files
    output = git(root, "diff-tree", "--stdin", "--root", "-r", "-z", "--name-only", "--no-renames",
                 stdin="".join(f"{c[0]} {c[2]}".strip() + "\n" for c in commits))
    if output is None:
        raise HistoryError("Some file history is missing from this clone, so no trend is shown.")
    current = None
    for item in output.split("\0"):
        if item in files:
            current = files[item]
        elif item and not ROUTINE.fullmatch(PurePosixPath(item).name):
            current.add(item)
    return files


def measure(commits, files):
    corrections = [c for c in commits if c[5]]
    touched, repeats = defaultdict(list), 0
    for commit in reversed(corrections):  # oldest first
        repeats += any(name in touched for name in files[commit[0]])
        for name in files[commit[0]]:
            touched[name].append(commit[1])
    again = {name: ids for name, ids in touched.items() if len(ids) > 1}
    counts = {
        "commits": len(commits),
        "merges": sum(c[3] for c in commits),
        "fixes": sum(c[5] == "fix" for c in commits),
        "reverts": sum(c[5] == "revert" for c in commits),
        "corrections": len(corrections),
        "repeat_corrections": repeats,
        "files_corrected": len(touched),
        "files_corrected_again": len(again),
    }
    return counts, again


def report(root, days, now=None):
    commits, shallow = read_history(root)
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0)
    middle, start = today - timedelta(days=days), today - timedelta(days=2 * days)
    oldest = commits[-1][4]
    cut_off = shallow or len(commits) == MAX_COMMITS
    comparable, note = oldest < start.timestamp(), None
    if not comparable:
        since = datetime.fromtimestamp(oldest, timezone.utc).date()
        note = (f"This clone's readable history stops at {since}. Periods it does not cover are left out."
                if cut_off else f"History starts on {since}, so there is no full earlier period to compare.")

    selected = {}
    for name, begin, end in (("recent", middle, today), ("previous", start, middle)):
        if oldest < begin.timestamp() or not cut_off:
            selected[name] = [c for c in commits if begin.timestamp() <= c[4] < end.timestamp()]
    files = changed_files(root, [c for group in selected.values() for c in group if c[5]])

    result = {"head": commits[0][1], "days": days, "timezone": "UTC", "comparable": comparable, "note": note}
    again = {}
    for name, begin, end in (("recent", middle, today), ("previous", start, middle)):
        counts = None
        if name in selected:
            counts, repeated = measure(selected[name], files)
            again = repeated if name == "recent" else again
        result[name] = {"from": str(begin.date()), "through": str((end - timedelta(days=1)).date()),
                        "counts": counts}
    result["change"] = {key: change(result, key, total) for _, key, total in METRICS}
    ranked = sorted(again.items(), key=lambda item: (-len(item[1]), item[0]))[:TOP]
    result["hotspots"] = [{"file": name, "corrections": len(ids), "latest_commits": ids[-TOP:][::-1]}
                          for name, ids in ranked]
    result["latest_reverts"] = [c[1] for c in selected.get("recent", []) if c[5] == "revert"][:TOP]
    return result


def change(result, key, total):
    if not result["comparable"]:
        return "not comparable"
    now, before = result["recent"]["counts"], result["previous"]["counts"]
    if min(now[total], before[total]) < MIN_SAMPLE:
        return "too few to compare"
    difference = now[key] * before[total] - before[key] * now[total]
    return "lower share" if difference < 0 else "higher share" if difference else "same share"


def cell(counts, key, total):
    if counts is None:
        return "not available"
    if not counts[total]:
        return "none to count"
    share = f" ({counts[key] / counts[total]:.0%})" if counts[total] >= MIN_SAMPLE else ""
    return f"{counts[key]} of {counts[total]}{share}"


def render(result):
    recent, previous = result["recent"], result["previous"]
    rows = [("", *(f"{p['from']} to {p['through']}" for p in (recent, previous)), "Change")]
    rows += [(label, cell(recent["counts"], key, total), cell(previous["counts"], key, total),
              result["change"][key]) for label, key, total in METRICS]
    lines = [f"Fix and rework trends at {result['head']}, {result['days']} completed UTC day(s) per period", ""]
    lines += [f"{a:<26}{b:<26}{c:<26}{d}".rstrip() for a, b, c, d in rows]
    if result["note"]:
        lines += ["", result["note"]]
    if result["hotspots"]:
        lines += ["", "Corrected more than once in the recent period:"]
        for spot in result["hotspots"]:
            name = "".join(ch if ch.isprintable() else "?" for ch in spot["file"])
            lines.append(f"  {name}: {spot['corrections']} ({', '.join(spot['latest_commits'])})")
    if result["latest_reverts"]:
        lines += ["", f"Recent reverts: {', '.join(result['latest_reverts'])}"]
    merges = sum((p["counts"] or {}).get("merges", 0) for p in (recent, previous))
    if merges:
        lines += ["", f"{merges} merge commit(s) could only be classified by branch name."]
    lines += ["", "Fixes and reverts are recognized by how the commit subject starts. Corrections are both.",
              "Repeats share a file with an earlier correction in the same period, not always the same bug.",
              "Changelogs, lockfiles and package manifests are ignored. These are leads, not proof of cause."]
    return "\n".join(lines)


def day_count(value):
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 365:
        raise argparse.ArgumentTypeError("use a whole number from 1 to 365")
    return int(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=day_count, default=7, help="completed days per period (default 7)")
    parser.add_argument("--json", action="store_true", help="print the same counts as JSON")
    args = parser.parse_args()
    try:
        result = report(os.getcwd(), args.days)
    except HistoryError as error:
        sys.exit(str(error))
    print(json.dumps(result, indent=2) if args.json else render(result))


if __name__ == "__main__":
    main()
