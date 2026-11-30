# Code Review Guidelines

Review diffs for real failures and excess complexity. Ignore style or formatting nits already enforced by `ruff`.

## Block On

- **Architecture layering**: Imports under `src/roller/` must flow downward across the 7 layers in [CONTRIBUTING.md](CONTRIBUTING.md) (`models/redaction/option_specs` → `execution/sandbox` → `wire/capture` → `harnesses` → `benches` → `actf/sft/hf/importer/viewer` → `collector/cli`).
- **Redaction & HF export** (`src/roller/hf_redaction.py`, `src/roller/redaction.py`, `src/roller/hf_dataset.py`):
  - Block leaks of collector credentials, tokens, endpoints, proxies, or internal hosts, and reject any inclusion of `runs/`.
  - Never strip benchmark task fixtures (intentional fake keys, test emails/IPs); fix redaction gaps in export rules, not ad-hoc scripts.
- **CLI, run-lock & `--resume`**:
  - Declare every new `roller collect` flag as an `OptionSpec` (mapped to YAML or in `COLLECT_ONLY_FLAGS`).
  - Put sample-affecting settings into `src/roller/run_lock.py` without changing existing runs' locks when unset; keep `--resume` compatible across patch releases.
- **Minimal code & honest docs**:
  - Flag defensive bloat, duplicated helpers, or redundant CI gates.
  - Commands in README/docs must work on the released version (or state git install pre-release); behaviour changes must note matching English/Chinese handbook and [CHANGELOG.md](CHANGELOG.md) updates.

## Human Approval Required

- `.github/workflows/`, `scripts/prebuilt_images.py`, `docker/`, `src/roller/hf_redaction.py`, `src/roller/redaction.py`, `src/roller/run_lock.py`, and all external-contributor PRs.

## Scope & Output Format

- Skip `unused/`, `assets/`, and `uv.lock`.
- Cite exact `path:line` (no guessed files), group findings by issue class, and tag `Important` vs `Pre-existing`.
- End with issue count (or explicit `No issues`) and unverified scope (e.g., real container/Harness runs).
