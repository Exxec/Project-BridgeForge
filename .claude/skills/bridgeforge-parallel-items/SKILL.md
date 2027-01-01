---
name: bridgeforge-parallel-items
description: Work several independent BridgeForge roadmap items at once with background agents, each in its own git worktree, then review each one independently, send the findings back to the agent that built it, and only then push and open one pull request per item. Covers choosing items that do not collide, the brief every builder gets, the reviewer brief aimed at "the dangerous direction", verifying worktree-only test failures from the main checkout, and the order of PRs. Use it when the owner says "continue the roadmap", "use agents", "do these in parallel", or when three or more queued sub-items (for example 98.23 (b)-(m)) are small and touch different modules.
---

# Several roadmap items in parallel

Built 2026-12-17 from a batch of five 98.23 sub-items. Four builders ran at once, four independent reviews followed, and
three of the four reviews found a HIGH safety bug that the builder's own tests passed (a stale baseline carried through a
changed jar; a left-out member's caught exceptions remembered under another member; an agent-made slot mismatch passing
verification). The review step is the point of this skill, not an option.

Ship each item with `bridgeforge-pr`; this skill only adds the parallel part around it.

## 1. Pick items that do not collide

- One roadmap sub-item (or two tiny related ones) per builder. Read each item's text in ROADMAP-3.md first.
- Prefer items that touch different modules. Generated files (`tests/cli_help_golden.json`, `docs/COMMANDS.md`,
  `docs/CHECKS.md`) will conflict between branches; that is expected and handled by the `bfregen` merge driver (CLAUDE.md).
- Every branch starts from `origin/main`, not from another open branch, unless it truly depends on it.
- Do the item that blocks your own next step yourself, in the main checkout, while the builders run.

## 2. The builder brief

Start each builder with the Agent tool, `isolation: "worktree"`, `run_in_background: true`. The brief carries:
- the first command: `git fetch origin && git checkout -b <type>/<item>-<slug> origin/main`;
- the item text, the evidence it rests on (RC8 rows, dates), and what was ruled out;
- where to look (grep terms), and "prefer an existing mechanism over a new one";
- house rules by name: safeio writes, tests first, `uvx ruff@0.17.5 check .`, CLI golden and `docs-index` regenerated,
  changelog fragment, ROADMAP-3 Done note, module ceiling 800 lines, Edit/Write rather than Python heredocs;
- the interpreter: `c:/Decrypt/Starsector/Project BridgeForge/.venv/Scripts/python.exe`, run from the worktree;
- **not** the full suite (about 10 minutes with `--jobs`, and several at once share the machine; CI runs it), only the touched test modules plus `test_cli_golden` and
  `test_checks_index`;
- commit with the roadmap subject and the attribution line, **do not push**;
- a report under 300-400 words: branch, worktree, hash, files, tests, decisions for the owner.

## 3. Review each branch, independently

When a builder reports, start a read-only reviewer (a fresh general-purpose agent, background) on its commit. Give it:
- the worktree path and hash, the files to read in full, a targeted test command;
- the item's purpose and the owner's rule it implements;
- **the dangerous direction**, spelled out: for an acceptance, carry or record change it is "something is accepted,
  carried or recorded while a relevant file changed / a line that implicates it is uncovered"; for a fixer it is "an edit
  where the game would not have failed"; for a check it is "a real failure judged safe";
- for code that is not one item's diff, `bridgeforge suite-review next --write FILE` writes the brief; the answer goes back with `suite-review record`,
  and each finding is settled there once it is checked;
- the four kinds that made most of the faults of the whole-repository review (`docs/WHOLE_REPO_REVIEW_PLAN.md`), asked for one by one: a missing line,
  file or row read as proof (K1); a check that passes without having looked, also in an error path (K4); a fix made in one caller that another
  caller needs too, so list every caller of what changed (K6); a rule that hides false alarms and can also hide a true one, so construct the true one
  (K8). No test can find K6 and K8 by their form;
- concrete hunting ground (attribution, paths with `!` jar members, absent-on-both-sides, junctions, partial failure,
  second runs, downstream readers);
- "only verified findings, most severe first, file:line, failing scenario, suggested fix".

## 4. Send the findings back to the builder

Use SendMessage to the builder's agent id (it resumes with its context): list every finding with its scenario and fix,
ask for tests first, a new commit in the same worktree, and no push. Answer the builder's owner questions in the same
message when they are yours to answer; otherwise collect them for the owner. A second review is worth it when the fix
was large.

## 5. Worktree-only test failures

A fresh worktree lacks gitignored helpers that the main checkout has, so some modules fail there for reasons unrelated
to the change (2026-12-17: `tests.test_revive`, 6 failures, `source-ast-unavailable` and `loose-script-compile-unavailable`).
Never accept "fails on main too" from a builder without checking. Check from the main checkout, which must be clean:

```bash
cd "c:/Decrypt/Starsector/Project BridgeForge"
git checkout -q --detach <hash> && .venv/Scripts/python.exe -m unittest tests.test_revive; git checkout -q <your-branch>
```

The git stash stack is shared by every worktree and session: never use a bare `git stash`/`stash pop`. Use a WIP commit,
or `git stash push -u -m <tag>` and `git stash apply <sha>`.

## 6. Push and open the PRs

Per item, after its fixes: push with `--no-verify` only under the owner's standing push authorisation and only while the
local pre-push hook trips on unrelated gitignored workspace files (say so in the PR); open the PR in the owner's layout
(TEST STEPS / BEFORE FIX / AFTER FIX / EXPECTED BEHAVIOR) naming the review and what it caught; watch CI.
Merge as in `bridgeforge-pr` step 8 once every check is green. Merge stacked PRs in order, the lowest first.

## 7. Report to the owner

One table: item, PR, what it removes from the owner's hands, what the review caught, open decisions. Decisions the
builders raised go to the owner as numbered questions with a recommendation first.
