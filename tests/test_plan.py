"""Run the murch command in throwaway projects, including ones that try to run code or leak files."""

import itertools
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MURCH = ROOT / "murch"
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "project"
        self.root.mkdir()

    def write(self, name, contents=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        return path

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=self.root, env=ENV, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def repo(self):
        self.git("init", "-q", "-b", "main")
        self.commit()

    def run_murch(self, *args, cwd=None, program=MURCH, env=ENV):
        return subprocess.run([sys.executable, str(program), *args], cwd=cwd or self.root,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def plan(self, *args, cwd=None, env=ENV):
        run = self.run_murch("plan", "--json", *args, cwd=cwd, env=env)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return json.loads(run.stdout)

    def monorepo(self):
        self.write("package.json", '{"packageManager":"pnpm@10","scripts":{"lint":"x"}}')
        self.write("AGENTS.md")
        self.write(".github/CODEOWNERS", "* @do-not-log")
        self.write(".github/workflows/ci.yml")
        self.write("models/orders.tla")
        self.write("libs/orders/package.json", '{"scripts":{"test":"x"},"devDependencies":{"fast-check":"1"}}')
        self.write("libs/orders/AGENTS.md")
        self.write("libs/orders/src/orderTotals.ts", "export const a = 1\n")
        self.write("libs/orders/src/orderFormat.ts", "export const b = 1\n")
        self.write("libs/orders/src/orderTotals.test.ts")
        self.write("apps/web/package.json", '{"scripts":{"test":"x"}}')
        self.write("apps/web/src/banner.ts", "export const c = 1\n")
        self.repo()

    def test_nearest_package_leads_and_names_what_to_reuse(self):
        self.monorepo()
        self.write("libs/orders/src/orderTotals.ts", "export const a = 2\n")
        plan = self.plan()
        self.assertEqual(plan["affected_packages"], ["libs/orders"])
        self.assertEqual(plan["read_first"][:2], ["libs/orders/AGENTS.md", "AGENTS.md"])
        self.assertEqual(plan["ownership"], [".github/CODEOWNERS"])
        self.assertEqual(plan["changed_code"], [{
            "path": "libs/orders/src/orderTotals.ts", "similar_code": ["libs/orders/src/orderFormat.ts"],
            "tests": ["libs/orders/src/orderTotals.test.ts"]}])
        self.assertEqual([(c["directory"], c["run_with"], c["scripts"]) for c in plan["checks"]],
                         [("libs/orders", "pnpm run", ["test"]), (".", "pnpm run", ["lint"])])
        self.assertEqual(plan["checks"][0]["tools_mentioned"], ["fast-check"])
        self.assertEqual(plan["formal_models"], ["models/orders.tla"])
        self.assertEqual(plan["risks"], [])  # an ordinary edit gets no race or fault advice
        self.assertNotIn("do-not-log", json.dumps(plan))

    def test_staged_unstaged_untracked_deleted_and_branch_changes(self):
        for name in ("staged.py", "undone.py", "edited.py", "gone.py", "kept.py"):
            self.write(name, "a = 1\n")
        self.repo()
        self.git("checkout", "-qb", "work")
        self.write("branch.py")
        self.commit()
        self.write("staged.py", "a = 2\n")
        self.write("undone.py", "a = 2\n")
        self.git("add", "-A")
        self.write("undone.py", "a = 1\n")
        self.write("edited.py", "a = 2\n")
        (self.root / "gone.py").unlink()
        self.write("new folder/é.py")
        self.write("notes.bin")
        expected = {"staged.py": "modified", "undone.py": "modified", "edited.py": "modified",
                    "gone.py": "deleted", "new folder/é.py": "untracked"}
        # The answer is the same from any folder in the checkout.
        plan = self.plan(cwd=self.root / "new folder")
        self.assertEqual({c["path"]: c["state"] for c in plan["changed"]}, expected)
        self.assertIn("1 untracked files that are not source, manifests or guides were left out.", plan["limits"])
        plan = self.plan("--base", "main")
        self.assertEqual({c["path"]: c["state"] for c in plan["changed"]}, {**expected, "branch.py": "added"})

    def test_unusable_comparisons_fail_and_empty_ones_say_so(self):
        run = self.run_murch("plan", "--base", "main")
        self.assertEqual((run.returncode, run.stdout), (2, ""))
        self.assertIn("not a Git repository", run.stderr)
        plan = self.plan()
        self.assertIsNone(plan["compared"])
        self.assertIn("Not a Git repository", plan["limits"][0])

        self.git("init", "-q", "-b", "main")
        self.write("first.py", "import threading\nthreading.Lock()\n")
        self.git("add", "-A")
        plan = self.plan()
        self.assertEqual(plan["compared"], "in a repository with no commits yet")
        self.assertEqual(plan["changed"], [{"path": "first.py", "state": "added"}])
        self.assertEqual(plan["risks"][0]["evidence"], ["first.py:2"])
        self.assertIn("no commits", self.run_murch("plan", "--base", "main").stderr)

        self.commit()
        plan = self.plan()
        self.assertEqual(plan["changed_total"], 0)
        self.assertIn("No uncommitted changes. Pass --base REF to include this branch's commits.", plan["limits"])
        for bad in ("missing", "--output=stolen", ""):
            run = self.run_murch("plan", "--json", f"--base={bad}")
            self.assertEqual(run.returncode, 2)
            self.assertIn("is not a commit here", json.loads(run.stdout)["error"])
        self.git("checkout", "-q", "--orphan", "other")
        self.git("commit", "-qm", "unrelated")
        self.assertIn("shares no history", self.run_murch("plan", "--base", "main").stderr)

        (self.root / ".git/HEAD").write_text("broken")
        self.assertIn("could not read the repository", self.run_murch("plan").stderr)

    def test_risks_come_from_changed_lines_and_stay_bounded(self):
        old = "import threading\nthreading.Lock()\nname = 1\n"
        for name in ("jobs.py", "send.py", "locked.py", "erased.py", "test_race.py"):
            self.write(name, old)
        self.repo()
        self.write("jobs.py", old.replace("name = 1", "name = 2  # do-not-log"))
        self.write("test_race.py", old + "threading.Thread()\n")
        self.write("note.py", "# retry the webhook later\n")
        self.assertEqual(self.plan()["risks"], [])  # old lines, tests and comments are not evidence
        self.write("locked.py", "import threading\nname = 1\n")  # removing protection is
        (self.root / "erased.py").unlink()
        self.write("send.py", old + "requests.post('do-not-log')\n")
        risks = {r["kind"]: r for r in self.plan()["risks"]}
        self.assertEqual(list(risks), ["external action", "concurrency", "combined states"])
        self.assertEqual(risks["external action"]["evidence"], ["send.py:4"])
        self.assertEqual(risks["concurrency"]["evidence"],
                         ["erased.py:0 (removed after this line)", "locked.py:1 (removed after this line)"])
        self.assertTrue(all(r["check"] and r["boundary"] for r in risks.values()))
        for args in ((), ("--json",)):
            self.assertNotIn("do-not-log", self.run_murch("plan", *args).stdout)

    def test_project_code_and_configured_programs_never_run(self):
        marker = self.tmp / "ran"
        bad = self.tmp / "bad.sh"
        bad.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        bad.chmod(0o755)
        self.write("package.json", json.dumps({"scripts": {"test": str(bad)}}))
        self.write("json.py", f"open({str(marker)!r}, 'w')")
        self.write("a.py", "a = 1\n")
        self.repo()
        self.write(".gitattributes", "*.py filter=evil diff=evil\n")
        for key in ("core.fsmonitor", "filter.evil.clean", "filter.evil.process", "diff.evil.command",
                    "diff.evil.textconv", "diff.external"):
            self.git("config", key, str(bad))
        self.git("config", "filter.evil.required", "true")
        hook = self.root / ".git/hooks/post-index-change"
        hook.parent.mkdir(exist_ok=True)
        shutil.copy(bad, hook)
        self.write("a.py", "a = 2\n")
        # Prove the trap works before trusting that murch avoids it.
        subprocess.run(["git", "diff"], cwd=self.root, env=ENV, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30)
        self.assertTrue(marker.exists())
        marker.unlink()
        index = (self.root / ".git/index").read_bytes()
        plan = self.plan(env={**ENV, "GIT_EXTERNAL_DIFF": str(bad), "GIT_DIR": "/nonexistent"})
        self.assertIn({"path": "a.py", "state": "modified"}, plan["changed"])
        self.assertFalse(marker.exists())
        self.assertEqual(index, (self.root / ".git/index").read_bytes())

    def test_links_and_secret_like_files_are_not_read(self):
        outside = self.tmp / "outside.py"
        outside.write_text("threading.Lock()\n")
        self.write("a.py")
        self.repo()
        (self.root / "linked.py").symlink_to(outside)
        (self.root / "folder").symlink_to(self.tmp, target_is_directory=True)
        for name in ("client_secrets.py", "credentials/a.py", "app/.secrets/a.py", ".env.d/a.py"):
            self.write(name, "threading.Lock()\n")
        self.write(".env", "threading.Lock()\n")
        plan = self.plan()
        self.assertEqual(plan["risks"], [])
        self.assertIn("4 changed files with secret-like names were not read.", plan["limits"])
        self.assertNotIn("outside.py", json.dumps(plan))
        self.write("plain.py", "threading.Lock()\n")
        self.assertEqual(self.plan()["risks"][0]["evidence"], ["plain.py:1"])

        # A repository can claim a working tree elsewhere.
        self.git("config", "core.worktree", str(self.tmp))
        self.assertEqual(self.run_murch("plan").returncode, 2)

    def test_a_filter_that_cannot_be_switched_off_stops_the_plan(self):
        self.write("a.py")
        self.repo()
        self.git("config", "--file", ".git/config", "filter.a=b.clean", "false")
        self.assertIn("cannot be switched off", self.run_murch("plan").stderr)

    def test_no_diff_runs_unless_every_filter_was_listed(self):
        self.write("a.py")
        self.repo()
        marker, tools = self.tmp / "diffed", self.tmp / "bin"
        tools.mkdir()
        fake = tools / "git"
        env = {**ENV, "PATH": f"{tools}{os.pathsep}{ENV['PATH']}"}
        for status in (1, 3):  # 1 is Git's answer for no filters, 3 a failure
            fake.write_text(f'#!/bin/sh\ncase " $* " in\n*" --get-regexp "*) exit {status};;\n'
                            f"*\" diff \"*) touch '{marker}';;\nesac\nexec '{shutil.which('git')}' \"$@\"\n")
            fake.chmod(0o755)
            run = self.run_murch("plan", env=env)
            self.assertEqual((run.returncode, marker.exists()), (0, True) if status == 1 else (2, False), run.stderr)
            marker.unlink(missing_ok=True)
        self.assertIn("could not all be listed", run.stderr)
        with (self.root / ".git/config").open("a") as config:
            config.writelines(f'[filter "{n:0100}"]\n\tclean = false\n' for n in range(1000))
        run = self.run_murch("plan")
        self.assertEqual(run.returncode, 2)
        self.assertIn("could not all be listed", run.stderr)

    def test_project_wide_guides_survive_many_changed_packages(self):
        wide = ["AGENTS.md", "CLAUDE.md", ".murch/checks.md"]
        for name in wide:
            self.write(name)
        for n in range(9):
            self.write(f"p{n}/package.json", "{}")
            self.write(f"p{n}/AGENTS.md")
        self.repo()
        self.write("p3/a.py")
        plan = self.plan()
        self.assertEqual(plan["read_first"], ["p3/AGENTS.md", *wide])  # small plans stay nearest first
        self.assertNotIn("guides are listed", " ".join(plan["limits"]))
        for n in range(9):
            self.write(f"p{n}/a.py")
        plan = self.plan()
        self.assertEqual(plan["read_first"], [*(f"p{n}/AGENTS.md" for n in range(5)), *wide])
        self.assertIn("Only 8 of 12 guides are listed. Look for others near each change.", plan["limits"])

    def test_closest_change_matches_comparing_every_pair(self):
        murch = runpy.run_path(str(MURCH))
        paths = ["a.py", "x/a.py", "x/y/a.py", "x/y/z/a.py", "x/w/a.py", "v/y/a.py", "v/y/z/q/a.py"]
        for size in (1, 2, 3):
            for changed in itertools.combinations(paths, size):
                near = murch["proximity"](changed)
                for path in paths:
                    self.assertEqual(near(path), min(murch["distance"](path, c) for c in changed), (path, changed))

    def test_large_changes_do_not_compare_every_pair(self):
        for n in range(1200):
            self.write(f"p{n % 30}/m{n}/part{n}.py")
            self.write(f"p{n % 30}/m{n}/test_part{n}.py")
        self.git("init", "-q")
        self.git("add", "-A")
        # Count the work, not the seconds: a busy machine must not fail this.
        count = ("import runpy, sys\nfrom pathlib import Path\nm = runpy.run_path(sys.argv[1])\n"
                 "g, calls, real = m['make_plan'].__globals__, [0], m['distance']\n"
                 "def counted(a, b):\n    calls[0] += 1\n    return real(a, b)\n"
                 "g['distance'] = counted\nplan = m['make_plan'](Path.cwd())\nprint(plan['changed_total'], calls[0])")
        run = subprocess.run([sys.executable, "-I", "-c", count, str(MURCH)], cwd=self.root, env=ENV,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        total, calls = map(int, run.stdout.split())
        self.assertEqual(total, 2400)
        self.assertLess(calls, 10 * total)

    def test_long_output_is_cut_and_says_so(self):
        self.write("a.py")
        self.repo()
        for n in range(230):
            self.write(f"src/part{n}.py", "threading.Lock()\n")
        self.write("bad\x1b[31m\nname.py")
        plan = self.plan()
        self.assertEqual((len(plan["changed"]), plan["changed_total"]), (100, 231))
        self.assertEqual(len(plan["risks"][0]["evidence"]), 8)
        limits = " ".join(plan["limits"])
        for words in ("Only 100 of 231 changed files", "Only 200 of 231 changed source files", "for 8 of 231"):
            self.assertIn(words, limits)
        text = self.run_murch("plan").stdout
        self.assertLess(len(text.splitlines()), 60)
        self.assertIn("bad?[31m?name.py", text)
        self.assertNotIn("\x1b", text)


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def test_help_is_the_default_and_works_through_a_link(self):
        link = self.tmp / "murch"
        link.symlink_to(MURCH)
        for args in ([], ["--help"]):
            run = subprocess.run([str(link), *args], cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            for name in ("plan", "guard", "trends"):
                self.assertIn(name, run.stdout)
        run = subprocess.run([str(link), "plan", "--json"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(json.loads(run.stdout)["root"], str(self.tmp))
        self.assertEqual(subprocess.run([str(link), "nope"], capture_output=True).returncode, 2)

    def test_the_linked_command_never_loads_modules_from_the_project(self):
        link, marker = self.tmp / "murch", self.tmp / "ran"
        link.symlink_to(MURCH)
        for name in ("json", "argparse", "shared", "runpy"):
            (self.tmp / f"{name}.py").write_text(f"open({str(marker)!r}, 'w')\n")
        env = {**ENV, "PYTHONPATH": str(self.tmp)}
        subprocess.run([sys.executable, "-c", "import json"], cwd=self.tmp, env=env, capture_output=True)
        self.assertTrue(marker.exists(), "The control must be able to run")
        marker.unlink()
        for args in (["plan"], ["guard", "--help"], ["trends", "--help"]):
            run = subprocess.run([str(link), *args], cwd=self.tmp, env=env, stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual((run.returncode, run.stderr), (0, ""), args)
        self.assertFalse(marker.exists())

    def test_other_commands_get_their_flags_folder_and_status(self):
        home, work = self.tmp / "install", self.tmp / "work"
        (home / "scripts").mkdir(parents=True)
        work.mkdir()
        shutil.copy(MURCH, home / "murch")
        for name, status in (("guard", 7), ("trends", 0)):
            (home / f"scripts/{name}.py").write_text(
                "import json, os, sys\nprint(json.dumps([sys.argv[1:], os.getcwd(), sys.executable, sys.flags.isolated]))\n"
                f"sys.exit({status})\n")
            args = ["--help", "--json", "a b", "$(x)", "--"]
            run = subprocess.run([sys.executable, str(home / "murch"), name, *args],
                                 cwd=work, capture_output=True, text=True)
            self.assertEqual(run.returncode, status)
            self.assertEqual(json.loads(run.stdout), [args, str(work), sys.executable, 1])
        (home / "scripts/guard.py").unlink()
        run = subprocess.run([sys.executable, str(home / "murch"), "guard"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("missing from this install", run.stderr)


if __name__ == "__main__":
    unittest.main()
