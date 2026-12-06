#!/usr/bin/env python3
"""
Opening Trainer untuk Lankeshwara (engine UCI).

Pemakaian:
    pip install chess
    python opening_trainer.py --engine Lankeshwara-avx2.exe --rep najdorf.pgn --color white

Repertoar: file PGN (boleh banyak varian, boleh nested variation).
Progres SRS disimpan di <rep>.progress.json.
"""
import argparse
import json
import random
from pathlib import Path

import chess
import chess.engine
import chess.pgn

MAX_BOX = 4


def key(board: chess.Board) -> str:
    """Kunci posisi tanpa clock -> transposisi otomatis menyatu."""
    return board.epd()


# ---------------------------------------------------------------- repertoar
def add_tree(node, board, book):
    for child in node.variations:
        mv = child.move
        k = key(board)
        moves = book.setdefault(k, [])
        if mv not in moves:
            moves.append(mv)
        board.push(mv)
        add_tree(child, board, book)
        board.pop()


def load_book(path):
    book = {}
    with open(path, encoding="utf-8") as f:
        while True:
            game = chess.pgn.read_game(f)
            if game is None:
                break
            add_tree(game, game.board(), book)
    return book


# --------------------------------------------------------------------- SRS
class Progress:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"session": 0, "pos": {}}
        self.recovery_path = None
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if (not isinstance(data, dict) or not isinstance(data.get("session"), int)
                        or not isinstance(data.get("pos"), dict)):
                    raise ValueError("invalid progress structure")
                self.data = data
            except (ValueError, UnicodeDecodeError):
                self.recovery_path = self._preserve_corrupt_file()

    def _preserve_corrupt_file(self):
        backup = self.path.with_name(f"{self.path.name}.corrupt")
        suffix = 1
        while backup.exists():
            backup = self.path.with_name(f"{self.path.name}.corrupt.{suffix}")
            suffix += 1
        self.path.replace(backup)
        return backup

    @property
    def session(self):
        return self.data["session"]

    def new_session(self):
        self.data["session"] += 1

    def due(self, k):
        return self.data["pos"].get(k, {}).get("due", 0) <= self.session

    def right(self, k):
        p = self.data["pos"].setdefault(k, {"box": 0, "due": 0})
        p["box"] = min(p["box"] + 1, MAX_BOX)
        p["due"] = self.session + (1 << p["box"])  # 2,4,8,16 sesi

    def wrong(self, k):
        p = self.data["pos"].setdefault(k, {"box": 0, "due": 0})
        p["box"] = 0
        p["due"] = self.session + 1

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        tmp.replace(self.path)


def due_weight(board, book, prog, user_color, memo, depth=0):
    """Hitung berapa posisi user yang jatuh tempo di bawah node ini."""
    k = key(board)
    if k in memo:
        return memo[k]
    memo[k] = 0
    if depth > 60:
        return 0
    total = 0
    if board.turn == user_color and prog.due(k):
        total += 1
    for mv in book.get(k, []):
        board.push(mv)
        total += due_weight(board, book, prog, user_color, memo, depth + 1)
        board.pop()
    memo[k] = total
    return total


# ------------------------------------------------------------------ engine
def move_score(engine, board, move, color, secs):
    """Skor (cp, dari sudut pandang `color`) kalau `move` dimainkan."""
    info = engine.analyse(board, chess.engine.Limit(time=secs), root_moves=[move])
    return info["score"].pov(color).score(mate_score=10000)


def parse_move(board, text):
    for parser in (board.parse_san, board.parse_uci):
        try:
            return parser(text)
        except ValueError:
            continue
    return None


def show(board, color):
    print()
    print(board.transform(chess.flip_vertical).__str__() if color == chess.BLACK else board)
    print()


# ------------------------------------------------------------------- drill
def play_out(board, engine, user_color, n_moves, secs):
    print(f"\n-- Keluar dari buku. Engine bermain {n_moves} langkah lagi --")
    for _ in range(n_moves):
        if board.is_game_over():
            break
        if board.turn == user_color:
            show(board, user_color)
            mv = None
            while mv is None:
                t = input("Langkahmu (atau 'stop')? ").strip()
                if t == "stop":
                    return
                mv = parse_move(board, t)
                if mv is None:
                    print("Langkah ilegal.")
            board.push(mv)
        else:
            res = engine.play(board, chess.engine.Limit(time=secs))
            print("Engine:", board.san(res.move))
            board.push(res.move)


def drill(book, prog, engine, user_color, secs, playout):
    prog.new_session()
    board = chess.Board()
    mistakes = 0
    memo = {}

    while True:
        k = key(board)
        moves = book.get(k)
        if not moves:
            print("Garis selesai.")
            if engine and playout:
                play_out(board, engine, user_color, playout, secs)
            break

        # --- giliran lawan: pilih cabang, condong ke yang banyak jatuh tempo
        if board.turn != user_color:
            weights = []
            for mv in moves:
                board.push(mv)
                weights.append(1 + due_weight(board, book, prog, user_color, memo))
                board.pop()
            mv = random.choices(moves, weights)[0]
            print("Lawan:", board.san(mv))
            board.push(mv)
            continue

        # --- giliran kamu
        show(board, user_color)
        text = input("Langkahmu ('hint' / 'quit')? ").strip()
        if text == "quit":
            break
        if text == "hint":
            print("Langkah pertama:", board.san(moves[0])[0], "...")
            continue

        mv = parse_move(board, text)
        if mv is None:
            print("Langkah ilegal.")
            continue

        if mv in moves:
            print("Benar.")
            prog.right(k)
            board.push(mv)
        else:
            mistakes += 1
            prog.wrong(k)
            good = ", ".join(board.san(m) for m in moves)
            print(f"Salah. Repertoar: {good}")
            if engine:
                s_book = move_score(engine, board, moves[0], user_color, secs)
                s_user = move_score(engine, board, mv, user_color, secs)
                diff = (s_user - s_book) / 100
                print(f"Lankeshwara: langkahmu {s_user/100:+.2f}, buku {s_book/100:+.2f} "
                      f"(selisih {diff:+.2f})")
                if diff > -0.15:
                    print("(Langkahmu cukup oke secara engine, tapi bukan bagian repertoar.)")
            board.push(moves[0])
            print("Dilanjutkan dengan:", board.peek().uci())

    prog.save()
    print(f"\nSesi {prog.session} selesai. Kesalahan: {mistakes}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", help="path ke Lankeshwara-avx2.exe (opsional)")
    ap.add_argument("--rep", required=True, help="file PGN repertoar")
    ap.add_argument("--color", choices=["white", "black"], default="white")
    ap.add_argument("--secs", type=float, default=0.3, help="waktu analisis per langkah")
    ap.add_argument("--playout", type=int, default=0,
                    help="main N langkah vs engine setelah keluar buku")
    args = ap.parse_args()

    book = load_book(args.rep)
    print(f"Repertoar dimuat: {len(book)} posisi.")
    prog = Progress(Path(args.rep).with_suffix(".progress.json"))
    if prog.recovery_path:
        print(f"Invalid progress moved to {prog.recovery_path}; starting a new progress file.")
    user_color = chess.WHITE if args.color == "white" else chess.BLACK

    engine = None
    if args.engine:
        engine = chess.engine.SimpleEngine.popen_uci(args.engine)
        print("Engine:", engine.id.get("name", "?"))
    try:
        drill(book, prog, engine, user_color, args.secs, args.playout)
    finally:
        if engine:
            engine.quit()


if __name__ == "__main__":
    main()
