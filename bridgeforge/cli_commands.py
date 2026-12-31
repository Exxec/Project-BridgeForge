"""Registry of the commands that live in their own module (ROADMAP 70 H2.1).

`cli.py` once held every command's parser and handler, so every feature branch edited the same two places and conflicted. A command
that lives in its own module defines `add_parser(subcommands)` and `run_cli(args) -> int` and is listed here with the command names
its handler serves; `cli.build_parser` and `cli.main` need no edit. `tests/test_cli_golden.py` pins every command's --help text.
"""
from __future__ import annotations

import argparse
import importlib

# module name (in bridgeforge/) -> command names its run_cli handles; the order is the order of the parsers in --help
COMMAND_MODULES: dict[str, tuple[str, ...]] = {
    'atlas.atlas_report': ("atlas",),
    "api_how": ("api",),
    "duplication_audit": ("duplication-audit",),
    "findings_diff": ("findings-diff",),
    "substitution_proposals": ("substitution-proposals",),
    "baseline_audit": ("baseline-audit", "baseline-accept"),
    "baseline_accept_finding": ("baseline-accept-finding",),
    "carry_records": ("carry-records",),
    "decision": ("decision",),
    "owner_inbox": ("owner-inbox",),
    "rig.rig_reset": ("rig-reset",),
    "rig.rig_up": ("rig-up",),
    "rig.rig_create": ("rig-create-test",),
    "run_manifest": ("run-manifest",),
    "revise": ("revise",),
    "cmd_case": ("case",),
    "cmd_portfolio": ("portfolio-scan",),
    "cmd_recipes": ("recipe-trial",),
    "cmd_case_exchange": ("case-exchange",),
    "cmd_behavior_comparison": ("case-behavior-compare",),
    "cmd_local_kit": ("local-kit",),
    "live.live_ledger": ("live-ledger",),
    "live.pause": ("live",),
    "roadmap_lint": ("roadmap-lint",),
    "roadmap_status": ("roadmap-status",),
    "roadmap_board": ("roadmap-board",),
    "roadmap_archive": ("roadmap-archive-done",),
    "agent_diff_check": ("agent-diff-check",),
    "hygiene": ("hygiene",),
    "auto_open": ("auto-open",),
    "dropped_sweep": ("dropped-features",),
    "hand_remove": ("remove",),
    "target_impact": ("target-impact",),
    "library_users": ("library-users",),
    "library_builds": ("library-builds",),
    "worktrees": ("worktrees",),
    "worktree_tasks": ("worktree",),
    "ci_triage": ("ci-triage",),
    "evidence_audit": ("evidence-audit",),
    "suite_review": ("suite-review",),
    "contract_hunt": ("contract-hunt",),
    "roadmap_next": ("roadmap-next",),
    "suite_sync": ("suite-sync",),
    "suite_session": ("suite-start", "suite-finish"),
    "machine_ready": ("machine-ready",),
    "failure_index": ("failures",),
    "knowledge": ("knowledge",),
    "suite_skills": ("suite-skills",),
    "skill_check": ("skill-check",),
    "maintenance": ("maintenance",),
    "cmd_battle_scenario": ("battle-scenario",),
    "probe.revalidate_plan": ("revalidate-plan",),
    "obf_relink": ("obf-relink",),
    "target_bump": ("target", "target-bump", "retarget"),
    "requalify": ("requalify",),
    "set_aside": ("set-aside",),
    "measured_run": ("measured-run",),
    "vanilla_migration": ("vanilla-migration",),
    "move_machine": ("migrate-inventory", "relocate", "migrate-verify"),
    "state_snapshot": ("state-snapshot",),
    "snapshot_restore": ("snapshot-restore-check",),
    "recovery_rehearsal": ("recovery-rehearsal",),
    "save.save_upgrade": ("save-upgrade",),
    "value_proposals": ("value-proposals",),
    "cmd_workspace": ("workspace", "plan", "apply", "rollback", "build-plan", "compile", "package-jar", "compile-feedback", "review-bundle", "validate", "save-risk", "pipeline", "packs", "migration-pack-candidate", "runtime-profile", "runtime-smoke", "inspect", "export-patch", "opportunities", "doctor", "conflicts", "provenance"),
    "scan.cmd_scan": ("mods-compat", "baseline-stats", "docs-index", "preset-check", "scan", "scan-coverage", "working-tree-layout", "source-authority", "build-input-manifest", "integration-scenarios", "compile-check", "revenantlib-check", "check-impact"),
    "cmd_analysis": ("corpus-audit", "cross-mod-analyze", "campaign-identity-inventory", "campaign-identity-check", "release-lineage", "library-api-inventory", "library-api-match", "dependency-api-check", "corpus-compare", "release-evaluate", "revival-audit", "api-diff"),
    "cmd_bytecode": ("decompile-jar", "delegate-method", "port-interfaces", "patch-jar-sources", "decompiler-review", "bytecode-inspect", "bytecode-plan", "bytecode-diff", "bytecode-apply", "copy-drift", "jar-audit", "jar-packets", "port-hullmod-state", "patch-jar-class", "src-to-jar", "rebuild-jar"),
    "cmd_translate": ("translate-export", "translate-apply", "translate-tm", "translate-check", "fix", "strip-plan", "descriptions", "translate-batch", "renamed-ids"),
    "save.cmd_save": ("compat-set", "save-compat", "save-removal-plan", "save-doctor", "save-fingerprint", "save-format-survey", "save-content", "save-diff", "save-growth", "save-inspect", "save-provenance", "save-removal", "save-scripts", "save-summary", "save-snapshot", "scenario"),
    "rig.cmd_rig": ("accept", "soak-report", "log-triage", "prepare-test", "env-check", "java-matrix", "boot-test", "dossier", "build-probe-mod", "probe-config", "bootstrap", "rig-create", "rig-doctor", "who-locks", "test-plan", "perf-gate"),
    "probe.cmd_probe_group": ("probe-group",),
    "cmd_behavior": ("lookup", "novelty", "behavior-decide", "archaeology", "behavior-diff", "behavior-map", "coverage", "expect", "hypotheses", "probe-baseline", "release-behavior-evaluate", "risk-register", "save-baseline"),
    "corpus.cmd_corpus": ("dependency-substitutes", "provider-index", "supersession", "finding-stats", "dependency-graph", "corpus-recheck", "sibling-assets", "vendor-copy", "revival-report-draft", "diff-data", "rebuild-from-reference", "corpus-index", "content-diff", "verify-shadow", "vendor-plan"),
    "corpus.corpus_releases": ("corpus",),
    "cmd_archive": ("audit-shipped", "audit-explain", "archive", "relink", "bump-version", "declare-providers", "close", "restore-from-done", "promote", "board", "intake", "archive-preflight", "archive-stage", "build-tag", "release", "release-policy", "done-audit", "fold"),
    "release_notes": ("release-notes",),
    "merge_train": ("merge-train",),
    "merge_plan": ("merge-plan",),
    "pr_runs": ("pr-runs",),
    "suite_health": ("suite-health",),
    "morning_report": ("morning-report",),
    "contract_check": ("contract-check",),
    "suite_graph": ("suite-graph",),
    "suite_snapshot": ("suite-snapshot",),
    "suite_bisect": ("suite-bisect",),
    "mod_set_minimize": ("minimize-mods",),
    "balance_record": ("balance-record",),
    "balance_verdict": ("balance-verdict",),
    "cmd_shadow": ("shadow-triage",),
    "cmd_gates": ("gates",),
    'research.cmd_research': ("research",),
    "genome.cmd_gene": ("gene",),
    "revive_batch": ("revive-batch",),
    "cmd_revive": ("revive-review", "mod-changelog", "ready-list", "revive-queue", "revive", "escalation"),
}


def register_all(subcommands) -> None:
    for module_name in COMMAND_MODULES:
        importlib.import_module(f"{__package__}.{module_name}").add_parser(subcommands)


def handler_for(command: str):
    """The `run_cli` of the module that serves `command`, or None for a command still handled inside cli.py."""
    for module_name, commands in COMMAND_MODULES.items():
        if command in commands:
            return importlib.import_module(f"{__package__}.{module_name}").run_cli
    return None


def dispatch(args: argparse.Namespace) -> int | None:
    handler = handler_for(args.command)
    return None if handler is None else handler(args)
