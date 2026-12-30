# Configuration and output

The CLI accepts JSON configuration files. Examples use reserved example URLs; replace them before a live run. The API must support non-streaming `/chat/completions`, text completions and the configured output-limit parameter.

## Endpoint fields

| Field | Meaning |
|---|---|
| `base_url` | API prefix such as `https://api.example.com/v1`. The CLI appends `/chat/completions`. |
| `model` | Requested model identifier. The tool does not authenticate its underlying weights. |
| `api_key_env` | Optional name of an environment variable holding a bearer credential. An unset named variable is an error. |
| `proxy_env` | Optional name of an environment variable holding an explicit HTTP proxy URL. |

HTTPS is required except for literal loopback addresses and `localhost`. URLs cannot embed credentials, query parameters or fragments. TLS verification is enabled, redirects are not followed, responses are capped at 2 MB, and automatic retries are disabled. Ambient proxy environment variables are not used unless named by `proxy_env`.

Credentials are read from the environment and are not stored in plans. Known credentials are redacted from response text and provider errors. Run artifacts can still contain endpoint metadata and provider-generated text; inspect them before sharing. The packaged benchmark is a separate selected-field export with no endpoint or infrastructure configuration.

## Reference configuration

Use `reference` for the endpoint, an integer `seed`, optional `probe_set` (`"classic"` or `"varied-v1"`, default `"classic"`), optional `bundle` from 1 to 16, and `calibration_counts` containing positive `short` and `long` counts. Defaults are 13 operations, 512 short and 64 long observations. Counts cannot exceed 10,000 per family.

`parameters` are sent with each request and saved in the profile. Set exactly one of `max_tokens` or `max_completion_tokens`, from 1 to 4,096. `model`, `messages`, `stream` and `n` cannot be overridden. Default parameters are `max_tokens=256` and `temperature=0`. Additional provider-supported controls, such as `thinking`, must be chosen before calibration. They are not portable guarantees about reasoning behavior.

`concurrency` defaults to 8 and must be from 1 to 32. `max_requests` defaults to 576 for calibration. Validation rejects a plan above the request cap before sending any request. The cap does not bound charges or total input tokens.

```sh
llm-audit calibrate reference.json runs/reference-01
```

This creates `plan.json`, `short.jsonl`, `long.jsonl`, the raw `profile.json`, and a prepared `audit-profile.json`. If reference quality is too poor for the allowed long-test sample count, preparation fails while preserving the completed calibration data.

To prepare a profile again without collecting new responses:

```sh
llm-audit prepare-profile runs/reference-01/profile.json runs/reference-01/another-audit-profile.json
```

To inspect greedy n-gram signature coverage of a probe set offline:

```sh
llm-audit probe-coverage --probe-set varied-v1 --family short --count 256
```

## Candidate configuration

Use `candidate` for the endpoint and a fresh integer `seed`. The seed must differ from calibration; also choose a different seed from earlier audits yourself. The CLI does not maintain a global seed registry outside a monitor ledger. `concurrency` defaults to 8 and `max_requests` to 96. A lower cap is accepted only if it covers the complete frozen schedule, even when an early stop might use fewer requests.

Candidate `parameters` and `probe_set` are taken from the profile. If supplied again in the candidate configuration, they must match exactly. Source changes invalidate old live-run profiles; create a fresh reference with the installed version.

```sh
llm-audit audit candidate.json runs/audit-01 --profile runs/reference-01/audit-profile.json
llm-audit replay runs/audit-01
```

The output contains a frozen `plan.json`, one JSONL file for each family actually run, and a completed `report.json`. Use a new output directory every time. There is no automatic resume or retry: after an interruption, inspect records and start a new run with a new seed. `replay` requires a complete report and the exact planned observation prefixes.

## Sequential monitoring

Initialize a ledger once for a prepared profile, then append each completed audit directory:

```sh
llm-audit monitor-init runs/reference-01/audit-profile.json runs/monitor-01
llm-audit monitor-add runs/monitor-01 runs/audit-01
llm-audit monitor-status runs/monitor-01
```

`monitor-add` replays the audit first, confirms it used the same profile and a fresh seed, appends only the binary outcomes and hashes to `entries.jsonl`, and outputs the updated e-value and alarm state (`not_detected_so_far` or `sequential_anomaly`). `monitor-status` validates the entire ledger offline without calling an API.

## Reproducible fault-injection proxy

Edit a copy of [fault-proxy.json](../examples/fault-proxy.json) and start the proxy:

```sh
llm-audit fault-proxy examples/fault-proxy.json
```

The proxy binds only to loopback addresses (`127.0.0.1`, `::1`, or `localhost`), requires HTTPS for remote upstreams, rejects streaming requests, logs every request and fault decision to `log_path` (recording prompt hashes rather than raw prompt text), and prints its summary on `SIGINT`/`SIGTERM`.

Supported `fault.kind` values:

| Kind | Parameters | Behavior |
|---|---|---|
| `normal` | — | Pass-through. |
| `swap` | `substitute_model`, optional `mask_response_model` (default `true`) | Replace `model` on all requests. |
| `mix` | `substitute_model`, `rate` in `(0, 1]`, optional `mask_response_model` | Replace `model` independently with probability `rate`. |
| `drop_prefix` | `rate`, optional `fraction` (`0.5`), optional `min_chars` (`200`) | Drop the leading fraction of longer user messages with probability `rate`. |
| `tail_truncate` | `keep_chars` | Keep only the final `keep_chars` characters of longer user messages. |
| `cap_tokens` | `max_tokens` | Cap `max_tokens` or `max_completion_tokens` downward to `max_tokens`. |
| `probe_evade` | `patterns` (regex list), `fallback` (non-evade fault) | Pass through cleanly if user text matches any regex; otherwise apply `fallback`. |

## Controlled multi-condition studies

Edit a copy of [study-30x.json](../examples/study-30x.json) to configure a randomized study (for example 30 audits per condition) using the local fault proxy and per-condition sequential monitors:

```sh
llm-audit plan-study examples/study-30x.json runs/study-plan.json
llm-audit run-study examples/study-30x.json runs/study-01
llm-audit verify-study runs/study-01
```

`plan-study` works offline without an API key and prints the worst-case request budget (`max_total_requests` can be set in the configuration to enforce an upfront bound). `run-study` also accepts `--profile <audit-profile.json>` to reuse a compatible calibrated profile. `verify-study` replays every trial and every monitor ledger offline.

## Costs, failures and exit codes

`requests` counts attempted calls, including failures. Input, output and total tokens are provider-reported values; `missing_usage` counts responses without a full usage record. Missing usage does not mean a free request. No currency estimate is produced.

Common error categories are `http_<status>`, `transport_result_unknown`, `invalid_json_response`, `invalid_completion_response` and `response_too_large`. Unknown transport outcomes are recorded without retrying because the upstream may already have processed the request. Error detail is diagnostic and is not used to infer a hidden cause.

Successful commands, including completed audits or monitors that alarm, exit with code 0. Read the JSON `alarm`/`status` fields for the result. Configuration errors, invalid artifacts and operational command failures exit with code 2. Unexpected programming errors may produce a traceback.

## 配置要点

参考端使用 `reference`，待测端使用 `candidate`；密钥通过 `api_key_env` 指定的环境变量提供。可选 `probe_set` 支持 `classic`（默认）与 `varied-v1`（多模板中英文与多格式探针），校准后固定。首次校准默认 576 次调用，完整单轮审计最多 96 次调用；请求上限不等于费用上限。所有输出目录必须是新目录。

每轮使用新种子，输出参数在参考校准后固定。单轮审计只检查待测种子与参考种子不同；多轮持续巡检可使用 `monitor-init`、`monitor-add`、`monitor-status` 记录独立种子并在整个监控周期内维持 1% 的序贯误报预算。只有本地回环测试端点和故障注入代理允许 HTTP，远程端点必须使用 HTTPS。

开源故障注入代理（`fault-proxy`）仅监听回环地址并记录每条请求的故障决策日志，可供本工具及第三方检测器在相同故障条件下横向评测；`plan-study`、`run-study` 与 `verify-study` 用于冻结随机化大样本实验计划、运行受控故障研究并离线复核。

接口失败保留为交付失败，不自动重试；中断的运行保留数据，以新目录、新种子开始新一轮。`replay`、`monitor-status` 与 `verify-study` 只接受完整且未被篡改的记录。退出码 0 表示命令成功完成，包括“检测到异常”；实际判断读取 JSON 的 `alarm` 与 `status`。配置、数据校验或操作错误使用退出码 2。
