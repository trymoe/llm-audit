import ipaddress
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Endpoint:
    def __init__(self, specification):
        if not isinstance(specification, dict) or set(specification) - {"base_url", "model", "api_key_env", "proxy_env"}:
            raise ValueError("endpoint requires base_url/model and optional api_key_env/proxy_env")
        self.model = specification.get("model")
        base_url = specification.get("base_url")
        if not isinstance(self.model, str) or not self.model.strip() or not isinstance(base_url, str):
            raise ValueError("endpoint model and base_url must be nonempty strings")
        key_env = specification.get("api_key_env")
        if key_env is not None and (not isinstance(key_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)):
            raise ValueError("api_key_env must name an environment variable")
        key = os.environ.get(key_env, "") if key_env else ""
        if key_env and not key:
            raise ValueError("the configured API key environment variable is empty or unset")
        if "\n" in key or "\r" in key:
            raise ValueError("API key cannot contain line breaks")
        proxy = None
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
            raise ValueError("base URL must not contain credentials, query parameters or fragments")
        loopback = parsed.hostname == "localhost"
        try:
            loopback = loopback or ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            pass
        if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
            raise ValueError("HTTPS is required except for a loopback test endpoint")
        proxy_env = specification.get("proxy_env")
        if proxy_env:
            proxy = os.environ.get(proxy_env)
        self.base_url = base_url.rstrip("/")
        self._key = key
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirect(),
        )

    def metadata(self):
        return {"base_url": self.base_url, "requested_model": self.model}

    def request(self, route, payload=None, timeout=60):
        headers = {"Content-Type": "application/json", "User-Agent": "TryMoe-LLM-Audit/0.1"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        body = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(self.base_url + route, data=body, headers=headers)
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    return {"error": "response_too_large", "seconds": time.monotonic() - started}
                data = json.loads(raw)
                return {"data": data, "http_status": response.status, "seconds": time.monotonic() - started}
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                payload = json.loads(error.read(8192))
                nested = payload.get("error", {})
                detail = nested.get("message", "") if isinstance(nested, dict) else nested
                detail = detail or payload.get("message", payload.get("msg", ""))
                detail = detail if isinstance(detail, str) else ""
                if self._key:
                    detail = detail.replace(self._key, "[REDACTED]")
                detail = re.sub(r"(?i)(?:bearer\s+|sk-)[A-Za-z0-9_.-]{8,}", "[REDACTED]", detail)[:500]
            except (ValueError, OSError, AttributeError):
                pass
            error.close()
            return {"error": f"http_{error.code}", "error_detail": detail, "http_status": error.code, "seconds": time.monotonic() - started}
        except (TimeoutError, OSError, urllib.error.URLError):
            return {"error": "transport_result_unknown", "seconds": time.monotonic() - started}
        except (ValueError, UnicodeError):
            return {"error": "invalid_json_response", "seconds": time.monotonic() - started}

    def complete(self, prompt, parameters, timeout=60):
        reserved = {"model", "messages", "stream", "n"}
        if reserved.intersection(parameters):
            raise ValueError("request parameters cannot override model, messages, stream or sample count")
        result = self.request("/chat/completions", {
            **parameters, "model": self.model, "messages": [{"role": "user", "content": prompt}], "stream": False,
        }, timeout)
        if "error" in result:
            return {**result, "text": ""}
        data = result.pop("data")
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"]
            if not isinstance(text, str):
                raise ValueError("nontext content")
        except (KeyError, IndexError, TypeError, ValueError):
            return {**result, "text": "", "error": "invalid_completion_response"}
        if self._key:
            text = text.replace(self._key, "[REDACTED]")
        usage = data.get("usage", {})
        usage = {name: value for name, value in usage.items() if name in ("prompt_tokens", "completion_tokens", "total_tokens") and type(value) is int and value >= 0} if isinstance(usage, dict) else {}
        returned_model = data.get("model")
        if not isinstance(returned_model, str) or len(returned_model) > 200:
            returned_model = None
        elif self._key:
            returned_model = returned_model.replace(self._key, "[REDACTED]")
        finish_reason = choice.get("finish_reason")
        if finish_reason not in ("stop", "length", "content_filter", "tool_calls", "function_call", None):
            finish_reason = "other"
        return {**result, "text": text, "usage": usage, "returned_model": returned_model, "finish_reason": finish_reason}
