"""Modlar (gruplar): bant, düzenleme, sırayla başlatma / durdurma.

MainWindow'a karıştırılır (mixin); self, MainWindow örneğidir.
"""

from __future__ import annotations
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QMenu,
    QToolButton,
)
from .. import strings as T
from .groups import GroupDialog


class GroupsMixin:
    def _refresh_groups(self) -> None:
        while self.group_layout.count():
            w = self.group_layout.takeAt(0).widget()
            if w:
                w.deleteLater()
        groups = self.ctx.groups
        self.group_band.setVisible(bool(groups))
        if not groups:
            return
        lbl = QLabel(T.GRP_BAND)
        lbl.setObjectName("RecentLabel")
        self.group_layout.addWidget(lbl)
        running = set(self.ctx.runner.running_ids())
        for group in groups:
            active = any(i in running for i in group.items)
            btn = QToolButton()
            btn.setObjectName("GroupChip")
            btn.setProperty("active", "true" if active else "false")
            btn.setText(f"{'■' if active else '▶'}  {group.icon + ' ' if group.icon else ''}{group.name}")
            btn.setToolTip(T.GRP_TIP.format(n=len(group.items), names=", ".join(
                self.ctx.items_by_id[i].name for i in group.items if i in self.ctx.items_by_id)))
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            menu = QMenu(btn)
            menu.addAction(T.GRP_START, lambda _=False, g=group.id: self.launch_group(g))
            menu.addAction(T.GRP_STOP, lambda _=False, g=group.id: self.stop_group(g))
            menu.addSeparator()
            if hasattr(self, "share_group"):
                menu.addAction(T.SH_MENU, lambda _=False, g=group.id: self.share_group(g))
            menu.addAction(T.MENU_EDIT, lambda _=False, g=group.id: self.edit_group(g))
            menu.addAction(T.MENU_DELETE, lambda _=False, g=group.id: self._config_write(
                lambda: self.ctx.config.delete_group(g)))
            btn.setMenu(menu)
            btn.clicked.connect(lambda _=False, g=group.id, a=active: self.stop_group(g) if a else self.launch_group(g))
            self.group_layout.addWidget(btn)
        self.group_layout.addStretch(1)

    def edit_group(self, group_id: str | None) -> None:
        raw = self.ctx.config.raw_group(group_id) if group_id else None
        dlg = GroupDialog(self, raw, self.ctx.items)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_raw:
            self._config_write(lambda: self.ctx.config.save_group(dlg.result_raw, group_id))

    def launch_group(self, group_id: str) -> None:
        group = next((g for g in self.ctx.groups if g.id == group_id), None)
        if group is None:
            return
        self._log_system(T.GRP_STARTING.format(g=group.name, n=len(group.items)))
        if hasattr(self, "_profile_before"):
            self._profile_before(group)
        queue = [i for i in group.items if not self.ctx.runner.is_running(i)]

        def step() -> None:
            if not queue:
                self._refresh_groups()
                return
            item_id = queue.pop(0)
            self.request_start(item_id)
            QTimer.singleShot(int(group.delay * 1000), step)

        step()

    def stop_group(self, group_id: str) -> None:
        group = next((g for g in self.ctx.groups if g.id == group_id), None)
        if group is None:
            return
        for item_id in group.items:
            self.ctx.runner.stop(item_id)
        self._log_system(T.GRP_STOPPING.format(g=group.name))
        if hasattr(self, "_profile_after_stop"):
            self._profile_after_stop(group)
