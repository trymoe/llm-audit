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

Use `reference` for the endpoint, an integer `seed`, optional `bundle` from 1 to 16, and `calibration_counts` containing positive `short` and `long` counts. Defaults are 13 operations, 512 short and 64 long observations. Counts cannot exceed 10,000 per family.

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

## Candidate configuration

Use `candidate` for the endpoint and a fresh integer `seed`. The seed must differ from calibration; also choose a different seed from earlier audits yourself. The CLI does not maintain a global seed registry. `concurrency` defaults to 8 and `max_requests` to 96. A lower cap is accepted only if it covers the complete frozen schedule, even when an early stop might use fewer requests.

Candidate parameters are taken from the profile. If supplied again in the candidate configuration, they must match exactly. Source changes invalidate old live-run profiles; create a fresh reference with the installed version.

```sh
llm-audit audit candidate.json runs/audit-01 --profile runs/reference-01/audit-profile.json
llm-audit replay runs/audit-01
```

The output contains a frozen `plan.json`, one JSONL file for each family actually run, and a completed `report.json`. Use a new output directory every time. There is no automatic resume or retry: after an interruption, inspect records and start a new run with a new seed. `replay` requires a complete report and the exact planned observation prefixes.

## Costs, failures and exit codes

`requests` counts attempted calls, including failures. Input, output and total tokens are provider-reported values; `missing_usage` counts responses without a full usage record. Missing usage does not mean a free request. No currency estimate is produced.

Common error categories are `http_<status>`, `transport_result_unknown`, `invalid_json_response`, `invalid_completion_response` and `response_too_large`. Unknown transport outcomes are recorded without retrying because the upstream may already have processed the request. Error detail is diagnostic and is not used to infer a hidden cause.

Successful commands, including completed audits that alarm, exit with code 0. Read the JSON `alarm`/`status` fields for the result. Configuration errors, invalid artifacts and operational command failures exit with code 2. Unexpected programming errors may produce a traceback.

## 配置要点

参考端使用 `reference`，待测端使用 `candidate`；密钥通过 `api_key_env` 指定的环境变量提供。首次校准默认 576 次调用，完整审计最多 96 次调用；请求上限不等于费用上限。所有输出目录必须是新目录。

每轮使用新种子，输出参数在参考校准后固定。程序只检查待测种子与参考种子不同，多轮之间的种子唯一性由使用者保证。代码或参考服务配置改变后重新校准。只有本地回环测试端点允许 HTTP，其他端点必须使用 HTTPS。

接口失败保留为交付失败，不自动重试；中断的运行保留数据，以新目录、新种子开始新一轮。`replay` 只接受完整记录。退出码 0 表示命令成功完成，包括“检测到异常”；实际判断读取 JSON 的 `alarm` 与 `status`。配置、数据校验或操作错误使用退出码 2。
