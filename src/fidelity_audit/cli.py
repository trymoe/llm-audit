import argparse
import json
import signal
import sys
import threading
from pathlib import Path

from . import __version__
from .calibrated import PROBE_SETS, audit, calibrate, make_probe, write_new
from .profile import prepare_profile


def run_proxy_server(configuration):
    from .proxy import proxy_from_config

    proxy = proxy_from_config(configuration)
    stop_event = threading.Event()

    def handle_signal(signum, frame):
        stop_event.set()

    previous_int = signal.getsignal(signal.SIGINT)
    previous_term = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    try:
        url = proxy.start()
        print(json.dumps({"base_url": url, "condition": proxy._condition_name, "log_path": str(proxy.log_path) if proxy.log_path else None}), flush=True)
        while not stop_event.wait(0.2):
            pass
    finally:
        proxy.stop()
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)
    print(json.dumps(proxy.summary()), flush=True)


def main():
    parser = argparse.ArgumentParser(prog="llm-audit", description="Audit exact-answer delivery on fixed synthetic tasks.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    calibration = sub.add_parser("calibrate", help="Collect an independent reference and freeze an audit profile")
    calibration.add_argument("configuration", type=Path)
    calibration.add_argument("destination", type=Path)
    inspection = sub.add_parser("audit", help="Collect fresh candidate answers using a prepared profile")
    inspection.add_argument("configuration", type=Path)
    inspection.add_argument("destination", type=Path)
    inspection.add_argument("--profile", required=True, type=Path)
    profile = sub.add_parser("prepare-profile", help="Derive the long sample count without calling an API")
    profile.add_argument("source", type=Path)
    profile.add_argument("destination", type=Path)
    replay = sub.add_parser("replay", help="Verify a saved candidate audit without calling an API")
    replay.add_argument("directory", type=Path)
    benchmark = sub.add_parser("verify-benchmark", help="Recompute the included scored-observation export offline")
    benchmark.add_argument("directory", type=Path)
    coverage = sub.add_parser("probe-coverage", help="Measure greedy n-gram signature coverage of a probe set offline")
    coverage.add_argument("--probe-set", default="varied-v1", choices=PROBE_SETS)
    coverage.add_argument("--family", default="short", choices=("short", "long"))
    coverage.add_argument("--count", type=int, default=256)
    coverage.add_argument("--seed", type=int, default=1)
    coverage.add_argument("--bundle", type=int, default=13)
    coverage.add_argument("--shingle-tokens", type=int, default=5)
    coverage.add_argument("--signatures", type=int, default=5)
    mon_init = sub.add_parser("monitor-init", help="Initialize an anytime-valid sequential monitor ledger for a prepared profile")
    mon_init.add_argument("profile", type=Path)
    mon_init.add_argument("ledger", type=Path)
    mon_add = sub.add_parser("monitor-add", help="Verify and append a completed audit to a sequential monitor ledger")
    mon_add.add_argument("ledger", type=Path)
    mon_add.add_argument("directory", type=Path)
    mon_status = sub.add_parser("monitor-status", help="Verify and inspect a sequential monitor ledger offline")
    mon_status.add_argument("ledger", type=Path)
    proxy_cmd = sub.add_parser("fault-proxy", help="Run a local reproducible fault-injection proxy for chat completions")
    proxy_cmd.add_argument("configuration", type=Path)
    plan_cmd = sub.add_parser("plan-study", help="Freeze a randomized controlled study plan without calling an API")
    plan_cmd.add_argument("configuration", type=Path)
    plan_cmd.add_argument("destination", type=Path)
    run_cmd = sub.add_parser("run-study", help="Execute a randomized controlled study through the local fault proxy")
    run_cmd.add_argument("configuration", type=Path)
    run_cmd.add_argument("destination", type=Path)
    run_cmd.add_argument("--profile", type=Path, default=None)
    verify_cmd = sub.add_parser("verify-study", help="Replay all trials and monitor ledgers in a completed study directory offline")
    verify_cmd.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "calibrate":
            raw = calibrate(json.loads(args.configuration.read_text()), args.destination)
            prepared = prepare_profile(raw)
            write_new(args.destination / "audit-profile.json", prepared)
            print(json.dumps({"audit_profile": str(args.destination / "audit-profile.json"), "long_requests": prepared["long_looks"][0][0]}))
        elif args.command == "audit":
            audit(json.loads(args.configuration.read_text()), json.loads(args.profile.read_text()), args.destination)
        elif args.command == "prepare-profile":
            prepared = prepare_profile(json.loads(args.source.read_text()))
            write_new(args.destination, prepared)
            print(json.dumps({"audit_profile": str(args.destination), "long_requests": prepared["long_looks"][0][0]}))
        elif args.command == "replay":
            from .replay import replay_audit

            print(json.dumps(replay_audit(args.directory), indent=2))
        elif args.command == "verify-benchmark":
            from .benchmark import verify_benchmark

            print(json.dumps(verify_benchmark(args.directory), indent=2))
        elif args.command == "probe-coverage":
            from .probes import signature_coverage

            if args.count < 1 or args.count > 10000:
                raise ValueError("probe-coverage count must be between 1 and 10000")
            prompts = [make_probe(args.seed, index, args.family, args.bundle, args.probe_set)["prompt"] for index in range(args.count)]
            result = signature_coverage(prompts, size=args.shingle_tokens, signatures=args.signatures)
            print(json.dumps({"probe_set": args.probe_set, "family": args.family, **result}, indent=2))
        elif args.command == "monitor-init":
            from .monitor import init_monitor

            print(json.dumps(init_monitor(json.loads(args.profile.read_text()), args.ledger), indent=2))
        elif args.command == "monitor-add":
            from .monitor import add_audit

            print(json.dumps(add_audit(args.ledger, args.directory), indent=2))
        elif args.command == "monitor-status":
            from .monitor import monitor_status

            print(json.dumps(monitor_status(args.ledger), indent=2))
        elif args.command == "fault-proxy":
            run_proxy_server(json.loads(args.configuration.read_text()))
        elif args.command == "plan-study":
            from .study import build_study_plan

            plan = build_study_plan(json.loads(args.configuration.read_text()))
            write_new(args.destination, plan)
            print(json.dumps({"study_plan": str(args.destination), "budget": plan["budget"]}, indent=2))
        elif args.command == "run-study":
            from .study import run_study

            summary = run_study(json.loads(args.configuration.read_text()), args.destination, profile_path=args.profile)
            print(json.dumps(summary, indent=2))
        else:
            from .study import verify_study

            print(json.dumps(verify_study(args.directory), indent=2))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"llm-audit: {error}", file=sys.stderr)
        raise SystemExit(2) from None
