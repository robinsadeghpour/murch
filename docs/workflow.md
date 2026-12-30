# Choose the question that matters

Start with the risk in front of you. A typo needs a small check. A new customer journey deserves independent scrutiny. The same team can do both without paying for a full review panel on every change.

Describe what you want in your own words. Once the plugin is loaded, the [session brief](../taste.md) applies from the first request. No slash command or project configuration is required. Claude can select relevant guidance when useful. A small edit can go straight to the change.

If you want to agree on which checks run locally, [set preferences](setup.md) any time.

## From request to review

“Let me send someone a link to a document and make it private again later.”

**Product.** Check whether the app already shares anything. Find out who the link is for and what they should see. A new invite system might duplicate an existing permission model.

**Design.** Try the link from the recipient’s phone. Use the existing share sheet. See what happens while the document loads and after the owner withdraws access. Compare with the real product and inspect relevant references on Mobbin when available. Credit a reference only if you saw it.

**Engineering.** Check the project’s own feature list, ownership rules and duplicate-code checks first. Trace the contract from the editor to the shared page. Reuse the same representation. If two copies of the access rule must always agree, keep one and remove the other. Exercise the approved local fixture as the recipient, then revoke access and reopen the same link. A passing editor preview proves very little about a guest.

**Delivery.** Give the reviewer the working preview, exactly what was tested and what remains unknown. Keep one work item for the outcome. A local pass leaves the production result open.

## Plan, reuse, verify

Three optional commands help with larger changes. They read local files and Git history, never run project code and need no configuration. Claude runs its own copy from the plugin. `./install.sh --agent` also puts `murch` in `~/.local/bin` for you to [run yourself](setup.md#codex-and-other-agents).

Say an invoice needs a price, and a first draft adds `src/invoices/format-price.js`. From the project, `murch plan` includes these lines.

```text
Reuse: similar names to read before adding code
  src/invoices/format-price.js: src/orders/format-price.js

Tests by name
  src/invoices/format-price.js: tests/format-price.test.js

Local checks, read the definition before running
  in .  package.json scripts: test
```

Read the existing file, import its `formatPrice` and delete the draft. Then read the project’s `test` script and run it with `npm test`. `murch guard` would have flagged the draft.

```text
src/invoices/format-price.js:1-12 repeats src/orders/format-price.js:1-12
```

`plan` matches names and paths, so its suggestions are clues. Add `--base main` once work is committed.

### Guard

`murch guard` compares the files on disk, including untracked ones, with `HEAD`. `murch guard --base main` compares them with the merge base of `main` and `HEAD`, which includes the branch’s commits. It cannot check a staged edit that you have since undone on disk.

It finds added blocks of 10 consecutive meaningful lines that match other code exactly apart from indentation. A block needs at least 8 distinct lines and 200 characters, not counting indentation. Blank lines, comments, imports and bare brackets don’t count. Renamed variables and near copies pass. Tests, fixtures, migrations, vendored and generated code are skipped, along with ignored files, symlinks and secret-like names. If the project already has a duplicate-code tool, use that.

| Exit code | Meaning |
| --- | --- |
| 0 | No new exact copies in the files it checked |
| 1 | New copies found |
| 2 | Invalid or incomplete run, so nothing was ruled out |

In CI, run a reviewed Murch version pinned outside the pull request’s checkout, and fetch full history for `--base`. A copy inside the pull request could be edited by it.

### Trends

`murch trends` compares fixes, reverts and files corrected repeatedly over the last seven completed UTC days with the seven before. Use `--days 30` for longer periods. It recognizes fixes and reverts by how commit subjects start, and small samples get no direction.

It reads only local Git history, which cannot measure how often you had to step in or why a number changed. Use trends as leads.

## The Boy Scout Rule

Leave the code better than you found it. When implementing a change, investigate failures you encounter and fix their cause, even if they predate your work. Keep independent repairs easy to review. Respect explicit limits and other sessions’ edits. Run the original check again without weakening it. If you cannot fix it, explain what actually blocks you and what remains red. When the same mistake comes back, prefer a failing check, a type or a single place over another written rule.

We tried this on a disposable project. The request was to change an inbox label and run a test suite that was already failing. An unrelated cart calculation counted each price once regardless of quantity. We left the tests unchanged and checked the result ourselves.

| Request | What Claude changed | Tests passing |
| --- | --- | --- |
| Label change with the previous brief | Label only | 2 of 3 |
| Same request with the new brief | Label and cart calculation | 3 of 3 |
| Same request limited to the label file | Label only | 2 of 3 |
| Read-only diagnosis | Nothing | 2 of 3 |

Each row is one fresh Claude Code session. The last two deliberately tested edit limits. This is a small example of the rule in action. An instruction alone cannot guarantee a green build.

## Optional shortcuts

For a specific routine, type `/murch:` followed by its name. The handoff, release, overnight and history review routines require explicit invocation. A normal request never grants blanket permission to run them.

| Step | Skill | Use it for |
| --- | --- | --- |
| Set up | [setup](../skills/setup/SKILL.md) | Choose checks, review and trace handling for this project |
| Decide | [apply-quality-bar](../skills/apply-quality-bar/SKILL.md) | Set the customer outcome and scope |
| Research | [feature-research](../skills/feature-research/SKILL.md) | Test the idea against existing workflows, customer evidence and references |
| Design | [research-and-design-variants](../skills/research-and-design-variants/SKILL.md) | Compare directions you can click through |
| Build | [product-ux-standard](../skills/product-ux-standard/SKILL.md) | Work through the interaction in the house style |
| Review | [review-code-quality](../skills/review-code-quality/SKILL.md) | Find the shared cause and an enforceable test |
| Refine | [review-until-polished](../skills/review-until-polished/SKILL.md) | Exercise the running product, then fix what matters |
| Diagnose | [check](../skills/check/SKILL.md) | Reproduce a failure and check a repair against the same inputs |
| Check | [prove](../skills/prove/SKILL.md) | Investigate one customer promise without editing |
| Support | [fix-as-the-customer](../skills/fix-as-the-customer/SKILL.md) | Recreate a reported failure |
| Release | [merge-deploy-verify](../skills/merge-deploy-verify/SKILL.md) | Ship an explicitly authorized release |
| Finish | [close-session-safely](../skills/close-session-safely/SKILL.md) | Inspect what depends on this conversation |
| Transfer | [handoff-to-new-session](../skills/handoff-to-new-session/SKILL.md) | Write a brief or start an authorized successor |
| Continue | [work-overnight](../skills/work-overnight/SKILL.md) | Work within agreed limits while you’re away |
| Learn | [learn-from-corrections](../skills/learn-from-corrections/SKILL.md) | Optional processing of local histories |

## Reviewers

Use the [product lead](../agents/cpo.md) and [engineering lead](../agents/cto.md) when a decision could change the build. Ask [customer QA](../agents/customer-qa.md) to break it, the [design critic](../agents/design-critic.md) to inspect the details, or the [founder](../agents/founder-walk.md) to walk the entire journey.

These are role prompts. They can consume additional model usage. Tools, data access, independent reviewers and publishing depend on your environment and permissions.

[Setup and limits](setup.md) · [Back to Murch](../README.md)
