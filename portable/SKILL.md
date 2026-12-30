---
name: murch
description: Product engineering guidance for turning a request into verified work a customer can use. Use when building or changing a feature or UI, fixing a customer bug, researching or comparing product designs, writing interface copy, reviewing code, design or a whole journey, diagnosing failed checks, or proving that something works. Not needed for questions or trivial edits.
---

# Murch

First find this file's real folder. It is usually installed as a link, and `../` below starts from where the link leads, not from where it sits. Run `cd -P "<folder you loaded this file from>" && pwd -P`, then resolve every link here against the path it prints. If `../taste.md` is not there, say the Murch install is incomplete instead of guessing.

Read [taste.md](../taste.md) first. It is the working agreement. Then open only the guide that fits the request. Small tasks need no guide.

The user's instructions, project rules and the host's permissions come first. Nothing here grants access or approval.

## Pick a guide

| The request | Read |
| --- | --- |
| Build or change something substantial | [apply-quality-bar](../skills/apply-quality-bar/SKILL.md) |
| Decide what to build, study customers or references | [feature-research](../skills/feature-research/SKILL.md) |
| Build or change UI, states, motion or copy | [product-ux-standard](../skills/product-ux-standard/SKILL.md) |
| Compare competing designs | [research-and-design-variants](../skills/research-and-design-variants/SKILL.md) |
| Polish a running interaction | [review-until-polished](../skills/review-until-polished/SKILL.md) |
| Fix what a customer reported | [fix-as-the-customer](../skills/fix-as-the-customer/SKILL.md) |
| Run checks or diagnose a failure | [check](../skills/check/SKILL.md) |
| Prove a claim without changing anything | [prove](../skills/prove/SKILL.md) |
| Review code, duplication or architecture | [review-code-quality](../skills/review-code-quality/SKILL.md) |
| Choose the project's checks | [setup](../skills/setup/SKILL.md) |
| Ask whether this session can close | [close-session-safely](../skills/close-session-safely/SKILL.md) |

Only when the user explicitly asks: [merge and deploy](../skills/merge-deploy-verify/SKILL.md), [hand off](../skills/handoff-to-new-session/SKILL.md), [work unattended](../skills/work-overnight/SKILL.md) or [learn from past corrections](../skills/learn-from-corrections/SKILL.md). The scripts for handoffs and nightly learning need Claude Code. Elsewhere, write the handoff brief and leave starting it to the user.

## Reading the guides on any host

- `$ARGUMENTS` means the user's request. `${CLAUDE_SKILL_DIR}` means the folder of the guide you are reading.
- A guide named in backticks, or as `/murch:name`, is `../skills/name/SKILL.md`.
- If a named tool is missing, use the host's equivalent or say what you could not check.

## Reviews

| Question | Role |
| --- | --- |
| Is this the right product decision? | [cpo](../agents/cpo.md) |
| Is this the right design in code? | [cto](../agents/cto.md) |
| Does the customer's job work, even when interrupted? | [customer-qa](../agents/customer-qa.md) |
| Is the visual craft good enough? | [design-critic](../agents/design-critic.md) |
| Does the whole journey tell one clear story? | [founder-walk](../agents/founder-walk.md) |

If subagents are available and authorized, give a fresh one the role file, the request and the work, without your verdict. Otherwise read the role file, make that pass yourself and call it a self-review. Never call it independent, even where the role says you did not build the work.

## Corrections and project checks

Follow `.murch/checks.md` and the project's own checks. Apply corrections already saved in project rules. Read a personal taste profile only if the user or their rules point you to it. When a correction repeats, prefer a check that would catch it, within the agreed scope.

## Optional commands

Use one only when its answer would change the work. Run it from the user's project, by the absolute path of `../murch`. If it does not start, use `python3 -I` with that path.

- `murch plan` helps choose the checks for a change.
- `murch guard` looks for evidence of added copies. Prefer the project's own duplicate check if it has one.
- `murch trends` reports historical evidence.

Add `--base REF` to `plan` or `guard` to include committed work. Treat the output as evidence, not permission or proof that the work is right. If a command is unavailable, continue without it.
