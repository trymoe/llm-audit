import contextlib
import io
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from fidelity_audit.calibrated import audit, calibrate, make_probe
from fidelity_audit.endpoint import Endpoint
from fidelity_audit.probes import VARIED_PROBE_SET
from fidelity_audit.profile import prepare_profile
from fidelity_audit.proxy import CLASSIC_PROBE_PATTERNS, FaultProxy, apply_fault, validate_fault_spec
from fidelity_audit.replay import independent_answer


def reply_for_task(task, wrong=False):
    value = task["expected"][0] + (1 if wrong else 0)
    if "answer_format" not in task:
        return f"ANSWER: {value}" if task["family"] == "short" else json.dumps([value])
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


class FaultProxyTests(unittest.TestCase):
    def test_fault_transformations_and_validation(self):
        payload = {"model": "ref", "max_tokens": 256, "messages": [{"role": "user", "content": "A" * 500}]}
        swapped, info = apply_fault(payload, {"kind": "swap", "substitute_model": "sub"}, random.Random(1))
        self.assertEqual(swapped["model"], "sub")
        self.assertTrue(info["fault_applied"] and info["mask_response_model"])
        dropped, dinfo = apply_fault(payload, {"kind": "drop_prefix", "rate": 1.0, "fraction": 0.5, "min_chars": 200}, random.Random(1))
        self.assertEqual(len(dropped["messages"][0]["content"]), 250)
        self.assertEqual(dinfo["detail"]["dropped_chars"], 250)
        truncated, tinfo = apply_fault(payload, {"kind": "tail_truncate", "keep_chars": 100}, random.Random(1))
        self.assertEqual(len(truncated["messages"][0]["content"]), 100)
        self.assertEqual(tinfo["detail"]["dropped_chars"], 400)
        capped, cinfo = apply_fault(payload, {"kind": "cap_tokens", "max_tokens": 32}, random.Random(1))
        self.assertEqual(capped["max_tokens"], 32)
        self.assertTrue(cinfo["fault_applied"])
        for bad in ({"kind": "unknown"}, {"kind": "swap"}, {"kind": "mix", "substitute_model": "s", "rate": 0},
                    {"kind": "drop_prefix", "rate": 0.5, "fraction": 1.0}, {"kind": "tail_truncate", "keep_chars": 0},
                    {"kind": "cap_tokens", "max_tokens": 0},
                    {"kind": "probe_evade", "patterns": ["["], "fallback": {"kind": "normal"}},
                    {"kind": "probe_evade", "patterns": ["a"], "fallback": {"kind": "probe_evade", "patterns": ["b"], "fallback": {"kind": "normal"}}}):
            with self.assertRaises(ValueError):
                validate_fault_spec(bad)

    def test_proxy_security_guards_and_error_redaction(self):
        with self.assertRaises(ValueError):
            FaultProxy({"base_url": "http://127.0.0.1:9999/v1"}, {"kind": "normal"}, host="0.0.0.0")
        with self.assertRaises(ValueError):
            FaultProxy({"base_url": "http://example.com/v1"}, {"kind": "normal"})

        class ErrorHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b"upstream-secret-token-value leaked")

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), ErrorHandler)
        upstream_url = f"http://127.0.0.1:{upstream.server_port}/v1"
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"TEST_UPSTREAM_KEY": "upstream-secret-token-value"}):
                with FaultProxy({"base_url": upstream_url, "api_key_env": "TEST_UPSTREAM_KEY"}, {"kind": "normal"}) as proxy:
                    endpoint = Endpoint({"base_url": proxy.base_url, "model": "ref"})
                    result = endpoint.complete("hello", {"max_tokens": 16})
                    self.assertEqual(result["error"], "http_500")
                    self.assertNotIn("upstream-secret-token-value", json.dumps(result))
        finally:
            upstream.shutdown()
            upstream.server_close()
            thread.join()

    def test_probe_evasion_defeats_classic_probes_but_not_varied_probes(self):
        varied_lookup = {}
        for seed in (7001, 7002):
            for family, count in (("short", 128), ("long", 64)):
                for i in range(count):
                    task = make_probe(seed, i, family, 13, VARIED_PROBE_SET)
                    varied_lookup[task["prompt"]] = task

        class BackendHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prompt = data["messages"][0]["content"]
                wrong = data["model"] == "weak-sub"
                if prompt in varied_lookup:
                    text = reply_for_task(varied_lookup[prompt], wrong=wrong)
                else:
                    family = "short" if prompt.startswith("Start with") else "long"
                    value = independent_answer(prompt, family)[0] + (1 if wrong else 0)
                    text = f"ANSWER: {value}" if family == "short" else json.dumps([value])
                body = json.dumps({
                    "model": data["model"],
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 15, "completion_tokens": 5, "total_tokens": 20},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), BackendHandler)
        upstream_url = f"http://127.0.0.1:{upstream.server_port}/v1"
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
                root = Path(directory)
                classic_profile = prepare_profile(calibrate(
                    {"reference": {"base_url": upstream_url, "model": "honest"}, "seed": 6001, "probe_set": "classic",
                     "calibration_counts": {"short": 128, "long": 64}, "max_requests": 192}, root / "ref_classic"))
                varied_profile = prepare_profile(calibrate(
                    {"reference": {"base_url": upstream_url, "model": "honest"}, "seed": 7001, "probe_set": VARIED_PROBE_SET,
                     "calibration_counts": {"short": 128, "long": 64}, "max_requests": 192}, root / "ref_varied"))
                evade_fault = {"kind": "probe_evade", "patterns": list(CLASSIC_PROBE_PATTERNS), "fallback": {"kind": "swap", "substitute_model": "weak-sub"}}
                with FaultProxy({"base_url": upstream_url}, evade_fault, seed=99, log_path=root / "events.jsonl", condition_name="evade") as proxy:
                    classic_report = audit({"candidate": {"base_url": proxy.base_url, "model": "honest"}, "seed": 6002, "probe_set": "classic"}, classic_profile, root / "cand_classic")
                    self.assertFalse(classic_report["alarm"])
                    summary_classic = proxy.summary()["conditions"]["evade"]
                    self.assertEqual(summary_classic["evaded"], summary_classic["requests"])
                    self.assertEqual(summary_classic["fault_applied"], 0)
                    proxy.set_condition(evade_fault, seed=100, condition_name="evade_varied")
                    varied_report = audit({"candidate": {"base_url": proxy.base_url, "model": "honest"}, "seed": 7002, "probe_set": VARIED_PROBE_SET}, varied_profile, root / "cand_varied")
                    self.assertTrue(varied_report["alarm"])
                    self.assertEqual(varied_report["cost"]["requests"], 8)
                    summary_varied = proxy.summary()["conditions"]["evade_varied"]
                    self.assertEqual(summary_varied["evaded"], 0)
                    self.assertEqual(summary_varied["fault_applied"], 8)
        finally:
            upstream.shutdown()
            upstream.server_close()
            thread.join()

    def test_cli_fault_proxy_health_and_clean_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Path(directory) / "proxy.json"
            cfg.write_text(json.dumps({
                "upstream": {"base_url": "http://127.0.0.1:9/v1"},
                "host": "127.0.0.1", "port": 0, "seed": 5, "condition_name": "demo", "fault": {"kind": "normal"},
            }))
            proc = subprocess.Popen([sys.executable, "-m", "fidelity_audit", "fault-proxy", str(cfg)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                started = json.loads(proc.stdout.readline())
                health_url = started["base_url"].replace("/v1", "/health")
                with urllib.request.urlopen(health_url, timeout=5) as response:
                    health = json.loads(response.read())
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["condition"], "demo")
            finally:
                proc.send_signal(signal.SIGTERM)
                out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(json.loads(out)["total_requests"], 0)


if __name__ == "__main__":
    unittest.main()
