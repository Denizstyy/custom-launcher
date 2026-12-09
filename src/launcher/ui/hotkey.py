"""⌨ Her yerden çalışan kısayol (Windows: RegisterHotKey).

Linux / Wayland'da uygulamalar genel kısayol yakalayamaz; orada sistem ayarlarında
`custom-launcher --quick` komutuna kısayol atanır (yardımda anlatılır).
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

MODS = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
_NAMED = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, **{f"f{i}": 0x6F + i for i in range(1, 13)}}


def parse(spec: str) -> tuple[int, int] | None:
    """'ctrl+alt+space' → (değiştiriciler, sanal tuş kodu). Geçersizse None."""
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return None
    *mods, key = parts
    if any(m not in MODS for m in mods) or not mods:
        return None  # değiştiricisiz genel kısayol yazmayı engeller
    if key in _NAMED:
        vk = _NAMED[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    else:
        return None
    flags = 0
    for m in mods:
        flags |= MODS[m]
    return flags, vk


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self.hotkey_id, self.callback = hotkey_id, callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            import ctypes
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                self.callback()
                return True, 0
        return False, 0


class GlobalHotkey:
    ID = 0x4C43  # "LC"

    def __init__(self, spec: str, callback, hotkey_id: int | None = None):
        self.spec, self.callback = spec, callback
        self.ID = hotkey_id or GlobalHotkey.ID
        self._filter: _Filter | None = None
        self._registered = False

    def register(self) -> bool:
        parsed = parse(self.spec)
        if parsed is None or sys.platform != "win32":
            return False
        try:  # pragma: no cover — yalnızca Windows
            import ctypes

            mods, vk = parsed
            if not ctypes.windll.user32.RegisterHotKey(None, self.ID, mods | MOD_NOREPEAT, vk):
                return False
            self._filter = _Filter(self.ID, self.callback)
            QCoreApplication.instance().installNativeEventFilter(self._filter)
            self._registered = True
            return True
        except (OSError, AttributeError):
            return False

    def unregister(self) -> None:
        if not self._registered:
            return
        try:  # pragma: no cover — yalnızca Windows
            import ctypes

            ctypes.windll.user32.UnregisterHotKey(None, self.ID)
            QCoreApplication.instance().removeNativeEventFilter(self._filter)
        except (OSError, AttributeError):
            pass
        self._registered = False
