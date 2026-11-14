# Study export

This directory contains synthetic tasks with actual hosted-model responses from the 2026-11-14 controlled study. It contains no customer prompts. The export removes endpoint URLs, local paths, infrastructure configuration, request identifiers, timing and provider error-detail strings.

| File | Contents |
|---|---|
| `protocol.json` | Task settings, reference seed, audit schedule, controlled faults and baseline revisions/settings. |
| `observations.jsonl` | 576 reference observations and 1,264 candidate observations, with answer text, scores, usage, normalized error categories and task identifiers. |
| `audits.json` | 22 candidate decisions, look statistics and costs. |
| `summary.json` | All three methods' aggregate results, costs and native status counts. |
| `provenance.json` | Original artifact digests, export scope and limits of public verification. |
| `sha256.json` | Integrity digests for the five data files. These are not a provider attestation. |

From the repository root:

```sh
llm-audit verify-benchmark data/study-2026-11-14
```

This regenerates the included prompts, independently solves them, rescores all observations, recomputes reference ceilings and candidate stopping decisions, and checks candidate aggregates and API-error sensitivity.

The original experiment also replayed native KBF and relaycheck decisions. Their raw records are absent from this public export, so this command does **not** independently validate those native decisions or the original gateway's fault execution. The aggregate values and provenance digests preserve that distinction.

The published [study report](../../docs/study-2026-11-14.md) describes the observed results and their limitations.
