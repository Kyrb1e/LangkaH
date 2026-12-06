import json
import tempfile
import unittest
from pathlib import Path

import chess

from opening_trainer import Progress, key, load_book


class OpeningTrainerTests(unittest.TestCase):
    def test_load_book_includes_variations(self):
        with tempfile.TemporaryDirectory() as directory:
            pgn_path = Path(directory) / "repertoire.pgn"
            pgn_path.write_text(
                '[Event "test"]\n\n1. e4 e5 (1... c5) 2. Nf3 *\n',
                encoding="utf-8",
            )

            book = load_book(pgn_path)
            board = chess.Board()
            self.assertEqual({board.san(move) for move in book[key(board)]}, {"e4"})
            board.push_san("e4")
            self.assertEqual({board.san(move) for move in book[key(board)]}, {"e5", "c5"})

    def test_progress_schedule_and_wrong_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            progress = Progress(Path(directory) / "progress.json")
            position = "startpos"

            self.assertTrue(progress.due(position))
            progress.right(position)
            self.assertEqual(progress.data["pos"][position]["box"], 1)
            progress.new_session()
            self.assertFalse(progress.due(position))
            progress.new_session()
            self.assertTrue(progress.due(position))

            progress.wrong(position)
            self.assertEqual(progress.data["pos"][position]["box"], 0)
            self.assertFalse(progress.due(position))
            progress.new_session()
            self.assertTrue(progress.due(position))

    def test_corrupt_progress_is_preserved_before_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "progress.json"
            path.write_text("not valid JSON", encoding="utf-8")

            progress = Progress(path)

            self.assertFalse(path.exists())
            self.assertEqual(progress.recovery_path, path.with_name("progress.json.corrupt"))
            self.assertEqual(progress.recovery_path.read_text(encoding="utf-8"), "not valid JSON")
            progress.save()
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"session": 0, "pos": {}})


if __name__ == "__main__":
    unittest.main()
