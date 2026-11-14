# Method and interpretation

The measurement unit is a request. A response succeeds only if the fixed scorer extracts the expected answer and no API error is recorded. Transport errors and output limits are retained; they are not silently dropped or retried.

The short generator creates a sequence of 13 arithmetic operations by default. The long generator places a random key-value pair near the beginning of about 36,000 characters of filler and asks for that value. These narrow task distributions do not represent general intelligence or all production workloads.

## Calibration and testing

For each family, collect an independent reference sample with `k` failures out of `m`. Compute a one-sided Clopper–Pearson upper confidence bound at error probability 0.001 and add a tolerance of 0.02, capped at one. This produces the tested failure ceiling `q`.

For an audit look with `x` failures in `n` requests, the p value is `P[Binomial(n, q) >= x]`.

| Short requests collected | Rejection budget |
|---:|---:|
| 8 | 0.0002 |
| 16 | 0.0003 |
| 32 | 0.0005 |
| 64 | 0.0030 |

Stop at the first rejected look. If the short family does not reject, test the long family once with budget 0.004. Its sample count is the smallest integer from 3 through 32 for which `q ** n <= 0.004`, chosen only from independent reference data before the audit. If no such count exists, profile preparation fails and retains the calibration records.

The two calibration budgets total 0.002; the online budgets total 0.008. Their union bound is 0.01 **for one audit**, under independent calibration, the same task distribution and a stationary normal service. Repeated audits are not covered by a lifetime 1% guarantee. Bursty failures, deployment changes, adaptive routing and probe recognition can invalidate the operational assumptions.

The procedure combines established binomial testing, Clopper–Pearson bounds and error-budget allocation. It is not presented as a new statistical theory. [SciPy's binomial documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binom.html) and [beta-distribution documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.beta.html) describe the numerical primitives used.

## Outcomes

| Status | Meaning |
|---|---|
| `delivery_anomaly` | A planned look crossed its rejection threshold. The cause is not inferred. |
| `not_detected_within_budget` | No planned look rejected. This is not a certification of equivalence or model identity. |
| `not_run_after_alarm` | The later family was skipped because the earlier family already rejected. |
| No completed `report.json` | The run is incomplete and cannot be verified as a completed audit. |

An output cap is part of the tested service configuration. A model that needs a longer answer may fail this measurement despite being capable of solving the task. API errors measure delivery availability as well as answer quality. The historical study therefore also recomputes alarms with recorded API errors treated as correct answers; that sensitivity calculation does not add missing observations or create a separate capability experiment.

## Evidence and integrity

Each live run stores the frozen task plan, prompt hashes, expected answers, responses, usage and decisions. A prepared profile records source hashes and calibration statistics. `replay` checks the plan, regenerates tasks, independently solves them, rescores observations and reproduces the stopping decision without an API request.

These checks detect inconsistent artifacts relative to the saved evidence. Local hashes do not establish a provider's identity, prove that a reference is official, or prevent an author from rewriting all artifacts together.
