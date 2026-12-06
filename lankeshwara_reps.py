#!/usr/bin/env python3
"""Lankeshwara Repertoire Trainer (PySide6). Requires opening_trainer.py alongside."""
import json
import math
import random
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

import chess
import chess.engine
import chess.svg
from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QKeySequence, QPainter, QPen, QPixmap,
                           QPolygonF, QRadialGradient, QShortcut)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDockWidget, QFileDialog,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QPlainTextEdit, QPushButton, QSpinBox, QStyle, QToolBar,
                               QVBoxLayout, QWidget)

from opening_trainer import Progress, due_weight, key, load_book, move_score

S = {  # all user-facing messages in one place
    "title": "Lankeshwara Repertoire Trainer",
    "deviation": "Deviation Detected: Out-of-Repertoire Move. Reverting to Last Valid Node.",
    "terminal": "Terminal Node Reached (Ply {ply}). Engaging Lankeshwara-avx2 Sparring Protocol.",
    "cycle": "Cycle {n} Completed. Advancing to Unexplored Branch [Coverage: {a}/{b} Positions].",
    "need": "Repertoire source and UCI engine must both be selected (File menu).",
    "correct": "Correct: {san} [Leitner box {box}]",
    "reveal": "Repertoire move(s): {moves}",
}
MONO = QFont("Consolas", 10)
HERE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
LIB = HERE / "openings.json"
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
COLORS = {"square light": "#f0d9b5", "square dark": "#b58863", "square light lastmove": "#cdd26a",
          "square dark lastmove": "#aaa23a", "margin": "#2b2b2b", "coord": "#d8d8d8"}
ARROW = {"g": "#15781B", "r": "#c33030", "b": "#1c5cd1", "y": "#e6a300"}


def log_error(text):
    try:
        with open(HERE / "error_log.txt", "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass


def _hook(t, v, tb):
    log_error("".join(traceback.format_exception(t, v, tb)))


sys.excepthook = _hook


class EvalBar(QWidget):
    """Vertical evaluation bar with a number (pawns, or M<n> for forced mate)."""

    def __init__(self):
        super().__init__()
        self.setFixedWidth(42)
        self.target = self.shown = 0.5
        self.text, self.flipped = "...", False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

    def set_eval(self, cp=None, mate=None):  # cp / mate from White's point of view
        if cp is None and mate is None:
            self.text = "..."
        elif mate is not None:
            self.target = 1.0 if mate > 0 else 0.0
            self.text = f"M{abs(mate)}"
        else:
            cp = max(-3000, min(3000, cp))
            self.target = 1 / (1 + math.exp(-0.00368208 * cp))  # win-probability curve
            self.text = f"{cp / 100:+.1f}"
        self._timer.start(15)
        self.update()

    def _step(self):
        self.shown += (self.target - self.shown) * 0.3
        if abs(self.target - self.shown) < 0.002:
            self.shown = self.target
            self._timer.stop()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#2b2b2b"))
        wh = int(round(h * self.shown))
        p.fillRect(0, 0 if self.flipped else h - wh, w, wh, QColor("#ececec"))
        p.setPen(QColor(120, 120, 120))
        p.drawLine(0, h // 2, w, h // 2)
        f = QFont("Segoe UI")
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        if self.text == "...":
            p.setPen(QColor(150, 150, 150))
            p.drawText(QRect(0, h // 2 - 10, w, 20), Qt.AlignCenter, self.text)
            return
        white_leads = self.shown >= 0.5
        at_bottom = white_leads != self.flipped  # the winning side's end of the bar
        p.setPen(QColor("#222222") if white_leads else QColor("#eeeeee"))
        p.drawText(QRect(0, h - 24 if at_bottom else 4, w, 20), Qt.AlignCenter, self.text)


class BoardWidget(QWidget):
    moved = Signal(object)

    def __init__(self, board):
        super().__init__()
        self.board, self.flipped, self.sel, self.last, self.locked = board, False, None, None, True
        self.drag_from, self.drag_pos, self.targets = None, None, set()
        self.arrows, self.marks, self.arrow_from, self.arrow_to = [], [], None, None
        self.hints, self._pp = [], {}
        self.anims, self.anim_ms, self.skip_anim, self._t0 = [], 200, False, 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.setMinimumSize(380, 380)

    def _square(self, pos):
        sc = min(self.width(), self.height()) / 390
        f, r = int((pos.x() / sc - 15) // 45), int((pos.y() / sc - 15) // 45)
        if not (0 <= f < 8 and 0 <= r < 8):
            return None
        return chess.square(7 - f, r) if self.flipped else chess.square(f, 7 - r)

    def _rect(self, sq, sc):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        col, row = (7 - f, r) if self.flipped else (f, 7 - r)
        return QRectF((15 + col * 45) * sc, (15 + row * 45) * sc, 45 * sc, 45 * sc)

    @staticmethod
    def _color(e):
        m = e.modifiers()
        if m & Qt.ShiftModifier:
            return "r"
        if m & Qt.ControlModifier:
            return "b"
        if m & Qt.AltModifier:
            return "y"
        return "g"

    def _arrow(self, p, a, b, color, sc):
        ra, rb = self._rect(a, sc), self._rect(b, sc)
        c1, c2 = ra.center(), rb.center()
        dx, dy = c2.x() - c1.x(), c2.y() - c1.y()
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy, sz = dx / length, dy / length, ra.width()
        tip = QPointF(c2.x() - ux * 0.08 * sz, c2.y() - uy * 0.08 * sz)
        base = QPointF(tip.x() - ux * 0.42 * sz, tip.y() - uy * 0.42 * sz)
        hw = 0.30 * sz
        col = QColor(color)
        col.setAlpha(190)
        p.setPen(QPen(col, 0.16 * sz, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(c1, base)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([tip, QPointF(base.x() - uy * hw, base.y() + ux * hw),
                                 QPointF(base.x() + uy * hw, base.y() - ux * hw)]))

    def _piece(self, symbol, size):  # cached, device-pixel-ratio aware => crisp, no per-move SVG work
        dpr = self.devicePixelRatioF()
        px = max(1, int(round(size * dpr)))
        pm = self._pp.get((symbol, px))
        if pm is None:
            if len(self._pp) > 80:
                self._pp.clear()
            pm = QPixmap(px, px)
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            pp = QPainter(pm)
            svg = chess.svg.piece(chess.Piece.from_symbol(symbol), size=45)
            QSvgRenderer(svg.encode()).render(pp, QRectF(0, 0, px / dpr, px / dpr))
            pp.end()
            self._pp[(symbol, px)] = pm
        return pm

    def animate(self, anims):
        if self.skip_anim or self.anim_ms <= 0 or not anims:
            return
        self.anims, self._t0 = anims, time.monotonic()
        self._timer.start(15)

    def _tick(self):
        if time.monotonic() - self._t0 >= self.anim_ms / 1000:
            self.anims = []
            self._timer.stop()
        self.update()

    def paintEvent(self, _):
        s = max(min(self.width(), self.height()), 1)
        sc = s / 390
        p = QPainter(self)
        p.fillRect(QRectF(0, 0, s, s), QColor(COLORS["margin"]))
        last = {self.last.from_square, self.last.to_square} if self.last else set()
        for sq in chess.SQUARES:
            light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            name = ("square light" if light else "square dark") + (" lastmove" if sq in last else "")
            p.fillRect(self._rect(sq, sc), QColor(COLORS[name]))
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if self.board.is_check():
            r = self._rect(self.board.king(self.board.turn), sc)
            g = QRadialGradient(r.center(), r.width() * 0.6)
            g.setColorAt(0, QColor(255, 0, 0, 210))
            g.setColorAt(1, QColor(255, 0, 0, 0))
            p.fillRect(r, QBrush(g))
        f = QFont()
        f.setPixelSize(max(int(10 * sc), 8))
        p.setFont(f)
        p.setPen(QColor(COLORS["coord"]))
        for i in range(8):
            fl, rk = (7 - i, i + 1) if self.flipped else (i, 8 - i)
            x = (15 + i * 45) * sc
            for t in (0, 375 * sc):
                p.drawText(QRectF(x, t, 45 * sc, 15 * sc), Qt.AlignCenter, "abcdefgh"[fl])
                p.drawText(QRectF(t, x, 15 * sc, 45 * sc), Qt.AlignCenter, str(rk))
        skip = {a[2] for a in self.anims}
        if self.drag_from is not None:
            skip.add(self.drag_from)
        size = 45 * sc
        for sq, pc in self.board.piece_map().items():
            if sq not in skip:
                p.drawPixmap(self._rect(sq, sc).topLeft(), self._piece(pc.symbol(), size))
        if self.sel is not None:
            p.fillRect(self._rect(self.sel, sc), QColor(255, 255, 0, 80))
            p.setPen(Qt.NoPen)
            for t in self.targets:
                r = self._rect(t, sc)
                if self.board.piece_at(t):
                    p.fillRect(r, QColor(200, 40, 40, 90))
                else:
                    p.setBrush(QColor(20, 90, 30, 120))
                    p.drawEllipse(r.center(), r.width() * 0.17, r.width() * 0.17)
        for sq, c in self.marks:  # right-click circles
            r = self._rect(sq, sc)
            col = QColor(ARROW[c])
            col.setAlpha(200)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(col, 0.07 * r.width()))
            p.drawEllipse(r.center(), r.width() * 0.44, r.width() * 0.44)
        for a, b2, c in self.hints:  # app-generated hints (repertoire / engine)
            self._arrow(p, a, b2, ARROW[c], sc)
        for a, b2, c in self.arrows:  # right-drag arrows
            self._arrow(p, a, b2, ARROW[c], sc)
        if self.arrow_from is not None and self.arrow_to not in (None, self.arrow_from):
            self._arrow(p, self.arrow_from, self.arrow_to, ARROW["g"], sc)
        if self.anims:  # sliding pieces (ease-out)
            t = min((time.monotonic() - self._t0) / (self.anim_ms / 1000), 1.0)
            e = 1 - (1 - t) ** 3
            for sym, a, b2 in self.anims:
                ra, rb = self._rect(a, sc), self._rect(b2, sc)
                pos = QPointF(ra.x() + (rb.x() - ra.x()) * e, ra.y() + (rb.y() - ra.y()) * e)
                p.drawPixmap(pos, self._piece(sym, size))
        if self.drag_from is not None and self.drag_pos is not None:
            pc = self.board.piece_at(self.drag_from)
            sz = 52 * sc
            p.drawPixmap(QPointF(self.drag_pos.x() - sz / 2, self.drag_pos.y() - sz / 2),
                         self._piece(pc.symbol(), sz))

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.arrow_from, self.arrow_to = self._square(e.position()), None
            return
        if self.arrows or self.marks:  # left click clears annotations
            self.arrows, self.marks = [], []
            self.update()
        if self.locked or e.button() != Qt.LeftButton:
            return
        sq = self._square(e.position())
        if sq is None:
            return
        if self.sel is not None and sq in self.targets:  # click-to-move
            return self._try(self.sel, sq)
        pc = self.board.piece_at(sq)
        if pc and pc.color == self.board.turn:
            self.sel, self.drag_from, self.drag_pos = sq, sq, e.position()
            self.targets = {m.to_square for m in self.board.legal_moves if m.from_square == sq}
            self.setCursor(Qt.ClosedHandCursor)
        else:
            self.sel, self.targets = None, set()
        self.update()

    def mouseMoveEvent(self, e):
        if self.arrow_from is not None:
            self.arrow_to = self._square(e.position())
            self.update()
        elif self.drag_from is not None:
            self.drag_pos = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton:
            a, b = self.arrow_from, self._square(e.position())
            self.arrow_from = self.arrow_to = None
            if a is not None and b is not None:
                c = self._color(e)
                if a == b:
                    old = [x for x in self.marks if x[0] == a]
                    self.marks = [x for x in self.marks if x[0] != a]
                    if not old or old[0][1] != c:
                        self.marks.append((a, c))
                else:
                    old = [x for x in self.arrows if x[:2] == (a, b)]
                    self.arrows = [x for x in self.arrows if x[:2] != (a, b)]
                    if not old or old[0][2] != c:
                        self.arrows.append((a, b, c))
            self.update()
            return
        if self.drag_from is None:
            return
        src, self.drag_from = self.drag_from, None
        self.unsetCursor()
        sq = self._square(e.position())
        if sq is not None and sq in self.targets:
            return self._try(src, sq, True)
        if sq != src:
            self.sel, self.targets = None, set()
        self.update()

    def _try(self, src, dst, dragged=False):
        mv = chess.Move(src, dst)
        p = self.board.piece_at(src)
        if p and p.piece_type == chess.PAWN and chess.square_rank(dst) in (0, 7):
            mv.promotion = chess.QUEEN
        self.sel, self.targets, self.drag_from = None, set(), None
        self.update()
        if mv in self.board.legal_moves:
            self.skip_anim = dragged  # a dragged piece is already where it was dropped
            self.moved.emit(mv)
            self.skip_anim = False


class Worker(QThread):
    log, score, done = Signal(str), Signal(object), Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            res = self.fn(self)
        except Exception as ex:  # surfaced in console, never crashes the UI
            self.log.emit(f"ERROR: {ex}")
            log_error(traceback.format_exc())
            res = None
        self.done.emit(res)


def fmt(board, inf):
    try:
        pv = board.variation_san(inf.get("pv", [])[:8])
    except Exception:
        pv = ""
    return (f"depth {inf.get('depth', '-')}/{inf.get('seldepth', '-')}  score {inf['score'].pov(board.turn)}  "
            f"nodes {inf.get('nodes', '-')}  nps {inf.get('nps', '-')}  "
            f"time {inf.get('time', 0):.1f}s  pv {pv}")


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(S["title"])
        self.cfg = QSettings("Lankeshwara", "RepsTrainer")
        self.book, self.prog, self.engine, self.worker = {}, None, None, None
        self.workers, self.analysed = set(), set()
        self.fwd, self.engine_skill, self.engine_pending = [], 21, False
        self._line_memo, self._memo_key, self._names = {}, None, None
        self.ext, self.ext_path = {}, None  # engine-extended positions (one global cache)
        self.ext_loaded, self.ext_dirty = False, False
        self.rep = self.engine_path = ""
        self.board, self.user = chess.Board(), chess.WHITE
        self.cycle, self.spar, self.active = 0, 0, False
        self.failed, self.terminal_said = set(), False
        self._closing = False

        # --- centre: board + thin eval bar
        self.bw = BoardWidget(self.board)
        self.bw.moved.connect(self.on_user_move)
        self.bar = EvalBar()
        c = QWidget()
        outer = QVBoxLayout(c)
        row = QHBoxLayout()
        row.addWidget(self.bar)
        row.addWidget(self.bw, 1)
        outer.addLayout(row, 1)
        navrow = QHBoxLayout()
        self.nav = []
        for icon, tip, fn in ((QStyle.SP_MediaSkipBackward, "First position (Home)", self.nav_first),
                              (QStyle.SP_MediaSeekBackward, "Back / take back (Left)", self.nav_back),
                              (QStyle.SP_MediaSeekForward, "Forward (Right)", self.nav_fwd),
                              (QStyle.SP_MediaSkipForward, "Last position (End)", self.nav_last)):
            btn = QPushButton()
            btn.setIcon(self.style().standardIcon(icon))
            btn.setToolTip(tip)
            btn.setMinimumHeight(34)
            btn.clicked.connect(fn)
            navrow.addWidget(btn)
            self.nav.append(btn)
        outer.addLayout(navrow)
        self.setCentralWidget(c)
        for seq, fn in (("Left", self.nav_back), ("Right", self.nav_fwd), ("Home", self.nav_first),
                        ("End", self.nav_last)):
            QShortcut(QKeySequence(seq), self).activated.connect(fn)

        # --- docks: repertoire tree / UCI telemetry
        self.tree, self.events, self.console = QPlainTextEdit(), QPlainTextEdit(), QPlainTextEdit()
        for w in (self.tree, self.events, self.console):
            w.setReadOnly(True)
            w.setFont(MONO)
            w.setMaximumBlockCount(2000)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.addWidget(self.tree, 1)
        bl.addWidget(self.events, 2)
        d1, d2 = QDockWidget("Repertoire Tree && Move List", self), QDockWidget("UCI Engine Output && Telemetry", self)
        d1.setWidget(box)
        d2.setWidget(self.console)
        self.addDockWidget(Qt.RightDockWidgetArea, d1)
        self.addDockWidget(Qt.RightDockWidgetArea, d2)
        self.splitDockWidget(d1, d2, Qt.Vertical)
        self.branches = QListWidget()
        self.branches.setFont(MONO)
        self.branches.itemClicked.connect(self.on_branch)
        d3 = QDockWidget("Branches", self)
        d3.setWidget(self.branches)
        self.addDockWidget(Qt.RightDockWidgetArea, d3)
        self.tabifyDockWidget(d2, d3)
        self.dock_branches, self.dock_console = d3, d2

        # --- toolbars (row 1: mode and actions, row 2: settings)
        tb, tb2 = QToolBar(), QToolBar()
        self.addToolBar(tb)
        self.addToolBarBreak()
        self.addToolBar(tb2)
        self.side, self.mode, self.tmode = QComboBox(), QComboBox(), QComboBox()
        self.side.addItems(["White", "Black"])
        self.mode.addItems(["Train", "Explore", "Play"])
        self.tmode.addItems(["Strict", "Flexible"])
        self.mode.setToolTip("Train: the opponent plays the repertoire against you.\n"
                             "Explore: browse the repertoire freely; moves are shown as arrows.\n"
                             "Play: a normal game against Lankeshwara.")
        self.tmode.setToolTip("Strict: only repertoire moves count.\n"
                              "Flexible: a move within the tolerance of the book move is accepted as a\n"
                              "playable alternative (not scored); a real mistake shows the book move as an arrow.")
        self.plies = QSpinBox(minimum=0, maximum=200, value=80)
        self.ms = QSpinBox(minimum=100, maximum=60000, value=1000, singleStep=100)
        self.tol = QSpinBox(minimum=0, maximum=100, value=15)
        self.delay = QSpinBox(minimum=0, maximum=5000, value=800, singleStep=100)
        self.loop = QCheckBox("Loop")
        self.anim = QSpinBox(minimum=0, maximum=1000, value=200, singleStep=50)
        self.anim.valueChanged.connect(lambda v: setattr(self.bw, "anim_ms", v))
        self.skill = QSpinBox(minimum=1, maximum=21, value=21)
        self.skill.setToolTip("Lankeshwara Skill_Level for Play mode (21 = full strength).")
        self.go_btn, rv = QPushButton("Start Cycle"), QPushButton("Reveal Book Move")
        self.go_btn.clicked.connect(self.start)
        rv.clicked.connect(self.reveal)
        for lbl, w in (("Side:", self.side), ("Mode:", self.mode), ("Train:", self.tmode)):
            tb.addWidget(QLabel(f" {lbl} "))
            tb.addWidget(w)
        for btn in (self.go_btn, rv):
            tb.addWidget(btn)
        for lbl, w in (("Plies after book:", self.plies), ("Move time (ms):", self.ms),
                       ("Tolerance (cp):", self.tol), ("Opp. delay (ms):", self.delay),
                       ("Animation (ms):", self.anim), ("Skill (1-21):", self.skill)):
            tb2.addWidget(QLabel(f" {lbl} "))
            tb2.addWidget(w)
        tb2.addWidget(self.loop)
        self.mode.currentTextChanged.connect(self.on_mode)
        self.side.currentTextChanged.connect(self.on_side)

        m = self.menuBar().addMenu("&File")
        for text, fn in (("Opening Library...", self.open_library),
                         ("Download Opening Library (one-time)...", self.download_library),
                         ("Load Repertoire (PGN)...", self.pick_rep), ("Select UCI Engine...", self.pick_engine),
                         ("Exit", self.close)):
            a = QAction(text, self)
            a.triggered.connect(fn)
            m.addAction(a)

        self.lib = []
        self.load_library()
        for what, fn in (("rep", self.load_rep), ("engine", self.open_engine)):
            path = self.cfg.value(what)
            if path:
                try:
                    fn(path)
                except Exception as ex:
                    self.say(f"Could not restore saved {what} '{path}': {ex}")
        self.refresh()
        self.on_mode(self.mode.currentText())

    # ------------------------------------------------------------ setup
    def pick_rep(self):
        p, _ = QFileDialog.getOpenFileName(self, "Repertoire", "", "PGN (*.pgn)")
        if p:
            try:
                self.load_rep(p)
            except Exception as ex:
                self.say(f"Could not load repertoire: {ex}")

    def pick_engine(self):
        p, _ = QFileDialog.getOpenFileName(self, "UCI engine", "", "Executable (*.exe)")
        if p:
            try:
                self.open_engine(p)
            except Exception as ex:
                self.say(f"Could not start engine: {ex}")

    def load_rep(self, path):
        self.rep, self.book = path, load_book(path)
        self.prog = Progress(Path(path).with_suffix(".progress.json"))
        if self.prog.recovery_path:
            self.say(f"Unreadable progress moved to {self.prog.recovery_path.name}; starting fresh.")
        self.load_ext()
        self.cfg.setValue("rep", path)
        self.say(f"Repertoire loaded: {len(self.book)} positions.")

    def open_engine(self, path):
        if self.engine:
            self.engine.quit()
        self.engine = chess.engine.SimpleEngine.popen_uci(path, **NO_WINDOW)
        self.engine.configure({"Hash": 256, "Threads": 2})
        self.engine_path = path
        self.engine_skill = 21
        self.cfg.setValue("engine", path)
        self.say(f"Engine ready: {self.engine.id.get('name', '?')}")

    def say(self, msg):
        self.events.appendPlainText(msg)
        self.statusBar().showMessage(msg, 10000)

    # --------------------------------------------------------- opening library
    def load_library(self):
        if LIB.exists():
            try:
                self.lib = json.loads(LIB.read_text(encoding="utf-8"))
                self.say(f"Opening library: {len(self.lib)} named openings.")
            except (ValueError, OSError) as ex:
                self.say(f"openings.json unreadable ({ex}); download it again from the File menu.")

    def download_library(self):
        def job(w):
            import csv
            import io
            import urllib.request
            out = []
            for ch in "abcde":
                url = f"https://raw.githubusercontent.com/lichess-org/chess-openings/master/{ch}.tsv"
                w.log.emit(f"Downloading {url}")
                txt = urllib.request.urlopen(url, timeout=30).read().decode("utf-8")
                for row in csv.DictReader(io.StringIO(txt), delimiter="\t"):
                    try:
                        b, moves = chess.Board(), []
                        for t in row["pgn"].replace(".", " ").split():
                            if not t.isdigit():
                                moves.append(b.push_san(t).uci())
                        out.append({"eco": row["eco"], "name": row["name"], "moves": moves})
                    except Exception:
                        continue
            LIB.write_text(json.dumps(out), encoding="utf-8")
            return len(out)

        def done(n):
            if n:
                self.say(f"Opening library installed: {n} openings.")
                self.load_library()
            else:
                self.say("Library download failed (see console).")
        self.say("Downloading opening library (requires internet, one-time)...")
        self.run(job, done)

    def open_library(self):
        if not self.lib:
            return self.say("Opening library not installed. Use File > Download Opening Library (one-time).")
        dlg = QDialog(self)
        dlg.setWindowTitle("Opening Library")
        dlg.resize(580, 540)
        v = QVBoxLayout(dlg)
        q = QLineEdit()
        q.setPlaceholderText("Search by name or ECO code (e.g. Sicilian, Najdorf, B90, Gambit)")
        lst = QListWidget()
        lst.setFont(MONO)
        inc = QCheckBox("Include all sub-variations of the selected opening")
        inc.setChecked(True)
        btn = QPushButton("Open Selected Opening (side and mode as chosen in the toolbar)")
        for w in (q, lst, inc, btn):
            v.addWidget(w)

        def fill():
            t = q.text().lower()
            lst.clear()
            hits = [i for i, e in enumerate(self.lib) if t in e["name"].lower() or t in e["eco"].lower()]
            for i in hits[:1000]:
                e = self.lib[i]
                it = QListWidgetItem(f'{e["eco"]}  {e["name"]}  [book {len(e["moves"])} ply + {self.plies.value()} engine]')
                it.setData(Qt.UserRole, i)
                lst.addItem(it)
            dlg.setWindowTitle(f"Opening Library ({min(len(hits), 1000)} of {len(hits)} shown)")

        def go():
            it = lst.currentItem()
            if it:
                dlg.accept()
                self.train_entry(self.lib[it.data(Qt.UserRole)], inc.isChecked())
        q.textChanged.connect(fill)
        btn.clicked.connect(go)
        lst.itemDoubleClicked.connect(lambda _: go())
        fill()
        dlg.exec()

    def train_entry(self, e, variations):
        m = e["moves"]
        sel = [x for x in self.lib if x["moves"][:len(m)] == m] if variations else [e]
        book = {}
        for x in sel:
            b = chess.Board()
            for u in x["moves"]:
                mv = chess.Move.from_uci(u)
                moves = book.setdefault(key(b), [])
                if mv not in moves:
                    moves.append(mv)
                b.push(mv)
        side = self.side.currentText()
        slug = re.sub(r"[^A-Za-z0-9]+", "_", e["name"])[:60]
        (HERE / "progress").mkdir(exist_ok=True)
        self.book = book
        self.prog = Progress(HERE / "progress" / f'{e["eco"]}_{slug}_{side}.json')
        if self.prog.recovery_path:
            self.say(f"Unreadable progress moved to {self.prog.recovery_path.name}; starting fresh.")
        self.load_ext()
        self.rep = f'Library: {e["eco"]} {e["name"]}'
        self.say(f'Opening selected: {e["eco"]} {e["name"]} - {len(sel)} lines, {len(book)} positions.')
        self.start()

    # ------------------------------------------------------------ flow
    def start(self):
        if self.mode.currentText() == "Explore":
            return self.explore_start()
        if self.mode.currentText() == "Play":
            return self.play_start()
        if self.worker and self.worker.isRunning():
            return self.say("Engine is busy; try again in a moment.")
        if not (self.book and self.engine):
            return self.say(S["need"])
        self.user = chess.WHITE if self.side.currentText() == "White" else chess.BLACK
        self.prog.new_session()
        self.cycle += 1
        self.board.reset()
        self.bw.last, self.bw.flipped = None, self.user == chess.BLACK
        self.failed.clear()
        self.bw.hints = []
        self.spar, self.terminal_said, self.active = 0, False, True
        self.advance()

    def push(self, mv):
        if key(self.board) not in self.book:
            self.spar += 1
        anims = self._anims(mv)
        self.board.push(mv)
        self.bw.last = mv
        self.bw.arrows, self.bw.marks, self.bw.hints = [], [], []
        self.bw.animate(anims)

    def _anims(self, mv):
        b = self.board
        pc = b.piece_at(mv.from_square)
        if not pc:
            return []
        out = [(pc.symbol(), mv.from_square, mv.to_square)]
        if b.is_castling(mv):
            rank, ks = chess.square_rank(mv.from_square), b.is_kingside_castling(mv)
            out = [(pc.symbol(), mv.from_square, chess.square(6 if ks else 2, rank)),
                   (chess.Piece(chess.ROOK, pc.color).symbol(), chess.square(7 if ks else 0, rank),
                    chess.square(5 if ks else 3, rank))]
        return out

    def advance(self):
        self.refresh()
        b = self.board
        if not self.active:
            return
        inbook = key(b) in self.book
        if not inbook and not self.terminal_said:
            self.say(S["terminal"].format(ply=len(b.move_stack)))
            self.terminal_said = True
        if b.is_game_over() or (not inbook and self.spar >= self.plies.value()):
            return self.end_cycle()
        if not inbook and key(b) not in self.ext:
            self.bw.locked = True
            return self.run(self.ext_job(b.copy()), lambda c, k=key(b): self.store_ext(k, c))
        if b.turn == self.user:
            self.bw.locked = False
            return
        self.bw.locked = True
        QTimer.singleShot(self.delay.value(), self.opp_move)

    def opp_move(self):
        b = self.board
        if not self.active or b.turn == self.user or b.is_game_over():
            return
        inbook = key(b) in self.book
        if not inbook and key(b) not in self.ext:
            return self.advance()
        if inbook:
            moves = self.book[key(b)]
            memo, ws = {}, []
            used = self.prog.data.setdefault("opp", {}).setdefault(key(b), {})
            for mv in moves:
                b.push(mv)
                due = due_weight(b, self.book, self.prog, self.user, memo)
                b.pop()
                ws.append((1 + due) ** 0.5 / (1 + used.get(mv.uci(), 0)))
            mv = random.choices(moves, ws)[0]
            used[mv.uci()] = used.get(mv.uci(), 0) + 1
            self.say(f"Opponent (repertoire): {b.san(mv)}")
            self.push(mv)
            QTimer.singleShot(150, self.advance)
        else:
            cands = self.ext[key(b)]
            if not cands:
                return self.end_cycle()
            uniq = list(dict.fromkeys(c[0] for c in cands))

            def cached(u):
                b.push(chess.Move.from_uci(u))
                ok = key(b) in self.ext
                b.pop()
                return ok
            mv = chess.Move.from_uci(random.choices(uniq, [1.0 if cached(u) else 0.2 for u in uniq])[0])
            self.say(f"Lankeshwara: {b.san(mv)}")
            self.push(mv)
            QTimer.singleShot(150, self.advance)

    def on_user_move(self, mv):
        if self.mode.currentText() == "Explore":
            return self.explore_move(mv)
        if self.mode.currentText() == "Play":
            if self.fwd and self.fwd[-1] == mv:
                self.fwd.pop()  # replaying the same move that was taken back
            else:
                self.fwd.clear()  # a genuinely new move: the old redo line no longer applies
            self.push(mv)
            self.refresh()
            return self.play_next()
        if not self.active:  # cycle stopped (e.g. engine failure): free movement
            self.push(mv)
            return self.refresh()
        b, k = self.board, key(self.board)
        moves = self.moves_at(k)
        if not moves:
            self.push(mv)
            return self.advance()
        if mv in moves:
            if k not in self.failed:
                self.prog.right(k)
            self.say(S["correct"].format(san=b.san(mv), box=self.prog.data["pos"].get(k, {}).get("box", "-")))
            self.push(mv)
            return self.advance()
        self.bw.locked = True
        flex = self.tmode.currentText() == "Flexible"
        self.run(self.judge_job(b.copy(), mv, moves[0]),
                 lambda delta: self.after_judge(k, mv, moves, delta, flex))

    def after_judge(self, k, mv, moves, delta, flex):
        if not self.active or key(self.board) != k:  # stale result (cycle restarted meanwhile)
            return
        b = self.board
        ok = delta is not None and delta >= -self.tol.value()
        if ok and flex:
            self.say(f"Playable alternative: {b.san(mv)} (delta {delta/100:+.2f}). "
                     "Not scored; continuing outside the repertoire.")
            self.push(mv)
            return self.advance()
        self.prog.wrong(k)
        self.prog.save()
        self.failed.add(k)
        self.say(S["deviation"])
        self.say(S["reveal"].format(moves=", ".join(b.san(m) for m in moves)))
        if flex:  # Flexible mode: point at the repertoire move(s)
            self.bw.hints = [(m.from_square, m.to_square, "g") for m in moves]
            self.bw.update()
        if ok:
            self.say(f"Note: {b.san(mv)} is an engine-acceptable alternative (delta {delta/100:+.2f}).")
        self.bw.locked = False

    # ------------------------------------------------------------- explore mode
    def on_mode(self, text):
        explore, play = text == "Explore", text == "Play"
        self.active = False
        self.fwd = []
        self.events.clear()
        self.console.clear()
        self.go_btn.setText("Reset Board" if explore else "New Game" if play else "Start Cycle")
        for w in (self.tmode, self.tol, self.plies, self.loop):
            w.setEnabled(text == "Train")
        self.delay.setEnabled(not explore)
        self.skill.setEnabled(play)
        self.board.reset()
        self.bw.last, self.bw.arrows, self.bw.marks, self.bw.hints = None, [], [], []
        self.bw.sel, self.bw.targets = None, set()
        self.branches.clear()
        (self.dock_branches if explore else self.dock_console).raise_()
        if explore:
            self.explore_start()
        else:
            self.bw.locked = True
            self.refresh()
            if play:
                self.say("Play mode: choose your side and press New Game.")

    def on_side(self, text):
        if self.mode.currentText() in ("Explore", "Play") and not self.active:
            self.user = chess.WHITE if text == "White" else chess.BLACK
            self.bw.flipped = self.user == chess.BLACK
            self.bw.update()

    def explore_start(self):
        self.active = False
        self.fwd = []
        self.board.reset()
        self.user = chess.WHITE if self.side.currentText() == "White" else chess.BLACK
        self.bw.last, self.bw.flipped = None, self.user == chess.BLACK
        self.bw.arrows, self.bw.marks = [], []
        self.bw.locked = False
        if not self.book:
            self.say("Load a repertoire first (File > Opening Library...).")
        self.explore_refresh()

    def explore_refresh(self):
        b, k = self.board, key(self.board)
        hints = [(m.from_square, m.to_square, "g") for m in self.book.get(k, [])]
        if k not in self.book:
            hints += [(m.from_square, m.to_square, "b") for m in self.moves_at(k)]
        self.bw.hints = hints
        self.refresh()
        if (self.engine and k not in self.analysed and not b.is_game_over()
                and not (self.worker and self.worker.isRunning())):
            self.analysed.add(k)
            self.run(self.ext_job(b.copy()), lambda c, kk=k: self.explore_store(kk, c))

    def explore_store(self, k, cands):
        if cands is None:
            return self.say("Engine unavailable; no engine lines for this position.")
        if self.worker:
            self.worker.wait()
        if k not in self.ext:
            self.ext[k] = cands
            self.ext_dirty = True
        if self.mode.currentText() == "Explore":
            self.explore_refresh()

    def explore_move(self, mv):
        if self.fwd and self.fwd[-1] == mv:
            self.fwd.pop()
        else:
            self.fwd.clear()
        self.push(mv)
        self.explore_refresh()

    def _play_busy(self):
        return self.engine_pending or (self.worker and self.worker.isRunning())

    def nav_first(self):
        mode = self.mode.currentText()
        if mode == "Explore" and self.board.move_stack:
            while self.board.move_stack:
                self.fwd.append(self.board.pop())
            self._nav_done()
        elif mode == "Play" and self.board.move_stack and not self._play_busy():
            while self.board.move_stack:
                self.fwd.append(self.board.pop())
            self._play_nav_done()

    def nav_back(self):
        mode, b = self.mode.currentText(), self.board
        if mode == "Explore" and b.move_stack:
            self.fwd.append(b.pop())
            self._nav_done()
        elif mode == "Play" and b.move_stack and not self._play_busy():
            self.fwd.append(b.pop())  # single-ply takeback only, whoever's move it was
            self._play_nav_done()

    def nav_fwd(self):
        mode = self.mode.currentText()
        if mode == "Explore" and self.fwd:
            self.explore_move(self.fwd[-1])
        elif mode == "Play" and self.fwd and not self._play_busy():
            self.board.push(self.fwd.pop())
            self._play_nav_done()

    def nav_last(self):
        mode = self.mode.currentText()
        if mode == "Explore" and self.fwd:
            while self.fwd:
                self.board.push(self.fwd.pop())
            self._nav_done()
        elif mode == "Play" and self.fwd and not self._play_busy():
            while self.fwd:
                self.board.push(self.fwd.pop())
            self._play_nav_done()

    def _nav_done(self):
        b = self.board
        self.bw.last = b.peek() if b.move_stack else None
        self.bw.arrows, self.bw.marks, self.bw.hints = [], [], []
        self.bw.sel, self.bw.targets = None, set()
        self.explore_refresh()

    def _play_nav_done(self):
        b = self.board
        self.bw.last = b.peek() if b.move_stack else None
        self.bw.arrows, self.bw.marks, self.bw.hints = [], [], []
        self.bw.sel, self.bw.targets = None, set()
        self.active = True
        self.refresh()
        self.play_next()  # won't auto-fire the engine while a redo (self.fwd) is pending

    def update_nav(self):
        m, have, fw = self.mode.currentText(), bool(self.board.move_stack), bool(self.fwd)
        on = m in ("Explore", "Play")
        for btn, cond in zip(self.nav, (on and have, on and have, on and fw, on and fw)):
            btn.setEnabled(cond)

    def explore_info(self):
        if self.mode.currentText() != "Explore":
            return ""
        b, k = self.board, key(self.board)
        if k in self.book:
            return "\nBook moves : " + ", ".join(b.san(m) for m in self.book[k])
        en = ", ".join(b.san(m) for m in self.moves_at(k))
        return "\nBook moves : -\nEngine line: " + (en or ("(analysing...)" if self.engine else "-"))

    def set_skill(self, v):  # called from engine jobs; keeps analysis at full strength
        if self.engine_skill != v:
            try:
                self.engine.configure({"Skill_Level": v})
                self.engine_skill = v
            except Exception:
                pass

    # ------------------------------------------------------------- play vs Lankeshwara
    def play_start(self):
        if not self.engine:
            return self.say("Select the UCI engine first (File > Select UCI Engine).")
        if self.worker and self.worker.isRunning():
            return self.say("Engine is busy; try again in a moment.")
        self.board.reset()
        self.user = chess.WHITE if self.side.currentText() == "White" else chess.BLACK
        self.bw.last, self.bw.flipped = None, self.user == chess.BLACK
        self.bw.arrows, self.bw.marks, self.bw.hints = [], [], []
        self.bw.sel, self.bw.targets = None, set()
        self.active, self.engine_pending, self.fwd = True, False, []
        self.say(f"New game: you play {self.side.currentText()} against Lankeshwara "
                 f"(Skill {self.skill.value()}, {self.ms.value()} ms/move).")
        self.refresh()
        self.play_next()

    def play_next(self):
        b = self.board
        if not self.active:
            return
        if b.is_game_over():
            o = b.outcome()
            why = o.termination.name.lower().replace("_", " ") if o else ""
            self.say(f"Game over: {b.result()} ({why}).")
            self.active = False
            self.bw.locked = True
            return
        self.bw.locked = b.turn != self.user
        if b.turn != self.user and not self.fwd:
            QTimer.singleShot(self.delay.value(), self.play_engine_move)

    def play_engine_move(self):
        b = self.board
        if (not self.active or self.mode.currentText() != "Play" or b.turn == self.user
                or b.is_game_over() or self.engine_pending):
            return
        if self.worker and self.worker.isRunning():
            return QTimer.singleShot(100, self.play_engine_move)
        self.engine_pending = True
        self.run(self.play_job(b.copy()), lambda m, k=key(b): self.on_engine_reply(k, m))

    def on_engine_reply(self, k, mv):
        self.engine_pending = False
        if not self.active or self.mode.currentText() != "Play" or key(self.board) != k:
            return
        if mv is None:
            self.say("Lankeshwara did not return a move (see the console).")
            self.bw.locked = False
            return
        self.say(f"Lankeshwara: {self.board.san(mv)}")
        self.push(mv)
        self.refresh()
        self.play_next()

    def play_job(self, board):
        secs, skill, kb = self.ms.value() / 1000, self.skill.value(), key(board)

        def run(w):
            self.set_skill(skill)
            lastd = -1
            with self.engine.analysis(board, chess.engine.Limit(time=secs)) as a:
                for inf in a:
                    if inf.get("depth") and inf["depth"] != lastd and "score" in inf and "pv" in inf:
                        lastd = inf["depth"]
                        sc = inf["score"].white()
                        w.score.emit((sc.score(mate_score=10000), sc.mate(), kb))
                        w.log.emit(fmt(board, inf))
                return a.wait().move
        return lambda w: self.call(w, lambda: run(w))

    # ------------------------------------------------------------- branches panel
    def name_of(self, k):
        if self._names is None:
            self._names = {}
            for e in self.lib:
                b = chess.Board()
                for u in e["moves"]:
                    b.push_uci(u)
                self._names.setdefault(key(b), f'{e["eco"]} {e["name"]}')
        return self._names.get(k)

    def count_lines(self, sb, memo, depth=0):
        k = key(sb)
        if k in memo:
            return memo[k]
        memo[k] = 1
        mvs = self.book.get(k)
        if mvs and depth < 100:
            total = 0
            for m in mvs:
                sb.push(m)
                total += self.count_lines(sb, memo, depth + 1)
                sb.pop()
            memo[k] = total
        return memo[k]

    def refresh_branches(self):
        self.branches.clear()
        b, k = self.board, key(self.board)
        mk = (self.rep, len(self.book))
        if mk != self._memo_key:
            self._line_memo, self._memo_key = {}, mk
        rows = []
        if k in self.book:
            sb = b.copy()
            for m in self.book[k]:
                san = b.san(m)
                sb.push(m)
                n, nm = self.count_lines(sb, self._line_memo), self.name_of(key(sb))
                sb.pop()
                rows.append((m, f"{san:<8}{n:>4} line{'s' if n != 1 else ' '}" + (f"   {nm}" if nm else "")))
        else:
            seen = []
            for u, cp in self.ext.get(k, []):
                if u in seen:
                    continue
                seen.append(u)
                m = chess.Move.from_uci(u)
                rows.append((m, f"{b.san(m):<8}{(cp if b.turn else -cp) / 100:+.2f}   engine"))
        for m, text in rows:
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, m.uci())
            self.branches.addItem(it)

    def on_branch(self, item):
        if self.mode.currentText() == "Explore":
            self.explore_move(chess.Move.from_uci(item.data(Qt.UserRole)))

    def reveal(self):
        k = key(self.board)
        moves = self.moves_at(k)
        if self.active and self.board.turn == self.user and moves:
            self.failed.add(k)
            self.prog.wrong(k)
            self.say(S["reveal"].format(moves=", ".join(self.board.san(m) for m in moves)))
            self.bw.hints = [(m.from_square, m.to_square, "g") for m in moves]
            self.bw.update()

    def end_cycle(self):
        self.bw.locked = True
        self.prog.save()
        self.save_ext()
        a, n = self.coverage()
        self.say(S["cycle"].format(n=self.cycle, a=a, b=n))
        if self.loop.isChecked():
            QTimer.singleShot(1200, self.loop_start)
        else:
            self.active = False

    def loop_start(self):
        if self.mode.currentText() == "Train" and self.loop.isChecked():
            self.start()

    def coverage(self):
        white = self.user == chess.WHITE
        ck = (self.rep, len(self.book), white)
        if getattr(self, "_cov_key", None) != ck:
            self._cov_key = ck
            self._cov_keys = [k for k in self.book if (k.split()[1] == "w") == white]
        pos = self.prog.data["pos"]
        return sum(1 for k in self._cov_keys if pos.get(k, {}).get("box", 0) >= 1), len(self._cov_keys)

    # ----------------------------------------------------------- engine
    # ------------------------------------------------ engine-extended repertoire
    def load_ext(self):
        self.ext_path = HERE / "ext_global.json"  # shared by all openings (and prebuild_all.py)
        if not self.ext_loaded:
            self.ext_loaded = True
            if self.ext_path.exists():
                try:
                    self.ext = json.loads(self.ext_path.read_text(encoding="utf-8"))
                    self.say(f"Engine extension cache: {len(self.ext)} positions.")
                except (ValueError, OSError) as ex:
                    bad = self.ext_path.with_suffix(".corrupt")
                    self.ext_path.replace(bad)
                    self.say(f"ext_global.json unreadable ({ex}); moved to {bad.name}. Starting with an empty cache.")

    def save_ext(self):
        if self.ext_path and self.ext_dirty:
            try:
                tmp = self.ext_path.with_suffix(".tmp")  # atomic write: never leaves a half-written cache
                tmp.write_text(json.dumps(self.ext, separators=(",", ":")), encoding="utf-8")
                tmp.replace(self.ext_path)
                self.ext_dirty = False
            except OSError as ex:
                self.say(f"Could not save engine cache: {ex}")

    def moves_at(self, k):
        if k in self.book:
            return self.book[k]
        return [chess.Move.from_uci(u) for u in dict.fromkeys(c[0] for c in self.ext.get(k, []))]

    def store_ext(self, k, cands):
        if cands is None:
            self.say("Engine unavailable; cycle stopped. Board unlocked for free play.")
            self.active = False
            self.bw.locked = False
            return
        self.ext[k] = cands
        self.ext_dirty = True
        self.advance()

    def restart_engine(self):
        try:
            self.engine.quit()
        except Exception:
            pass
        self.engine = chess.engine.SimpleEngine.popen_uci(self.engine_path, **NO_WINDOW)
        self.engine.configure({"Hash": 256, "Threads": 2})
        self.engine_skill = 21

    def call(self, w, fn):
        try:
            return fn()
        except (chess.engine.EngineError, OSError, TimeoutError) as ex:
            w.log.emit(f"Engine error ({type(ex).__name__}: {ex}). Restarting Lankeshwara...")
            self.restart_engine()
            return fn()

    def ext_job(self, board):
        secs = self.ms.value() / 1000  # read widgets on the GUI thread only
        kb = key(board)

        def run(w):
            self.set_skill(21)
            last, lastd = {}, -1
            limit = chess.engine.Limit(time=secs)
            with self.engine.analysis(board, limit, multipv=3) as a:
                for inf in a:
                    if "pv" not in inf or "score" not in inf:
                        continue
                    r = inf.get("multipv", 1)
                    last[r] = inf
                    if r == 1 and inf.get("depth") != lastd:
                        lastd = inf.get("depth")
                        sc = inf["score"].white()
                        w.score.emit((sc.score(mate_score=10000), sc.mate(), kb))
                        w.log.emit(fmt(board, inf))
                a.wait()
            c = []
            for r in sorted(last):
                u = last[r]["pv"][0].uci()
                if all(u != x[0] for x in c):
                    c.append([u, last[r]["score"].pov(board.turn).score(mate_score=10000)])
            return [x for x in c if x[1] >= c[0][1] - 40] if c else []
        return lambda w: self.call(w, lambda: run(w))

    def run(self, job, on_done):
        w = Worker(job)
        w.log.connect(self.console.appendPlainText)
        w.score.connect(self.set_bar)
        w.done.connect(on_done)
        self.worker = w
        self.workers.add(w)
        w.finished.connect(lambda w=w: self.workers.discard(w))
        w.start()

    def judge_job(self, board, mv, book_mv):
        secs = self.ms.value() / 1000

        def run(w):
            self.set_skill(21)
            sb = move_score(self.engine, board, book_mv, board.turn, secs)
            su = move_score(self.engine, board, mv, board.turn, secs)
            w.log.emit(f"Evaluation (user): played {board.san(mv)} {su/100:+.2f} | "
                       f"repertoire {board.san(book_mv)} {sb/100:+.2f} | delta {(su-sb)/100:+.2f}")
            return su - sb
        return lambda w: self.call(w, lambda: run(w))

    def set_bar(self, ev):
        cp, mate, k = ev
        if k == key(self.board):  # ignore results for a position we already left
            self.bar.flipped = self.bw.flipped
            self.bar.set_eval(None if mate is not None else cp, mate)

    def update_bar(self):  # instant value from the cache; live analysis refines it
        self.bar.flipped = self.bw.flipped
        c = self.ext.get(key(self.board))
        if not c:
            return self.bar.set_eval()
        cp = c[0][1] if self.board.turn else -c[0][1]
        if abs(cp) >= 9000:
            n = max(10000 - abs(cp), 1)
            self.bar.set_eval(None, n if cp > 0 else -n)
        else:
            self.bar.set_eval(cp)

    def refresh(self):
        b = self.board
        a, n = self.coverage() if self.prog else (0, 0)
        node = "[IN-BOOK]" if key(b) in self.book else ("[ENGINE ACTIVE]" if self.terminal_said else "[IDLE]")
        self.tree.setPlainText(
            f"Repertoire : {self.rep or '-'} ({len(self.book)} positions)\n"
            f"Cycle      : {self.cycle}    Ply: {len(b.move_stack)}    "
            f"Side to move: {'White' if b.turn else 'Black'}\n"
            f"Coverage   : {a}/{n} positions\nNode       : {node}\n"
            f"Line       : {chess.Board().variation_san(b.move_stack)}" + self.explore_info())
        self.bw.update()
        self.update_bar()
        self.update_nav()
        if self.mode.currentText() == "Explore":
            self.refresh_branches()

    def _close_after_workers(self):
        if any(w.isRunning() for w in self.workers):
            QTimer.singleShot(50, self._close_after_workers)
            return
        self.close()

    def closeEvent(self, e):
        if any(w.isRunning() for w in self.workers):
            e.ignore()
            if not self._closing:
                self._closing = True
                self.setEnabled(False)
                self.say("Waiting for background work to finish before closing.")
                QTimer.singleShot(50, self._close_after_workers)
            return
        if self.prog:
            self.prog.save()
        self.save_ext()
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                pass
        super().closeEvent(e)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = Main()
    win.resize(1180, 720)
    win.show()
    sys.exit(app.exec())
