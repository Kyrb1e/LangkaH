#!/usr/bin/env python3
"""
Pre-build engine extensions for ALL openings in openings.json.

For every leaf opening (one that is not a prefix of another), Lankeshwara
plays the best line for N plies beyond the book. Every analyzed position
(top-3 candidates within 40 cp) is stored in ext_global.json, which the
trainer app reads. Resumable: run the same command again after Ctrl+C.
Close the trainer app while this runs (both write ext_global.json).

Test first:
    python prebuild_all.py --engine Lankeshwara-avx2.exe --limit 20
Full run:
    python prebuild_all.py --engine Lankeshwara-avx2.exe --time 0.1 --workers 4
"""
import argparse
import json
import multiprocessing as mp
import os
import time
from multiprocessing import util
from pathlib import Path

import chess
import chess.engine

W = {}


def key(b):
    return b.epd()


def init(engine_path, hash_mb, secs, plies, base):
    eng = chess.engine.SimpleEngine.popen_uci(engine_path)
    eng.configure({"Hash": hash_mb, "Threads": 1})
    util.Finalize(None, eng.quit, exitpriority=10)
    W.update(engine=eng, secs=secs, plies=plies, base=base, mine={})


def walk(moves):
    eng, secs = W["engine"], W["secs"]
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
            infos = eng.analyse(b, chess.engine.Limit(time=secs), multipv=3)
            sc = [[i["pv"][0].uci(), i["score"].pov(b.turn).score(mate_score=10000)]
                  for i in infos if "pv" in i]
            c = [x for x in sc if x[1] >= sc[0][1] - 40] if sc else []
            W["mine"][k] = new[k] = c
        if not c:
            break
        b.push_uci(c[0][0])
    return new


def leaf_tasks(lib):
    prefixes = set()
    for e in lib:
        m = e["moves"]
        for i in range(1, len(m)):
            prefixes.add(tuple(m[:i]))
    seen, tasks = set(), []
    for e in lib:
        m = e["moves"]
        if not m or tuple(m) in prefixes:
            continue
        b = chess.Board()
        for u in m:
            b.push_uci(u)
        if key(b) not in seen:
            seen.add(key(b))
            tasks.append(m)
    return tasks


def save(path, cache):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--openings", default=str(here / "openings.json"))
    ap.add_argument("--out", default=str(here / "ext_global.json"))
    ap.add_argument("--time", type=float, default=0.1, help="seconds per position")
    ap.add_argument("--plies", type=int, default=80)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--hash", type=int, default=64)
    ap.add_argument("--limit", type=int, default=0, help="only first N lines (test)")
    args = ap.parse_args()

    lib = json.loads(Path(args.openings).read_text(encoding="utf-8"))
    tasks = leaf_tasks(lib)
    if args.limit:
        tasks = tasks[:args.limit]
    out = Path(args.out)
    cache = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    print(f"{len(tasks)} leaf lines | {len(cache)} cached positions | {args.workers} workers")

    t0, done = time.time(), 0
    pool = mp.Pool(args.workers, init, (args.engine, args.hash, args.time, args.plies, cache))
    try:
        for new in pool.imap_unordered(walk, tasks, chunksize=1):
            cache.update(new)
            done += 1
            if done % 25 == 0 or done == len(tasks):
                el = time.time() - t0
                eta = el / done * (len(tasks) - done)
                print(f"\r{done}/{len(tasks)} lines  {len(cache)} positions  "
                      f"elapsed {el/60:.1f} min  ETA {eta/60:.1f} min   ", end="", flush=True)
            if done % 200 == 0:
                save(out, cache)
        pool.close()
        pool.join()
    except KeyboardInterrupt:
        print("\nInterrupted; saving progress (run the same command to resume).")
        pool.terminate()
    save(out, cache)
    print(f"\nSaved {len(cache)} positions to {out}")


if __name__ == "__main__":
    mp.freeze_support()
    main()
