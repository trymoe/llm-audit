import hashlib
import json
import math
import re
from pathlib import Path

from .calibrated import cost_of, make_probe, reject, score_task, source_hashes
from .core import digest_file
from .probes import independent_varied_answer
from .profile import validate_profile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def independent_answer(prompt, family):
    if family == "long":
        key = re.search(r"value stored for (entry_\d+)", prompt)[1]
        return [int(re.search(rf"(?m)^{key} = (\d+)$", prompt)[1])]
    value = int(re.search(r"Start with (\d+)", prompt)[1])
    for operation, amount in re.findall(r"(add|take away|multiply by) (\d+)", prompt):
        n = int(amount)
        value = value + n if operation == "add" else value - n if operation == "take away" else value * n
    return [value]


def check_row(task, row):
    require(task["prompt_sha256"] == hashlib.sha256(task["prompt"].encode()).hexdigest(), "invalid planned prompt digest")
    try:
        expected = independent_varied_answer(task) if "spec" in task else independent_answer(task["prompt"], task["family"])
    except (KeyError, TypeError, ValueError, StopIteration):
        expected = None
    require(task["expected"] == expected, "invalid expected answer")
    for name in ("task_id", "prompt_sha256", "expected"):
        require(row[name] == task["id" if name == "task_id" else name], f"record does not match planned {name}")
    require(row["correct"] == score_task(row["response"], task), "stored score differs from response")


def evaluate_rows(rows, ceiling, schedule):
    looks = []
    alarm = False
    for n, budget in schedule:
        require(len(rows) >= n, "incomplete audit: required look has not been collected")
        failures = sum(1 - row["correct"] for row in rows[:n])
        alarm, p = reject(failures, n, ceiling, budget)
        looks.append({"n": n, "failures": failures, "p_value": p, "alpha": budget, "alarm": alarm})
        if alarm:
            break
    require(len(rows) == looks[-1]["n"], "rows extend beyond the frozen stopping rule")
    return alarm, looks


def same_looks(saved, actual):
    if len(saved) != len(actual):
        return False
    for recorded, computed in zip(saved, actual):
        if set(recorded) != set(computed) or any(recorded[key] != computed[key] for key in computed if key != "p_value"):
            return False
        if not math.isclose(recorded["p_value"], computed["p_value"], rel_tol=1e-12, abs_tol=1e-15):
            return False
    return True


def replay_audit(directory):
    directory = Path(directory)
    plan = json.loads((directory / "plan.json").read_text())
    saved = json.loads((directory / "report.json").read_text())
    profile = plan["profile"]
    validate_profile(profile)
    require(plan["seed"] != profile["seed"], "reference seed reused")
    require(plan["parameters"] == profile["parameters"], "planned parameters changed")
    require(plan["method"] == saved["method"] == profile["method"], "method changed")
    require(profile["sources"] == source_hashes(), "audit source differs from installed package")
    require(saved["plan_sha256"] == digest_file(directory / "plan.json"), "audit plan digest changed")
    alarm = False
    all_rows = []
    require(len(saved["families"]) == 2, "report must contain both families")
    for family, result in zip(("short", "long"), saved["families"]):
        require(result["family"] == family, "report family order changed")
        rows = read_jsonl(directory / f"{family}.jsonl")
        tasks = plan["tasks"][family]
        require(len(tasks) == profile[family + "_looks"][-1][0], "planned task count changed")
        for i, task in enumerate(tasks):
            require(task == make_probe(plan["seed"], i, family, profile["bundle"], profile["probe_set"]), "planned task changed")
        if alarm:
            require(not rows and result["status"] == "not_run_after_alarm", "requests were recorded after an alarm")
            continue
        require(len(rows) <= len(tasks), "unplanned rows")
        for task, row in zip(tasks, rows):
            check_row(task, row)
        alarm, looks = evaluate_rows(rows, profile["families"][family]["null_failure_ceiling"], profile[family + "_looks"])
        require(same_looks(result["looks"], looks), "stored test statistics changed")
        require(result["null_failure_ceiling"] == profile["families"][family]["null_failure_ceiling"], "stored failure ceiling changed")
        require(result["observations"] == len(rows), "stored sample count changed")
        require(result["failures"] == sum(1 - row["correct"] for row in rows), "stored failure count changed")
        require(result["cost"] == cost_of(rows), "stored usage changed")
        require(result["status"] == ("delivery_anomaly" if alarm else "not_detected_within_budget"), "stored family status changed")
        all_rows.extend(rows)
    require(saved["alarm"] == alarm, "stored alarm changed")
    require(saved["status"] == ("delivery_anomaly" if alarm else "not_detected_within_budget"), "stored audit status changed")
    require(saved["cost"] == cost_of(all_rows), "stored total usage changed")
    return {"verified": True, "alarm": alarm, "observations": len(all_rows), "cost": cost_of(all_rows)}
