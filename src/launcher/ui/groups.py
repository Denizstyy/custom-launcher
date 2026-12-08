"""Gruplar (modlar): birden çok öğeyi sırayla tek tıkla başlatma / durdurma."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import strings as T
from ..core.config import slugify
from ..core.models import CATEGORY_ICONS, AppItem


class GroupDialog(QDialog):
    """Grup oluşturma / düzenleme. Sonuç: self.result_raw."""

    def __init__(self, parent: QWidget, raw: dict[str, Any] | None, items: list[AppItem]):
        super().__init__(parent)
        self.setWindowTitle(T.GRP_TITLE_EDIT if raw else T.GRP_TITLE_NEW)
        self.resize(520, 720)
        self.original = copy.deepcopy(raw) if raw else {}
        self.result_raw: dict[str, Any] | None = None
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(self.original.get("name", ""))
        self.name.setPlaceholderText(T.GRP_NAME_HINT)
        self.icon = QLineEdit(self.original.get("icon") or "")
        self.icon.setPlaceholderText("🎮")
        self.delay = QDoubleSpinBox()
        self.delay.setRange(0, 120)
        self.delay.setSuffix(" s")
        self.delay.setValue(float(self.original.get("delay", 1.0)))
        form.addRow(T.ED_NAME, self.name)
        form.addRow(T.ED_ICON, self.icon)
        form.addRow(T.GRP_DELAY, self.delay)
        from PySide6.QtWidgets import QCheckBox

        self.game_mode = QCheckBox(T.GRP_GAME_MODE)
        self.game_mode.setChecked(bool(self.original.get("game_mode", False)))
        self.game_mode.setToolTip(T.GRP_GAME_MODE_TIP)
        form.addRow("", self.game_mode)
        lay.addLayout(form)
        lay.addWidget(QLabel(T.GRP_ITEMS))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(T.SEARCH_PLACEHOLDER.split("(")[0].strip())
        lay.addWidget(self.filter)
        self.list = QListWidget()
        selected = list(self.original.get("items") or [])
        # Seçili öğeler kendi sıralarında üstte, diğerleri altta
        ordered = [i for sid in selected for i in items if i.id == sid] + [i for i in items if i.id not in selected]
        for item in ordered:
            row = QListWidgetItem(f"{item.icon if item.icon and len(item.icon) <= 3 else CATEGORY_ICONS.get(item.category, '')}  {item.name}")
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.id in selected else Qt.CheckState.Unchecked)
            self.list.addItem(row)
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)  # başlatma sırası sürükleyerek
        lay.addWidget(self.list, 1)
        hint = QLabel(T.GRP_ORDER_HINT)
        hint.setObjectName("CardMeta")
        lay.addWidget(hint)
        lay.addWidget(QLabel(T.GRP_STOP_FIRST))
        self.stop_list = QListWidget()
        self.stop_list.setMaximumHeight(140)
        stops = set(self.original.get("stop") or [])
        for item in sorted(items, key=lambda i: (i.id not in stops, i.name.casefold())):
            row = QListWidgetItem(f"{item.icon if item.icon and len(item.icon) <= 3 else CATEGORY_ICONS.get(item.category, '')}  {item.name}")
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.id in stops else Qt.CheckState.Unchecked)
            self.stop_list.addItem(row)
        lay.addWidget(self.stop_list)
        self.filter.textChanged.connect(self._filter)

        self.error = QLabel()
        self.error.setObjectName("FormError")
        self.error.hide()
        lay.addWidget(self.error)
        buttons = QDialogButtonBox()
        save = QPushButton(T.ED_SAVE)
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        cancel = QPushButton(T.DLG_CANCEL)
        cancel.clicked.connect(self.reject)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        lay.addWidget(buttons)

    def _filter(self, text: str) -> None:
        t = text.casefold()
        for i in range(self.list.count()):
            row = self.list.item(i)
            row.setHidden(bool(t) and t not in row.text().casefold())

    def _save(self) -> None:
        ids = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
               if self.list.item(i).checkState() == Qt.CheckState.Checked]
        name = self.name.text().strip()
        if not name or not ids:
            self.error.setText("⚠ " + T.GRP_INVALID)
            self.error.show()
            return
        raw = copy.deepcopy(self.original)
        raw["id"] = raw.get("id") or slugify(name) or "grup"
        raw["name"] = name
        raw["items"] = ids
        raw["delay"] = self.delay.value()
        stop = [self.stop_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.stop_list.count())
                if self.stop_list.item(i).checkState() == Qt.CheckState.Checked]
        stop = [i for i in stop if i not in ids]
        if stop:
            raw["stop"] = stop
        else:
            raw.pop("stop", None)
        if self.game_mode.isChecked():
            raw["game_mode"] = True
        else:
            raw.pop("game_mode", None)
        if self.icon.text().strip():
            raw["icon"] = self.icon.text().strip()
        else:
            raw.pop("icon", None)
        self.result_raw = raw
        self.accept()
