# Method and interpretation

The measurement unit is a request. A response succeeds only if the fixed scorer extracts the expected answer and no API error is recorded. Transport errors and output limits are retained; they are not silently dropped or retried.

The short generator creates a sequence of 13 arithmetic operations by default. The long generator places a random key-value pair near the beginning of about 36,000 characters of filler and asks for that value. These narrow task distributions do not represent general intelligence or all production workloads.

## Probe sets

Two deterministic probe sets are provided:

- `classic`: the original fixed English templates used in the 2026-11-14 study. A single 5-token shingle matches 100% of classic short or long prompts, so a simple regex filter can recognize and selectively route them.
- `varied-v1`: multi-template English and Chinese prompts that vary openings, arithmetic phrasing, step layouts, long-context filler styles (prose, logs, tables, inventory lines, notes), distractor keys, lookup phrasing and answer formats (`label`, `tag`, `boxed`, `json_object`, `json_array`). Long prompts remain 34,000–38,000+ characters with the target in the first 5% so tail truncation still removes it.

`llm-audit probe-coverage` measures greedy n-gram shingle coverage offline. Varying surface templates eliminates trivial single-regex fingerprints, but it does not guarantee immunity against an adaptive classifier or semantic probe detector. `varied-v1` has not yet been benchmarked in a new hosted study; the historical 2026-11-14 study used `classic`.

## Single-audit calibration and testing

For each family, collect an independent reference sample with `k` failures out of `m`. Compute a one-sided Clopper–Pearson upper confidence bound at error probability 0.001 and add a tolerance of 0.02, capped at one. This produces the tested failure ceiling `q`.

For an audit look with `x` failures in `n` requests, the p value is `P[Binomial(n, q) >= x]`.

| Short requests collected | Rejection budget |
|---:|---:|
| 8 | 0.0002 |
| 16 | 0.0003 |
| 32 | 0.0005 |
| 64 | 0.0030 |

Stop at the first rejected look. If the short family does not reject, test the long family once with budget 0.004. Its sample count is the smallest integer from 3 through 32 for which `q ** n <= 0.004`, chosen only from independent reference data before the audit. If no such count exists, profile preparation fails and retains the calibration records.

The two calibration budgets total 0.002; the online budgets total 0.008. Their union bound is 0.01 **for one audit**, under independent calibration, the same task distribution and a stationary normal service. Individual per-audit alarms are not covered by a lifetime 1% guarantee across repeated audits. Bursty failures, deployment changes, adaptive routing and probe recognition can invalidate the operational assumptions.

## Repeated-audit sequential monitoring

For repeated audits sharing one prepared profile, `anytime_failure_rate_monitor_v1` maintains an anytime-valid changepoint mixture e-process across an unbounded sequence of audits:

- For each family with ceiling `q` in `(0, 1)`, form Bernoulli likelihood-ratio martingales for alternatives `p = q + f * (1 - q)` with `f in {0.05, 0.1, 0.2, 0.4, 0.7, 0.95}`.
- Average equally across alternatives and across the two families, and mix over audit start indices `k = 0, 1, 2, ...` with prior weights `w_0 = 1/2` and `w_k = 1 / (2k(k + 1))` for `k >= 1` (leaving unused future mass `1 / (2(a + 1))` equal to 1). Mixing over start indices prevents long normal runs from burying a later changepoint while remaining computable in constant time per observation.
- Raise `sequential_anomaly` the first time the combined e-value reaches `1 / 0.008 = 125`.

Whenever every candidate request's conditional failure probability given past observations stays at or below `q`, the combined process is a nonnegative supermartingale starting at 1. By Ville's inequality, the probability of ever raising `sequential_anomaly` across any number of audits and any stopping rule is at most `0.008`. Combined with the `0.002` calibration budget, the union bound is `0.01` over the lifetime of the monitor on that profile.

This lifetime bound applies to the monitor's `sequential_anomaly` decision only. It does not convert separate per-audit binomial alarms into a lifetime 1% bound, and it still depends on independent calibration, unique fresh audit seeds, and conditional failure rates staying at or below `q`.

The procedures combine established binomial testing, Clopper–Pearson bounds, e-processes / test martingales and error-budget allocation. They are not presented as a new statistical theory. [SciPy's binomial documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binom.html) and [beta-distribution documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.beta.html) describe the numerical primitives used.

## Controlled fault-injection proxy and studies

`llm-audit fault-proxy` runs a loopback OpenAI-compatible `/chat/completions` proxy that injects seeded, logged faults (`normal`, `swap`, `mix`, `drop_prefix`, `tail_truncate`, `cap_tokens`, `probe_evade`) so this tool and external detectors (such as KBF or relaycheck) can be evaluated under identical fault conditions. `llm-audit plan-study`, `run-study` and `verify-study` freeze randomized multi-condition schedules (for example 30 repeats per condition), record every proxy fault event, compute exact two-sided 95% Clopper–Pearson intervals and API-error sensitivity counts, attach per-condition sequential monitors, and allow complete offline replay.

Controlled fault injections measure detector behavior on synthetic interventions; they are not evidence of provider misconduct.

## Outcomes

| Status | Meaning |
|---|---|
| `delivery_anomaly` | A single-audit planned look crossed its rejection threshold. The cause is not inferred. |
| `not_detected_within_budget` | No planned look rejected in a single audit. This is not a certification of equivalence or model identity. |
| `not_run_after_alarm` | The later family was skipped because the earlier family already rejected. |
| `sequential_anomaly` | The anytime-valid monitor e-value crossed `125` across appended audits on one profile. |
| `not_detected_so_far` | The monitor e-value has not crossed `125` across appended audits. Not a certification of correctness or identity. |
| No completed `report.json` | The run is incomplete and cannot be verified as a completed audit. |

An output cap is part of the tested service configuration. A model that needs a longer answer may fail this measurement despite being capable of solving the task. API errors measure delivery availability as well as answer quality. Both the historical study and `run-study` therefore also recompute alarms with recorded API errors treated as correct answers; that sensitivity calculation does not add missing observations or create a separate capability experiment.

## Evidence and integrity

Each live run stores the frozen task plan, prompt hashes, expected answers, responses, usage and decisions. A prepared profile records source hashes and calibration statistics. `replay` checks the plan, regenerates tasks, independently solves them, rescores observations and reproduces the stopping decision without an API request. `monitor-status` and `verify-study` likewise verify saved ledgers and study summaries offline.

These checks detect inconsistent artifacts relative to the saved evidence. Local hashes do not establish a provider's identity, prove that a reference is official, or prevent an author from rewriting all artifacts together.
