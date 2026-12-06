# Instructions for AI coding agents

## Project summary

This is a Windows chess repertoire trainer. The desktop application is `lankeshwara_reps.py`; shared chess, PGN, and spaced-repetition logic is in `opening_trainer.py`. The cache builders are `prebuild_all.py` and `selfplay_grow.py`. Read [`docs/architecture.md`](docs/architecture.md) before making changes that affect data flow, storage, or engine behavior.

## Working conventions

- Keep GUI-specific code in `lankeshwara_reps.py` and reusable repertoire/SRS behavior in `opening_trainer.py`.
- Preserve the existing JSON formats unless a migration is part of the requested change. Position keys use `chess.Board.epd()`; move lists use UCI strings.
- Treat `ext_global.json` as shared mutable user data. Do not regenerate, truncate, or replace it as a side effect of unrelated work. The two generator scripts and the GUI can write to this path.
- Do not modify large opening, progress, backup, log, or binary artifacts unless the task specifically requires it. Inspect `git status` before and after edits.
- Keep engine work off the Qt GUI thread. Ensure engine processes and worker threads are shut down through the existing lifecycle.
- Keep paths compatible with both script execution and PyInstaller's frozen executable behavior (`HERE` in `lankeshwara_reps.py`).
- Keep documentation and commands aligned with the current scripts. The GUI's **Train** mode requires both a repertoire and UCI engine; Explore and Play use different paths.

## Validation

Use checks appropriate to the change. For Python-only edits, a syntax check can be run with:

```powershell
python -m py_compile lankeshwara_reps.py opening_trainer.py prebuild_all.py selfplay_grow.py
```

Do not launch long cache-generation jobs as a validation step. They consume substantial CPU and mutate `ext_global.json`. Avoid running the GUI or engine unless the task asks for runtime verification.

## Documentation map

- [`README.md`](README.md): setup, user workflows, packaging, and script usage.
- [`docs/architecture.md`](docs/architecture.md): module boundaries, runtime flows, data formats, and operational cautions.
