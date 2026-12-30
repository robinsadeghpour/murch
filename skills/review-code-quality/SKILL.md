---
name: review-code-quality
description: Audit maintainability, duplication or architecture when a code review is requested.
---

# Codebase audit

Scope: $ARGUMENTS (default: the current change or work area)

## Rules for the whole audit
- Prefer deleting over simplifying, simplifying over optimizing, optimizing over automating.
- Do not remove features. Before removing or rewriting anything, read the commits that added it to learn why it exists.
- Evidence over opinion. Reading code finds dead weight; logs find the real bugs.
- Change nothing in step 1 to 5. Report first, then fix what the user agrees to, in small PRs.

## 1. Evidence
Before judging the code, check error tracking, logs, product analytics and reports from users and teammates. List the real bugs and the paths nobody uses. Query online sources or run project code only with approval. Say which sources you could not reach.

## 2. Read against the standard
For a substantial diff or unclear ownership, first run `python3 -I "${CLAUDE_SKILL_DIR}/../../murch" plan` from the project. Read the similar code it names. For new duplicates, use the project's own check. If none exists, run `guard` from the same trusted copy. Add `--base REF` to include committed work. Guard finds exact copies only. Exit 1 means copies, exit 2 incomplete.

Run each check separately and verbatim, with no pipe, `;` or shell wrapper. If one is unavailable, unapproved or incomplete, say so and compare by hand.

Use the project's written standard if it has one. Otherwise: descriptive names, single-purpose files, one component per file, no duplication, outside services behind adapters, layering kept. Record each finding with file and line.

If a retry could repeat a side effect or a rollout could spread a failure, consult `references/reliability.md` for examples. Apply only what the actual contract and scale justify.

## 3. Check yourself
Answer in writing and retract what does not hold:
- Which of these are bugs a user would hit, and which are taste?
- Am I sure? What did I assume and not verify?
- Did my own earlier work create any of the redundancy I am reporting?

## 4. Show, don't grade
- The code you are proud of, and the code next to it you would be embarrassed by.
- The newcomer hour. Where would an engineer new to this code get lost first? Give specific places.

## 5. The next agent is the newcomer
It starts from zero, finds things by search and copies the neighbouring file. So answer:
- What here would it copy that it should not? (Count hand-made and shared versions.)
- Which states, components or helpers exist that it would not find by searching?
- What has more than one obvious place?
- What would make each recurring mistake impossible?

## 6. Fix, in this order of preference
To stop a mistake from coming back, use the first that works:
1. a check that fails (lint rule, test, CI script),
2. a type,
3. one obvious place,
4. a good example nearby,
5. a written rule, last, because it costs context every time.

Show the control failing on the original mistake and passing after the fix. A preference with real exceptions stays guidance.

## Report
- **Real bugs**, with the evidence for each.
- **Delete** (with the commit that explains why it was there), **simplify**, **leave alone**.
- **Traps for the next agent**, and the check, type or single place that removes each.
- **Proposed order of work**, as small PRs.
When authorized, record agreed standards in the project’s existing guide. Keep follow-ups together in the existing work item.
