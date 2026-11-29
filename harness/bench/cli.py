"""bench: command line for the harness. See README.md for the order of steps."""
from __future__ import annotations

import argparse
import subprocess
import sys

from . import settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench")
    sub = parser.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("tasks", help="dataset download and pilot manifest")
    t.add_argument("action", choices=["fetch", "build", "show"])
    t.add_argument("--no-optional", action="store_true", help="leave out optional pilot repos (MudBlazor)")
    t.add_argument("--set", choices=["pilot", "testrun", "benchmark"], default="pilot",
                   help="testrun: 4 repos x first 3 tasks -> tasks/testrun.jsonl (docs/TESTRUN.md); "
                        "benchmark: the chains and controls of docs/BENCHMARK_SELECTION.md -> tasks/benchmark.jsonl")

    p = sub.add_parser("probe", help="issue-only localisation probe (needs OPENROUTER_API_KEY)")
    p.add_argument("--only")

    sub.add_parser("bundle", help="build bundle/dist (runs bundle/build.sh)")

    i = sub.add_parser("images", help="pre-pull every task image in the manifest")
    i.add_argument("--only")

    n = sub.add_parser("network", help="egress allowlist")
    n.add_argument("action", choices=["up", "down", "check"])

    c = sub.add_parser("check", help="readiness checks")
    c.add_argument("what", choices=["tools", "prepare", "overhead"])

    s = sub.add_parser("synthetic", help="synthetic tasks (becos-ai/becos-synthetic-tasks): import, images")
    s.add_argument("action", choices=["import", "images"])
    s.add_argument("--src", help="checkout of becos-synthetic-tasks (default $BENCH_SYNTHETIC_SRC or ../becos-synthetic-tasks)")
    s.add_argument("--out", help="manifest to write (default data/synthetic/manifest.jsonl)")
    s.add_argument("--only", help="exact synthetic task ID to import/build (e.g. LF2-06)")

    r = sub.add_parser("run", help="agent runs")
    r.add_argument("phase", choices=["phase1", "phaseb", "phasec", "calibrate"])
    r.add_argument("--model", default="glm-4.6", help="calibrate: calibration model preset (bench/synthetic.py)")
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--parallel", type=int)
    r.add_argument("--only", help="instance id substring or exact repo name")
    r.add_argument("--limit", type=int)
    r.add_argument("--chain", help="Phase B: the one chain this invocation runs (e.g. sqlglot)")
    r.add_argument("--stop-after", type=int, help="Phase B: stop after this chain position (trial); rerun to continue")
    r.add_argument("--exercise", help="Phase B/C exercise label (fresh label/tenant for a full rerun)")
    r.add_argument("--tenant-id", help="the freshly provisioned tenant (B: one per chain; C: one per task)")
    r.add_argument("--memory-token-env", help="NAME of env variable containing that tenant's token; never the token itself")
    r.add_argument("--resume-capture-dropped", action="store_true",
                   help="Phase B: continue a chain that aborted only because the plugin dropped an over-long session")

    g = sub.add_parser("grade", help="grade finished runs in fresh containers")
    g.add_argument("--only")
    g.add_argument("--regrade", action="store_true")
    g.add_argument("--parallel", type=int, default=2)

    v = sub.add_parser("validate-gold", help="real fix must resolve, empty patch must not (every pilot task)")
    v.add_argument("--only")
    v.add_argument("--parallel", type=int, default=2)

    report = sub.add_parser("report", help="write a phase report")
    report.add_argument("--phase", choices=["phase1", "phaseb", "phasec", "calibration"], default="phase1")

    f = sub.add_parser("freeze-a", help="freeze the graded Phase A baselines for Phase B (once, before any B run)")
    f.add_argument("--allow-missing", action="store_true", help="freeze tasks without a valid A run as excluded")

    args = parser.parse_args(argv)

    if args.cmd == "tasks":
        from . import tasks
        if args.action == "fetch":
            tasks.fetch()
        elif args.action == "build":
            if args.set == "testrun":
                manifest = tasks.build(repos=settings.TESTRUN, per_repo=settings.TESTRUN_PER_REPO,
                                       out=settings.ROOT / "tasks" / "testrun.jsonl")
                print("wrote tasks/testrun.jsonl; use BENCH_MANIFEST=tasks/testrun.jsonl for every other command")
            elif args.set == "benchmark":
                manifest = tasks.build_benchmark()
                print("wrote tasks/benchmark.jsonl; use BENCH_MANIFEST=tasks/benchmark.jsonl for every other command")
            else:
                manifest = tasks.build(include_optional=not args.no_optional)
            print(tasks.summary(manifest))
        else:
            print(tasks.summary(tasks.load_manifest()))
    elif args.cmd == "probe":
        from . import probe
        rows = probe.run(args.only)
        print(f"{sum(r['flagged'] for r in rows)} of {len(rows)} tasks flagged")
    elif args.cmd == "bundle":
        return subprocess.call(["bash", str(settings.ROOT / "bundle" / "build.sh")])
    elif args.cmd == "images":
        from . import docker
        from .tasks import load_manifest
        for entry in load_manifest():
            if args.only and args.only not in entry["instance_id"] and args.only != entry["repo"]:
                continue
            print(f"pull {entry['docker_image']}")
            docker.pull(entry["docker_image"])
    elif args.cmd == "network":
        from . import checks, network
        {"up": network.up, "down": network.down, "check": checks.network_check}[args.action]()
    elif args.cmd == "check":
        from . import checks
        {"tools": checks.tools_in_images, "prepare": checks.prepare_in_images, "overhead": checks.disabled_overhead}[args.what]()
    elif args.cmd == "synthetic":
        from . import synthetic
        from pathlib import Path
        src = Path(args.src).expanduser().resolve() if args.src else None
        try:
            if args.action == "import":
                out = Path(args.out).expanduser().resolve() if args.out else synthetic.default_manifest()
                entries = synthetic.import_tasks(src, out, only=args.only)
                print(f"wrote {len(entries)} tasks -> {out}; use BENCH_MANIFEST={out} for every other command")
            else:
                for image, commit in synthetic.build_images(src, only=args.only).items():
                    print(f"{image}: base commit {commit} (matches the tasks)")
        except ValueError as error:
            parser.exit(2, f"synthetic: {error}\n")
    elif args.cmd == "run":
        from . import run
        if args.resume_capture_dropped and args.phase != "phaseb":
            parser.error("--resume-capture-dropped applies to phaseb only")
        if args.phase == "phaseb":
            if args.reps != 1 or args.limit is not None or args.parallel is not None or args.only:
                parser.error("phaseb runs one chain, one repetition, sequentially; use --chain NAME")
            if not all((args.chain, args.exercise, args.tenant_id, args.memory_token_env)):
                parser.error("phaseb requires --chain NAME --exercise LABEL --tenant-id ID --memory-token-env NAME")
            from .chains import run_chain
            try:
                run_chain(args.chain, args.exercise, args.tenant_id, args.memory_token_env, args.stop_after,
                          resume_capture_dropped_abort=args.resume_capture_dropped)
            except ValueError as error:
                parser.exit(2, f"phaseb: {error}\n")
        elif args.phase == "phasec":
            if args.reps != 1 or args.limit is not None or args.parallel not in (None, 2):
                parser.error("phasec runs one repetition of one task pair on two slots; use --only EXACT_ID")
            if not all((args.only, args.exercise, args.tenant_id, args.memory_token_env)):
                parser.error("phasec requires --only EXACT_ID --exercise LABEL --tenant-id ID --memory-token-env NAME")
            from .interrupted import run_pair
            for row in run_pair(args.only, args.exercise, args.tenant_id, args.memory_token_env):
                print(f"{row['run_id']}: {row['outcome']}")
            # C always runs one repetition, exactly one task pair (2 slots); phase1 flags do not apply.
        elif args.phase == "calibrate":
            from . import synthetic
            try:
                synthetic.run_calibration(args.model, reps=args.reps, parallel=args.parallel or 2, only=args.only,
                                          limit=args.limit)
            except ValueError as error:
                parser.exit(2, f"calibrate: {error}\n")
        else:
            run.run_phase1(args.reps, args.parallel or 3, args.only, args.limit)
    elif args.cmd == "grade":
        from . import grade
        grade.grade_runs(args.only, args.regrade, args.parallel)
    elif args.cmd == "validate-gold":
        from . import grade
        rows = grade.validate_gold(args.only, args.parallel)
        bad = [r["instance_id"] for r in rows if not r["ok"]]
        print(f"{len(rows) - len(bad)} OK, {len(bad)} to drop: {', '.join(bad) or 'none'}")
    elif args.cmd == "report":
        from . import report
        if args.phase == "calibration":
            from . import synthetic
            print(synthetic.calibration_report())
        else:
            print({"phaseb": report.phaseb, "phasec": report.phasec}.get(args.phase, report.phase1)())
    elif args.cmd == "freeze-a":
        from . import baseline
        try:
            state = baseline.freeze(args.allow_missing)
        except ValueError as error:
            parser.exit(2, f"freeze-a: {error}\n")
        print(f"frozen {len(state['baselines'])} A baselines, {len(state['missing'])} excluded -> {baseline.path()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
