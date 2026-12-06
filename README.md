# Lankeshwara Repertoire Trainer

A Windows desktop chess opening trainer. It loads a repertoire from PGN or the bundled opening library, drills the user's moves, and can use a UCI chess engine to analyze deviations and continue play beyond the repertoire.

## Requirements

- Python 3.10 or newer (the current project environment uses Python 3.11).
- `python-chess` and `PySide6` for the desktop app.
- A UCI-compatible chess engine executable for Train and Play modes and live analysis. The repository currently includes `Lankeshwara-avx2.exe`.
- `pyinstaller` only when building the Windows executable.

Install and launch from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe lankeshwara_reps.py
```

In the app, choose **File > Select UCI Engine** and load a PGN with **File > Load Repertoire**. The last selected engine and PGN paths are remembered through Qt `QSettings`. The app can also download its opening library from the Lichess chess-openings repository; that operation needs an internet connection.

The command-line trainer is available separately:

```powershell
.\.venv\Scripts\python.exe opening_trainer.py --rep .\contoh_repertoar.pgn --color white --engine .\Lankeshwara-avx2.exe
```

Omit `--engine` for repertoire-only practice. Run `python opening_trainer.py --help` for options.

## Training modes

- **Train** walks a repertoire line and asks the user to play their moves. Strict mode requires a book move; Flexible mode can accept an engine-approved alternative. The GUI needs an engine for this mode.
- **Explore** browses moves and branches without scoring answers. Engine analysis can extend play past the book.
- **Play** plays a normal game against the selected engine.

The command-line trainer provides a simpler spaced-repetition drill. Progress is tracked per chess position, so transpositions share progress.

## Project map

| Path | Purpose |
| --- | --- |
| `lankeshwara_reps.py` | PySide6 desktop GUI: board rendering, modes, navigation, engine integration, and cache handling. |
| `opening_trainer.py` | Shared chess/repertoire helpers and command-line drill, including PGN loading and spaced-repetition progress. |
| `prebuild_all.py` | Multiprocess engine analysis of repertoire leaf lines; writes continuation candidates to the global cache. |
| `selfplay_grow.py` | Multiprocess self-play that explores and adds more positions to that cache. |
| `openings.json` | Named opening library. Each entry contains an ECO code, a name, and a list of UCI moves. |
| `progress/` | Progress files created for openings selected from the built-in library. |
| `contoh_repertoar.pgn` | Small sample repertoire for trying the app and CLI. |
| `build_exe.bat`, `LankeshwaraReps.spec` | PyInstaller packaging inputs. |

See [`docs/architecture.md`](docs/architecture.md) for component boundaries, data formats, and operational details. See [`AGENTS.md`](AGENTS.md) for guidance for AI coding agents and orchestrators.

## Build the Windows app

Run:

```powershell
.\build_exe.bat
```

The script creates a local `.venv`, installs pinned dependencies, and creates `dist/LankeshwaraReps.exe`. It copies `openings.json` and the sample PGN beside the executable. Select the UCI engine separately in the app.

## Build the engine continuation cache

Close the GUI while either cache-generation job is running. Both the app and generators write `ext_global.json`; running them together can overwrite updates.

Analyze book leaf lines:

```powershell
.\.venv\Scripts\python.exe prebuild_all.py --engine .\Lankeshwara-avx2.exe --limit 20
.\.venv\Scripts\python.exe prebuild_all.py --engine .\Lankeshwara-avx2.exe --time 0.1 --workers 4
```

Grow the cache through self-play:

```powershell
.\.venv\Scripts\python.exe selfplay_grow.py --engine .\Lankeshwara-avx2.exe --hours 8 --workers 6
```

Both commands resume from the existing cache file. `selfplay_grow.py` can be stopped with Ctrl+C or a `STOP.txt` file beside the script. See each script's `--help` output for worker, analysis-time, and output-path options.

## Data and generated files

- A repertoire PGN becomes an in-memory map from a position key (`python-chess` EPD, excluding move counters) to its legal repertoire moves.
- A PGN's progress file is saved beside it as `<name>.progress.json`. Library-selected openings save progress under `progress/`.
- `ext_global.json` is a shared position cache. Each key maps to candidate `[uci_move, centipawn_score]` pairs; scores are from the side-to-move perspective. The app and both generators use this same file.
- Progress and cache writes use a temporary file followed by a replace. Keep backups of data you care about before manual edits or long generation jobs.

`ext_global.backup.json`, when present locally, is an ignored backup artifact. The app uses `ext_global.json` as its active cache.

## Development checks

Install the pinned development tools and run the regression suite and linter:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\ruff check .
```

## Troubleshooting

- If the app starts without an engine, use **File > Select UCI Engine** and select a compatible engine executable.
- If the opening library is missing or unreadable, use **File > Download Opening Library** while online.
- GUI exceptions are appended to `error_log.txt` beside the application. Engine output and training events are shown in the GUI docks.
- The build script requires Python to be on `PATH` and a working pip installation.
