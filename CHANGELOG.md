# Changelog

## 0.2.0 — 2026-12-30

- Multi-template English/Chinese `varied-v1` probe set with varied phrasing, filler styles and answer formats, plus offline `probe-coverage` analysis.
- Anytime-valid sequential monitor (`monitor-init`, `monitor-add`, `monitor-status`) using a changepoint start-time mixture e-process with a 1% lifetime monitor false-alarm budget per calibrated profile.
- Loopback reproducible fault-injection proxy (`fault-proxy`) supporting `normal`, `swap`, `mix`, `drop_prefix`, `tail_truncate`, `cap_tokens` and regex-based `probe_evade` with JSONL event logs.
- Randomized multi-condition controlled study planner, runner and offline verifier (`plan-study`, `run-study`, `verify-study`) with exact 95% Clopper–Pearson intervals, API-error sensitivity counts and a 30-repeat example configuration.

These additions extend the methodology and evaluation harness; they do not represent a new hosted-model efficacy study.

## 0.1.0 — prepared 2026-11-14

- Standalone package and `llm-audit` command for calibration, adaptive profile preparation, candidate audits and offline replay.
- Environment-based endpoint credentials, fixed output parameters, bounded request counts and no automatic retries.
- A selected-field study export containing 1,840 reference/candidate observations, 22 candidate audit reports and comparison aggregates.
- English and Chinese entry documentation, method assumptions, usage semantics, local HTTP tests and package verification.

This is packaging of a research method, not a new efficacy experiment. No registry publication is implied by this changelog.
