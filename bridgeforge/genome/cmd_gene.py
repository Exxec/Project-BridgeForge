"""The `gene` command (ROADMAP-3 94.G1): `gene describe MOD KIND:ID` writes one feature's gene manifest."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bridgeforge.cut_list import first_items
from bridgeforge.vendor_plan import VendorPlanError

from .gene import CLOSABLE_KINDS, GeneError, describe, dumps

UNDECIDED_SHOWN = 10


def add_parser(subcommands) -> None:
    gene = subcommands.add_parser("gene", help="feature genome (94.G1): describe one feature of a mod as a gene manifest (gene.json); read-only")
    gene_sub = gene.add_subparsers(dest="gene_command", required=True)
    describe_cmd = gene_sub.add_parser("describe", help="write the gene manifest of one content piece: its members with hashes, needs, licence, "
                                                        "phenotype obligations and a content-hash identity")
    describe_cmd.add_argument("mod", type=Path, help="mod folder or workspace (working/ is used)")
    describe_cmd.add_argument("anchor", help=f"kind:id, kind one of {', '.join(CLOSABLE_KINDS)}")
    describe_cmd.add_argument("--vanilla-core", type=Path, help="starsector-core, so parts vanilla provides are listed as needs, not missing")
    describe_cmd.add_argument("--write", type=Path, help="write the manifest to this file instead of printing it")
    contract_cmd = gene_sub.add_parser("contract", help="the gene.json contract sister repositories pin (GR-1): check the committed "
                                                        "docs/contracts/gene/ folder, or write it, and print CONTRACT.json's SHA-256")
    contract_cmd.add_argument("--folder", type=Path, help="contract folder (default: docs/contracts/gene in the checkout)")
    contract_cmd.add_argument("--write", action="store_true", help="write the folder instead of checking it")
    trace_cmd = gene_sub.add_parser("trace", help="what cites a roadmap id (GR-4): commits, the pull requests that merged them, tests and "
                                                  "documents of this checkout; read-only, offline")
    trace_cmd.add_argument("item", help="a roadmap id, e.g. 94.G1 or GR-4")
    trace_cmd.add_argument("--json", action="store_true")
    sisters_cmd = gene_sub.add_parser("sisters", help="the cross-repository check (GR-4): each sister repository's genome entry against "
                                                      "section 12 of docs/FEATURE_GENOME_ROADMAP.md, and its gene contract pin against "
                                                      "this checkout's contract; reads GitHub through gh unless --clone is given")
    sisters_cmd.add_argument("--clone", action="append", default=[], metavar="REPO=DIR",
                             help="read this repository from a local checkout instead of GitHub; repeatable")
    sisters_cmd.add_argument("--json", action="store_true")
    census_cmd = gene_sub.add_parser("census", help="gene census of a corpus (GR-2): feature kinds per mod and, per plugin hook, how many "
                                                    "features it sets up together; read-only, one progress line per mod, resumable")
    census_cmd.add_argument("corpus", type=Path, help="folder of mods or archives, e.g. Done (folders starting with _ are skipped)")
    census_cmd.add_argument("--write", type=Path, required=True, help="the per-mod result (JSON); keep it outside the repository, it "
                                                                     "names third-party mods. A checkpoint sits beside it while running")
    census_cmd.add_argument("--quiet", action="store_true", help="no per-mod progress lines on stderr")
    from bridgeforge.corpus_coverage import add_argument as add_coverage_argument
    add_coverage_argument(census_cmd)
    prove_cmd = gene_sub.add_parser("prove", help="the static halves of a gene's subtraction and isolation proofs (94.G2), written with "
                                                  "gene.json as evidence files into a fresh folder; the boot halves need the test rig")
    prove_cmd.add_argument("mod", type=Path, help="mod folder or workspace (working/ is used)")
    prove_cmd.add_argument("anchor", help=f"kind:id, kind one of {', '.join(CLOSABLE_KINDS)}")
    prove_cmd.add_argument("--out", type=Path, required=True, help="a new or empty folder outside the repository (it holds copies of the mod)")
    prove_cmd.add_argument("--vanilla-core", type=Path, required=True, help="starsector-core, for vanilla needs and the scans")
    prove_cmd.add_argument("--provider-root", type=Path, action="append", default=[],
                           help="a mods/ folder holding the libraries the donor's sources import, for cutting a star system's "
                                "registration from its plugin (repeatable)")
    set_cmd = gene_sub.add_parser("prove-set", help="one carrier for a gene and every gene its needs name, in turn, with its static "
                                                    "isolation proof (94.G2 slice 11); one progress line per gene, resumable")
    set_cmd.add_argument("mod", type=Path, help="mod folder or workspace (working/ is used)")
    set_cmd.add_argument("anchor", help=f"kind:id, kind one of {', '.join(CLOSABLE_KINDS)}")
    set_cmd.add_argument("--out", type=Path, required=True, help="a new or empty folder outside the repository (it holds copies of the "
                                                                "mod); a checkpoint sits beside it while running")
    set_cmd.add_argument("--vanilla-core", type=Path, required=True, help="starsector-core, for vanilla needs and the scans")
    set_cmd.add_argument("--quiet", action="store_true", help="no per-gene progress lines on stderr")
    set_cmd.add_argument("--provider-root", type=Path, action="append", default=[],
                         help="a mods/ folder holding the carrier's declared dependencies: their styles, sounds and files count "
                              "as present in the carrier check (repeatable)")
    evidence_cmd = gene_sub.add_parser("evidence", help="evidence files about a gene (WP5): check that one carries the common header and is "
                                                        "about this gene as it stands")
    evidence_sub = evidence_cmd.add_subparsers(dest="evidence_command", required=True)
    check_cmd = evidence_sub.add_parser("check", help="check an evidence file's header against a gene manifest and, with --root, "
                                                      "recompute its inputs' SHA-256")
    check_cmd.add_argument("file", type=Path, help="the evidence file (JSON)")
    check_cmd.add_argument("--gene", type=Path, required=True, help="the gene.json the evidence is about")
    check_cmd.add_argument("--root", type=Path, help="the folder the inputs' paths are relative to (a mod or workspace); without it "
                                                     "the inputs are not re-hashed")
    check_cmd.add_argument("--vanilla-core", type=Path, help="a starsector-core: also check that the evidence was made against this one")
    check_cmd.add_argument("--provider-root", type=Path, action="append", default=[],
                           help="a mods/ folder: also check that the evidence was made against the libraries in it (repeatable)")
    boot_cmd = gene_sub.add_parser("boot", help="the boot halves of a gene's proofs (94.G2): stage a half's work copy for a live run "
                                                "on the test rig, then read the run back into the proof as evidence")
    boot_sub = boot_cmd.add_subparsers(dest="boot_command", required=True)
    stage_cmd = boot_sub.add_parser("stage", help="copy a half's work copy into a boot queue as a workspace with a marker; "
                                                  "`probe-group plan --retest` and `install` then stage it on the rig")
    evaluate_cmd = boot_sub.add_parser("evaluate", help="judge a boot run of a half against the proof, copy its logs into the proof "
                                                        "and write boot-<half>-<TESTID>.json; a gene boot run is never recorded")
    for command in (stage_cmd, evaluate_cmd):
        command.add_argument("proof", type=Path, help="the proof folder `gene prove` or `gene prove-set` wrote")
        command.add_argument("half", choices=("subtraction", "carrier"), help="which work copy: the donor without the gene, or the carrier")
        command.add_argument("--rig", type=Path, required=True, help="the test rig")
    stage_cmd.add_argument("--queue", type=Path, required=True, help="the boot queue (a folder of workspaces, apart from In operation)")
    evaluate_cmd.add_argument("test_id", help="the run id the boot ran under")
    evaluate_cmd.add_argument("--json", action="store_true")
    from .bank import add_bank_parser
    from .collisions import add_parser as add_collisions_parser
    from .compose import add_parser as add_compose_parser
    from .edit import add_parser as add_edit_parser
    from .impact import add_parser as add_impact_parser
    from .insertion import add_parser as add_insert_parser
    from .rename import add_parser as add_rename_parser

    add_bank_parser(gene_sub)
    add_impact_parser(gene_sub)
    add_collisions_parser(gene_sub)
    add_compose_parser(gene_sub)
    add_edit_parser(gene_sub)
    add_insert_parser(gene_sub)
    add_rename_parser(gene_sub)


def _run_boot(args: argparse.Namespace) -> int:
    import json

    from .boot import BootError, evaluate, stage

    try:
        if args.boot_command == "stage":
            result = stage(args.proof, args.half, args.queue, args.rig)
        else:
            result = evaluate(args.proof, args.half, args.rig, args.test_id)
    except (BootError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.boot_command == "stage":
        moved = f"; the older copy moved to {result['replaced']}" if result["replaced"] else ""
        print(f"Staged {args.half} of gene {result['gene']['identity'][:16]} as {result['workspace']}{moved}")
        print(f"Static half: {result['static']}; work copy: {result['work_copy']}")
        print(f"Next: probe-group plan --queue {args.queue} --rig {args.rig} --retest {result['workspace']} --write <plan>")
        return 0
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{args.half} boot {args.test_id}: {result['verdict']} ({result['boot_verdict']}): {result['why']}")
        print(f"  static half: {result['static']}; work copy: {result['work_copy']}")
        print(f"  {result['cores']}")
        for row in result.get("unexplained") or []:
            print(f"  unexplained: {row}")
        for ref, seen in sorted((result.get("provided") or {}).items()):
            print(f"  {ref}: {seen}")
        expression = result.get("expression")
        if expression:
            print(f"In play: {expression['verdict']}")
            for ref, seen in expression["checks"].items():
                print(f"  {ref}: {seen['status']}")
                for line in seen["lines"]:
                    print(f"    {line}")
            for ref in expression["unchecked"]:
                print(f"  {ref}: the probe has no check for this gene")
            for problem in expression["problems"]:
                print(f"  {problem}")
        print(f"Written: {result['written']}")
    return 0 if result["verdict"] == "PASS" else 1


def _run_evidence(args: argparse.Namespace) -> int:
    import json

    from .evidence import check

    try:
        made = json.loads(args.file.read_text(encoding="utf-8"))
        gene = json.loads(args.gene.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    from .isolation import stated_of, undecided_words
    from .made_against import FIELD, checks_words, in_words

    try:
        problems = check(made, gene if isinstance(gene, dict) else {}, args.root, core=args.vanilla_core, provider_roots=args.provider_root)
    except OSError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"PROBLEM {problem}")
    if not problems:
        rehashed = f", {len(made['inputs'])} input(s) re-hashed" if args.root else ", inputs not re-hashed (no --root)"
        isolation = made["kind"] in ("isolation-proof", "set-isolation-proof") and "composition" not in made
        verdict = stated_of(made, [gene]) if isolation else f"{made['verdict']}{undecided_words(made)}"
        compared = "compared" if args.vanilla_core else "not compared (no --vanilla-core)"
        print(f"OK {made['kind']} {verdict} about gene {made['gene']['identity'][:16]}{rehashed}; {in_words(made.get(FIELD))}, {compared}{checks_words(made.get(FIELD))}")
    return 1 if problems else 0


def _run_census(args: argparse.Namespace) -> int:
    from .census import render_summary, run_census

    if not args.corpus.is_dir():
        print(f"bridgeforge: {args.corpus} is not a folder", file=sys.stderr)
        return 2
    result = run_census(args.corpus, args.write, quiet=args.quiet)
    print(render_summary(result["summary"]))
    print(f"Written: {args.write}")
    from bridgeforge.corpus_coverage import finish, limit
    return finish(result["coverage"], limit(args))


def _print_undecided(rows: list[dict]) -> None:
    """Shown, not failed: nothing says they are faults, and a person may look."""
    for line in first_items([f"  not compared: {row['finding']} {row['file']}: {row['reference']}" for row in rows], UNDECIDED_SHOWN):
        print(line)


def _run_prove(args: argparse.Namespace) -> int:
    from .proof import ProofError, prove

    try:
        result = prove(args.mod, args.anchor, args.out, vanilla_core=args.vanilla_core, provider_roots=args.provider_root)
    except (ProofError, GeneError, VendorPlanError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    for kind, stated in result["stated"].items():
        print(f"{kind}: {stated} (static half; boot half NOT_RUN)")
    _print_undecided(result["undecided"])
    print(f"gene {result['gene'][:16]}; evidence in {result['out']}")
    return 0 if all(v == "PASS" for v in result["verdicts"].values()) else 1


def _run_prove_set(args: argparse.Namespace) -> int:
    from .gene_set import prove_set
    from .proof import ProofError

    try:
        result = prove_set(args.mod, args.anchor, args.out, vanilla_core=args.vanilla_core, quiet=args.quiet,
                           provider_roots=args.provider_root)
    except (ProofError, GeneError, VendorPlanError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(f"set-isolation-proof: {result['stated']} (static half; boot half NOT_RUN): {result['carried']} gene(s) carried, "
          f"{result['refused']} refused, {result['failures']} unresolved reference(s), "
          f"{result['unresolved']} anchor(s) the carrier does not define, {result['load_gaps']} load gap(s), {result['missing']} part(s) the genes list as missing")
    _print_undecided(result["undecided"])
    print(f"gene {result['gene'][:16]}; evidence in {result['out']}")
    return 0 if result["verdict"] == "PASS" else 1


def run_cli(args: argparse.Namespace) -> int:
    if args.command != "gene":
        return 2
    if args.gene_command == "prove":
        return _run_prove(args)
    if args.gene_command == "prove-set":
        return _run_prove_set(args)
    if args.gene_command == "census":
        return _run_census(args)
    if args.gene_command == "evidence":
        return _run_evidence(args)
    if args.gene_command == "boot":
        return _run_boot(args)
    if args.gene_command == "bank":
        from .bank import run_bank_cli

        return run_bank_cli(args)
    if args.gene_command == "impact":
        from .impact import run_cli as run_impact_cli

        return run_impact_cli(args)
    if args.gene_command == "collisions":
        from .collisions import run_cli as run_collisions_cli

        return run_collisions_cli(args)
    if args.gene_command == "verify-edit":
        from .edit import run_cli as run_edit_cli

        return run_edit_cli(args)
    if args.gene_command == "compose":
        from .compose import run_cli as run_compose_cli

        return run_compose_cli(args)
    if args.gene_command == "insert":
        from .insertion import run_cli as run_insert_cli

        return run_insert_cli(args)
    if args.gene_command == "rename-class":
        from .rename import run_cli as run_rename_cli

        return run_rename_cli(args)
    if args.gene_command == "contract":
        return _run_contract(args)
    if args.gene_command == "trace":
        return _run_trace(args)
    if args.gene_command == "sisters":
        return _run_sisters(args)
    try:
        gene = describe(args.mod, args.anchor, vanilla_core=args.vanilla_core)
    except (GeneError, VendorPlanError, OSError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    if args.write:
        from bridgeforge.safeio import atomic_write_text

        atomic_write_text(args.write, dumps(gene), newline="")
        print(f"Written: {args.write} (identity {gene['identity'][:16]}, {len(gene['members'])} members)", file=sys.stderr)
    else:
        print(dumps(gene), end="")
    return 0


def _run_contract(args: argparse.Namespace) -> int:
    from bridgeforge.paths import checkout_root

    from .contract import CONTRACT_RELATIVE, check_contract, contract_sha256, write_contract

    folder = args.folder or checkout_root() / CONTRACT_RELATIVE
    if args.write:
        print(f"Written: {folder}; pin CONTRACT.json sha256 {write_contract(folder)}")
        return 0
    problems = check_contract(folder)
    for problem in problems:
        print(f"bridgeforge: {problem}", file=sys.stderr)
    if problems:
        print("bridgeforge: run `bridgeforge gene contract --write`, review the diff, and update the sister repositories' pins",
              file=sys.stderr)
        return 1
    print(f"{folder}: current; pin CONTRACT.json sha256 {contract_sha256()}")
    return 0


def _run_trace(args: argparse.Namespace) -> int:
    import json

    from bridgeforge.paths import checkout_root

    from .trace import render, trace

    try:
        result = trace(args.item, checkout_root())
    except RuntimeError as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0


def _run_sisters(args: argparse.Namespace) -> int:
    import json

    from bridgeforge.paths import checkout_root

    from .contract import contract_sha256
    from .sisters import GENOME_DOC, check_sisters, clone_reader, github_reader, render

    clones = {}
    for spec in args.clone:
        name, sep, folder = spec.partition("=")
        if not sep or not name or not folder:
            print(f"bridgeforge: --clone takes REPO=DIR, got {spec!r}", file=sys.stderr)
            return 2
        clones[name] = Path(folder)
    root = checkout_root()
    read = clone_reader(clones) if clones else github_reader
    try:
        result = check_sisters((root / GENOME_DOC).read_text(encoding="utf-8"), (root / "ROADMAP-3.md").read_text(encoding="utf-8"),
                               read, contract_sha256())
    except (OSError, RuntimeError) as exc:
        print(f"bridgeforge: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0 if result["ok"] else 1
