import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .calibrated import audit, calibrate, write_new
from .profile import prepare_profile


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
        else:
            from .benchmark import verify_benchmark

            print(json.dumps(verify_benchmark(args.directory), indent=2))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"llm-audit: {error}", file=sys.stderr)
        raise SystemExit(2) from None
