"""Run the duplicate guard against disposable Git repositories."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

GUARD = Path(__file__).resolve().parents[1] / "scripts/guard.py"
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def block(name="total", count=12):
    return "".join(f"    {name}_{i} = calculate_{name}(order, rate={i})\n" for i in range(count))


class Guard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("a.py", "def a(order):\n" + block())
        self.write("b.py", "def b():\n    return 1\n")
        self.commit()

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
            cwd=self.root, env=ENV, check=True, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=30).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def guard(self, code, *args, cwd=None, env=ENV):
        result = subprocess.run([sys.executable, str(GUARD), "--json", *args],
                                cwd=cwd or self.root, env=env, capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("calculate_", result.stdout + result.stderr)
        return json.loads(result.stdout)

    # New copies

    def test_copy_is_found_unstaged_staged_and_untracked(self):
        self.write("b.py", "def b(order):\n\n" + block())
        expected = [{"path": "b.py", "start_line": 3, "end_line": 14,
                     "same_as": {"path": "a.py", "start_line": 2, "end_line": 13}}]
        self.assertEqual(self.guard(1)["findings"], expected)
        self.git("add", "-A")
        self.assertEqual(self.guard(1)["findings"], expected)
        self.git("reset", "-q", "--hard")
        self.write("new file.py", "def c(order):\n" + block())
        self.assertEqual(self.guard(1)["findings"][0]["path"], "new file.py")

    def test_copy_in_the_same_file_and_between_two_new_files(self):
        self.write("a.py", "def a(order):\n" + block() + "def again(order):\n" + block())
        self.assertEqual(self.guard(1)["findings"][0]["start_line"], 15)
        self.git("reset", "-q", "--hard")
        self.write("x.ts", block("fresh"))
        self.write("y.ts", block("fresh"))
        self.assertEqual(self.guard(1)["total"], 1)

    def test_copy_of_a_file_edited_in_the_same_change_is_one_finding(self):
        lines = block("old", 22)
        self.write("z.js", lines)
        self.commit()
        # One new statement, enough to fill whole windows, and new code above the old.
        for text, last in ((lines + block("new", 1), 23), (lines + block("new", 15), 37),
                           (block("new", 15) + lines, 37)):
            for name in ("a.js", "b.py"):  # a new file, and one that already existed
                self.write("z.js", text)
                self.write(name, text)
                self.assertEqual(self.guard(1)["findings"], [
                    {"path": name, "start_line": 1, "end_line": last,
                     "same_as": {"path": "z.js", "start_line": 1, "end_line": last}}])
                self.git("reset", "-q", "--hard")
                self.git("clean", "-fdq")
        # Two real copies stay two findings.
        for name in ("a.js", "c.js", "z.js"):
            self.write(name, lines + block("new", 1))
        self.assertEqual([(f["path"], f["same_as"]["path"]) for f in self.guard(1)["findings"]],
                         [("a.js", "z.js"), ("c.js", "z.js")])

    def test_indentation_comments_and_line_endings_do_not_hide_a_copy(self):
        body = "".join("    " + line + "\r\n    # note\r\n" for line in block().splitlines())
        (self.root / "b.py").write_bytes(body.encode())
        self.guard(1)

    def test_string_values_do_not_hide_the_code_after_them(self):
        self.write("b.py", 'TEXT = """\nhello\n"""\n' + block())
        self.guard(1)

    def test_base_covers_commits_on_the_branch_only(self):
        self.git("checkout", "-qb", "feature")
        self.write("b.py", block())
        self.commit()
        self.guard(0)
        self.guard(1, "--base", "main")
        # Main moves on by removing code this branch still has: not the branch's doing.
        self.git("reset", "-q", "--hard", "main")
        self.write("c.py", block("kept") + "x = 1\n")
        self.write("d.py", block("kept"))
        self.commit()
        self.git("branch", "-f", "main")
        self.git("checkout", "-q", "main")
        self.git("rm", "-q", "d.py")
        self.commit()
        self.git("checkout", "-q", "feature")
        self.guard(0, "--base", "main")

    # Things that must pass

    def test_moves_renames_and_line_shifts_pass(self):
        self.write("a.py", "# heading\n\nx = 1\n" + (self.root / "a.py").read_text())
        self.guard(0)
        self.write("a.py", "def a():\n    return 2\n")
        self.write("b.py", block())
        self.guard(0)
        self.git("reset", "-q", "--hard")
        self.git("mv", "a.py", "moved.py")
        self.guard(0)

    def test_old_copies_pass_when_edited_moved_or_fixed_together(self):
        self.write("b.py", "def b(order):\n" + block())
        self.commit()
        self.write("b.py", "x = 1\n" + (self.root / "b.py").read_text() + "y = 2\n")
        self.guard(0)
        for name in ("a.py", "b.py"):
            path = self.root / name
            path.write_text(path.read_text().replace("rate=5", "rate=50"))
        self.guard(0)
        self.git("mv", "b.py", "c.py")
        self.guard(0)

    def test_small_repetitive_and_non_code_blocks_pass(self):
        imports = "".join(f"import package_number_{i}_with_a_long_name\n" for i in range(15))
        names = "".join(f"    long_exported_name_number_{i},\n" for i in range(15))
        prose = "".join(f"Licence sentence number {i} says something.\n" for i in range(15))
        python = imports + f"from thing import (\n{names})\n" + f'"""\n{prose}"""\n'
        script = f"import {{\n{names}}} from 'thing'\n/*\n{prose}*/\n"
        for name, text in (("short", block("s", 9)), ("same", "    append_the_same_line(value)\n" * 30),
                           ("tiny", "".join(f"a{i} = {i}\n" for i in range(12))), ("head", python)):
            self.write(f"{name}1.py", text)
            self.write(f"{name}2.py", text)
        self.write("one.ts", script)
        self.write("two.ts", script)
        self.guard(0)

    def test_out_of_scope_files_pass(self):
        for name in ("tests/b.py", "test_b.py", "vendor/b.py", "notes.md", "b.test.ts"):
            self.write(name, block())
        self.write("made.py", "# @generated\n" + block())
        self.write(".gitignore", "ignored.py\n")
        self.write("ignored.py", block())
        self.guard(0)

    # Safety and honest failure

    def test_symlinks_are_not_followed(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "b.py").write_text(block())
        (self.root / "link.py").symlink_to(outside / "b.py")
        self.write("dir/b.py", "x = 1\n")
        self.commit()
        (self.root / "dir/b.py").unlink()
        (self.root / "dir").rmdir()
        (self.root / "dir").symlink_to(outside)
        self.assertEqual(self.guard(0)["scope"]["skipped_symlink_or_sparse"], 2)

    def test_secret_like_files_are_not_read(self):
        names = (".env.py", "secrets/b.py", "app/.secrets/b.py", "credentials/b.py", ".env.d/b.py", "client_secret.py")
        for name in names:
            self.write(name, block())
            (self.root / name).chmod(0)  # reading one would make the run incomplete
        self.assertEqual(self.guard(0)["scope"]["skipped_secret_names"], len(names))
        self.write("environment.py", block())
        self.assertEqual([f["path"] for f in self.guard(1)["findings"]], ["environment.py"])

    def test_only_the_checkout_holding_the_folder_is_read(self):
        self.write("b.py", block())
        other = self.root.parent / "other"
        self.git("init", "-q", str(other))
        env = {**ENV, "GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other),
               "GIT_INDEX_FILE": str(other / "index")}
        self.write("sub/x.txt", "")
        self.assertEqual(self.guard(1, cwd=self.root / "sub", env=env)["total"], 1)
        self.git("worktree", "add", "-q", str(self.root.parent / "linked"))
        self.guard(0, cwd=self.root.parent / "linked")
        for target in (other, self.root.parent):
            self.git("config", "core.worktree", str(target))
            self.assertIn("work tree", self.guard(2)["error"])

    def test_configured_programs_never_run_and_nothing_is_written(self):
        marker = self.root.parent / "ran"
        program = self.root.parent / "program"
        program.write_text(f"#!/bin/sh\necho ran >> '{marker}'\ncat\n")
        program.chmod(0o755)
        self.write(".gitattributes", "*.py filter=evil diff=evil\n")
        self.commit()
        for key in ("filter.evil.clean", "filter.evil.smudge", "diff.evil.textconv",
                    "diff.evil.command", "diff.external", "core.fsmonitor"):
            self.git("config", key, str(program))
        self.write("b.py", block())
        index = (self.root / ".git/index").read_bytes()
        self.guard(1)
        self.assertFalse(marker.exists())
        self.assertEqual((self.root / ".git/index").read_bytes(), index)
        self.git("diff")
        self.assertTrue(marker.exists(), "The control must be able to run")

    def test_invalid_or_incomplete_runs_exit_two(self):
        self.guard(2, "--base", "missing")
        self.guard(2, "--base=--help")
        self.guard(2, "--base", f"$(touch {self.root / 'pwned'})")
        self.assertFalse((self.root / "pwned").exists())
        self.guard(2, cwd=self.root.parent)
        self.write("huge.py", "x = 1\n" * 200_000)
        self.assertIn("huge.py", self.guard(2)["error"])
        self.commit()
        self.assertEqual(self.guard(0)["scope"]["skipped_large"], 1)

    def test_a_broken_install_is_incomplete_not_a_finding(self):
        alone = self.root.parent / "guard.py"
        shutil.copy(GUARD, alone)
        result = subprocess.run([sys.executable, str(alone)], cwd=self.root, env=ENV, capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_merge_conflict_is_incomplete(self):
        self.git("checkout", "-qb", "other")
        self.write("b.py", "x = 1\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.write("b.py", "x = 2\n")
        self.commit()
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "other")
        self.assertIn("conflict", self.guard(2)["error"])

    def test_text_output_states_places_and_scope(self):
        self.write("b.py", block())
        result = subprocess.run([sys.executable, str(GUARD)], cwd=self.root, env=ENV,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("b.py:1-12 repeats a.py:2-13", result.stdout)
        self.assertIn("Checked 1 changed against 1 unchanged", result.stdout)
        self.assertNotIn("calculate_", result.stdout)

    def test_a_clean_result_without_changes_points_to_base(self):
        def text(*args):
            return subprocess.run([sys.executable, str(GUARD), *args], cwd=self.root, env=ENV, check=True,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
        self.assertIn("Use --base REF", text())
        self.assertNotIn("Use --base REF", text("--base", "main"))
        self.write("b.py", "x = 1\n")
        self.assertNotIn("Use --base REF", text())


if __name__ == "__main__":
    unittest.main()
