import hashlib
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from scipy.stats import beta, binom

from .core import digest_file, parse_answer
from .endpoint import Endpoint
from .probes import VARIED_PROBE_SET, make_varied_probe, score_varied


METHOD = "calibrated_request_failure_v1"
CALIBRATION_ERROR = 0.001
MARGIN = 0.02
SHORT_LOOKS = ((8, 0.0002), (16, 0.0003), (32, 0.0005), (64, 0.003))
LONG_LOOKS = ((3, 0.004),)
PROBE_SETS = ("classic", VARIED_PROBE_SET)


def source_hashes():
    root = Path(__file__).parent
    return {name: digest_file(root / name) for name in ("calibrated.py", "core.py", "endpoint.py", "probes.py", "profile.py")}


def make_probe(seed, index, family, bundle=13, probe_set="classic"):
    if family not in ("short", "long") or type(bundle) is not int or not 1 <= bundle <= 16:
        raise ValueError("invalid probe configuration")
    if probe_set == VARIED_PROBE_SET:
        return make_varied_probe(seed, index, family, bundle)
    if probe_set != "classic":
        raise ValueError("unknown probe set")
    rng = random.Random(f"{seed}:{index}:{family}")
    key = "entry_" + str(rng.randrange(100000, 999999))
    value = rng.randrange(100000, 999999)
    lines = [f"{key} = {value}"]
    target_length = 320 if family == "short" else 36000
    current_length = len(lines[0])
    j = 0
    while current_length < target_length:
        line = f"Record F{j} describes a quiet town with {rng.randrange(10, 999)} trees beside its river."
        lines.append(line)
        current_length += len(line) + 1
        j += 1
    expected = [value]
    if family == "short":
        initial = rng.randrange(10, 40)
        value = initial
        operations = []
        for _ in range(bundle):
            operation = rng.choice(("add", "take away", "multiply by"))
            amount = rng.randrange(2, 4) if operation == "multiply by" else rng.randrange(2, 10)
            value = value + amount if operation == "add" else value - amount if operation == "take away" else value * amount
            operations.append(f"{operation} {amount}")
        expected = [value]
        lines = [f"Start with {initial}. In exactly this order: " + "; then ".join(operations) + ". What is the final value?"]
        output_rule = "Finish with exactly one line: ANSWER: <integer>."
        lines.append(output_rule)
    else:
        output_rule = f"Return a JSON array containing only the value stored for {key}."
        lines.append(output_rule + " If that entry is absent, use -1 for its value. Output the array only.")
    prompt = "\n".join(lines)
    return {"id": f"{family}-{index:05d}", "family": family, "prompt": prompt, "expected": expected,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}


def score(response, expected):
    if response.get("error"):
        return 0
    text = response.get("text", "").strip()
    if len(expected) == 1 and parse_answer(text) == expected[0]:
        return 1
    answers = re.findall(r"(?m)^\s*ANSWER:\s*(\[[^\]\n]*\])\s*$", text)
    if len(answers) == 1:
        text = answers[0]
    if text.startswith("```") and text.endswith("```"):
        text = "\n".join(text.splitlines()[1:-1]).strip()
    try:
        values = json.loads(text)
    except (ValueError, TypeError):
        return 0
    return int(isinstance(values, list) and all(type(value) is int for value in values) and values == expected)


def score_task(response, task):
    return score_varied(response, task) if "answer_format" in task else score(response, task["expected"])


def upper_failure_probability(failures, observations, delta=CALIBRATION_ERROR):
    if type(failures) is not int or type(observations) is not int or not 0 <= failures <= observations or observations < 1 or not 0 < delta < 1:
        raise ValueError("invalid calibration observations or error budget")
    return 1.0 if failures == observations else float(beta.ppf(1 - delta, failures + 1, observations - failures))


def reject(failures, observations, ceiling, budget):
    if type(failures) is not int or type(observations) is not int or not 0 <= failures <= observations or observations < 1 or not 0 <= ceiling <= 1 or not 0 < budget < 1:
        raise ValueError("invalid test arguments")
    p = float(binom.sf(failures - 1, observations, ceiling))
    return p <= budget, p


def cost_of(rows):
    result = {"requests": len(rows), "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "missing_usage": 0, "errors": 0}
    for row in rows:
        response = row["response"]
        usage = response.get("usage", {})
        result["errors"] += bool(response.get("error"))
        result["missing_usage"] += not all(name in usage for name in ("prompt_tokens", "completion_tokens", "total_tokens"))
        for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
            result[name] += usage.get(name, 0)
    return result


def collect(endpoint, tasks, path, parameters, concurrency=8):
    def request(task):
        response = endpoint.complete(task["prompt"], parameters, 60)
        return {"task_id": task["id"], "prompt_sha256": task["prompt_sha256"], "expected": task["expected"],
                "response": response, "correct": score_task(response, task)}
    rows = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool, path.open("a") as handle:
        for row in pool.map(request, tasks):
            rows.append(row)
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
    return rows


def write_new(path, data):
    with path.open("x") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def validate_parameters(parameters):
    if not isinstance(parameters, dict) or {"model", "messages", "stream", "n"}.intersection(parameters):
        raise ValueError("parameters must not override model, messages, stream or sample count")
    limits = [parameters[key] for key in ("max_tokens", "max_completion_tokens") if key in parameters]
    if len(limits) != 1 or type(limits[0]) is not int or not 1 <= limits[0] <= 4096:
        raise ValueError("set exactly one output token limit from 1 to 4096")
    json.dumps(parameters, allow_nan=False)


def validate_configuration(configuration, endpoint_name):
    if not isinstance(configuration, dict) or endpoint_name not in configuration:
        raise ValueError(f"configuration requires {endpoint_name}")
    if type(configuration.get("seed")) is not int:
        raise ValueError("configuration requires an integer seed")
    concurrency = configuration.get("concurrency", 8)
    if type(concurrency) is not int or not 1 <= concurrency <= 32:
        raise ValueError("concurrency must be an integer from 1 to 32")
    cap = configuration.get("max_requests", 576 if endpoint_name == "reference" else 96)
    if type(cap) is not int or not 1 <= cap <= 20000:
        raise ValueError("max_requests must be an integer from 1 to 20000")
    bundle = configuration.get("bundle", 13)
    if type(bundle) is not int or not 1 <= bundle <= 16:
        raise ValueError("bundle must be an integer from 1 to 16")
    if configuration.get("probe_set", "classic") not in PROBE_SETS:
        raise ValueError("probe_set must be one of: " + ", ".join(PROBE_SETS))


def calibrate(configuration, destination):
    validate_configuration(configuration, "reference")
    endpoint = Endpoint(configuration["reference"])
    seed = configuration.get("seed", 2026111401)
    bundle = configuration.get("bundle", 13)
    probe_set = configuration.get("probe_set", "classic")
    counts = configuration.get("calibration_counts", {"short": 512, "long": 64})
    if not isinstance(counts, dict) or counts.keys() != {"short", "long"} or any(type(n) is not int or not 1 <= n <= 10000 for n in counts.values()):
        raise ValueError("invalid calibration counts")
    parameters = configuration.get("parameters", {"max_tokens": 256, "temperature": 0})
    validate_parameters(parameters)
    if sum(counts.values()) > configuration.get("max_requests", 576):
        raise ValueError("calibration exceeds max_requests")
    destination.mkdir(parents=True, exist_ok=False)
    tasks = [make_probe(seed, index, family, bundle, probe_set) for family, n in counts.items() for index in range(n)]
    plan = {"created_at": datetime.now(timezone.utc).isoformat(), "method": METHOD, "seed": seed, "bundle": bundle, "probe_set": probe_set,
            "reference": endpoint.metadata(), "parameters": parameters, "tasks": tasks, "source_sha256": digest_file(__file__), "sources": source_hashes(),
            "calibration_delta_per_family": CALIBRATION_ERROR, "margin": MARGIN, "short_looks": SHORT_LOOKS, "long_looks": LONG_LOOKS}
    write_new(destination / "plan.json", plan)
    all_rows = []
    profiles = {}
    for family in counts:
        selected = [task for task in tasks if task["family"] == family]
        family_rows = []
        for start in range(0, len(selected), 32):
            rows = collect(endpoint, selected[start:start + 32], destination / f"{family}.jsonl", parameters, configuration.get("concurrency", 8))
            family_rows.extend(rows)
            print(json.dumps({"calibration": family, "completed": len(family_rows), "failed": sum(1 - r["correct"] for r in family_rows)}), flush=True)
        all_rows.extend(family_rows)
        failures = sum(1 - row["correct"] for row in family_rows)
        upper = upper_failure_probability(failures, len(family_rows))
        profiles[family] = {"observations": len(family_rows), "failures": failures, "reference_failure_upper": upper,
                            "null_failure_ceiling": min(1.0, upper + MARGIN), "cost": cost_of(family_rows)}
    profile = {"method": METHOD, "created_at": datetime.now(timezone.utc).isoformat(), "bundle": bundle, "probe_set": probe_set, "seed": seed,
               "parameters": parameters, "reference": endpoint.metadata(), "families": profiles, "margin": MARGIN,
               "alpha_per_audit": 0.01, "calibration_delta_total": 0.002, "online_alpha_total": 0.008,
               "short_looks": SHORT_LOOKS, "long_looks": LONG_LOOKS, "cost": cost_of(all_rows),
               "plan_sha256": digest_file(destination / "plan.json"), "source_sha256": digest_file(__file__), "sources": source_hashes(),
               "scope": "Request-level exact-answer delivery under the same probe distribution and stationary normal service; historical reference, not model identity or per-item loss; not a lifetime false-alarm guarantee"}
    write_new(destination / "profile.json", profile)
    print(json.dumps({"profile": str(destination / "profile.json"), "families": profiles}), flush=True)
    return profile


def audit(configuration, profile, destination):
    from .profile import validate_profile

    validate_profile(profile)
    if profile["sources"] != source_hashes():
        raise ValueError("auditor source differs from the calibrated source")
    validate_configuration(configuration, "candidate")
    endpoint = Endpoint(configuration["candidate"])
    seed = configuration["seed"]
    if seed == profile["seed"]:
        raise ValueError("audit seed must differ from calibration seed")
    if sum(profile[family + "_looks"][-1][0] for family in ("short", "long")) > configuration.get("max_requests", 96):
        raise ValueError("audit exceeds max_requests")
    if configuration.get("parameters", profile["parameters"]) != profile["parameters"]:
        raise ValueError("audit parameters must match calibration")
    if configuration.get("probe_set", profile["probe_set"]) != profile["probe_set"]:
        raise ValueError("audit probe set must match calibration")
    destination.mkdir(parents=True, exist_ok=False)
    tasks = {family: [make_probe(seed, index, family, profile["bundle"], profile["probe_set"]) for index in range(int(profile[family + "_looks"][-1][0]))]
             for family in ("short", "long")}
    plan = {"created_at": datetime.now(timezone.utc).isoformat(), "method": METHOD, "seed": seed,
            "candidate": endpoint.metadata(), "profile": profile, "tasks": tasks, "parameters": profile["parameters"]}
    write_new(destination / "plan.json", plan)
    all_rows = []
    reports = []
    started = time.monotonic()
    alarm = False
    for family in ("short", "long"):
        if alarm:
            reports.append({"family": family, "status": "not_run_after_alarm", "observations": 0})
            continue
        family_rows = []
        looks = []
        ceiling = profile["families"][family]["null_failure_ceiling"]
        for n, budget in profile[family + "_looks"]:
            rows = collect(endpoint, tasks[family][len(family_rows):n], destination / f"{family}.jsonl", profile["parameters"], configuration.get("concurrency", 8))
            family_rows.extend(rows)
            all_rows.extend(rows)
            failures = sum(1 - row["correct"] for row in family_rows)
            alarm, p = reject(failures, len(family_rows), ceiling, budget)
            looks.append({"n": len(family_rows), "failures": failures, "p_value": p, "alpha": budget, "alarm": alarm})
            if alarm:
                break
        reports.append({"family": family, "status": "delivery_anomaly" if alarm else "not_detected_within_budget",
                        "observations": len(family_rows), "failures": sum(1 - row["correct"] for row in family_rows),
                        "looks": looks, "null_failure_ceiling": ceiling, "cost": cost_of(family_rows)})
    report = {"method": METHOD, "alarm": alarm, "status": "delivery_anomaly" if alarm else "not_detected_within_budget",
              "families": reports, "cost": cost_of(all_rows), "seconds": time.monotonic() - started,
              "plan_sha256": digest_file(destination / "plan.json"), "scope": profile["scope"]}
    write_new(destination / "report.json", report)
    print(json.dumps({"audit": str(destination), "alarm": alarm, "cost": report["cost"]}), flush=True)
    return report
