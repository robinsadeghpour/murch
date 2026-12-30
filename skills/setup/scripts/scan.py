#!/usr/bin/env python3
"""Locate likely check and ownership definitions without loading the project's code or environment."""

import json
import os
from pathlib import Path
import re

# These are places to inspect. A file or script name is never proof a check works.
ROOT_FILES = (
    "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "ARCHITECTURE.md", "docs/architecture.md", "docs/testing.md", ".murch/checks.md",
    "Makefile", "justfile", "Taskfile.yml", "turbo.json", "pnpm-workspace.yaml",
    "pyproject.toml", "pytest.ini", "tox.ini", "Cargo.toml", "go.mod", "build.gradle",
    "pom.xml", "Gemfile", "composer.json", ".pre-commit-config.yaml", "tsconfig.json",
    "biome.json", "biome.jsonc", "lefthook.yml", "mise.toml", "Package.swift",
    "knip.json", "knip.jsonc", ".jscpd.json", ".dependency-cruiser.js", ".dependency-cruiser.cjs",
    ".importlinter", "build.gradle.kts", "deno.json", "mix.exs", "CMakeLists.txt",
    ".github/copilot-instructions.md", ".cursorrules",
)
CI_FILES = (".gitlab-ci.yml", ".circleci/config.yml", "Jenkinsfile", "azure-pipelines.yml",
            ".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS", ".coderabbit.yaml")
LOCAL_FILES = ("playwright.config.*", "vitest.config.*", "cypress.config.*", "sentry*config.*",
               "instrumentation.*", "instrumentation-client.*", "src/services/tracing.*",
               "otel.config.*", "src/instrumentation.*", "src/tracing.*", "opentelemetry.*")
LOCKS = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun",
         "bun.lockb": "bun", "package-lock.json": "npm"}
CHECK = re.compile(r"(?:^|[:_-])(check|verify|type-?check|test|lint|ci|build|review|unit|e2e|"
                   r"boundaries|validate|coverage|smoke|integration|audit|format|quality|features?|"
                   r"owners?|ownership|codeowners|duplicates?|duplication|unused|dead|knip|jscpd|"
                   r"depcruise|architecture)(?:$|[:_-])", re.I)

# Known names only, so nothing else in a manifest can reach the output.
TOOL_MANIFESTS = ("package.json", "pyproject.toml", "requirements-dev.txt", "Cargo.toml", "go.mod",
                  "Gemfile", "mix.exs", "build.gradle", "build.gradle.kts", "pom.xml")
TOOLS = re.compile(r"(?<![\w-])(vitest|jest|mocha|playwright|cypress|pytest|rspec|junit|testcontainers|"
                   r"fast-check|hypothesis|proptest|quickcheck|rapid|jqwik|stream_data|"
                   r"loom|shuttle|kani|goleak|jcstress|lincheck|toxiproxy|nock|msw|respx|wiremock|"
                   r"stryker|mutmut|ruff|mypy|pyright|eslint|biome)(?![\w])", re.I)
TARGET_FILES = ("Makefile", "justfile")
FORMAL = (".tla", ".als", ".qnt", ".dfy", ".lean", ".thy", ".pml", ".smt2", ".fizz", ".fst")
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "target", "venv", "__pycache__", "Pods", "DerivedData"}
FILE_CAP = 20_000


def walk(root):
    """Relative file paths, without hidden or generated folders or links. Stops at FILE_CAP."""
    found = []
    for folder, dirs, files in os.walk(root):  # does not follow links
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            if len(found) == FILE_CAP:
                return found, True
            found.append((Path(folder) / name).relative_to(root).as_posix())
    return found, False


def scan(root, focus=(), files=None):
    """Clues for the project. focus: relative package folders to include wherever they live.
    files: relative paths the caller already listed, which saves walking the tree."""
    root = root.resolve()
    warnings = []

    def regular(path):
        # Don't follow links out of the selected checkout or read named pipes.
        return (not any((root / p).is_symlink() for p in path.relative_to(root).parents)
                and not path.is_symlink() and path.is_file())

    def names(paths):
        return sorted({p.relative_to(root).as_posix() for p in paths if regular(p)})

    def manifest(path):
        try:
            with path.open("rb") as src:
                data = src.read(512_001)
            if len(data) > 512_000:
                raise ValueError()
            value = json.loads(data)
            if not isinstance(value, dict) or not isinstance(value.get("scripts", {}), dict):
                raise ValueError()
            return value
        except (ValueError, RecursionError, OSError):
            warnings.append(f"Inspect {path.relative_to(root)} manually. Unreadable, oversized or malformed.")
            return {}

    def text(path):
        try:
            with path.open("rb") as src:
                return src.read(512_000).decode("utf-8", "replace")
        except OSError:
            warnings.append(f"Inspect {path.relative_to(root)} manually. Unreadable.")
            return ""

    chosen = [root / name for name in focus if ".." not in Path(name).parts]
    chosen = [p for p in chosen if p != root and p.is_dir() and p.resolve() == p]
    sources = [root, *chosen]
    for folder in ("apps", "packages", "services"):
        parent = root / folder
        if parent.is_symlink() or not parent.is_dir():
            continue
        sources.extend(sorted(p for p in parent.iterdir()
                              if p not in chosen and not p.is_symlink() and p.is_dir()))
    if len(sources) > 81:
        warnings.append("Only the first 80 nested directories were scanned. Check the affected workspace.")
    sources = sources[:81]
    scripts, managers = {}, {tool for path, tool in LOCKS.items()
                             for folder in [root, *chosen] if regular(folder / path)}
    targets, tools = {}, {}
    config = []
    for folder in sources:
        for pattern in LOCAL_FILES:
            parent = folder
            for part in Path(pattern).parent.parts:
                parent = parent / part
                if parent.is_symlink():
                    break
            else:
                config.extend(parent.glob(Path(pattern).name))
        for name in TARGET_FILES:
            path = folder / name
            if regular(path):
                found = sorted({t for t in re.findall(r"^([a-zA-Z][\w.-]{0,62})[^:=\n]*:(?!=)", text(path), re.M)
                                if CHECK.search(t)})
                if found:
                    targets[path.relative_to(root).as_posix()] = found[:32]
        for name in TOOL_MANIFESTS:
            path = folder / name
            found = regular(path) and sorted({t.lower() for t in TOOLS.findall(text(path))})
            if found:
                tools[path.relative_to(root).as_posix()] = found
        path = folder / "package.json"
        if not regular(path):
            continue
        data = manifest(path)
        keys = [k for k in data.get("scripts", {}) if CHECK.search(k)
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9:_.-]{0,62}", k)]
        if keys or folder == root:
            scripts[path.relative_to(root).as_posix()] = sorted(keys)[:32]
        if len(keys) > 32:
            warnings.append(f"Only 32 of {len(keys)} matching scripts in {path.relative_to(root)} are listed.")
        manager = str(data.get("packageManager", "")).split("@")[0]
        if manager in LOCKS.values():
            managers.add(manager)

    workflows = root / ".github/workflows"
    ci = [root / name for name in CI_FILES]
    if not (root / ".github").is_symlink() and not workflows.is_symlink() and workflows.is_dir():
        ci.extend(p for p in workflows.iterdir() if p.suffix in (".yaml", ".yml"))
    if files is None:
        files, capped = walk(root)
        if capped:
            warnings.append(f"Only the first {FILE_CAP} files were searched for formal models.")
    if len(managers) > 1:
        warnings.append("Multiple package managers. Confirm the right one for the package with CI.")
    return {
        "project_files": names(root / name for name in ROOT_FILES),
        "ci_and_review": names(ci),
        "test_and_trace_configs": names(config),
        "package_managers": sorted(managers),
        "candidate_script_names": scripts,
        "candidate_targets": targets,
        "test_tools_mentioned": tools,
        "formal_models": names(root / name for name in files if name.endswith(FORMAL)),
        "warnings": warnings,
    }


if __name__ == "__main__":
    print(json.dumps(scan(Path.cwd()), indent=2))
