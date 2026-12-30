#!/usr/bin/env python3
"""Find substantial code blocks that a change duplicates. Read-only, optional.

Compares files as they are on disk, tracked or untracked, with HEAD, or with the merge base
of HEAD and --base. The index is not read separately: a copy that is staged but already
undone on disk shows up only once committed, with --base.

A finding is at least 10 consecutive meaningful lines, 8 of them different and 200
characters in total, now present more often than before, that match other code exactly
apart from indentation. Blank lines, comments, imports and bare brackets do not count.
Moved code and old copies pass.

Exit codes: 0 clean, 1 new duplicates, 2 invalid or incomplete run.
Prints paths and line numbers, never code. If the project already runs a duplicate-code
tool (jscpd, PMD CPD, SonarQube), prefer it: it also finds renamed and near copies.
"""

import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import os
import re
import runpy
import stat
import subprocess
import sys

WINDOW, MIN_DISTINCT, MIN_CHARS = 10, 8, 200
MAX_FILES, MAX_BYTES = 20_000, 100_000_000
MAX_CHANGED_BYTES, MAX_FILE_BYTES = 10_000_000, 1_000_000
MAX_SHOWN = 50

HASH_COMMENTS = {"py", "rb", "sh", "bash", "zsh", "ex", "exs"}
SOURCE = HASH_COMMENTS | set(
    "js jsx mjs cjs ts tsx mts cts vue svelte go rs java kt kts swift c h cc cpp cxx hpp "
    "m mm cs php scala dart lua".split())
SKIP_DIRS = set(
    "node_modules vendor third_party dist generated __generated__ migrations fixtures "
    "test tests __tests__ spec specs __snapshots__".split())
SKIP_NAMES = re.compile(r"^test_|_test\.|[._-](test|spec|min|gen|generated|pb)\.|_pb2", re.I)
GENERATED = re.compile(rb"@generated|\bDO NOT EDIT\b")
IMPORT = re.compile(
    rb"(import\b(?!\()|from\s+\S+\s+import\b|export\s*(type\s*)?[*{]|#\s*(include|import)\b"
    rb"|use\s|using\s+[\w.:]+|package\s|require\b|(const|let|var)\s.*=\s*require\()")
WORD = re.compile(rb"[\w\x80-\xff]")


class Incomplete(Exception):
    """The check could not cover what it promises."""


@lru_cache(None)
def shared():
    # Loaded during the check, so a broken install exits 2 and not 1.
    return runpy.run_path(os.path.join(os.path.dirname(os.path.realpath(__file__)), "shared.py"))


def git(root, *args, data=b""):
    # Plumbing that never reads work tree content, so filters and diff drivers cannot run.
    command, env = shared()["git_command"](*args)
    try:
        result = subprocess.run(command, cwd=root, input=data, capture_output=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise Incomplete(f"git {args[0]} could not run or timed out") from None
    return result.stdout if result.returncode == 0 else None


def in_scope(path):
    *folders, name = path.split("/")
    return (name.rpartition(".")[2].lower() in SOURCE and not SKIP_NAMES.search(name)
            and not SKIP_DIRS.intersection(part.lower() for part in folders))


def read(root, path, limit):
    """Return bytes, or None for a missing file, a symlink or anything not a regular file."""
    full = os.path.join(root, path)
    parent = os.path.dirname(full)
    if os.path.realpath(parent) != parent or os.path.islink(full):
        return None
    try:
        fd = os.open(full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = file.read(limit + 1)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        raise Incomplete(f"could not read {show(path)}") from None
    if len(data) > limit:
        raise Incomplete(f"more than {MAX_BYTES // 1_000_000} MB of source")
    return data


def meaningful(path, data):
    """Return [(stripped line, line number)] without blanks, comments, imports and brackets."""
    if b"\0" in data or GENERATED.search(data[:1000]):
        return []
    extension = path.rpartition(".")[2].lower()
    comment = b"#" if extension in HASH_COMMENTS else b"--" if extension == "lua" else b"//"
    lines, until, skipping = [], None, False
    for number, line in enumerate(data.splitlines(), 1):
        line = line.strip()
        if until:  # inside a block comment, a multi-line string or a multi-line import
            skip = skipping
            if line.startswith((b")", b"}")) if until == b")" else until in line:
                until = None
        elif line.startswith(comment):
            continue
        elif comment == b"//" and line.startswith((b"/*", b"{/*")):
            skip, skipping = True, True
            until = None if b"*/" in line else b"*/"
        elif IMPORT.match(line):
            skip, skipping = True, True
            opened = line.endswith((b"(", b"{")) and not line.startswith(b"using")
            until = b")" if opened else None
        else:
            skip = False
            for quote in (b'"""', b"'''") if extension == "py" else ():
                if quote in line:
                    skip = skipping = line.startswith(quote)  # a docstring, not a value
                    until = quote if line.count(quote) % 2 else None
                    break
        if not skip and WORD.search(line):
            lines.append((line, number))
    return lines


def windows(lines):
    for i in range(len(lines) - WINDOW + 1):
        block = tuple(line for line, _ in lines[i:i + WINDOW])
        if len(set(block)) >= MIN_DISTINCT and sum(map(len, block)) >= MIN_CHARS:
            yield i, hash(block), block


def compare(before, after, unchanged):
    """before/after: {path: lines} of changed files. unchanged: {path: bytes}."""
    old_lines = Counter(line for lines in before.values() for line, _ in lines)
    new_lines = Counter(line for lines in after.values() for line, _ in lines)
    old = {path: Counter(key for _, key, _ in windows(lines)) for path, lines in before.items()}
    new = {path: Counter(key for _, key, _ in windows(lines)) for path, lines in after.items()}
    old_total, new_total = Counter(), Counter()
    for total, counts in ((old_total, old), (new_total, new)):
        for count in counts.values():
            total.update(count)
    # Totals over all changed files make moves and renames neutral. Requiring most lines to
    # have multiplied as well lets the same small fix land in two copies that already existed.
    wanted, needles = set(), set()
    for lines in after.values():
        for _, key, block in windows(lines):
            if new_total[key] > old_total[key] and sum(
                    new_lines[line] > old_lines[line] for line in block) >= MIN_DISTINCT:
                wanted.add(key)
                needles.update(block)
    if not wanted:
        return []

    located, places = dict(after), defaultdict(list)
    for path, data in unchanged.items():
        if len(needles.intersection(map(bytes.strip, data.splitlines()))) >= MIN_DISTINCT:
            located[path] = meaningful(path, data)
    for path, lines in located.items():
        for i, key, _ in windows(lines):
            if key in wanted:
                added = path in after and new[path][key] > old.get(path, {}).get(key, 0)
                places[key].append((added, path, i))
    # Overlapping windows must agree on the original: old code first, then the file that
    # already held most of it, then any file that existed before.
    held = Counter(path for found in places.values() for added, path, _ in found if not added)
    hits = []
    for found in places.values():
        (_, origin, j), *copies = sorted(found, key=lambda place: (
            place[0], -held[place[1]], place[1] in after and place[1] not in before, place))
        hits += [(path, i, origin, j) for added, path, i in copies
                 if added and (path != origin or i - j >= WINDOW)]
    runs = []
    for path, i, origin, j in sorted(hits):
        if runs and runs[-1][0] == [path, i - 1, origin, j - 1]:
            runs[-1][0][:] = [path, i, origin, j]
        else:
            runs.append(([path, i, origin, j], i, j))

    def place(path, first, last):
        lines = located[path]
        return {"path": path, "start_line": lines[first][1], "end_line": lines[last + WINDOW - 1][1]}
    return [{**place(path, first, i), "same_as": place(origin, origin_first, j)}
            for (path, i, origin, j), first, origin_first in runs]


def check(base):
    root = os.path.realpath(".")
    while not os.path.lexists(os.path.join(root, ".git")):
        root, child = os.path.dirname(root), root
        if root == child:
            raise Incomplete("not inside a Git work tree")
    # core.worktree can point somewhere else; only accept the folder that holds .git.
    top = git(".", "rev-parse", "--show-toplevel")
    if not top or os.path.realpath(os.fsdecode(top.rstrip(b"\r\n"))) != root:
        raise Incomplete(f"Git does not use {show(root)} as its work tree")
    if base is None:
        commit = git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        problem = "HEAD has no commit to compare with"
    else:
        ref = None if base.startswith("-") else git(
            root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
        commit = ref and git(root, "merge-base", ref.decode().strip(), "HEAD")
        problem = "--base is not a commit sharing history with HEAD (in CI, fetch full history)"
    if not commit:
        raise Incomplete(problem)
    commit = commit.decode().strip()

    tree = git(root, "ls-tree", "-r", "-l", "-z", commit)
    listing = git(root, "ls-files", "-z", "-t", "-c", "-o", "--exclude-standard")
    if tree is None or listing is None:
        raise Incomplete("Git could not list the files")
    paths, sparse, secret, is_secret = set(), set(), set(), shared()["SECRET"].search
    for entry in filter(None, listing.split(b"\0")):
        path = os.fsdecode(entry[2:])
        if in_scope(path):
            if entry[:1] == b"M":
                raise Incomplete("resolve the merge conflicts first")
            (secret if is_secret(path) else sparse if entry[:1] == b"S" else paths).add(path)
    baseline = {}
    for entry in filter(None, tree.split(b"\0")):
        meta, name = entry.split(b"\t", 1)
        mode, _, oid, size = meta.split()
        path = os.fsdecode(name)
        if mode.startswith(b"100") and path not in sparse and in_scope(path) and not is_secret(path):
            baseline[path] = oid.decode(), size
    if len(paths) > MAX_FILES:
        raise Incomplete(f"more than {MAX_FILES:,} source files")

    current, unchanged, used, large, unread = {}, {}, 0, 0, len(sparse)
    for path in sorted(paths):
        data = read(root, path, MAX_BYTES - used)
        if data is None:
            unread += os.path.lexists(os.path.join(root, path))
            continue
        used += len(data)
        oid = baseline.get(path, ("",))[0]
        same = oid and any(
            hashlib.new("sha256" if len(oid) == 64 else "sha1", b"blob %d\0" % len(body) + body,
                        usedforsecurity=False).hexdigest() == oid
            for body in (data, data.replace(b"\r\n", b"\n")))
        if not same and len(data) > MAX_FILE_BYTES:
            raise Incomplete(f"changed file over 1 MB: {show(path)}")
        if len(data) > MAX_FILE_BYTES:
            large += 1
        else:
            (unchanged if same else current)[path] = data
        if same:
            del baseline[path]  # what remains was changed or removed
    if any(not size.isdigit() for _, size in baseline.values()):
        raise Incomplete("the comparison commit is missing file contents (partial clone)")
    if max(sum(map(len, current.values())),
           sum(int(size) for _, size in baseline.values())) > MAX_CHANGED_BYTES:
        raise Incomplete(f"more than {MAX_CHANGED_BYTES // 1_000_000} MB of changed source")

    before, position = {}, 0
    blobs = git(root, "cat-file", "--batch",
                data="".join(oid + "\n" for oid, _ in baseline.values()).encode()) or b""
    for path, (oid, size) in baseline.items():
        header = f"{oid} blob {int(size)}\n".encode()
        if not blobs.startswith(header, position):
            raise Incomplete("Git could not read the comparison commit")
        start = position + len(header)
        position = start + int(size) + 1
        before[path] = meaningful(path, blobs[start:position - 1])
    findings = compare(before, {p: meaningful(p, d) for p, d in current.items()}, unchanged)
    return {"status": "duplicates" if findings else "clean", "base": commit,
            "scope": {"changed_files": len(current), "unchanged_files": len(unchanged),
                      "skipped_large": large, "skipped_symlink_or_sparse": unread,
                      "skipped_secret_names": len(secret)},
            "total": len(findings), "findings": findings[:MAX_SHOWN]}


def show(path):
    return path if path.isprintable() else json.dumps(path)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", metavar="REF", help="compare with the merge base of REF and HEAD")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    args = parser.parse_args()
    try:
        report = check(args.base)
    except Incomplete as error:
        report = {"status": "incomplete", "error": str(error)}
    except Exception as error:  # a crash would exit 1, which means "duplicates found"
        report = {"status": "incomplete", "error": f"unexpected {type(error).__name__}"}
    if args.json:
        print(json.dumps(report))
    elif report["status"] == "incomplete":
        print(f"Duplicate check incomplete: {report['error']}. Nothing was ruled out.", file=sys.stderr)
    else:
        for item in report["findings"]:
            print("{}:{}-{} repeats {}:{}-{}".format(*(
                value for where in (item, item["same_as"])
                for value in (show(where["path"]), where["start_line"], where["end_line"]))))
        if report["total"]:
            print(f"{report['total']} new duplicate block(s), {len(report['findings'])} shown. "
                  "Reuse the existing code, or keep the copy if the two should change separately.")
        else:
            print("No new exact duplicate blocks.")
        scope = report["scope"]
        print(f"Checked {scope['changed_files']} changed against {scope['unchanged_files']} unchanged "
              f"source files since {report['base'][:12]}. Skipped {scope['skipped_large']} over 1 MB, "
              f"{scope['skipped_symlink_or_sparse']} symlinked or not checked out and "
              f"{scope['skipped_secret_names']} with secret-like names. "
              "Tests, fixtures, migrations, vendored and generated code are out of scope.")
        if not scope["changed_files"] and args.base is None:
            print("No uncommitted source changes to check. Use --base REF to include this branch's commits.")
    return {"clean": 0, "duplicates": 1}.get(report["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
