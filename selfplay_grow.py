#!/usr/bin/env python3
"""
Unattended self-play that keeps growing ext_global.json.

Each game starts from the end of a random opening (openings.json) and Lankeshwara
plays against itself for N plies. Moves are drawn from the top-3 candidates and
branches that are NOT yet in the cache are strongly preferred, so every game adds
new positions instead of repeating the main line. Positions are analysed once and
stored (top-3 candidates within 40 cp), exactly the format the trainer reads.

Leave it running (default 8 hours):
    python selfplay_grow.py --engine Lankeshwara-avx2.exe --hours 8 --workers 6
Stop early: press Ctrl+C, or create a file named STOP.txt next to this script.
Resumable: run the same command again. Close the trainer app while this runs.
On Windows the PC is kept awake while it runs (set "when I close the lid" to
"Do nothing" in Power options if you use a laptop).
"""
import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import time
from multiprocessing import util
from pathlib import Path

import chess
import chess.engine

from prebuild_all import key, leaf_tasks, save

W = {}


def init(engine_path, hash_mb, secs, plies, base):
    eng = chess.engine.SimpleEngine.popen_uci(engine_path)
    eng.configure({"Hash": hash_mb, "Threads": 1})
    util.Finalize(None, eng.quit, exitpriority=10)
    W.update(engine=eng, secs=secs, plies=plies, base=base, mine={})


def candidates(b):
    infos = W["engine"].analyse(b, chess.engine.Limit(time=W["secs"]), multipv=3)
    out = []
    for i in infos:
        if "pv" not in i:
            continue
        u = i["pv"][0].uci()
        if all(u != x[0] for x in out):
            out.append([u, i["score"].pov(b.turn).score(mate_score=10000)])
    return [x for x in out if x[1] >= out[0][1] - 40] if out else []


def game(task):
    moves, seed = task
    rng = random.Random(seed)
    b = chess.Board()
    for u in moves:
        b.push_uci(u)
    new = {}
    for _ in range(W["plies"]):
        if b.is_game_over():
            break
        k = key(b)
        c = W["base"].get(k) or W["mine"].get(k)
        if not c:
            c = candidates(b)
            W["mine"][k] = new[k] = c
        if not c:
            break
        uniq = [x[0] for x in c]
        weights = []
        for u in uniq:  # prefer branches nobody has explored yet
            b.push_uci(u)
            known = key(b) in W["base"] or key(b) in W["mine"]
            b.pop()
            weights.append(0.12 if known else 1.0)
        b.push_uci(rng.choices(uniq, weights)[0])
    return new


def keep_awake(on):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def append_log(path, message):
    with path.open("a", encoding="utf-8") as f:
        f.write(message + "\n")


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--openings", default=str(here / "openings.json"))
    ap.add_argument("--out", default=str(here / "ext_global.json"))
    ap.add_argument("--time", type=float, default=0.2, help="seconds per new position")
    ap.add_argument("--plies", type=int, default=80, help="plies per game after the opening")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--hash", type=int, default=64)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--save-every", type=int, default=30, help="games between saves")
    args = ap.parse_args()

    lib = json.loads(Path(args.openings).read_text(encoding="utf-8"))
    leaves = leaf_tasks(lib)
    out = Path(args.out)
    cache = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    start_size, t0 = len(cache), time.time()
    deadline = t0 + args.hours * 3600
    stop_file = here / "STOP.txt"
    log = here / "selfplay_log.txt"
    rng = random.Random()
    print(f"{len(leaves)} openings | {start_size} cached positions | {args.workers} workers | "
          f"{args.hours} h. Ctrl+C or STOP.txt to stop.")
    keep_awake(True)
    pool = mp.Pool(args.workers, init, (args.engine, args.hash, args.time, args.plies, cache))
    pending, games = [], 0

    def submit():
        pending.append(pool.apply_async(game, ((rng.choice(leaves), rng.getrandbits(32)),)))

    try:
        for _ in range(args.workers * 2):
            submit()
        while pending:
            for r in pending[:]:
                if not r.ready():
                    continue
                pending.remove(r)
                try:
                    cache.update(r.get())
                except Exception as ex:  # one bad game must not end an overnight run
                    append_log(log, f"game error: {ex}")
                games += 1
                if time.time() < deadline and not stop_file.exists():
                    submit()
                if games % args.save_every == 0:
                    save(out, cache)
                if games % 10 == 0:
                    msg = (f"{games} games  +{len(cache) - start_size} new  {len(cache)} total  "
                           f"elapsed {(time.time() - t0) / 60:.0f} min")
                    print("\r" + msg + "   ", end="", flush=True)
                    append_log(log, msg)
            time.sleep(0.5)
        pool.close()
        pool.join()
    except KeyboardInterrupt:
        print("\nInterrupted; saving.")
        pool.terminate()
    finally:
        save(out, cache)
        keep_awake(False)
    print(f"\nDone: {games} games, +{len(cache) - start_size} positions, {len(cache)} total -> {out}")


if __name__ == "__main__":
    mp.freeze_support()
    main()
