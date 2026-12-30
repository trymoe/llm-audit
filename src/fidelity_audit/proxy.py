import copy
import hashlib
import ipaddress
import json
import os
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .endpoint import NoRedirect


FAULT_KINDS = ("normal", "swap", "mix", "drop_prefix", "tail_truncate", "cap_tokens", "probe_evade")
CLASSIC_PROBE_PATTERNS = (
    r"Start with \d+\. In exactly this order:",
    r"trees beside its river\.",
    r"Return a JSON array containing only the value stored for entry_\d+\.",
)
MAX_BODY_BYTES = 2_000_000


def is_loopback_host(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_fault_spec(spec, allow_evade=True):
    if not isinstance(spec, dict) or spec.get("kind") not in FAULT_KINDS:
        raise ValueError("fault specification requires a valid kind")
    kind = spec["kind"]
    if kind == "normal":
        return
    if kind == "swap":
        model = spec.get("substitute_model")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("swap requires a nonempty substitute_model")
        if "mask_response_model" in spec and type(spec["mask_response_model"]) is not bool:
            raise ValueError("mask_response_model must be a boolean")
        return
    if kind == "mix":
        model = spec.get("substitute_model")
        rate = spec.get("rate")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("mix requires a nonempty substitute_model")
        if type(rate) not in (int, float) or not 0 < rate <= 1:
            raise ValueError("mix requires a rate in (0, 1]")
        if "mask_response_model" in spec and type(spec["mask_response_model"]) is not bool:
            raise ValueError("mask_response_model must be a boolean")
        return
    if kind == "drop_prefix":
        rate = spec.get("rate")
        fraction = spec.get("fraction", 0.5)
        min_chars = spec.get("min_chars", 200)
        if type(rate) not in (int, float) or not 0 < rate <= 1:
            raise ValueError("drop_prefix requires a rate in (0, 1]")
        if type(fraction) not in (int, float) or not 0 < fraction < 1:
            raise ValueError("drop_prefix fraction must be in (0, 1)")
        if type(min_chars) is not int or min_chars < 0:
            raise ValueError("drop_prefix min_chars must be a non-negative integer")
        return
    if kind == "tail_truncate":
        keep_chars = spec.get("keep_chars")
        if type(keep_chars) is not int or keep_chars < 1:
            raise ValueError("tail_truncate requires a positive integer keep_chars")
        return
    if kind == "cap_tokens":
        cap = spec.get("max_tokens")
        if type(cap) is not int or cap < 1:
            raise ValueError("cap_tokens requires a positive integer max_tokens")
        return
    if not allow_evade:
        raise ValueError("nested probe_evade fallback is not allowed")
    patterns = spec.get("patterns")
    if not isinstance(patterns, list) or not patterns or any(not isinstance(item, str) or not item for item in patterns):
        raise ValueError("probe_evade requires a nonempty list of regex patterns")
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as error:
            raise ValueError(f"invalid probe_evade regex: {error}") from None
    validate_fault_spec(spec.get("fallback"), allow_evade=False)


def user_text_parts(messages):
    parts = []
    if not isinstance(messages, list):
        return parts
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
    return parts


def transform_user_texts(messages, transform):
    dropped = 0
    if not isinstance(messages, list):
        return dropped
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            updated = transform(content)
            dropped += max(0, len(content) - len(updated))
            message["content"] = updated
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                    updated = transform(item["text"])
                    dropped += max(0, len(item["text"]) - len(updated))
                    item["text"] = updated
    return dropped


def apply_fault(payload, spec, rng):
    validate_fault_spec(spec)
    modified = copy.deepcopy(payload)
    original_text = "\n".join(user_text_parts(modified.get("messages")))
    original_chars = len(original_text)
    prompt_sha256 = hashlib.sha256(original_text.encode()).hexdigest()
    kind = spec["kind"]
    if kind == "probe_evade":
        for index, pattern in enumerate(spec["patterns"]):
            if re.search(pattern, original_text):
                return modified, {
                    "fault_kind": kind, "fault_applied": False, "evaded": True, "mask_response_model": False,
                    "original_chars": original_chars, "forwarded_chars": original_chars, "prompt_sha256": prompt_sha256,
                    "detail": {"action": "evaded_by_pattern", "pattern_index": index},
                }
        forwarded, info = apply_fault(modified, spec["fallback"], rng)
        info["fault_kind"] = kind
        info["detail"] = {**info["detail"], "fallback_kind": spec["fallback"]["kind"]}
        return forwarded, info
    applied = False
    mask = False
    detail = {"action": "pass_through"}
    if kind == "swap":
        modified["model"] = spec["substitute_model"]
        applied = True
        mask = spec.get("mask_response_model", True)
        detail = {"action": "swap", "substitute_model": spec["substitute_model"]}
    elif kind == "mix":
        if rng.random() < spec["rate"]:
            modified["model"] = spec["substitute_model"]
            applied = True
            mask = spec.get("mask_response_model", True)
            detail = {"action": "mix_swap", "substitute_model": spec["substitute_model"], "rate": spec["rate"]}
    elif kind == "drop_prefix":
        min_chars = spec.get("min_chars", 200)
        fraction = spec.get("fraction", 0.5)
        if original_chars > min_chars and rng.random() < spec["rate"]:
            dropped = transform_user_texts(modified.get("messages"), lambda text: text[int(len(text) * fraction):] if len(text) > min_chars else text)
            applied = dropped > 0
            detail = {"action": "drop_prefix", "dropped_chars": dropped, "fraction": fraction}
    elif kind == "tail_truncate":
        keep_chars = spec["keep_chars"]
        dropped = transform_user_texts(modified.get("messages"), lambda text: text[-keep_chars:] if len(text) > keep_chars else text)
        applied = dropped > 0
        detail = {"action": "tail_truncate", "keep_chars": keep_chars, "dropped_chars": dropped}
    elif kind == "cap_tokens":
        cap = spec["max_tokens"]
        parameter = "max_completion_tokens" if "max_completion_tokens" in modified else "max_tokens"
        previous = modified.get(parameter)
        if type(previous) is not int or previous > cap:
            modified[parameter] = cap
            applied = True
            detail = {"action": "cap_tokens", "parameter": parameter, "previous": previous, "capped_to": cap}
    forwarded_text = "\n".join(user_text_parts(modified.get("messages")))
    return modified, {
        "fault_kind": kind, "fault_applied": applied, "evaded": False, "mask_response_model": mask,
        "original_chars": original_chars, "forwarded_chars": len(forwarded_text), "prompt_sha256": prompt_sha256,
        "detail": detail,
    }


def validate_upstream_spec(specification, require_credentials=True):
    if not isinstance(specification, dict) or set(specification) - {"base_url", "api_key_env", "proxy_env", "timeout"}:
        raise ValueError("upstream requires base_url and optional api_key_env/proxy_env/timeout")
    base_url = specification.get("base_url")
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("upstream base_url must be a nonempty string")
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError("upstream base URL must not contain credentials, query parameters or fragments")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and is_loopback_host(parsed.hostname)):
        raise ValueError("upstream requires HTTPS except for a loopback test endpoint")
    key_env = specification.get("api_key_env")
    if key_env is not None and (not isinstance(key_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)):
        raise ValueError("upstream api_key_env must name an environment variable")
    key = os.environ.get(key_env, "") if key_env else ""
    if require_credentials and key_env and not key:
        raise ValueError("the configured upstream API key environment variable is empty or unset")
    if "\n" in key or "\r" in key:
        raise ValueError("upstream API key cannot contain line breaks")
    timeout = specification.get("timeout", 60)
    if type(timeout) not in (int, float) or not 1 <= timeout <= 600:
        raise ValueError("upstream timeout must be between 1 and 600 seconds")
    proxy_env = specification.get("proxy_env")
    if proxy_env is not None and (not isinstance(proxy_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", proxy_env)):
        raise ValueError("upstream proxy_env must name an environment variable")
    return base_url.rstrip("/"), key, os.environ.get(proxy_env) if proxy_env else None, timeout


class UpstreamClient:
    def __init__(self, specification):
        base_url, key, proxy, timeout = validate_upstream_spec(specification, require_credentials=True)
        self.base_url = base_url
        self._key = key
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirect(),
        )

    def forward_chat(self, payload, incoming_auth=None):
        headers = {"Content-Type": "application/json", "User-Agent": "TryMoe-LLM-Audit-Proxy/0.2"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        elif incoming_auth and "\n" not in incoming_auth and "\r" not in incoming_auth:
            headers["Authorization"] = incoming_auth
        body = json.dumps(payload).encode()
        request = urllib.request.Request(self.base_url + "/chat/completions", data=body, headers=headers)
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_BODY_BYTES + 1)
                if len(raw) > MAX_BODY_BYTES:
                    return 502, json.dumps({"error": {"message": "upstream response exceeded size limit"}}).encode(), None, "response_too_large", time.monotonic() - started
                parsed = None
                try:
                    parsed = json.loads(raw)
                except (ValueError, UnicodeError):
                    pass
                return response.status, raw, parsed, None, time.monotonic() - started
        except urllib.error.HTTPError as error:
            raw = error.read(65536)
            error.close()
            if self._key:
                raw = raw.replace(self._key.encode(), b"[REDACTED]")
            return error.code, raw, None, f"http_{error.code}", time.monotonic() - started
        except (TimeoutError, OSError, urllib.error.URLError):
            return 502, json.dumps({"error": {"message": "upstream transport error"}}).encode(), None, "transport_result_unknown", time.monotonic() - started


class ProxyServer(ThreadingHTTPServer):
    request_queue_size = 128
    allow_reuse_address = True


class FaultProxy:
    def __init__(self, upstream, fault, seed=1, host="127.0.0.1", port=0, log_path=None, condition_name=None):
        if not isinstance(host, str) or not is_loopback_host(host):
            raise ValueError("fault proxy only binds to loopback addresses")
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("fault proxy port must be an integer from 0 to 65535")
        if type(seed) is not int:
            raise ValueError("fault proxy requires an integer seed")
        validate_fault_spec(fault)
        self.upstream = UpstreamClient(upstream)
        self.host = host
        self.port = port
        self.log_path = Path(log_path) if log_path is not None else None
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._fault = copy.deepcopy(fault)
        self._condition_name = condition_name or fault["kind"]
        self._seed = seed
        self._seq = 0
        self._condition_seq = 0
        self._events = []
        self._server = None
        self._thread = None

    @property
    def base_url(self):
        if self._server is None:
            raise RuntimeError("fault proxy is not started")
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self._server.server_port}/v1"

    def set_condition(self, fault, seed, condition_name=None):
        if type(seed) is not int:
            raise ValueError("fault condition requires an integer seed")
        validate_fault_spec(fault)
        with self._lock:
            self._fault = copy.deepcopy(fault)
            self._seed = seed
            self._condition_name = condition_name or fault["kind"]
            self._condition_seq = 0

    def _next_fault(self, payload):
        with self._lock:
            seq = self._seq
            self._seq += 1
            condition_seq = self._condition_seq
            self._condition_seq += 1
            fault = copy.deepcopy(self._fault)
            condition_name = self._condition_name
            rng = random.Random(f"fault-proxy:{self._seed}:{condition_name}:{condition_seq}")
        modified, info = apply_fault(payload, fault, rng)
        return seq, condition_name, modified, info

    def _record(self, event):
        with self._lock:
            self._events.append(event)
            if self.log_path is not None:
                with self.log_path.open("a") as handle:
                    handle.write(json.dumps(event, ensure_ascii=False) + "\n")
                    handle.flush()

    def events(self):
        with self._lock:
            return copy.deepcopy(self._events)

    def summary(self):
        by_condition = {}
        for event in self.events():
            bucket = by_condition.setdefault(event["condition"], {"requests": 0, "fault_applied": 0, "evaded": 0, "errors": 0})
            bucket["requests"] += 1
            bucket["fault_applied"] += int(event["fault_applied"])
            bucket["evaded"] += int(event["evaded"])
            bucket["errors"] += int(bool(event.get("error")))
        return {"total_requests": sum(item["requests"] for item in by_condition.values()), "conditions": by_condition}

    def _handler_class(self):
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send_json(self, status, data):
                raw = json.dumps(data, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/health":
                    with proxy._lock:
                        info = {"status": "ok", "condition": proxy._condition_name, "requests": proxy._seq}
                    self._send_json(200, info)
                    return
                self._send_json(404, {"error": {"message": "not found"}})

            def do_POST(self):
                if self.path not in ("/v1/chat/completions", "/chat/completions"):
                    self._send_json(404, {"error": {"message": "unsupported route"}})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json(400, {"error": {"message": "invalid content length"}})
                    return
                if length <= 0 or length > MAX_BODY_BYTES:
                    self._send_json(413, {"error": {"message": "invalid request size"}})
                    return
                try:
                    payload = json.loads(self.rfile.read(length))
                except (ValueError, UnicodeError):
                    self._send_json(400, {"error": {"message": "invalid json request"}})
                    return
                if not isinstance(payload, dict) or not isinstance(payload.get("model"), str):
                    self._send_json(400, {"error": {"message": "request must be a JSON object with a model string"}})
                    return
                if payload.get("stream"):
                    self._send_json(400, {"error": {"message": "streaming requests are not supported by fault-proxy"}})
                    return
                requested_model = payload["model"]
                seq, condition_name, modified, info = proxy._next_fault(payload)
                status, raw, parsed, error, seconds = proxy.upstream.forward_chat(modified, self.headers.get("Authorization"))
                if status == 200 and isinstance(parsed, dict) and info["mask_response_model"] and "model" in parsed:
                    parsed["model"] = requested_model
                    raw = json.dumps(parsed, ensure_ascii=False).encode()
                usage = parsed.get("usage", {}) if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict) else {}
                usage = {name: value for name, value in usage.items() if name in ("prompt_tokens", "completion_tokens", "total_tokens") and type(value) is int and value >= 0}
                proxy._record({
                    "seq": seq, "timestamp": datetime.now(timezone.utc).isoformat(), "condition": condition_name,
                    "fault_kind": info["fault_kind"], "requested_model": requested_model, "forwarded_model": modified.get("model"),
                    "prompt_sha256": info["prompt_sha256"], "original_chars": info["original_chars"], "forwarded_chars": info["forwarded_chars"],
                    "fault_applied": info["fault_applied"], "evaded": info["evaded"], "detail": info["detail"],
                    "http_status": status, "error": error, "seconds": seconds, "usage": usage,
                })
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    def start(self):
        if self._server is not None:
            raise RuntimeError("fault proxy already started")
        server_class = ProxyServer
        if ":" in self.host:
            class IPv6ProxyServer(ProxyServer):
                address_family = socket.AF_INET6
            server_class = IPv6ProxyServer
        self._server = server_class((self.host, self.port), self._handler_class())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stop()


def proxy_from_config(configuration):
    if not isinstance(configuration, dict) or "upstream" not in configuration or "fault" not in configuration:
        raise ValueError("fault proxy configuration requires upstream and fault")
    return FaultProxy(
        upstream=configuration["upstream"],
        fault=configuration["fault"],
        seed=configuration.get("seed", 1),
        host=configuration.get("host", "127.0.0.1"),
        port=configuration.get("port", 8787),
        log_path=configuration.get("log_path"),
        condition_name=configuration.get("condition_name"),
    )
