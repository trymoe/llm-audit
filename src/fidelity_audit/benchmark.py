import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from .calibrated import SHORT_LOOKS, cost_of, make_probe, reject, upper_failure_probability
from .core import digest_file
from .profile import minimum_all_failure_sample
from .replay import check_row, evaluate_rows, read_jsonl, require, same_looks


def verify_benchmark(directory):
    directory = Path(directory)
    manifest = json.loads((directory / "sha256.json").read_text())
    require(set(manifest) == {"protocol.json", "audits.json", "summary.json", "provenance.json", "observations.jsonl"}, "unexpected benchmark manifest")
    for name, expected in manifest.items():
        require(digest_file(directory / name) == expected, f"benchmark digest changed: {name}")
    protocol = json.loads((directory / "protocol.json").read_text())
    audits = json.loads((directory / "audits.json").read_text())
    summary = json.loads((directory / "summary.json").read_text())
    require(protocol["schema_version"] == 1, "unsupported benchmark schema")
    require(protocol["short_looks"] == [list(look) for look in SHORT_LOOKS], "unexpected short look schedule")
    require(protocol["margin"] == 0.02 and protocol["calibration_delta_per_family"] == 0.001, "unexpected calibration budget")
    require(protocol["alpha_per_audit"] == 0.01, "unexpected total error budget")
    require([audit["trial"] for audit in audits] == protocol["schedule"], "audit schedule changed")
    indexed_audits = {audit["trial"]["id"]: audit for audit in audits}
    require(len(indexed_audits) == len(audits) == 22, "expected 22 unique candidate audits")
    groups = defaultdict(list)
    seen = set()
    rows = read_jsonl(directory / "observations.jsonl")
    for row in rows:
        require(row["phase"] in ("reference", "audit") and row["family"] in ("short", "long"), "unexpected observation group")
        if row["phase"] == "reference":
            require(row["trial_id"] is None and row["condition"] == "normal" and row["seed"] == protocol["reference_seed"], "reference identity changed")
        else:
            trial = indexed_audits[row["trial_id"]]
            require(row["condition"] == trial["trial"]["condition"] and row["seed"] == trial["seed"], "candidate identity changed")
            require(row["seed"] != protocol["reference_seed"], "reference seed reused")
        task = make_probe(row["seed"], row["task_index"], row["family"], protocol["bundle"])
        check_row(task, row)
        require(row["prompt_sha256"] not in seen, "duplicate prompt in independent observations")
        seen.add(row["prompt_sha256"])
        groups[(row["phase"], row["trial_id"], row["family"])].append(row)
    for records in groups.values():
        require([row["task_index"] for row in records] == list(range(len(records))), "missing or reordered observations")
    ceilings = {}
    reference_rows = []
    for family in ("short", "long"):
        records = groups[("reference", None, family)]
        require(len(records) == protocol["reference_counts"][family], "reference count changed")
        failures = sum(1 - row["correct"] for row in records)
        ceilings[family] = min(1.0, upper_failure_probability(failures, len(records)) + protocol["margin"])
        reference_rows.extend(records)
    require(cost_of(reference_rows) == summary["preparation"]["calibrated_reference"], "reference cost changed")
    n = minimum_all_failure_sample(ceilings["long"], 0.004)
    require(protocol["long_looks"] == [[n, 0.004]], "long sample count does not follow calibration")
    recomputed = []
    for audit in audits:
        alarm = False
        sensitivity = False
        all_rows = []
        require(len(audit["families"]) == 2, "missing audit family")
        for family, saved in zip(("short", "long"), audit["families"]):
            require(saved["family"] == family, "family order changed")
            records = groups[("audit", audit["trial"]["id"], family)]
            if alarm:
                require(not records and saved["status"] == "not_run_after_alarm", "collected observations after stopping")
                continue
            alarm, looks = evaluate_rows(records, ceilings[family], protocol[family + "_looks"])
            require(same_looks(saved["looks"], looks), "candidate statistical decision changed")
            require(saved["observations"] == len(records) and saved["failures"] == sum(1 - row["correct"] for row in records), "candidate count changed")
            require(math.isclose(saved["null_failure_ceiling"], ceilings[family], rel_tol=1e-12), "candidate ceiling changed")
            require(saved["cost"] == cost_of(records), "candidate family cost changed")
            require(saved["status"] == ("delivery_anomaly" if alarm else "not_detected_within_budget"), "candidate family status changed")
            for look in looks:
                failures = sum(not row["correct"] and not row["response"].get("error") for row in records[:look["n"]])
                sensitivity |= reject(failures, look["n"], ceilings[family], look["alpha"])[0]
            all_rows.extend(records)
        require(audit["alarm"] == alarm, "candidate alarm changed")
        require(audit["status"] == ("delivery_anomaly" if alarm else "not_detected_within_budget"), "candidate status changed")
        require(audit["cost"] == cost_of(all_rows), "candidate cost changed")
        recomputed.append({"condition": audit["trial"]["condition"], "alarm": alarm, "sensitivity": sensitivity, "cost": cost_of(all_rows)})
    output = []
    for group in summary["groups"]:
        require(sum(group["status_counts"].values()) == group["audits"], "aggregate status counts changed")
        if group["method"] != "calibrated_adaptive":
            continue
        selected = [row for row in recomputed if row["condition"] == group["condition"]]
        require(len(selected) == group["audits"] and sum(row["alarm"] for row in selected) == group["alarms"], "candidate aggregate changed")
        require(sum(row["sensitivity"] for row in selected) == group["alarms_remaining_if_errors_correct"], "error sensitivity changed")
        total = Counter()
        for row in selected:
            total.update(row["cost"])
        require(dict(total) == group["cost_total"], "candidate aggregate cost changed")
        require(all(math.isclose(group["mean_cost"][key], value / len(selected), rel_tol=1e-12) for key, value in total.items()), "candidate mean cost changed")
        output.append({"condition": group["condition"], "alarms": group["alarms"], "audits": group["audits"], "alarms_if_api_errors_were_correct": group["alarms_remaining_if_errors_correct"]})
    require(sum(group["audits"] for group in summary["groups"]) == 66, "published aggregate audit count changed")
    return {"verified": True, "observations_rescored": len(rows), "candidate_audits_replayed": len(audits), "reference_failure_ceilings": ceilings, "native_baselines_replayed_from_this_export": False, "results": output}
