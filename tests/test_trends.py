"""Check trend counts against throwaway Git histories with fixed dates."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/trends.py"
trends = runpy.run_path(str(SCRIPT))
# With 7 days: recent is 8 to 14 March, previous is 1 to 7 March.
NOW = datetime(2026, 3, 15, 12, tzinfo=timezone.utc)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test",
           GIT_AUTHOR_EMAIL="test@example.com", GIT_COMMITTER_NAME="Test",
           GIT_COMMITTER_EMAIL="test@example.com")


class TrendsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "project"
        self.root.mkdir()
        self.edits = 0
        self.git("init", "-q", "-b", "main")

    def git(self, *args, when="2026-02-01T00:00:00Z"):
        env = dict(ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        return subprocess.run(["git", *args], cwd=self.root, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, subject, when, *names):
        for name in names or ("other.py",):
            self.edits += 1
            (self.root / name).write_text(str(self.edits))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject, when=when if "T" in when else when + "T12:00:00Z")
        return self.git("rev-parse", "--short", "HEAD")

    def report(self, root=None, days=7):
        return trends["report"](root or self.root, days, NOW)

    def cli(self, cwd, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, env=ENV,
                              capture_output=True, text=True)

    def test_periods_use_completed_utc_days(self):
        self.commit("start", "2026-02-01")
        self.commit("too old", "2026-02-28T23:59:59Z")
        self.commit("previous", "2026-03-01T00:00:00Z")
        self.commit("previous", "2026-03-07T23:59:59Z")
        self.commit("recent", "2026-03-08T00:00:00Z")
        self.commit("recent", "2026-03-15T01:59:59+02:00")
        self.commit("today", "2026-03-15T00:00:00Z")
        data = self.report()
        self.assertEqual((data["previous"]["counts"]["commits"], data["recent"]["counts"]["commits"]), (2, 2))
        self.assertEqual((data["recent"]["from"], data["recent"]["through"]), ("2026-03-08", "2026-03-14"))

    def test_repeated_fixes_are_counted_and_unrelated_work_is_not(self):
        self.commit("start", "2026-02-01")
        self.commit("fix: old one", "2026-03-02", "cart.py")
        first = self.commit("fix(cart): PRIVATE-TITLE", "2026-03-09", "cart.py", "CHANGELOG.md")
        self.commit("feat: cart", "2026-03-10", "cart.py")
        second = self.commit("Fixes rounding", "2026-03-11", "cart.py")
        self.commit("fix: login", "2026-03-12", "login.py", "CHANGELOG.md")
        undone = self.commit('Revert "feat: search"', "2026-03-13", "search.py")
        data = self.report()
        recent = data["recent"]["counts"]
        self.assertEqual((recent["commits"], recent["fixes"], recent["reverts"]), (5, 3, 1))
        self.assertEqual((recent["repeat_corrections"], recent["corrections"]), (1, 4))
        self.assertEqual((recent["files_corrected_again"], recent["files_corrected"]), (1, 3))
        self.assertEqual(data["previous"]["counts"]["repeat_corrections"], 0)
        self.assertEqual(data["hotspots"],
                         [{"file": "cart.py", "corrections": 2, "latest_commits": [second, first]}])
        self.assertEqual(data["latest_reverts"], [undone])
        self.assertEqual(set(data["change"].values()), {"too few to compare"})
        for text in (trends["render"](data), json.dumps(data)):
            self.assertNotIn("PRIVATE-TITLE", text)
        self.assertNotIn("%", trends["render"](data))

    def test_direction_compares_shares_not_counts(self):
        self.commit("start", "2026-02-01")
        for number in range(10):
            self.commit("fix: a" if number < 5 else "feat: a", "2026-03-03", f"{number}.py")
        for number in range(20):
            self.commit("fix: a" if number < 6 else "feat: a", "2026-03-10", f"{number}.py")
        data = self.report()
        self.assertEqual(data["change"]["fixes"], "lower share")
        self.assertEqual(data["change"]["reverts"], "same share")
        self.assertIn("6 of 20 (30%)", trends["render"](data))

    def test_subject_classification(self):
        for subject in ("fix: a", "Fixed a", "hotfix(api)!: a", "🐛 fix a", "Merge branch 'fix/a'",
                        "Merge pull request #1 from someone/bugfix-a"):
            self.assertTrue(trends["FIX"].match(subject), subject)
        for subject in ("feat: fix a", "fixture: a", "fixup! a", "Fixed-width a", "Merge branch 'prefix/a'"):
            self.assertFalse(trends["FIX"].match(subject), subject)
        self.assertTrue(trends["REVERT"].match('Revert "fix: a"'))
        self.assertFalse(trends["REVERT"].match('Revert "Revert "feat: a""'))

    def test_merged_branch_counts_once_with_its_files(self):
        self.commit("start", "2026-02-01")
        self.commit("fix: before", "2026-03-09", "cart.py")
        self.git("switch", "-q", "-c", "fix/cart")
        self.commit("fix: step one", "2026-03-10", "cart.py")
        self.commit("fix: step two", "2026-03-10", "cart.py")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "fix/cart", "-m", "Merge branch 'fix/cart'", when="2026-03-11T12:00:00Z")
        data = self.report()
        recent = data["recent"]["counts"]
        self.assertEqual((recent["commits"], recent["merges"], recent["fixes"]), (2, 1, 2))
        self.assertEqual(data["hotspots"][0]["corrections"], 2)

    def test_shallow_clone_leaves_out_what_it_cannot_see(self):
        self.commit("start", "2026-02-01")
        self.commit("fix: a", "2026-03-02")
        self.commit("fix: b", "2026-03-04")
        self.commit("fix: c", "2026-03-10")
        self.commit("fix: d", "2026-03-11")
        for depth, recent, previous in ((1, None, None), (3, 2, None), (5, 2, 2)):
            clone = self.tmp / f"depth-{depth}"
            self.git("clone", "-q", "--depth", str(depth), self.root.as_uri(), str(clone))
            data = self.report(clone)
            got = [(data[p]["counts"] or {}).get("commits") for p in ("recent", "previous")]
            self.assertEqual(got, [recent, previous], depth)
            self.assertEqual(data["comparable"], previous is not None)
            self.assertEqual("not available" in trends["render"](data), previous is None)

    def test_commit_limit_leaves_out_what_it_did_not_read(self):
        for day in ("2026-02-01", "2026-03-02", "2026-03-09", "2026-03-10"):
            self.commit("fix: a", day)
        with patch.dict(trends["report"].__globals__, MAX_COMMITS=2):
            data = self.report()
        self.assertIsNone(data["recent"]["counts"])
        self.assertIsNone(data["previous"]["counts"])
        self.assertFalse(data["comparable"])

    def test_missing_file_history_is_an_error_and_is_not_fetched(self):
        self.commit("start", "2026-02-01")
        self.commit("fix: a", "2026-03-09")
        self.commit("later", "2026-03-10")
        self.git("config", "uploadpack.allowFilter", "true")
        clone = self.tmp / "treeless"
        self.git("clone", "-q", "--no-checkout", "--filter=tree:0", self.root.as_uri(), str(clone))
        packs = sorted((clone / ".git/objects").rglob("*"))
        with self.assertRaisesRegex(trends["HistoryError"], "missing from this clone"):
            self.report(clone)
        self.assertEqual(packs, sorted((clone / ".git/objects").rglob("*")))

    def test_only_the_project_in_this_folder_is_read(self):
        self.commit("start", "2026-02-01")
        head = self.git("rev-parse", "--short", "HEAD")
        other = self.tmp / "other"
        self.git("clone", "-q", str(self.root), str(other))
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "other"], cwd=other, env=ENV, check=True)
        env = {**ENV, "GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
        seen = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=self.root, env=env,
                              capture_output=True, text=True).stdout.strip()
        self.assertNotEqual(seen, head, "The control must reach the other project")
        run = subprocess.run([sys.executable, "-I", str(SCRIPT), "--json"], cwd=self.root, env=env,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(json.loads(run.stdout)["head"], head)

    def test_young_and_quiet_projects_make_no_comparison(self):
        self.commit("fix: first", "2026-03-10")
        data = self.report()
        self.assertFalse(data["comparable"])
        self.assertEqual(data["recent"]["counts"]["commits"], 1)
        self.assertIn("History starts on 2026-03-10", trends["render"](data))
        quiet = trends["report"](self.root, 7, datetime(2026, 6, 1, tzinfo=timezone.utc))
        self.assertTrue(quiet["comparable"])
        self.assertEqual(set(quiet["change"].values()), {"too few to compare"})
        self.assertIn("none to count", trends["render"](quiet))
        self.assertNotIn("0 of 0", trends["render"](quiet))

    def test_command_line(self):
        outside = self.tmp / "plain"
        outside.mkdir()
        for folder, message in ((outside, "No readable Git project"), (self.root, "no commits yet")):
            result = self.cli(folder, "--json")
            self.assertEqual((result.returncode, result.stdout), (1, ""))
            self.assertIn(message, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        self.commit("start", "2026-02-01")
        self.assertEqual(json.loads(self.cli(self.root, "--json", "--days", "3").stdout)["days"], 3)
        self.assertIn("Fix and rework trends", self.cli(self.root).stdout)
        for days in ("0", "-1", "366", "1.5"):
            self.assertEqual(self.cli(self.root, "--days", days).returncode, 2)


if __name__ == "__main__":
    unittest.main()
