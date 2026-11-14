# Contributing

Install Python 3.12 or newer and work from a source checkout:

```sh
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
llm-audit verify-benchmark data/study-2026-11-14
python scripts/check_repository.py
python -m build
python scripts/smoke_wheel.py
```

These checks use synthetic loopback HTTP fixtures and saved observations. They do not need API credentials or live model requests.

For a bug report, include the package/Python versions, the command, the error category, and a minimal redacted configuration or synthetic reproduction. Do not attach credentials, customer prompts, full private response logs or internal endpoint details.

Changes to scoring, prompt generation, stopping rules or calibration require focused tests and a clear explanation of the affected statistical assumptions. Preserve failures and unsuccessful experiments. Do not tune a method on the same samples used to claim improved validation performance.

The published data export is immutable within a study directory. Corrections belong in a new versioned export with an explanation of what changed; regenerating a checksum alone is not validation. Native baseline aggregates must remain distinguishable from independently replayable observations.

Use clear names and place design explanations in project documentation. Do not add explanatory code comments, docstrings or commented-out code. Necessary executable/tool directives may remain. Keep the English and Chinese READMEs consistent in claims, defaults, limitations and next steps.
