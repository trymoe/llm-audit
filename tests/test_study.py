import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fidelity_audit.calibrated import make_probe
from fidelity_audit.probes import VARIED_PROBE_SET
from fidelity_audit.proxy import CLASSIC_PROBE_PATTERNS
from fidelity_audit.study import build_study_plan, clopper_pearson_interval, run_study, verify_study


def build_answer(task, wrong=False, truncated=False):
    if truncated:
        return "Step 1: starting to work on this"
    value = task["expected"][0] + (1 if wrong else 0)
    fmt = task["answer_format"]
    kind, name = fmt["kind"], fmt["name"]
    if kind == "label":
        return f"{name}: {value}"
    if kind == "tag":
        return f"<{name}>{value}</{name}>"
    if kind == "boxed":
        return f"\\boxed{{{value}}}"
    if kind == "json_array":
        return json.dumps([value])
    return json.dumps({name: value})


class StudyTests(unittest.TestCase):
    def test_clopper_pearson_intervals_match_exact_reference_values(self):
        ci_3_3 = clopper_pearson_interval(3, 3)
        self.assertAlmostEqual(ci_3_3["low"], 0.025 ** (1 / 3), places=6)
        self.assertEqual(ci_3_3["high"], 1.0)
        ci_0_10 = clopper_pearson_interval(0, 10)
        self.assertEqual(ci_0_10["low"], 0.0)
        self.assertAlmostEqual(ci_0_10["one_sided_95_upper"], 1 - 0.05 ** (1 / 10), places=6)
        ci_30_30 = clopper_pearson_interval(30, 30)
        self.assertAlmostEqual(ci_30_30["low"], 0.025 ** (1 / 30), places=6)

    def test_plan_study_runs_offline_on_example_without_api_key(self):
        example = Path(__file__).resolve().parents[1] / "examples/study-30x.json"
        env = {key: value for key, value in os.environ.items() if key != "AUDIT_UPSTREAM_KEY"}
        with tempfile.TemporaryDirectory() as directory:
            plan_path = Path(directory) / "plan.json"
            result = subprocess.run([sys.executable, "-m", "fidelity_audit", "plan-study", str(example), str(plan_path)],
                                    capture_output=True, text=True, check=True, env=env)
            info = json.loads(result.stdout)
            self.assertEqual(info["budget"]["candidate_trials"], 210)
            self.assertEqual(info["budget"]["calibration_requests"], 576)
            plan = json.loads(plan_path.read_text())
            seeds = {plan["reference_seed"]} | {trial["seed"] for trial in plan["schedule"]}
            self.assertEqual(len(seeds), 211)
        cfg = json.loads(example.read_text())
        cfg["max_total_requests"] = 100
        with self.assertRaises(ValueError):
            build_study_plan(cfg)

    def test_run_study_and_offline_verify_study_end_to_end(self):
        study_seed = 80000
        cfg_conditions = [
            {"name": "normal", "repeats": 2, "fault": {"kind": "normal"}},
            {"name": "swap", "repeats": 2, "fault": {"kind": "swap", "substitute_model": "sub"}},
            {"name": "tail32000", "repeats": 2, "fault": {"kind": "tail_truncate", "keep_chars": 32000}},
            {"name": "cap64", "repeats": 2, "fault": {"kind": "cap_tokens", "max_tokens": 64}},
            {"name": "evade_classic", "repeats": 2, "fault": {"kind": "probe_evade", "patterns": list(CLASSIC_PROBE_PATTERNS), "fallback": {"kind": "swap", "substitute_model": "sub"}}},
        ]
        lookup = {}
        for seed in [study_seed] + [study_seed + 1 + i for i in range(10)]:
            for family, count in (("short", 128), ("long", 64)):
                for i in range(count):
                    task = make_probe(seed, i, family, 13, VARIED_PROBE_SET)
                    lookup[task["prompt"]] = task

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prompt = data["messages"][0]["content"]
                task = lookup.get(prompt)
                if task is None:
                    text = "-1"
                    finish = "stop"
                else:
                    wrong = data["model"] == "sub"
                    truncated = data.get("max_tokens", 256) <= 64 and task["family"] == "short"
                    text = build_answer(task, wrong=wrong, truncated=truncated)
                    finish = "length" if truncated else "stop"
                body = json.dumps({
                    "model": data["model"],
                    "choices": [{"message": {"content": text}, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 6, "total_tokens": 26},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        base_url = f"http://127.0.0.1:{server.server_port}/v1"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
                root = Path(directory)
                cfg = {
                    "upstream": {"base_url": base_url}, "reference_model": "honest", "seed": study_seed,
                    "probe_set": VARIED_PROBE_SET, "bundle": 13, "calibration_counts": {"short": 128, "long": 64},
                    "parameters": {"max_tokens": 256, "temperature": 0}, "concurrency": 4, "conditions": cfg_conditions,
                }
                study_dir = root / "study"
                summary = run_study(cfg, study_dir)
                by_name = {row["condition"]: row for row in summary["conditions"]}
                self.assertEqual(by_name["normal"]["alarms"], 0)
                self.assertFalse(by_name["normal"]["monitor"]["alarm"])
                for faulty in ("swap", "tail32000", "cap64", "evade_classic"):
                    self.assertEqual(by_name[faulty]["alarms"], 2)
                self.assertTrue(by_name["swap"]["monitor"]["alarm"])
                self.assertTrue(by_name["evade_classic"]["monitor"]["alarm"])
                self.assertEqual(by_name["evade_classic"]["proxy"]["evaded"], 0)
                verified = verify_study(study_dir)
                self.assertTrue(verified["verified"])
                self.assertEqual(verified["trials_replayed"], 10)
                cli_out = json.loads(subprocess.run([sys.executable, "-m", "fidelity_audit", "verify-study", str(study_dir)],
                                                    capture_output=True, text=True, check=True).stdout)
                self.assertTrue(cli_out["verified"])
                summary_path = study_dir / "study-summary.json"
                tampered = json.loads(summary_path.read_text())
                tampered["conditions"][0]["alarms"] = 1
                summary_path.write_text(json.dumps(tampered))
                with self.assertRaises(ValueError):
                    verify_study(study_dir)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
