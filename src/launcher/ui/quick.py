"""Hızlı başlatıcı / komut paleti: yaz → Enter. Ctrl+K, tepsi menüsü, Windows'ta Ctrl+Alt+Space
(her yerden) veya `custom-launcher --quick` ile açılır. Kartlar, gruplar ve launcher komutları
(Ayarlar, Zamanlayıcı, Yıllık özet…) aranır; ">" ile başlayan arama yalnızca komutları gösterir.

Wayland'da uygulamalar genel kısayol yakalayamadığı için sistem kısayolu olarak
`custom-launcher --quick` komutu atanır; çalışan launcher bu isteği alıp pencereyi açar.
"""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeyEvent
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .. import strings as T
from ..core.models import CATEGORY_ICONS, category_label
from .icons import item_pixmap


def _fold(text: str) -> str:
    text = text.replace("ı", "i").replace("İ", "i")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


class _Cmd:
    def __init__(self, name: str):
        self.name = name
        self.favorite = False


class QuickLauncher(QDialog):
    launch = Signal(str)        # öğe kimliği
    launch_group = Signal(str)  # grup kimliği

    def __init__(self, parent: QWidget):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("QuickLauncher")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.resize(620, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 10)
        self.input = QLineEdit()
        self.input.setObjectName("QuickInput")
        self.input.setPlaceholderText(T.QUICK_PLACEHOLDER)
        self.input.textChanged.connect(self._refresh)
        self.input.installEventFilter(self)
        lay.addWidget(self.input)
        self.list = QListWidget()
        self.list.setObjectName("QuickList")
        self.list.setIconSize(QSize(28, 28))
        self.list.itemActivated.connect(self._activate)
        lay.addWidget(self.list, 1)
        hint = QLabel(T.QUICK_HINT)
        hint.setObjectName("CardMeta")
        lay.addWidget(hint)
        self._entries: list[tuple[str, str, str, object]] = []  # (tür, kimlik, aranacak metin, öğe/grup)
        self._commands: list = []

    def open(self, items, groups, usage: dict[str, int], os_name: str, resolve, commands=None) -> None:  # noqa: A003
        """Listeyi doldurup pencereyi ekranın ortasında açar. commands: [(etiket, çağrılabilir)]."""
        self._usage, self._os_name, self._resolve = usage, os_name, resolve
        self._commands = list(commands or [])
        self._entries = [("group", g.id, _fold(f"{g.name} mod"), g) for g in groups]
        for idx, (label, _fn) in enumerate(self._commands):
            self._entries.append(("cmd", str(idx), _fold(f"> {label}"), _Cmd(label)))
        for it in items:
            if it.profile_for(os_name) is not None:
                self._entries.append(("item", it.id, _fold(f"{it.name} {it.description} {' '.join(it.tags)} {it.category}"), it))
        self.input.clear()
        self._refresh("")
        screen = (self.parent().screen() if self.parent() else None) or self.screen()
        geo = screen.availableGeometry()
        self.move(geo.center().x() - self.width() // 2, geo.top() + geo.height() // 4)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def _refresh(self, text: str) -> None:
        only_cmds = text.lstrip().startswith(">")
        words = _fold(text.lstrip().lstrip(">")).split()
        scored = []
        for kind, key, hay, obj in self._entries:
            if only_cmds and kind != "cmd":
                continue
            if kind == "cmd" and not words and not only_cmds:
                continue  # boş aramada komutlar listeyi kalabalıklaştırmasın
            if words and not all(w in hay for w in words):
                continue
            name = _fold(obj.name)
            score = (0 if words and name.startswith(words[0]) else 1,
                     {"group": 0, "item": 1, "cmd": 2}[kind],
                     0 if getattr(obj, "favorite", False) else 1,
                     -self._usage.get(key, 0), name)
            scored.append((score, kind, key, obj))
        scored.sort(key=lambda s: s[0])
        self.list.clear()
        for _score, kind, key, obj in scored[:40]:
            if kind == "cmd":
                row = QListWidgetItem(f"⚡  {obj.name}   ·  {T.QUICK_CMD}")
            elif kind == "group":
                row = QListWidgetItem(f"{obj.icon or '▶'}  {obj.name}   ·  {T.QUICK_GROUP.format(n=len(obj.items))}")
            else:
                row = QListWidgetItem(f"{obj.name}   ·  {category_label(obj.category)}")
                pix = item_pixmap(obj.icon, self._resolve(obj), 28, self._os_name)
                if pix is not None:
                    row.setIcon(QIcon(pix))
                else:
                    row.setText(f"{obj.icon if obj.icon and len(obj.icon) <= 3 else CATEGORY_ICONS.get(obj.category, '')}  {row.text()}")
            row.setData(Qt.ItemDataRole.UserRole, (kind, key))
            self.list.addItem(row)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _activate(self, row: QListWidgetItem | None = None) -> None:
        row = row or self.list.currentItem()
        if row is None:
            return
        kind, key = row.data(Qt.ItemDataRole.UserRole)
        self.hide()
        if kind == "cmd":
            self._commands[int(key)][1]()
            return
        (self.launch_group if kind == "group" else self.launch).emit(key)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key = QKeyEvent(event).key() if not isinstance(event, QKeyEvent) else event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(row, self.list.count() - 1)))
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate()
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(obj, event)

    def changeEvent(self, event) -> None:  # noqa: N802
        # Odak kaybolunca kapan (Spotlight/Rofi davranışı)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow() and self.isVisible():
            self.hide()
        super().changeEvent(event)
