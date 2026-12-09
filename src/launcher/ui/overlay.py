"""🕹 Oyun içi panel: oyunun üstünde açılan küçük, yarı saydam kontrol paneli.

Windows'ta Ctrl+Alt+O (ayarlanabilir), Linux'ta `custom-launcher --overlay` komutuna atanan sistem
kısayoluyla açılır / kapanır. Kenarlıksız (borderless) pencere modundaki oyunların üstünde görünür;
"özel tam ekran" (exclusive fullscreen) oyunlarda işletim sistemi pencereyi gizleyebilir.
"""

from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import strings as T


class GameOverlay(QWidget):
    action = Signal(str)   # pc eylemi (volume_up…), "clip", "screenshot", "stop_game", "launcher", "palette"

    def __init__(self, parent=None):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setObjectName("GameOverlay")
        self._game: tuple[str, float] | None = None   # (ad, başlangıç time.time())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("OverlayPanel")
        panel.setStyleSheet(
            "#OverlayPanel { background: rgba(12, 14, 20, 228); border: 1px solid rgba(255,255,255,40); border-radius: 18px; }"
            "#OverlayPanel QLabel { color: #e8eaf2; background: transparent; }"
            "#OverlayPanel QPushButton { color: #e8eaf2; background: rgba(255,255,255,18); border: 1px solid rgba(255,255,255,30);"
            " border-radius: 12px; padding: 8px 8px; font-size: 20px; min-width: 64px; }"
            "#OverlayPanel QPushButton:hover { background: rgba(139,92,246,120); }"
            "#OverlayPanel QPushButton#Danger { color: #fb7185; }")
        outer.addWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.clock = QLabel()
        self.clock.setStyleSheet("font-size: 30px; font-weight: 800;")
        self.game = QLabel()
        self.game.setStyleSheet("font-size: 14px; color: #c4b5fd;")
        self.game.setWordWrap(True)
        info = QVBoxLayout()
        info.addWidget(self.clock)
        info.addWidget(self.game)
        top.addLayout(info, 1)
        close = QPushButton("✕")
        close.setFixedWidth(44)
        close.setToolTip(T.OV_CLOSE)
        close.clicked.connect(self.hide)
        top.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(8)
        buttons = [
            ("🔉", "volume_down", T.PC_A_VOLUME_DOWN), ("🔇", "mute", T.PC_A_MUTE), ("🔊", "volume_up", T.PC_A_VOLUME_UP),
            ("⏮", "previous", T.OV_PREV), ("⏯", "play_pause", T.OV_PLAY), ("⏭", "next", T.OV_NEXT),
            ("🎬", "clip", T.OV_CLIP), ("📷", "screenshot", T.OV_SHOT), ("⌨", "palette", T.OV_PALETTE),
        ]
        for i, (icon, act, tip) in enumerate(buttons):
            b = QPushButton(icon)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, a=act: self.action.emit(a))
            grid.addWidget(b, i // 3, i % 3)
        lay.addLayout(grid)
        bottom = QHBoxLayout()
        home = QPushButton(T.OV_LAUNCHER)
        home.clicked.connect(lambda: (self.hide(), self.action.emit("launcher")))
        self.stop = QPushButton(T.OV_STOP)
        self.stop.setObjectName("Danger")
        self.stop.clicked.connect(lambda: (self.hide(), self.action.emit("stop_game")))
        bottom.addWidget(home)
        bottom.addWidget(self.stop)
        lay.addLayout(bottom)
        self.hint = QLabel(T.OV_HINT)
        self.hint.setStyleSheet("font-size: 11px; color: #9aa1b5;")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.setFixedWidth(330)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_game(self, name: str | None, started: float | None) -> None:
        self._game = (name, started or time.time()) if name else None
        self.stop.setEnabled(name is not None)

    def _tick(self) -> None:
        self.clock.setText(datetime.now().strftime("%H:%M"))
        if self._game:
            mins = int((time.time() - self._game[1]) // 60)
            self.game.setText(T.OV_GAME.format(n=self._game[0], h=mins // 60, m=mins % 60))
        else:
            self.game.setText(T.OV_NO_GAME)

    def toggle(self) -> None:
        if self.isVisible():
            self.hide()
            return
        self._tick()
        self.adjustSize()
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.top() + 24)
        self.show()
        self.raise_()
        self.activateWindow()
        self._timer.start(15000)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
