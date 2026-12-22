# AGENTS.md — MipCode

Guidance for Gemini and Codex agents working in `D:/Projects/mipcode`.

## Architecture & Core Invariants
- Zero-dependency core under `src/mipdelta/` (stdlib AST, deterministic static checks, pure `urllib` for optional `--review` via `GEMINI_API_KEY`/`GOOGLE_API_KEY` or `OPENAI_API_KEY`).
- Agent lifecycle hooks use `--hook agent-post-edit` and `--hook agent-stop` with `MIPDELTA_PROJECT_DIR` (or `AGENT_PROJECT_DIR`).
- Keep `src/mipdelta/` free of optional runtime imports unless guarded behind explicit CLI/extra flags (`[api]`, `[ast]`, `[auth-evidence]`).
- Preserve the two-sided Golden Corpus in `tests/test_fixit_precision_loop.py` (`40/40` Must-Fire, `0/55` Must-Not-Fire).

## Verification
```powershell
$env:PYTHONPATH = "D:\Projects\mipcode\src"
pytest -q tests experiments\prereq_read_airlock\test_prereq_read.py
git diff --check
```

## Boundaries
- Never publish to PyPI or deploy `coherion.net` without explicit operator approval.
- Never force-push `main`.
- Preserve historical benchmark result records under `results/` and `experiments/sherlock_recall/`.
