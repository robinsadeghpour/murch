"""The portable skill and its installer. Every install runs against a disposable HOME."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def links(text):
    return re.findall(r"\]\(([^)#\s]+)[^)]*\)", text)


class SkillTests(unittest.TestCase):
    def setUp(self):
        _, self.header, self.body = (ROOT / "portable/SKILL.md").read_text().split("---\n", 2)

    def test_header_is_portable(self):
        fields = dict(line.split(": ", 1) for line in self.header.splitlines())
        self.assertEqual(set(fields), {"name", "description"})
        self.assertEqual(fields["name"], "murch")
        self.assertLessEqual(len(fields["description"]), 1024)
        self.assertNotIn(": ", fields["description"])  # would be invalid unquoted YAML
        self.assertLessEqual(len(self.body.split()), 600)

    def test_every_guide_and_role_is_routed_once(self):
        expected = [ROOT / "taste.md", *ROOT.glob("skills/*/SKILL.md"), *ROOT.glob("agents/*.md")]
        self.assertEqual(sorted(links(self.body)), sorted("../" + str(p.relative_to(ROOT)) for p in expected))

    def test_explicit_only_guides_stay_explicit(self):
        line, = [l for l in self.body.splitlines() if l.startswith("Only when the user explicitly asks:")]
        listed = set(links(line))
        hidden = {"../" + str(p.relative_to(ROOT)) for p in ROOT.glob("skills/*/SKILL.md")
                  if "disable-model-invocation: true" in p.read_text().split("---", 2)[1]}
        self.assertEqual(listed, hidden)


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home with spaces"
        self.home.mkdir()
        self.repo = self.release("release one")
        self.skill = self.home / ".agents/skills/murch"
        self.command = self.home / ".local/bin/murch"

    def release(self, name):
        repo = self.tmp / name
        repo.mkdir()
        for item in ("install.sh", "taste.md"):
            shutil.copy2(ROOT / item, repo / item)
        for item in ("portable", "skills", "agents"):
            shutil.copytree(ROOT / item, repo / item, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        (repo / "murch").write_text("#!/bin/sh\necho murch \"$@\"\n")
        (repo / "murch").chmod(0o755)
        return repo

    def run_install(self, *args, script=None, code=0):
        result = subprocess.run([str(script or self.repo / "install.sh"), *args], cwd=self.tmp,
                                env={"HOME": str(self.home), "PATH": os.environ["PATH"]},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def tree(self):
        return {str(p.relative_to(self.home)): os.readlink(p) if p.is_symlink() else
                p.read_text() if p.is_file() else None for p in self.home.rglob("*")}

    def test_install_repeat_and_remove(self):
        self.run_install("--agent")
        self.assertEqual(os.readlink(self.skill), str(self.repo / "portable"))
        self.assertEqual(os.readlink(self.command), str(self.repo / "murch"))
        ran = subprocess.run([str(self.command), "plan"], capture_output=True, text=True)
        self.assertEqual(ran.stdout, "murch plan\n")
        before = self.tree()
        self.run_install("--agent")
        self.command.unlink()
        self.run_install("--agent", script=f"{self.skill}/../install.sh")
        self.assertEqual(self.tree(), before)  # repaired with the real path, not through the skill link

        neighbor = self.skill.parent / "other"
        neighbor.mkdir()
        self.run_install("--remove-agent")
        self.run_install("--remove-agent")
        self.assertFalse(self.skill.is_symlink() or self.command.is_symlink())
        self.assertTrue(neighbor.is_dir())
        self.assertTrue((self.repo / "murch").is_file())

    def test_remove_through_the_installed_link(self):
        self.run_install("--agent")
        self.run_install("--remove-agent", script=f"{self.skill}/../install.sh")
        self.assertFalse(self.skill.is_symlink() or self.command.is_symlink())

    def test_conflicts_change_nothing_and_survive_removal(self):
        other = self.release("release two")

        def file(path): path.write_text("mine")
        def folder(path): path.mkdir()
        def dangling(path): path.symlink_to(self.tmp / "gone")
        def other_release(path): path.symlink_to(other / ("portable" if path == self.skill else "murch"))
        def whole_checkout(path): path.symlink_to(self.repo)

        for target in (self.skill, self.command):
            for occupy in (file, folder, dangling, other_release, whole_checkout):
                with self.subTest(target=target.name, parent=target.parent.name, kind=occupy.__name__):
                    shutil.rmtree(self.home)
                    target.parent.mkdir(parents=True)
                    occupy(target)
                    before = self.tree()
                    self.assertIn(str(target), self.run_install("--agent", code=1).stderr)
                    self.assertEqual(self.tree(), before)
                    self.run_install("--remove-agent")
                    self.assertEqual(self.tree(), before)

    def test_removal_keeps_a_link_the_user_made_another_way(self):
        alias = self.tmp / "current"
        alias.symlink_to(self.repo)
        for target, name in ((self.skill, "portable"), (self.command, "murch")):
            target.parent.mkdir(parents=True)
            target.symlink_to(alias / name)
        before = self.tree()
        self.run_install("--agent")  # already leads here, so nothing to do
        self.run_install("--remove-agent")
        self.assertEqual(self.tree(), before)

    def test_only_the_murch_skill_is_discoverable(self):
        self.run_install("--agent")
        found = [str(Path(folder, name).relative_to(self.skill))
                 for folder, dirs, files in os.walk(self.skill, followlinks=True) for name in dirs + files]
        self.assertEqual(found, ["SKILL.md"])
        self.assertFalse((self.skill / "SKILL.md").is_symlink())
        self.assertEqual(os.listdir(self.skill.parent), ["murch"])

    def test_every_reference_works_from_the_installed_link(self):
        self.run_install("--agent")
        printed = subprocess.run(["sh", "-c", 'cd -P "$1" && pwd -P', "sh", str(self.skill)],
                                 capture_output=True, text=True, check=True).stdout.rstrip("\n")
        text = (self.skill / "SKILL.md").read_text()
        self.assertIn("../skills/work-overnight/SKILL.md", links(text))
        for link in links(text) + ["../murch"]:
            # normpath drops ".." as text, like a host that never asks the file system.
            self.assertTrue(os.path.isfile(os.path.normpath(os.path.join(printed, link))), link)
            self.assertFalse(os.path.isfile(os.path.normpath(os.path.join(self.skill, link))), link)
        for guide in (self.repo / "skills").glob("*/SKILL.md"):
            for link in links(guide.read_text()):
                if "://" not in link:
                    self.assertTrue((guide.parent / link).exists(), f"{guide.parent.name}: {link}")

    def test_blocked_parent_changes_nothing(self):
        (self.home / ".local").write_text("a file")
        before = self.tree()
        self.run_install("--agent", code=1)
        self.assertEqual(self.tree(), before)

    def test_incomplete_release_or_unknown_option_changes_nothing(self):
        for args in (["--agents"], ["--agent", "extra"], [""]):
            self.run_install(*args, code=2)
        (self.repo / "murch").chmod(0o644)
        self.run_install("--agent", code=1)
        (self.repo / "murch").unlink()
        self.run_install("--agent", code=1)
        shutil.copy2(self.repo / "install.sh", self.repo / "murch")
        (self.repo / "portable/SKILL.md").unlink()
        self.run_install("--agent", code=1)
        self.assertEqual(self.tree(), {})

    def test_remove_cleans_links_left_dangling_by_an_update(self):
        self.run_install("--agent")
        (self.repo / "murch").unlink()
        shutil.rmtree(self.repo / "portable")
        self.run_install("--remove-agent")
        self.assertFalse(self.skill.is_symlink() or self.command.is_symlink())

    def test_no_argument_still_links_claude_accounts_only(self):
        for name in (".claude", ".claude-team", ".claude-shared", ".claude-unused"):
            (self.home / name).mkdir()
        for name in (".claude", ".claude-team", ".claude-shared"):
            (self.home / name / "settings.json").write_text("{}")
        (self.home / ".claude-shared/skills").symlink_to(self.home / ".claude/skills")
        own = self.home / ".claude-team/skills/check"
        own.mkdir(parents=True)
        self.run_install()
        self.run_install()
        for name in (".claude", ".claude-team", ".claude-shared"):
            self.assertEqual(os.readlink(self.home / name / "skills/prove"), str(self.repo / "skills/prove"))
            self.assertEqual(os.readlink(self.home / name / "agents/cto.md"), str(self.repo / "agents/cto.md"))
        self.assertFalse(own.is_symlink())
        self.assertEqual(list((self.home / ".claude-unused").iterdir()), [])
        self.assertFalse((self.home / ".agents").exists() or (self.home / ".local").exists())


if __name__ == "__main__":
    unittest.main()
