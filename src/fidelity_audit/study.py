import copy
import json
import math
import random
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scipy.stats import beta

from .calibrated import PROBE_SETS, audit, calibrate, cost_of, reject, validate_parameters, write_new
from .core import digest_file
from .monitor import add_audit, init_monitor, monitor_status
from .profile import prepare_profile, validate_profile
from .proxy import FaultProxy, validate_fault_spec, validate_upstream_spec
from .replay import read_jsonl, replay_audit, require


STUDY_METHOD = "controlled_fault_study_v1"
CONDITION_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def clopper_pearson_interval(successes, trials, confidence=0.95):
    if type(successes) is not int or type(trials) is not int or not 0 <= successes <= trials or trials < 1 or not 0 < confidence < 1:
        raise ValueError("invalid binomial interval arguments")
    alpha = 1 - confidence
    low = 0.0 if successes == 0 else float(beta.ppf(alpha / 2, successes, trials - successes + 1))
    high = 1.0 if successes == trials else float(beta.ppf(1 - alpha / 2, successes + 1, trials - successes))
    one_sided_upper = 1.0 if successes == trials else float(beta.ppf(confidence, successes + 1, trials - successes))
    return {"low": low, "high": high, "one_sided_95_upper": one_sided_upper}


def error_sensitivity_alarm(directory):
    directory = Path(directory)
    plan = json.loads((directory / "plan.json").read_text())
    report = json.loads((directory / "report.json").read_text())
    profile = plan["profile"]
    alarm = False
    for family_report in report["families"]:
        if family_report["status"] == "not_run_after_alarm":
            continue
        family = family_report["family"]
        rows = read_jsonl(directory / f"{family}.jsonl")
        ceiling = profile["families"][family]["null_failure_ceiling"]
        for look in family_report["looks"]:
            failures = sum(not row["correct"] and not row["response"].get("error") for row in rows[:look["n"]])
            alarm |= reject(failures, look["n"], ceiling, look["alpha"])[0]
    return alarm


def validate_study_config(configuration, require_credentials=False):
    if not isinstance(configuration, dict):
        raise ValueError("study configuration must be a JSON object")
    if "upstream" not in configuration or not isinstance(configuration.get("reference_model"), str) or not configuration["reference_model"].strip():
        raise ValueError("study configuration requires upstream and nonempty reference_model")
    validate_upstream_spec(configuration["upstream"], require_credentials=require_credentials)
    if type(configuration.get("seed")) is not int:
        raise ValueError("study configuration requires an integer seed")
    probe_set = configuration.get("probe_set", "varied-v1")
    if probe_set not in PROBE_SETS:
        raise ValueError("probe_set must be one of: " + ", ".join(PROBE_SETS))
    bundle = configuration.get("bundle", 13)
    if type(bundle) is not int or not 1 <= bundle <= 16:
        raise ValueError("bundle must be an integer from 1 to 16")
    counts = configuration.get("calibration_counts", {"short": 512, "long": 64})
    if not isinstance(counts, dict) or counts.keys() != {"short", "long"} or any(type(n) is not int or not 1 <= n <= 10000 for n in counts.values()):
        raise ValueError("invalid calibration counts")
    parameters = configuration.get("parameters", {"max_tokens": 256, "temperature": 0})
    validate_parameters(parameters)
    concurrency = configuration.get("concurrency", 8)
    if type(concurrency) is not int or not 1 <= concurrency <= 32:
        raise ValueError("concurrency must be an integer from 1 to 32")
    max_per_audit = configuration.get("max_requests_per_audit", 96)
    if type(max_per_audit) is not int or not 67 <= max_per_audit <= 20000:
        raise ValueError("max_requests_per_audit must be an integer from 67 to 20000")
    conditions = configuration.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        raise ValueError("study configuration requires a nonempty conditions list")
    names = set()
    for item in conditions:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not CONDITION_NAME.fullmatch(item["name"]):
            raise ValueError("each condition requires a filesystem-safe name")
        if item["name"] in names:
            raise ValueError(f"duplicate condition name: {item['name']}")
        names.add(item["name"])
        repeats = item.get("repeats")
        if type(repeats) is not int or not 1 <= repeats <= 500:
            raise ValueError("condition repeats must be an integer from 1 to 500")
        validate_fault_spec(item.get("fault"))


def build_study_plan(configuration):
    validate_study_config(configuration)
    seed = configuration["seed"]
    probe_set = configuration.get("probe_set", "varied-v1")
    bundle = configuration.get("bundle", 13)
    counts = configuration.get("calibration_counts", {"short": 512, "long": 64})
    parameters = configuration.get("parameters", {"max_tokens": 256, "temperature": 0})
    concurrency = configuration.get("concurrency", 8)
    max_per_audit = configuration.get("max_requests_per_audit", 96)
    entries = []
    for condition in configuration["conditions"]:
        for repeat in range(condition["repeats"]):
            entries.append({"condition": condition["name"], "repeat": repeat})
    rng = random.Random(f"study-schedule:{seed}")
    rng.shuffle(entries)
    schedule = []
    for index, item in enumerate(entries):
        schedule.append({
            "id": f"trial_{index:03d}", "condition": item["condition"], "repeat": item["repeat"],
            "seed": seed + 1 + index, "proxy_seed": seed + 1_000_000 + index,
        })
    worst_case_candidate = len(schedule) * max_per_audit
    worst_case_total = sum(counts.values()) + worst_case_candidate
    max_total = configuration.get("max_total_requests")
    if max_total is not None:
        if type(max_total) is not int or max_total < 1:
            raise ValueError("max_total_requests must be a positive integer")
        if worst_case_total > max_total:
            raise ValueError("planned worst-case requests exceed max_total_requests")
    upstream_meta = {"base_url": configuration["upstream"]["base_url"].rstrip("/")}
    return {
        "method": STUDY_METHOD, "created_at": datetime.now(timezone.utc).isoformat(), "seed": seed,
        "reference_seed": seed, "reference_model": configuration["reference_model"], "upstream": upstream_meta,
        "probe_set": probe_set, "bundle": bundle, "calibration_counts": copy.deepcopy(counts),
        "parameters": copy.deepcopy(parameters), "concurrency": concurrency, "max_requests_per_audit": max_per_audit,
        "conditions": copy.deepcopy(configuration["conditions"]), "schedule": schedule,
        "budget": {"calibration_requests": sum(counts.values()), "candidate_trials": len(schedule),
                   "worst_case_candidate_requests": worst_case_candidate, "worst_case_total_requests": worst_case_total},
    }


def summarize_condition(name, condition_spec, trial_records, monitor, proxy_bucket):
    audits = len(trial_records)
    alarms = sum(record["alarm"] for record in trial_records)
    sensitivity = sum(record["alarm_if_api_errors_correct"] for record in trial_records)
    total_cost = Counter()
    for record in trial_records:
        total_cost.update(record["cost"])
    cost_total = {key: total_cost.get(key, 0) for key in ("requests", "prompt_tokens", "completion_tokens", "total_tokens", "missing_usage", "errors")}
    mean_cost = {key: value / audits for key, value in cost_total.items()}
    return {
        "condition": name, "fault": condition_spec["fault"], "audits": audits, "alarms": alarms,
        "alarm_rate": alarms / audits, "ci95": clopper_pearson_interval(alarms, audits),
        "alarms_if_api_errors_were_correct": sensitivity,
        "monitor": {"alarm": monitor["alarm"], "status": monitor["status"], "peak_log10_e_value": monitor["peak_log10_e_value"],
                    "first_crossing": monitor["first_crossing"], "lifetime_alpha": monitor["lifetime_alpha"]},
        "cost_total": cost_total, "mean_cost": mean_cost, "proxy": proxy_bucket,
    }


def run_study(configuration, destination, profile_path=None):
    validate_study_config(configuration, require_credentials=True)
    plan = build_study_plan(configuration)
    destination = Path(destination)
    profile = None
    if profile_path is not None:
        profile = json.loads(Path(profile_path).read_text())
        validate_profile(profile)
        if profile["probe_set"] != plan["probe_set"] or profile["bundle"] != plan["bundle"] or profile["parameters"] != plan["parameters"]:
            raise ValueError("supplied profile does not match study probe_set, bundle or parameters")
        if any(trial["seed"] == profile["seed"] for trial in plan["schedule"]):
            raise ValueError("supplied profile seed collides with a scheduled trial seed")
    destination.mkdir(parents=True, exist_ok=False)
    write_new(destination / "study-plan.json", plan)
    if profile is None:
        ref_endpoint = {"base_url": configuration["upstream"]["base_url"], "model": configuration["reference_model"]}
        for optional in ("api_key_env", "proxy_env"):
            if configuration["upstream"].get(optional):
                ref_endpoint[optional] = configuration["upstream"][optional]
        ref_config = {
            "reference": ref_endpoint, "seed": plan["reference_seed"], "bundle": plan["bundle"],
            "probe_set": plan["probe_set"], "calibration_counts": plan["calibration_counts"],
            "parameters": plan["parameters"], "concurrency": plan["concurrency"],
            "max_requests": sum(plan["calibration_counts"].values()),
        }
        raw_profile = calibrate(ref_config, destination / "reference")
        profile = prepare_profile(raw_profile)
        write_new(destination / "reference" / "audit-profile.json", profile)
    condition_map = {item["name"]: item for item in plan["conditions"]}
    monitors_root = destination / "monitors"
    trials_root = destination / "trials"
    monitors_root.mkdir(parents=True, exist_ok=False)
    trials_root.mkdir(parents=True, exist_ok=False)
    for name in condition_map:
        init_monitor(profile, monitors_root / name)
    by_condition = {name: [] for name in condition_map}
    proxy_log = destination / "proxy-events.jsonl"
    with FaultProxy(upstream=configuration["upstream"], fault={"kind": "normal"}, seed=plan["seed"], log_path=proxy_log) as proxy:
        for trial in plan["schedule"]:
            name = trial["condition"]
            proxy.set_condition(condition_map[name]["fault"], trial["proxy_seed"], condition_name=name)
            candidate_config = {
                "candidate": {"base_url": proxy.base_url, "model": plan["reference_model"]},
                "seed": trial["seed"], "concurrency": plan["concurrency"],
                "max_requests": plan["max_requests_per_audit"], "probe_set": plan["probe_set"],
                "parameters": plan["parameters"],
            }
            trial_dir = trials_root / trial["id"]
            report = audit(candidate_config, profile, trial_dir)
            add_audit(monitors_root / name, trial_dir)
            by_condition[name].append({
                "id": trial["id"], "seed": trial["seed"], "alarm": report["alarm"],
                "alarm_if_api_errors_correct": error_sensitivity_alarm(trial_dir), "cost": report["cost"],
            })
        proxy_summary = proxy.summary()
    results = []
    for item in plan["conditions"]:
        name = item["name"]
        monitor = monitor_status(monitors_root / name)
        proxy_bucket = proxy_summary["conditions"].get(name, {"requests": 0, "fault_applied": 0, "evaded": 0, "errors": 0})
        results.append(summarize_condition(name, item, by_condition[name], monitor, proxy_bucket))
    summary = {
        "method": STUDY_METHOD, "probe_set": plan["probe_set"], "bundle": plan["bundle"],
        "reference_cost": profile["cost"], "reference_ceilings": {fam: profile["families"][fam]["null_failure_ceiling"] for fam in ("short", "long")},
        "long_requests": profile["long_looks"][0][0], "trials": len(plan["schedule"]),
        "proxy_total_requests": proxy_summary["total_requests"], "conditions": results,
        "plan_sha256": digest_file(destination / "study-plan.json"),
    }
    write_new(destination / "study-summary.json", summary)
    return summary


def verify_study(directory):
    directory = Path(directory)
    plan = json.loads((directory / "study-plan.json").read_text())
    summary = json.loads((directory / "study-summary.json").read_text())
    require(plan.get("method") == STUDY_METHOD and summary.get("method") == STUDY_METHOD, "unsupported study method")
    require(summary.get("plan_sha256") == digest_file(directory / "study-plan.json"), "study plan digest changed")
    condition_map = {item["name"]: item for item in plan["conditions"]}
    by_condition = {name: [] for name in condition_map}
    for trial in plan["schedule"]:
        trial_dir = directory / "trials" / trial["id"]
        replayed = replay_audit(trial_dir)
        trial_plan = json.loads((trial_dir / "plan.json").read_text())
        require(trial_plan["seed"] == trial["seed"], "trial seed differs from study plan")
        by_condition[trial["condition"]].append({
            "id": trial["id"], "seed": trial["seed"], "alarm": replayed["alarm"],
            "alarm_if_api_errors_correct": error_sensitivity_alarm(trial_dir), "cost": replayed["cost"],
        })
    proxy_events = read_jsonl(directory / "proxy-events.jsonl")
    proxy_by_condition = {}
    for event in proxy_events:
        bucket = proxy_by_condition.setdefault(event["condition"], {"requests": 0, "fault_applied": 0, "evaded": 0, "errors": 0})
        bucket["requests"] += 1
        bucket["fault_applied"] += int(event["fault_applied"])
        bucket["evaded"] += int(event["evaded"])
        bucket["errors"] += int(bool(event.get("error")))
    require(summary["trials"] == len(plan["schedule"]), "study trial count changed")
    require(summary["proxy_total_requests"] == len(proxy_events), "proxy event total changed")
    require(len(summary["conditions"]) == len(plan["conditions"]), "condition summary count changed")
    for item, recorded in zip(plan["conditions"], summary["conditions"]):
        name = item["name"]
        require(recorded["condition"] == name, "condition summary order changed")
        monitor = monitor_status(directory / "monitors" / name)
        require(monitor["audits"] == item["repeats"], "monitor audit count does not match condition repeats")
        proxy_bucket = proxy_by_condition.get(name, {"requests": 0, "fault_applied": 0, "evaded": 0, "errors": 0})
        expected = summarize_condition(name, item, by_condition[name], monitor, proxy_bucket)
        for field in ("audits", "alarms", "alarms_if_api_errors_were_correct", "cost_total", "proxy", "fault"):
            require(recorded[field] == expected[field], f"condition summary changed for {name}.{field}")
        require(math.isclose(recorded["alarm_rate"], expected["alarm_rate"], rel_tol=1e-12, abs_tol=1e-15), f"alarm rate changed for {name}")
        for key in ("low", "high", "one_sided_95_upper"):
            require(math.isclose(recorded["ci95"][key], expected["ci95"][key], rel_tol=1e-12, abs_tol=1e-15), f"confidence interval changed for {name}.{key}")
        for key in ("alarm", "status", "first_crossing", "lifetime_alpha"):
            require(recorded["monitor"][key] == expected["monitor"][key], f"monitor summary changed for {name}.{key}")
        require(math.isclose(recorded["monitor"]["peak_log10_e_value"], expected["monitor"]["peak_log10_e_value"], rel_tol=1e-12, abs_tol=1e-15), f"monitor peak changed for {name}")
    return {"verified": True, "trials_replayed": len(plan["schedule"]), "monitors_verified": len(plan["conditions"]),
            "proxy_events": len(proxy_events), "conditions": [item["condition"] for item in summary["conditions"]]}
