import contextlib
import copy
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
from unittest.mock import patch

from fidelity_audit.calibrated import audit, calibrate
from fidelity_audit.endpoint import Endpoint
from fidelity_audit.profile import prepare_profile
from fidelity_audit.replay import independent_answer, replay_audit


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                cls.calls.append(data)
                model = data["model"]
                if model == "redirect":
                    self.send_response(302)
                    self.send_header("Location", cls.base_url + "/unexpected")
                    self.end_headers()
                    return
                if model == "error":
                    self.send_response(429)
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "test-private-credential-value"}}).encode())
                    return
                if model == "invalid_json":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"not json")
                    return
                prompt = data["messages"][0]["content"]
                family = "short" if prompt.startswith("Start with") else "long"
                value = independent_answer(prompt, family)[0]
                if model == "wrong":
                    value += 1
                text = f"ANSWER: {value}" if family == "short" else json.dumps([value])
                if model == "echo":
                    text = "test-private-credential-value"
                response = {"model": model, "choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}
                body = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        class Server(ThreadingHTTPServer):
            request_queue_size = 128

        cls.server = Server(("127.0.0.1", 0), Handler)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}/v1"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.calls.clear()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.silence = contextlib.redirect_stdout(io.StringIO())
        self.silence.__enter__()

    def tearDown(self):
        self.silence.__exit__(None, None, None)
        self.temp.cleanup()

    def reference(self, model="normal"):
        return {"reference": {"base_url": self.base_url, "model": model}, "seed": 4001, "calibration_counts": {"short": 128, "long": 64}, "max_requests": 192}

    def candidate(self, model="normal"):
        return {"candidate": {"base_url": self.base_url, "model": model}, "seed": 4002, "max_requests": 96}

    def prepared(self):
        return prepare_profile(calibrate(self.reference(), self.root / "reference"))

    def test_real_transport_normal_run_and_early_stop_replay(self):
        profile = self.prepared()
        normal = audit(self.candidate(), profile, self.root / "normal")
        self.assertFalse(normal["alarm"])
        self.assertEqual(normal["cost"]["requests"], 64 + profile["long_looks"][0][0])
        self.assertTrue(replay_audit(self.root / "normal")["verified"])
        bad = audit(self.candidate("wrong"), profile, self.root / "wrong")
        self.assertTrue(bad["alarm"])
        self.assertEqual(bad["cost"]["requests"], 8)
        self.assertEqual(bad["families"][1]["status"], "not_run_after_alarm")
        self.assertEqual(replay_audit(self.root / "wrong")["observations"], 8)
        self.assertEqual(len(self.calls), 192 + normal["cost"]["requests"] + 8)

    def test_request_cap_rejects_before_any_request_or_directory(self):
        config = self.reference()
        config["max_requests"] = 191
        with self.assertRaises(ValueError):
            calibrate(config, self.root / "reference")
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / "reference").exists())

    def test_fresh_seed_and_candidate_request_cap_are_enforced(self):
        profile = self.prepared()
        self.calls.clear()
        for key, value in (("seed", profile["seed"]), ("max_requests", 8)):
            config = self.candidate()
            config[key] = value
            with self.assertRaises(ValueError):
                audit(config, profile, self.root / key)
        self.assertEqual(self.calls, [])

    def test_changed_profile_statistics_and_parameters_are_rejected(self):
        profile = self.prepared()
        self.calls.clear()
        changed = copy.deepcopy(profile)
        changed["families"]["short"]["null_failure_ceiling"] = 0.000001
        with self.assertRaises(ValueError):
            audit(self.candidate(), changed, self.root / "modified")
        config = self.candidate()
        config["parameters"] = {"max_tokens": 1024}
        with self.assertRaises(ValueError):
            audit(config, profile, self.root / "changed_parameters")
        self.assertEqual(self.calls, [])

    def test_unreliable_reference_preserves_evidence_without_audit_profile(self):
        config = self.reference("wrong")
        config["calibration_counts"] = {"short": 8, "long": 8}
        profile = calibrate(config, self.root / "reference")
        with self.assertRaises(ValueError):
            prepare_profile(profile)
        self.assertTrue((self.root / "reference/profile.json").exists())
        self.assertEqual(len(self.calls), 16)

    def test_replay_rejects_missing_and_modified_observations(self):
        profile = self.prepared()
        audit(self.candidate("wrong"), profile, self.root / "audit")
        path = self.root / "audit/short.jsonl"
        lines = path.read_text().splitlines()
        path.write_text("\n".join(lines[:-1]) + "\n")
        with self.assertRaises(ValueError):
            replay_audit(self.root / "audit")
        row = json.loads(lines[0])
        row["response"]["text"] = f"ANSWER: {row['expected'][0]}"
        lines[0] = json.dumps(row)
        path.write_text("\n".join(lines) + "\n")
        with self.assertRaises(ValueError):
            replay_audit(self.root / "audit")

    def test_existing_output_is_never_overwritten(self):
        directory = self.root / "reference"
        directory.mkdir()
        (directory / "keep.txt").write_text("original")
        with self.assertRaises(FileExistsError):
            calibrate(self.reference(), directory)
        self.assertEqual((directory / "keep.txt").read_text(), "original")
        self.assertEqual(self.calls, [])

    def test_transport_redaction_no_retry_and_no_redirect(self):
        prompt = "Start with 10. In exactly this order: add 2."
        with patch.dict(os.environ, {"AUDIT_TEST_KEY": "test-private-credential-value"}):
            for model, expected in (("error", "http_429"), ("redirect", "http_302"), ("invalid_json", "invalid_json_response"), ("echo", None)):
                endpoint = Endpoint({"base_url": self.base_url, "model": model, "api_key_env": "AUDIT_TEST_KEY"})
                result = endpoint.complete(prompt, {"max_tokens": 32})
                self.assertEqual(result.get("error"), expected)
                self.assertNotIn("test-private-credential-value", json.dumps(result))
        self.assertEqual(len(self.calls), 4)

    def test_endpoint_rejects_unsafe_urls_and_missing_keys(self):
        for url in ("http://example.com/v1", "https://user:password@example.com", "https://example.com?key=value"):
            with self.assertRaises(ValueError):
                Endpoint({"base_url": url, "model": "normal"})
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            Endpoint({"base_url": self.base_url, "model": "normal", "api_key_env": "ABSENT_TEST_KEY"})

    def test_cli_complete_workflow(self):
        reference_file = self.root / "reference.json"
        candidate_file = self.root / "candidate.json"
        reference_file.write_text(json.dumps(self.reference()))
        candidate_file.write_text(json.dumps(self.candidate("wrong")))
        base = [sys.executable, "-m", "fidelity_audit"]
        subprocess.run(base + ["calibrate", str(reference_file), str(self.root / "reference")], capture_output=True, text=True, check=True)
        subprocess.run(base + ["audit", str(candidate_file), str(self.root / "audit"), "--profile", str(self.root / "reference/audit-profile.json")], capture_output=True, text=True, check=True)
        replay = subprocess.run(base + ["replay", str(self.root / "audit")], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(replay.stdout)["observations"], 8)


if __name__ == "__main__":
    unittest.main()
