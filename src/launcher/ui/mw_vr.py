"""VR desteği (mixin): üst çubuktaki 🥽 menüsü, VR oyunlarından önce çalışma ortamını açma,
"yalnızca VR oyunları" süzgeci.

MainWindow'a karıştırılır (mixin); self, MainWindow örneğidir.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMenu, QToolButton

from .. import strings as T
from ..core import vr

RUNTIME_WAIT_SECONDS = 45.0


class _VRSignals(QObject):
    status = Signal(object)              # VRStatus (menü / düğme için)
    checked = Signal(str, object)        # öğe, VRStatus (başlatma öncesi)
    ready = Signal(str, str, bool)       # öğe, ortam adı, zamanında açıldı mı


class VRMixin:
    def _setup_vr(self) -> None:
        self._vr_sig = _VRSignals(self)
        self._vr_sig.status.connect(self._on_vr_status)
        self._vr_sig.checked.connect(self._on_vr_checked)
        self._vr_sig.ready.connect(self._on_vr_ready)
        self._vr_status: vr.VRStatus | None = None
        self._vr_passed: set[str] = set()
        self._vr_busy: set[str] = set()
        self.vr_only = False
        self._refresh_vr_status()

    def _build_vr_button(self) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("VrButton")
        btn.setText("🥽")
        btn.setToolTip(T.VR_TIP)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.vr_menu = QMenu(btn)
        self.vr_menu.aboutToShow.connect(self._fill_vr_menu)
        btn.setMenu(self.vr_menu)
        # macOS'te VR yok; VR olarak işaretli öğe de yoksa düğme yer kaplamasın
        btn.setVisible(self.ctx.os_name != "macos")
        return btn

    # ------------------------------------------------------------------ #
    # Durum
    # ------------------------------------------------------------------ #
    def _refresh_vr_status(self) -> None:
        if self.ctx.os_name == "macos":
            return
        os_name = self.ctx.os_name
        threading.Thread(target=lambda: self._vr_sig.status.emit(vr.detect(os_name)),
                         daemon=True, name="vr-status").start()

    def _on_vr_status(self, status) -> None:
        self._vr_status = status
        btn = getattr(self, "vr_btn", None)
        if btn is None:
            return
        active = bool(status.running) or bool(status.headsets)
        btn.setText("🥽 ●" if status.running else "🥽")
        btn.setProperty("active", "true" if active else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def _fill_vr_menu(self) -> None:
        m = self.vr_menu
        m.clear()
        if self.ctx.os_name == "macos":
            m.addAction(T.VR_MAC).setEnabled(False)
            return
        st = self._vr_status
        if st is None:
            m.addAction(T.VR_CHECKING).setEnabled(False)
        else:
            if st.headsets is None:
                line = T.VR_HEADSET_UNKNOWN
            elif st.headsets:
                line = T.VR_HEADSETS.format(h=", ".join(st.headsets))
            else:
                line = T.VR_NO_HEADSET
            m.addAction(line).setEnabled(False)
            if st.openxr:
                m.addAction(T.VR_OPENXR.format(n=st.openxr)).setEnabled(False)
            if not st.runtimes:
                m.addAction(T.VR_NO_RUNTIME).setEnabled(False)
            m.addSeparator()
            for rt in st.runtimes:
                state = T.VR_RUNNING if rt.id in st.running else T.VR_STOPPED
                info = m.addAction(T.VR_RUNTIME_LINE.format(n=rt.name, s=state))
                info.setEnabled(False)
                info.setToolTip(rt.location)
                if rt.id not in st.running:
                    m.addAction(T.VR_START.format(n=rt.name), lambda r=rt: self._start_vr_runtime(r))
        m.addSeparator()
        flt = m.addAction(T.VR_FILTER)
        flt.setCheckable(True)
        flt.setChecked(self.vr_only)
        flt.toggled.connect(self._toggle_vr_filter)
        m.addAction(T.VR_REFRESH, self._refresh_vr_status)

    def _toggle_vr_filter(self, on: bool) -> None:
        self.vr_only = on
        self._apply_filters()

    def _start_vr_runtime(self, rt) -> bool:
        self._log_system(T.VR_STARTING_RT.format(n=rt.name))
        try:
            vr.start_runtime(rt, self.ctx.os_name)
        except OSError as exc:
            self._log_system(T.VR_RT_FAILED.format(n=rt.name, e=exc))
            return False
        return True

    # ------------------------------------------------------------------ #
    # Başlatma öncesi: VR oyunu → çalışma ortamı açık mı?
    # ------------------------------------------------------------------ #
    def _vr_ready(self, item) -> bool:
        """True → devam. False → ortam denetleniyor/açılıyor; hazır olunca öğe kendiliğinden başlar."""
        if not item.is_vr or self.ctx.os_name == "macos":
            return True
        if item.id in self._vr_passed:
            self._vr_passed.discard(item.id)
            return True
        if item.id in self._vr_busy:
            return False
        self._vr_busy.add(item.id)
        self.statusBar().showMessage(T.VR_CHECKING, 3000)
        os_name, item_id = self.ctx.os_name, item.id
        threading.Thread(target=lambda: self._vr_sig.checked.emit(item_id, vr.detect(os_name)),
                         daemon=True, name="vr-check").start()
        return False

    def _on_vr_checked(self, item_id: str, status) -> None:
        self._on_vr_status(status)
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            self._vr_busy.discard(item_id)
            return
        settings = self.ctx.settings
        if settings.vr_headset_warning and status.headsets == []:
            self.log_panel.append(item_id, "error", T.VR_HEADSET_WARN)
        profile = item.profile_for(self.ctx.os_name)
        rt = vr.choose_runtime(settings.vr_runtime, status)
        if rt is None:
            if settings.vr_runtime != "none":
                self.log_panel.append(item_id, "info", T.VR_NO_RT_WARN)
            self._vr_continue(item_id)
            return
        if rt.id in status.running or (rt.id == "steamvr" and vr.steam_handles_runtime(profile and profile.target)):
            self._vr_continue(item_id)
            return
        self.log_panel.append(item_id, "info", T.VR_STARTING_RT.format(n=rt.name))
        if not self._start_vr_runtime(rt):
            self._vr_continue(item_id)
            return

        def wait() -> None:
            deadline = time.monotonic() + RUNTIME_WAIT_SECONDS
            while time.monotonic() < deadline:
                if vr.runtime_running(rt):
                    time.sleep(2.0)  # süreç açıldı; sürücülerin yüklenmesi için kısa pay
                    self._vr_sig.ready.emit(item_id, rt.name, True)
                    return
                time.sleep(1.5)
            self._vr_sig.ready.emit(item_id, rt.name, False)

        threading.Thread(target=wait, daemon=True, name="vr-wait").start()

    def _on_vr_ready(self, item_id: str, name: str, ok: bool) -> None:
        if ok:
            self.log_panel.append(item_id, "info", T.VR_RT_READY.format(n=name))
        else:
            self.log_panel.append(item_id, "error", T.VR_RT_TIMEOUT.format(n=name, s=RUNTIME_WAIT_SECONDS))
        self._refresh_vr_status()
        self._vr_continue(item_id)

    def _vr_continue(self, item_id: str) -> None:
        """VR denetimi bitti: bağımlılıklarla devam et (internet denetimi sonrası akışla aynı)."""
        self._vr_busy.discard(item_id)
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        self._vr_passed.add(item_id)
        if self._start_deps(item):
            self._skip_prelaunch.add(item_id)
            self.request_start(item_id)
