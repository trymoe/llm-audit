import contextlib
import io
import json
import math
import random
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import product
from pathlib import Path

from fidelity_audit.calibrated import audit, calibrate
from fidelity_audit.monitor import MONITOR_ALPHA, add_audit, evaluate_monitor_entries, init_monitor, monitor_status, reserve_weight, start_weight
from fidelity_audit.profile import prepare_profile
from fidelity_audit.replay import independent_answer


class MonitorTests(unittest.TestCase):
    def test_start_prior_weights_telescope_to_one(self):
        total = 0.0
        for index in range(25):
            total += start_weight(index)
            self.assertAlmostEqual(total + reserve_weight(index + 1), 1.0, places=12)

    def test_exact_supermartingale_expectation_under_null(self):
        ceilings = {"short": 0.15, "long": 0.25}
        for true_rates, expect_equal in ((ceilings, True), ({"short": 0.05, "long": 0.10}, False)):
            expected_e = 0.0
            for s0 in product((0, 1), repeat=3):
                for l0 in product((0, 1), repeat=2):
                    for s1 in product((0, 1), repeat=2):
                        for l1 in product((0, 1), repeat=2):
                            prob = 1.0
                            for bit in s0 + s1:
                                prob *= true_rates["short"] if bit else (1 - true_rates["short"])
                            for bit in l0 + l1:
                                prob *= true_rates["long"] if bit else (1 - true_rates["long"])
                            entries = [
                                {"seed": 1, "failures": {"short": list(s0), "long": list(l0)}},
                                {"seed": 2, "failures": {"short": list(s1), "long": list(l1)}},
                            ]
                            res = evaluate_monitor_entries(entries, ceilings)
                            expected_e += prob * math.exp(res["current_log_e"])
            if expect_equal:
                self.assertAlmostEqual(expected_e, 1.0, places=12)
            else:
                self.assertLessEqual(expected_e, 1.0 + 1e-12)

    def test_anytime_false_alarm_control_and_delayed_changepoint_power(self):
        ceilings = {"short": 0.05, "long": 0.20}
        rng = random.Random(20261230)
        false_alarms = 0
        trials = 400
        for trial in range(trials):
            entries = [
                {"seed": trial * 100 + k + 1, "failures": {
                    "short": [int(rng.random() < ceilings["short"]) for _ in range(32)],
                    "long": [int(rng.random() < ceilings["long"]) for _ in range(4)],
                }}
                for k in range(10)
            ]
            if evaluate_monitor_entries(entries, ceilings)["crossing"] is not None:
                false_alarms += 1
        self.assertLessEqual(false_alarms / trials, MONITOR_ALPHA * 2.5)
        clean = [{"seed": i + 1, "failures": {"short": [0] * 64, "long": [0] * 4}} for i in range(100)]
        self.assertIsNone(evaluate_monitor_entries(clean, ceilings)["crossing"])
        delayed_swap = clean + [{"seed": 101, "failures": {"short": [1] * 8, "long": []}}]
        crossing = evaluate_monitor_entries(delayed_swap, ceilings)["crossing"]
        self.assertIsNotNone(crossing)
        self.assertEqual(crossing["audit_index"], 100)
        delayed_tail = clean + [{"seed": 101 + k, "failures": {"short": [0] * 64, "long": [1] * 4}} for k in range(3)]
        tail_crossing = evaluate_monitor_entries(delayed_tail, ceilings)["crossing"]
        self.assertIsNotNone(tail_crossing)
        self.assertEqual(tail_crossing["family"], "long")
        drift_rng = random.Random(99)
        drift = [
            {"seed": k + 1, "failures": {"short": [int(drift_rng.random() < 0.2) for _ in range(64)], "long": [0] * 4}}
            for k in range(6)
        ]
        self.assertIsNotNone(evaluate_monitor_entries(drift, ceilings)["crossing"])

    def test_monitor_ledger_cli_and_tamper_rejection(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prompt = data["messages"][0]["content"]
                family = "short" if prompt.startswith("Start with") else "long"
                value = independent_answer(prompt, family)[0] + (1 if data["model"] == "bad" else 0)
                text = f"ANSWER: {value}" if family == "short" else json.dumps([value])
                body = json.dumps({
                    "model": data["model"],
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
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
                ref = calibrate({"reference": {"base_url": base_url, "model": "ok"}, "seed": 5001, "calibration_counts": {"short": 128, "long": 64}, "max_requests": 192}, root / "ref")
                profile = prepare_profile(ref)
                profile_path = root / "ref/audit-profile.json"
                profile_path.write_text(json.dumps(profile))
                audit({"candidate": {"base_url": base_url, "model": "ok"}, "seed": 5002}, profile, root / "a1")
                audit({"candidate": {"base_url": base_url, "model": "ok"}, "seed": 5003}, profile, root / "a2")
                audit({"candidate": {"base_url": base_url, "model": "bad"}, "seed": 5004}, profile, root / "a3")
                base = [sys.executable, "-m", "fidelity_audit"]
                ledger = root / "ledger"
                init_out = json.loads(subprocess.run(base + ["monitor-init", str(profile_path), str(ledger)], capture_output=True, text=True, check=True).stdout)
                self.assertFalse(init_out["alarm"])
                self.assertEqual(init_out["audits"], 0)
                s1 = json.loads(subprocess.run(base + ["monitor-add", str(ledger), str(root / "a1")], capture_output=True, text=True, check=True).stdout)
                self.assertFalse(s1["alarm"])
                self.assertEqual(s1["audits"], 1)
                with self.assertRaises(ValueError):
                    add_audit(ledger, root / "a1")
                s2 = add_audit(ledger, root / "a2")
                self.assertFalse(s2["alarm"])
                s3 = json.loads(subprocess.run(base + ["monitor-add", str(ledger), str(root / "a3")], capture_output=True, text=True, check=True).stdout)
                self.assertTrue(s3["alarm"])
                self.assertEqual(s3["status"], "sequential_anomaly")
                self.assertEqual(s3["first_crossing"]["audit_index"], 2)
                st = json.loads(subprocess.run(base + ["monitor-status", str(ledger)], capture_output=True, text=True, check=True).stdout)
                self.assertEqual(st["audits"], 3)
                entries_path = ledger / "entries.jsonl"
                lines = entries_path.read_text().splitlines()
                tampered = json.loads(lines[0])
                tampered["audit_alarm"] = True
                lines[0] = json.dumps(tampered)
                entries_path.write_text("\n".join(lines) + "\n")
                with self.assertRaises(ValueError):
                    monitor_status(ledger)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
