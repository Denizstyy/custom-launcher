import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core.models import Settings
from launcher.core.schema import SETTINGS_SCHEMA, validate

try:
    from PySide6.QtWidgets import QApplication, QToolButton, QWidget

    HAS_QT = True
except ImportError:
    HAS_QT = False


class SettingTests(unittest.TestCase):
    def test_default_on(self):
        self.assertTrue(Settings.from_dict({}).auto_update)
        self.assertFalse(Settings.from_dict({"auto_update": False}).auto_update)
        self.assertEqual(validate({"auto_update": False}, SETTINGS_SCHEMA, "s"), [])


class _Sync:
    """threading.Thread yerine: işi hemen, aynı thread'de çalıştırır (sinyaller doğrudan bağlanır)."""

    def __init__(self, target=None, daemon=None, name=None):
        self.target = target

    def start(self):
        self.target()


@unittest.skipUnless(HAS_QT, "PySide6 gerekli")
class AutoUpdateFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def make(self, mode="exe", auto_install=True, running=()):
        from launcher.core import updater
        from launcher.ui import update

        self.updater, self.update = updater, update
        win = QWidget()
        win.notify = mock.Mock()
        win._log_system = mock.Mock()
        win.ctx = mock.Mock()
        win.ctx.runner.running_ids.return_value = list(running)
        btn = QToolButton()
        self.tmp = tempfile.TemporaryDirectory()
        with mock.patch.object(updater, "install_mode", return_value=mode), \
             mock.patch.object(updater, "cleanup_old_exe"):
            ctl = update.UpdateController(win, btn, Path(self.tmp.name), Path(self.tmp.name), auto_check=False,
                                          auto_install=auto_install)
        return ctl, win, btn

    def tearDown(self):
        self.tmp.cleanup()

    def info(self, version="99.0.0"):
        return self.updater.ReleaseInfo(version=version, tag=f"v{version}", url="https://example/rel", notes="")

    def run_check(self, ctl, info, apply_result="ok"):
        with mock.patch.object(self.update.threading, "Thread", _Sync), \
             mock.patch.object(self.updater, "cached_check", return_value=info), \
             mock.patch.object(self.updater, "update_exe", return_value=apply_result) as exe, \
             mock.patch.object(self.updater, "update_git", return_value=apply_result) as git, \
             mock.patch.object(self.update, "restart_app") as restart:
            ctl.check(user=False)
        return exe, git, restart

    def test_installs_silently_and_restarts_when_idle_in_tray(self):
        ctl, win, btn = self.make()
        win.hide()
        exe, git, restart = self.run_check(ctl, self.info())
        exe.assert_called_once()
        self.assertEqual(ctl.pending, "99.0.0")
        restart.assert_called_once_with(win, minimized=True)
        self.assertIn("99.0.0", btn.text())

    def test_waits_while_user_is_using_it(self):
        ctl, win, btn = self.make(running=["steam"])
        exe, git, restart = self.run_check(ctl, self.info())
        exe.assert_called_once()
        restart.assert_not_called()                 # bir uygulama çalışıyor: yeniden başlatma yok
        self.assertEqual(ctl.pending, "99.0.0")
        win.notify.assert_called()                  # "kuruldu, bir sonraki açılışta" bildirimi

    def test_git_mode(self):
        ctl, win, btn = self.make(mode="git")
        exe, git, restart = self.run_check(ctl, self.info())
        git.assert_called_once()
        exe.assert_not_called()

    def test_manual_mode_only_notifies(self):
        ctl, win, btn = self.make(mode="manual")
        exe, git, restart = self.run_check(ctl, self.info())
        exe.assert_not_called()
        git.assert_not_called()
        self.assertIsNone(ctl.pending)
        win.notify.assert_called_once()

    def test_turned_off_only_notifies(self):
        ctl, win, btn = self.make(auto_install=False)
        exe, git, restart = self.run_check(ctl, self.info())
        exe.assert_not_called()
        win.notify.assert_called_once()

    def test_failure_is_not_retried_and_does_not_pop_dialogs(self):
        from launcher.core.errors import LauncherError

        ctl, win, btn = self.make()
        with mock.patch.object(self.update, "show_error") as dialog:
            self.run_check(ctl, self.info(), apply_result=None)  # update_exe → hata fırlatacak şekilde aşağıda
            with mock.patch.object(self.update.threading, "Thread", _Sync), \
                 mock.patch.object(self.updater, "cached_check", return_value=self.info("98.0.0")), \
                 mock.patch.object(self.updater, "update_exe", side_effect=LauncherError("indirme hatası")):
                ctl.pending = None
                ctl.check(user=False)
                ctl.check(user=False)
            dialog.assert_not_called()
        self.assertIn("98.0.0", ctl._failed)
        self.assertIsNone(ctl.pending)

    def test_no_update_when_current(self):
        from launcher import __version__

        ctl, win, btn = self.make()
        exe, git, restart = self.run_check(ctl, self.info(__version__))
        exe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
