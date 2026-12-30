"""Exercise discovery against throwaway repositories. Never run their code."""

import json
from pathlib import Path
import runpy
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[1] / "skills/setup/scripts/scan.py"
scan = runpy.run_path(str(HELPER))["scan"]


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()

    def write(self, name, contents=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)

    def test_inventory_leaves_secrets_and_scripts_alone(self):
        marker = self.root / "ran"
        self.write("package.json", json.dumps({
            "packageManager": "pnpm@10",
            "scripts": {"test": f"touch {marker}", "lint:fix": "fix --write",
                        "test;echo unsafe": "no", "pretest": "echo do-not-log", "deploy": "push"},
        }))
        self.write(".env.local", "KEY=private")
        self.write("apps/web/package.json", '{"scripts":{"type-check":"tsc"}}')
        self.write("apps/web/playwright.config.ts", "throw Error('do-not-log')")
        self.write("packages/api/src/services/tracing.ts", "do-not-log")
        self.write(".github/workflows/review.yml", "do-not-log")
        self.write(".murch/checks.md", "old manual content")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        data = scan(self.root)
        self.assertEqual(data["candidate_script_names"],
                         {"package.json": ["lint:fix", "test"], "apps/web/package.json": ["type-check"]})
        self.assertEqual(data["package_managers"], ["pnpm"])
        self.assertEqual(data["ci_and_review"], [".github/workflows/review.yml"])
        self.assertEqual(data["test_and_trace_configs"],
                         ["apps/web/playwright.config.ts", "packages/api/src/services/tracing.ts"])
        self.assertIn(".murch/checks.md", data["project_files"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        for forbidden in ("do-not-log", "KEY", "private", "touch", "unsafe", "old manual content"):
            self.assertNotIn(forbidden, json.dumps(data))

    def test_no_false_success_when_project_has_no_configuration(self):
        self.assertFalse(any(scan(self.root).values()))
        self.write("pyproject.toml")
        self.write(".gitlab-ci.yml")
        self.assertEqual(scan(self.root)["ci_and_review"], [".gitlab-ci.yml"])
        self.assertEqual(scan(self.root)["project_files"], ["pyproject.toml"])

    def test_ownership_and_duplicate_tools_are_found_but_not_run(self):
        marker = self.root / "ran"
        names = ["features:list", "owners", "find-duplicates", "unused", "deadline", "homeowners"]
        self.write("package.json", json.dumps({"scripts": {n: f"touch {marker}" for n in names}}))
        self.write("docs/CODEOWNERS", "do-not-log")
        self.write("knip.json", "do-not-log")
        data = scan(self.root)
        self.assertEqual(data["candidate_script_names"],
                         {"package.json": ["features:list", "find-duplicates", "owners", "unused"]})
        self.assertEqual(data["ci_and_review"], ["docs/CODEOWNERS"])
        self.assertEqual(data["project_files"], ["knip.json"])
        self.assertNotIn("do-not-log", json.dumps(data))
        self.assertFalse(marker.exists())

    def test_targets_tools_and_models_are_named_without_contents(self):
        self.write("Makefile", "VERSION := 1\ntest: deps\n\tdo-not-log\ndeploy:\n\tpush\ncheck-all fast:\n")
        self.write("lib/core/pyproject.toml", "[tool.pytest]\nname='do-not-log'\ndev=['hypothesis>=6']")
        self.write("docs/models/order.tla", "do-not-log")
        self.write("node_modules/x/other.tla")
        self.write("lib/linked/keep")
        (self.root / "lib/link").symlink_to(self.root / "lib/core", target_is_directory=True)
        data = scan(self.root)
        self.assertEqual(data["candidate_targets"], {"Makefile": ["check-all", "test"]})
        self.assertEqual(data["formal_models"], ["docs/models/order.tla"])
        self.assertEqual(data["test_tools_mentioned"], {})  # not a folder the scan visits by itself
        data = scan(self.root, focus=["lib/core", "lib/link", "../project"], files=["gone.tla"])
        self.assertEqual(data["test_tools_mentioned"], {"lib/core/pyproject.toml": ["hypothesis", "pytest"]})
        self.assertEqual(data["formal_models"], [])
        self.assertNotIn("do-not-log", json.dumps(data))

    def test_a_shortened_script_list_says_so(self):
        self.write("package.json", json.dumps({"scripts": {f"test:{n}": "true" for n in range(33)}}))
        data = scan(self.root)
        self.assertEqual(len(data["candidate_script_names"]["package.json"]), 32)
        self.assertEqual(data["warnings"], ["Only 32 of 33 matching scripts in package.json are listed."])

    def test_invalid_inputs_are_gaps(self):
        self.write("package.json", '{"scripts": []}')
        self.write("apps/web/package.json", "x" * 512001)
        self.write("yarn.lock")
        self.write("pnpm-lock.yaml")
        data = scan(self.root)
        self.assertEqual(len(data["warnings"]), 3)
        self.assertEqual(data["package_managers"], ["pnpm", "yarn"])

    def test_skip_external_files_and_workspace_links(self):
        other = self.root.parent / "unrelated"
        other.mkdir()
        (other / "package.json").write_text('{"scripts":{"test:outside":"true"}}')
        (other / "check.yml").touch()
        (other / "tracing.ts").touch()
        (self.root / "package.json").symlink_to(other / "package.json")
        (self.root / "apps").mkdir()
        (self.root / "apps/web").symlink_to(other, target_is_directory=True)
        (self.root / ".github").mkdir()
        (self.root / ".github/workflows").symlink_to(other, target_is_directory=True)
        (self.root / "src").symlink_to(other, target_is_directory=True)
        self.assertFalse(any(scan(self.root).values()))
