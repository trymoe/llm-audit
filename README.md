# TryMoe LLM Audit

A research-stage CLI for detecting changes in **exact-answer delivery** through chat-completion APIs. It calibrates a normal reference, tests fresh synthetic tasks with a fixed response budget, supports repeated-audit sequential monitoring, includes a reproducible fault-injection proxy, and saves evidence that can be replayed offline.

[简体中文](README.zh-CN.md) · [Method](docs/method.md) · [Configuration](docs/configuration.md) · [Study results](docs/study-2026-11-14.md) · [MIT license](LICENSE)

The tool measures delivery on its specified tasks. It does not authenticate model weights, establish hidden reasoning effort, or certify a provider. An alarm can reflect answer errors, output truncation, or API failures. A non-alarm means the configured test budget did not detect an anomaly.

## Try it without an API key

Requires Python 3.12 or newer. From a source checkout:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
llm-audit verify-benchmark data/study-2026-11-14
llm-audit probe-coverage --probe-set varied-v1 --family short --count 256
```

These commands make no API requests. `verify-benchmark` regenerates synthetic tasks, rescores 1,840 reference/candidate observations, and replays 22 candidate audits from the included export. KBF and relaycheck aggregates are included for context; their native results cannot be independently replayed from this export. `probe-coverage` compares greedy n-gram signature coverage between `classic` and `varied-v1` probe sets.

The package currently installs from source. No package-registry release is assumed.

## Audit and monitor an endpoint

Edit copies of [reference.json](examples/reference.json) and [candidate.json](examples/candidate.json) with your endpoint URLs and requested model identifiers. Set `"probe_set": "varied-v1"` in the reference configuration to use multi-template English/Chinese prompts and varied answer formats (`classic` remains the default for compatibility). Supply credentials through the named environment variables, `AUDIT_REFERENCE_KEY` and `AUDIT_CANDIDATE_KEY`.

```sh
llm-audit calibrate examples/reference.json runs/reference-01
llm-audit audit examples/candidate.json runs/audit-01 --profile runs/reference-01/audit-profile.json
llm-audit replay runs/audit-01
```

For repeated audits against the same prepared profile, use the anytime-valid sequential monitor ledger, which maintains a lifetime 1% false-alarm bound for its `sequential_anomaly` decision across arbitrary stopping times and includes a changepoint start-time mixture for delayed degradation:

```sh
llm-audit monitor-init runs/reference-01/audit-profile.json runs/monitor-01
llm-audit monitor-add runs/monitor-01 runs/audit-01
llm-audit monitor-status runs/monitor-01
```

Calibration makes **576 requests by default**: 512 short tasks and 64 long tasks. A complete audit uses 64 short requests and 3–32 long requests, with earlier stopping at predefined checkpoints. Long prompts contain about 34,000–38,000 characters. These calls can incur API charges; `max_requests` bounds attempts, not money or total input tokens.

Use a fresh integer seed for each audit. Keep output parameters and `probe_set` fixed after calibration. The default parameters are `max_tokens=256` and `temperature=0`; provider-specific reasoning controls require explicit configuration before calibration. The included historical study explicitly disabled thinking through its upstream's extension.

The CLI requires a new output directory and does not automatically retry failed requests. If a run is interrupted, keep its records and use a new run directory and seed. Partial records do not produce a verified completed audit. See [configuration and output semantics](docs/configuration.md).

## Reproducible fault-injection proxy and controlled studies

To benchmark this tool or external OpenAI-compatible detectors (such as KBF or relaycheck) under identical seeded faults—including `swap`, `mix`, `drop_prefix`, `tail_truncate`, `cap_tokens`, and regex-based `probe_evade`—run the loopback fault proxy using a copy of [fault-proxy.json](examples/fault-proxy.json):

```sh
llm-audit fault-proxy examples/fault-proxy.json
```

To freeze, run, and offline-verify a randomized larger-sample controlled study (for example 30 repeats per condition with exact 95% Clopper–Pearson intervals, API-error sensitivity checks, and per-condition sequential monitors), edit a copy of [study-30x.json](examples/study-30x.json):

```sh
llm-audit plan-study examples/study-30x.json runs/study-plan.json
llm-audit run-study examples/study-30x.json runs/study-01
llm-audit verify-study runs/study-01
```

## What the current evidence shows

The 2026-11-14 study used real responses obtained through Tuzi with **controlled fault injection** and `classic` probes. It did not discover provider misconduct. Requested model identifiers were not independently authenticated. `varied-v1`, sequential monitoring, and the 30-repeat study runner have not yet received a new hosted benchmark.

| Condition | This method | KBF | relaycheck |
|---|---:|---:|---:|
| Full identifier substitution | 3/3 | 3/3 | 3/3 |
| 20% request substitution | 2/3 | 2/3 | 0/3 |
| 20% input-prefix deletion | 3/3* | 0/3 | 0/3 |
| Retain only the final 32,000 characters | 3/3 | Not covered | 3/3 |
| Normal-control strict alarms | 0/10 | 0/10 | 0/10 |

*Only 1/3 prefix-deletion alarms remains when recorded API errors are treated as successful answers. This is a conservative post-hoc sensitivity check on collected prefixes, not a new capability experiment.*

Full substitution took 8 online requests with this method, 38 with KBF, and 189 with relaycheck. The signal came from responses exhausting the 256-token output budget. Normal audits used 68, 38.4, and 189 requests on average; this method's reference preparation consumed 576 requests and 634,396 reported tokens. It has not established a general accuracy or total-cost advantage.

Each fault condition has only three audits. The native hypotheses and thresholds differ. relaycheck used 23 compatible probes with 8 audit samples each, rather than its default 24 samples, and produced warnings in 5/10 normal controls. Context lengths also differ. Read the [complete comparison and limits](docs/study-2026-11-14.md) before interpreting the table.

## Development

```sh
python -m unittest discover -s tests -v
python scripts/check_repository.py
python -m build
python scripts/smoke_wheel.py
```

Tests use local synthetic HTTP fixtures and exported observations; no paid model calls are needed. CI is configured for Python 3.12 and 3.14. See [contributing](CONTRIBUTING.md) and [third-party notices](docs/third-party-notices.md).
