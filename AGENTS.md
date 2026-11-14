# Project instructions

This repository contains a standalone research-stage API delivery auditor. Keep runtime code independent of deployment infrastructure and organization-private configuration.

Use `python -m unittest discover -s tests -v`, `llm-audit verify-benchmark data/study-2026-11-14`, and `python scripts/check_repository.py` for local validation. Use `python -m build` and `python scripts/smoke_wheel.py` for packaging changes. These checks do not require a live API key.

Do not add explanatory code comments, block comments, docstrings or commented-out code. Put explanations in documentation and use clear names. Keep required execution/tool directives when needed.

Preserve fixed plans, original errors and statistical error budgets. A delivery anomaly does not prove lower intrinsic capability, model substitution or provider misconduct. A non-alarm does not certify correctness or identity. Keep English and Chinese claims consistent.

Treat generated run data as private until reviewed for sharing. Keep credentials, local filesystem paths, server configuration and customer prompts out of tracked files. Do not change the published study export in place to make results look better.
