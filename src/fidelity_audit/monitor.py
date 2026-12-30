import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from .calibrated import CALIBRATION_ERROR, write_new
from .core import digest_file
from .profile import validate_profile
from .replay import evaluate_rows, read_jsonl, replay_audit, require


MONITOR_METHOD = "anytime_failure_rate_monitor_v1"
MONITOR_ALPHA = 0.008
ALTERNATIVE_FRACTIONS = (0.05, 0.1, 0.2, 0.4, 0.7, 0.95)
FAMILIES = ("short", "long")
MONITOR_SCOPE = ("Lifetime false-alarm bound for this monitor across any number of audits on one profile, assuming each candidate request's conditional failure probability "
                 "stays at or below the profile ceiling; it does not cover separate per-audit alarms, model identity or causes of failure")


def canonical_digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def log_add_exp(first, second):
    if first == -math.inf:
        return second
    if second == -math.inf:
        return first
    high, low = (first, second) if first >= second else (second, first)
    return high + math.log1p(math.exp(low - high))


def log_mean_exp(values):
    top = max(values)
    if top == -math.inf:
        return -math.inf
    return top + math.log(sum(math.exp(value - top) for value in values) / len(values))


def start_weight(audit_index):
    return 0.5 if audit_index == 0 else 0.5 / (audit_index * (audit_index + 1))


def reserve_weight(audits_started):
    return 1.0 if audits_started == 0 else 0.5 / audits_started


def alternatives(ceiling):
    if not 0 < ceiling < 1:
        return []
    return [ceiling + fraction * (1 - ceiling) for fraction in ALTERNATIVE_FRACTIONS]


def log_e_value(failures, observations, ceiling):
    if type(failures) is not int or type(observations) is not int or not 0 <= failures <= observations or not 0 <= ceiling <= 1:
        raise ValueError("invalid monitor statistics")
    options = alternatives(ceiling)
    if not options:
        return 0.0
    successes = observations - failures
    return log_mean_exp([failures * math.log(p / ceiling) + successes * math.log((1 - p) / (1 - ceiling)) for p in options])


def evaluate_monitor_entries(entries, ceilings, alpha=MONITOR_ALPHA):
    if not 0 < alpha < 1:
        raise ValueError("monitor alpha must be between 0 and 1")
    counts = {family: [0, 0] for family in FAMILIES}
    options = {family: alternatives(ceilings[family]) for family in FAMILIES}
    log_active = {family: ([-math.inf] * len(options[family]) if options[family] else None) for family in FAMILIES}
    threshold = math.log(1 / alpha)
    current = 0.0
    peak = 0.0
    crossing = None
    for audit_index, entry in enumerate(entries):
        log_w = math.log(start_weight(audit_index))
        reserve = reserve_weight(audit_index + 1)
        log_reserve = math.log(reserve)
        for family in FAMILIES:
            if log_active[family] is not None:
                log_active[family] = [log_add_exp(value, log_w) for value in log_active[family]]
        for family in FAMILIES:
            ceiling = ceilings[family]
            family_options = options[family]
            for position, bit in enumerate(entry["failures"][family]):
                counts[family][0] += bit
                counts[family][1] += 1
                if family_options:
                    log_active[family] = [
                        value + (math.log(p / ceiling) if bit else math.log((1 - p) / (1 - ceiling)))
                        for value, p in zip(log_active[family], family_options)
                    ]
                family_log_e = [
                    log_mean_exp(log_active[name]) if log_active[name] is not None else math.log(1 - reserve)
                    for name in FAMILIES
                ]
                current = log_add_exp(log_reserve, log_mean_exp(family_log_e))
                peak = max(peak, current)
                if crossing is None and current >= threshold:
                    crossing = {"audit_index": audit_index, "seed": entry["seed"], "family": family, "observation": position + 1}
    return {"counts": counts, "current_log_e": current, "peak_log_e": peak, "threshold_log_e": threshold, "crossing": crossing}


def load_header(ledger):
    header = json.loads((Path(ledger) / "monitor.json").read_text())
    require(header.get("method") == MONITOR_METHOD, "unsupported monitor method")
    require(header.get("alpha") == MONITOR_ALPHA and header.get("alternative_fractions") == list(ALTERNATIVE_FRACTIONS), "monitor error budget or alternatives were changed")
    require(header.get("profile_sha256") == canonical_digest(header["profile"]), "monitored profile was changed")
    validate_profile(header["profile"])
    return header


def init_monitor(profile, ledger):
    validate_profile(profile)
    ledger = Path(ledger)
    ledger.mkdir(parents=True, exist_ok=False)
    header = {"method": MONITOR_METHOD, "created_at": datetime.now(timezone.utc).isoformat(), "alpha": MONITOR_ALPHA,
              "calibration_delta_total": 2 * CALIBRATION_ERROR, "lifetime_alpha": MONITOR_ALPHA + 2 * CALIBRATION_ERROR,
              "alternative_fractions": list(ALTERNATIVE_FRACTIONS), "start_prior": "w0=0.5, wk=0.5/(k*(k+1))",
              "profile_sha256": canonical_digest(profile), "profile": profile, "scope": MONITOR_SCOPE}
    write_new(ledger / "monitor.json", header)
    (ledger / "entries.jsonl").open("x").close()
    return monitor_status(ledger)


def validate_entries(header, entries):
    profile = header["profile"]
    seeds = {profile["seed"]}
    plans = set()
    for entry in entries:
        require(type(entry.get("seed")) is int and entry["seed"] not in seeds, "monitored audit seeds must be unique and differ from calibration")
        require(entry.get("plan_sha256") not in plans, "the same audit was monitored twice")
        seeds.add(entry["seed"])
        plans.add(entry["plan_sha256"])
        alarm = False
        for family in FAMILIES:
            bits = entry["failures"][family]
            require(isinstance(bits, list) and all(bit in (0, 1) and type(bit) is int for bit in bits), "monitor outcomes must be 0/1 integers")
            if alarm:
                require(not bits, "monitored audit continued after its own alarm")
                continue
            alarm, _ = evaluate_rows([{"correct": 1 - bit} for bit in bits], profile["families"][family]["null_failure_ceiling"], profile[family + "_looks"])
        require(entry.get("audit_alarm") == alarm, "monitored audit alarm does not match its outcomes")


def monitor_status(ledger):
    ledger = Path(ledger)
    header = load_header(ledger)
    entries = read_jsonl(ledger / "entries.jsonl")
    validate_entries(header, entries)
    ceilings = {family: header["profile"]["families"][family]["null_failure_ceiling"] for family in FAMILIES}
    result = evaluate_monitor_entries(entries, ceilings, header["alpha"])
    counts = result["counts"]
    crossing = result["crossing"]
    alarm = crossing is not None
    return {"method": MONITOR_METHOD, "alarm": alarm, "status": "sequential_anomaly" if alarm else "not_detected_so_far",
            "audits": len(entries), "per_audit_alarms": sum(entry["audit_alarm"] for entry in entries),
            "observations": {family: {"requests": counts[family][1], "failures": counts[family][0], "null_failure_ceiling": ceilings[family]} for family in FAMILIES},
            "log10_e_value": result["current_log_e"] / math.log(10), "peak_log10_e_value": result["peak_log_e"] / math.log(10),
            "alarm_log10_threshold": result["threshold_log_e"] / math.log(10), "first_crossing": crossing,
            "alpha": header["alpha"], "lifetime_alpha": header["lifetime_alpha"], "scope": header["scope"]}


def add_audit(ledger, directory):
    ledger = Path(ledger)
    directory = Path(directory)
    header = load_header(ledger)
    entries = read_jsonl(ledger / "entries.jsonl")
    validate_entries(header, entries)
    replay = replay_audit(directory)
    plan = json.loads((directory / "plan.json").read_text())
    require(canonical_digest(plan["profile"]) == header["profile_sha256"], "audit used a different profile from this monitor")
    entry = {"added_at": datetime.now(timezone.utc).isoformat(), "seed": plan["seed"], "plan_sha256": digest_file(directory / "plan.json"),
             "report_sha256": digest_file(directory / "report.json"), "audit_alarm": replay["alarm"],
             "failures": {family: [1 - row["correct"] for row in read_jsonl(directory / f"{family}.jsonl")] for family in FAMILIES}}
    validate_entries(header, entries + [entry])
    with (ledger / "entries.jsonl").open("a") as handle:
        handle.write(json.dumps(entry) + "\n")
    return monitor_status(ledger)
