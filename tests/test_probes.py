import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fidelity_audit.calibrated import audit, calibrate, make_probe, score_task
from fidelity_audit.probes import VARIED_PROBE_SET, independent_varied_answer, signature_coverage
from fidelity_audit.profile import prepare_profile
from fidelity_audit.proxy import CLASSIC_PROBE_PATTERNS
from fidelity_audit.replay import replay_audit


def format_reply(task, value, with_scratchpad=False):
    fmt = task["answer_format"]
    kind, name = fmt["kind"], fmt["name"]
    if kind == "label":
        body = f"{name}: {value}"
    elif kind == "tag":
        body = f"<{name}>{value}</{name}>"
    elif kind == "boxed":
        body = f"\\boxed{{{value}}}"
    elif kind == "json_array":
        body = json.dumps([value])
    else:
        body = json.dumps({name: value})
    return f"Step 1: compute carefully.\n{body}" if with_scratchpad else body


class VariedProbeTests(unittest.TestCase):
    def test_varied_probes_are_reproducible_diverse_and_truncation_sensitive(self):
        a = make_probe(101, 0, "short", 13, VARIED_PROBE_SET)
        self.assertEqual(a, make_probe(101, 0, "short", 13, VARIED_PROBE_SET))
        self.assertNotEqual(a, make_probe(102, 0, "short", 13, VARIED_PROBE_SET))
        formats = set()
        languages = set()
        for index in range(80):
            short = make_probe(202, index, "short", 13, VARIED_PROBE_SET)
            self.assertEqual(short["expected"], independent_varied_answer(short))
            formats.add(short["answer_format"]["kind"])
            languages.add(short["language"])
            reply = format_reply(short, short["expected"][0], with_scratchpad=True)
            self.assertEqual(score_task({"text": reply}, short), 1)
            self.assertEqual(score_task({"text": format_reply(short, short["expected"][0] + 1)}, short), 0)
            self.assertEqual(score_task({"text": reply, "error": "http_500"}, short), 0)
        self.assertEqual(formats, {"label", "tag", "boxed", "json_object", "json_array"})
        self.assertEqual(languages, {"en", "zh"})
        for index in range(24):
            long_task = make_probe(303, index, "long", 13, VARIED_PROBE_SET)
            self.assertEqual(long_task["expected"], independent_varied_answer(long_task))
            self.assertGreater(len(long_task["prompt"]), 34000)
            self.assertNotIn(str(long_task["expected"][0]), long_task["prompt"][-32000:])
            self.assertEqual(score_task({"text": format_reply(long_task, long_task["expected"][0])}, long_task), 1)

    def test_varied_scorer_accepts_fenced_json_and_rejects_ambiguous_or_boolean_outputs(self):
        task_obj = {"expected": [42], "answer_format": {"kind": "json_object", "name": "answer"}}
        self.assertEqual(score_task({"text": "Work:\n```json\n{\"answer\": 42}\n```"}, task_obj), 1)
        self.assertEqual(score_task({"text": "{\"answer\": true}"}, {"expected": [1], "answer_format": {"kind": "json_object", "name": "answer"}}), 0)
        task_box = {"expected": [-7], "answer_format": {"kind": "boxed", "name": None}}
        self.assertEqual(score_task({"text": "Therefore \\boxed{-7}."}, task_box), 1)
        self.assertEqual(score_task({"text": "\\boxed{-7} and \\boxed{-7}"}, task_box), 0)
        task_label = {"expected": [19], "answer_format": {"kind": "label", "name": "答案"}}
        self.assertEqual(score_task({"text": "步骤如下\n答案：19。"}, task_label), 1)

    def test_signature_coverage_and_classic_regex_resistance(self):
        for family in ("short", "long"):
            classic = [make_probe(11, i, family, 13, "classic")["prompt"] for i in range(64)]
            varied = [make_probe(11, i, family, 13, VARIED_PROBE_SET)["prompt"] for i in range(64)]
            classic_cov = signature_coverage(classic, size=5, signatures=3)
            varied_cov = signature_coverage(varied, size=5, signatures=3)
            self.assertEqual(classic_cov["cumulative_coverage"][0], 1.0)
            self.assertLess(varied_cov["cumulative_coverage"][0], 0.6)
            classic_hits = sum(any(re.search(pat, text) for pat in CLASSIC_PROBE_PATTERNS) for text in classic)
            varied_hits = sum(any(re.search(pat, text) for pat in CLASSIC_PROBE_PATTERNS) for text in varied)
            self.assertEqual(classic_hits, len(classic))
            self.assertEqual(varied_hits, 0)

    def test_varied_end_to_end_calibrate_audit_replay_and_cli_coverage(self):
        lookup = {}
        for seed in (9001, 9002, 9003):
            for family, count in (("short", 128), ("long", 64)):
                for i in range(count):
                    task = make_probe(seed, i, family, 13, VARIED_PROBE_SET)
                    lookup[task["prompt"]] = task

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                task = lookup[data["messages"][0]["content"]]
                value = task["expected"][0] + (1 if data["model"] == "wrong" else 0)
                text = format_reply(task, value, with_scratchpad=(task["family"] == "short"))
                body = json.dumps({
                    "model": data["model"],
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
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
                ref_cfg = {"reference": {"base_url": base_url, "model": "normal"}, "seed": 9001, "probe_set": VARIED_PROBE_SET,
                           "calibration_counts": {"short": 128, "long": 64}, "max_requests": 192}
                profile = prepare_profile(calibrate(ref_cfg, root / "ref"))
                self.assertEqual(profile["probe_set"], VARIED_PROBE_SET)
                ok = audit({"candidate": {"base_url": base_url, "model": "normal"}, "seed": 9002, "probe_set": VARIED_PROBE_SET}, profile, root / "ok")
                self.assertFalse(ok["alarm"])
                self.assertTrue(replay_audit(root / "ok")["verified"])
                bad = audit({"candidate": {"base_url": base_url, "model": "wrong"}, "seed": 9003}, profile, root / "bad")
                self.assertTrue(bad["alarm"])
                self.assertEqual(replay_audit(root / "bad")["observations"], 8)
                with self.assertRaises(ValueError):
                    audit({"candidate": {"base_url": base_url, "model": "normal"}, "seed": 9004, "probe_set": "classic"}, profile, root / "mismatch")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
        cli = subprocess.run([sys.executable, "-m", "fidelity_audit", "probe-coverage", "--probe-set", VARIED_PROBE_SET, "--count", "32"],
                             capture_output=True, text=True, check=True)
        parsed = json.loads(cli.stdout)
        self.assertEqual(parsed["probe_set"], VARIED_PROBE_SET)
        self.assertEqual(parsed["probes"], 32)


if __name__ == "__main__":
    unittest.main()
