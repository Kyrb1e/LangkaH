# Architecture and data flows

## Runtime components

```text
PGN repertoire ──load_book()──> position → repertoire moves ──┐
                                                              ├──> GUI or CLI drill
progress JSON <────────────── Progress / spaced repetition ───┘

UCI engine ──> live analysis, judging, play, and cache generation
                                      │
                                      v
                              ext_global.json
```

The desktop entry point is `lankeshwara_reps.py`. Its `Main` window owns the current board, loaded book, progress object, engine process, and extension cache. `BoardWidget` handles board drawing and input; `EvalBar` displays evaluation; `Worker` runs long engine or download jobs on `QThread` so the UI stays responsive. Engine failures are caught by a wrapper that restarts the engine once and retries the operation.

`opening_trainer.py` is shared by the GUI and the terminal drill. It loads each PGN variation recursively and records each move under the position before that move. Since positions use `board.epd()`, move counters do not distinguish otherwise identical positions.

## GUI flow

The GUI can load an external PGN, select a named entry from the Lichess-derived opening library, or enter Explore mode. Training chooses opponent branches with weights informed by how many due user positions remain below each branch. A correct move advances spaced-repetition progress; an incorrect move lowers its box and schedules it again soon. Flexible mode compares the user's move with a book move using engine analysis and the configured centipawn tolerance.

When a position is outside the book, the GUI may analyze it with the engine and store candidate moves in `ext_global.json`. Explore and Play modes have distinct flows; Train requires both a loaded repertoire and an engine. Closing the app waits briefly for background workers, saves progress and dirty cache state, and quits the engine.

## Command-line jobs

`prebuild_all.py` finds opening lines that are not prefixes of longer entries, deduplicates leaf positions, then dispatches analysis tasks to a multiprocessing pool. For each position it stores up to three principal-variation first moves within 40 centipawns of the top candidate, then follows the top candidate for the configured number of plies.

`selfplay_grow.py` starts from random leaf lines. It analyzes uncached positions and samples from near-best candidates, favoring branches absent from the worker's known cache. It saves periodically and on interruption. Both jobs use one engine process per worker, configured with one engine thread each.

## Data formats

### `openings.json`

Top-level JSON array. Each item is shaped like:

```json
{"eco":"A00","name":"Example Opening","moves":["e2e4","e7e5"]}
```

The moves are UCI strings from the initial position. The GUI constructs a book from a selected entry and, optionally, entries whose moves share that prefix.

### Progress JSON

```json
{"session":3,"pos":{"<position EPD>":{"box":2,"due":7}}}
```

`session` increments at the start of a drill. Correct answers advance a position's box (up to 4) and set its next due session; incorrect answers reset it to box 0 and make it due next session. Progress files are per repertoire path or per selected library opening and side.

### Engine extension cache

`ext_global.json` is a JSON object keyed by position EPD. Each value is an array of `[uci_move, score_cp]` pairs. The score is from the position's side-to-move perspective. The GUI uses the moves to continue beyond the repertoire and the scores for evaluation display. The cache is shared across all openings.

## Files, state, and external dependencies

- `lankeshwara_reps.py` resolves runtime data from `HERE`: the directory containing the script, or the frozen executable when bundled.
- Qt `QSettings` stores last selected repertoire and engine paths under organization `Lankeshwara`, application `RepsTrainer`.
- External dependencies are `python-chess`, `PySide6`, and a UCI engine. `PyInstaller` is used only for packaging.
- The GUI downloads library data from the `lichess-org/chess-openings` GitHub repository for ECO groups A through E.
- Build and cache jobs target Windows in this repository; the scripts use multiprocessing and the engine executable is Windows-specific.

## Operational cautions

The GUI and cache-generation scripts share `ext_global.json`; do not run them concurrently against the same output. Use `--out` to direct a generator to a separate cache if needed. Preserve the existing cache before replacing or cleaning generated data. `build_exe.bat` creates a one-file GUI executable but does not bundle `openings.json` or the UCI engine.
