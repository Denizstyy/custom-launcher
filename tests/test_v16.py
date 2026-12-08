import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ROOT

from launcher.core import system
from launcher.core.history import History
from launcher.core.models import AppItem, Settings
from launcher.core.platform import PathResolver
from launcher.core.protondb import ProtonDBCache
from launcher.core.runner import ProcessRunner, RunnerCallbacks, build_plan, gpu_env, parse_env_file

try:
    import psutil  # noqa: F401
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False


def plan_for(profile: dict, os_name: str = "linux"):
    it = AppItem.from_dict({"id": "x", "name": "X", "category": "Araç", "profiles": {os_name: profile}})
    return build_plan(it, PathResolver({}, os_name, ROOT), Settings())


class EnvFileTests(unittest.TestCase):
    def test_parse(self):
        env = parse_env_file('# yorum\nexport A=1\nB="iki kelime"\nC=\'x\'\nD=deger # not\nbozuk satir\n1X=y\n')
        self.assertEqual(env, {"A": "1", "B": "iki kelime", "C": "x", "D": "deger"})

    def test_plan_loads_env_file_and_profile_overrides(self):
        d = Path(tempfile.mkdtemp())
        (d / ".env").write_text("PORT=8000\nMODE=dev\n")
        p = plan_for({"type": "command", "target": "true", "working_dir": str(d), "env_file": ".env", "env": {"MODE": "prod"}})
        self.assertEqual(p.env["PORT"], "8000")
        self.assertEqual(p.env["MODE"], "prod")

    def test_missing_env_file_warns(self):
        p = plan_for({"type": "command", "target": "true", "env_file": "/yok/.env"})
        self.assertTrue(any(".env" in w for w in p.warnings))


class GpuAdminTests(unittest.TestCase):
    def test_gpu_env(self):
        self.assertEqual(gpu_env("integrated", "linux"), {"DRI_PRIME": "0"})
        self.assertEqual(gpu_env("discrete", "linux")["DRI_PRIME"], "1")
        self.assertEqual(gpu_env("discrete", "windows"), {})

    def test_admin_wraps_with_pkexec(self):
        p = plan_for({"type": "executable", "target": "/usr/bin/true", "args": ["-x"], "run_as_admin": True})
        self.assertEqual(p.main.argv[:2], ["pkexec", "env"])
        self.assertEqual(p.main.argv[-2:], ["/usr/bin/true", "-x"])

    def test_admin_windows_uses_uac(self):
        p = plan_for({"type": "executable", "target": "C:/Games/x.exe", "run_as_admin": True}, "windows")
        self.assertEqual(p.main.argv[0], "powershell")
        self.assertIn("-Verb RunAs", p.main.argv[-1])


@unittest.skipIf(sys.platform.startswith("win"), "Linux süreç testi")
class ConsoleTests(unittest.TestCase):
    def test_send_input_to_interactive_process(self):
        tmp = Path(tempfile.mkdtemp())
        lines = []
        runner = ProcessRunner(Settings(stop_grace_seconds=1), tmp / "logs", History(tmp / "h.json"),
                               RunnerCallbacks(on_output=lambda i, s, t: lines.append(t)))
        plan = plan_for({"type": "executable", "target": sys.executable,
                         "args": ["-u", "-c", "import sys\nfor l in sys.stdin: print('YANKI:' + l.strip())"],
                         "interactive": True})
        thread = runner.launch(plan)
        deadline = time.time() + 5
        while not runner.is_interactive("x") and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(runner.send_input("x", "merhaba"))
        deadline = time.time() + 5
        while not any("YANKI:merhaba" in l for l in lines) and time.time() < deadline:
            time.sleep(0.05)
        runner.stop("x")
        thread.join(5)
        self.assertTrue(any("YANKI:merhaba" in l for l in lines))
        self.assertFalse(runner.send_input("x", "kapalı"))


@unittest.skipUnless(HAS_QT, "PySide6 gerekli")
class ThemeTests(unittest.TestCase):
    def test_accent_and_font_scale(self):
        from launcher.ui.theme import customize_qss

        qss = "a { color: #8b5cf6; background: rgba(139, 92, 246, 0.2); font-size: 10pt; }"
        out = customize_qss(qss, "green", 1.2)
        self.assertIn("#10b981", out)
        self.assertIn("rgba(16, 185, 129, 0.2)", out)
        self.assertIn("12.0pt", out)
        self.assertEqual(customize_qss(qss, "purple", 1.0), qss)


class SystemTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PSUTIL, "psutil gerekli")
    def test_find_external_detects_process_by_exe(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            time.sleep(0.3)
            import psutil

            # macOS'ta çerçeve Python'u Python.app içindeki programa geçer; gerçek exe yolunu kullan
            exe = psutil.Process(proc.pid).exe()
            found = system.find_external({"py": exe}, skip_pids=set())
            self.assertIn("py", found)
            none = system.find_external({"py": exe}, skip_pids={proc.pid, os.getpid()} | set(found.values()))
            self.assertNotEqual(none.get("py"), proc.pid)
        finally:
            proc.kill()

    @unittest.skipIf(sys.platform.startswith("win") or sys.platform == "darwin",
                     "Linux autostart (macOS LaunchAgent: test_macos)")
    def test_autostart_desktop_file(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
            self.assertFalse(system.autostart_enabled())
            system.set_autostart(True)
            text = (Path(tmp) / "autostart" / "custom-launcher.desktop").read_text()
            self.assertIn("--minimized", text)
            self.assertTrue(system.autostart_enabled())
            system.set_autostart(False)
            self.assertFalse(system.autostart_enabled())


class ProtonDBTests(unittest.TestCase):
    def test_cache_ttl(self):
        path = Path(tempfile.mkdtemp()) / "p.json"
        cache = ProtonDBCache(path)
        cache._data["1"] = ["gold", time.time()]
        cache._data["2"] = ["silver", time.time() - 8 * 24 * 3600]
        self.assertEqual(cache.get("1"), "gold")
        self.assertIsNone(cache.get("2"))  # süresi dolmuş


if __name__ == "__main__":
    unittest.main()


class BugfixTests(unittest.TestCase):
    def test_write_settings_backs_up_broken_file(self):
        from launcher.core.config import ConfigManager
        from tests.helpers import item, make_root

        root = make_root([item("a")])
        cm = ConfigManager(root)
        cm.settings_path.write_text("{bozuk json", encoding="utf-8")
        cm.write_settings({"drives": {}})
        backups = list(cm.config_dir.glob("settings.json.bozuk-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{bozuk json")

    @unittest.skipUnless(HAS_QT, "PySide6 gerekli")
    def test_daily_limit_not_double_counted_after_exit(self):
        from launcher.ui.extras2 import V16Mixin

        class Fake(V16Mixin):
            pass

        f = Fake()
        f._run_started = {}
        f.ctx = mock.Mock()
        f.ctx.history.daily.return_value = [("2026-12-06", {"x": 600.0})]
        self.assertEqual(f._used_today("x"), 600.0)  # süreç bitti, başlangıç zamanı silinmiş
        f._run_started["x"] = time.monotonic() - 60
        self.assertAlmostEqual(f._used_today("x"), 660.0, delta=2)


@unittest.skipIf(sys.platform.startswith("win"), "Linux süreç testi")
class ServiceTests(unittest.TestCase):
    def test_service_plans(self):
        p = plan_for({"type": "docker", "target": "db"})
        self.assertEqual(p.main.argv, ["docker", "start", "-a", "db"])
        self.assertEqual(p.stop_command, "docker stop db")
        p = plan_for({"type": "systemd", "target": "x.service"})
        self.assertEqual(p.phase_steps("pre")[0].display, "systemctl --user start x.service")
        self.assertEqual(p.stop_command, "systemctl --user stop x.service")
        p = plan_for({"type": "systemd", "target": "x.service", "scope": "system"})
        self.assertTrue(p.stop_command.startswith("pkexec "))
        p = plan_for({"type": "compose", "target": "/srv/app/compose.yml"})
        self.assertEqual(p.cwd, "/srv/app")
        self.assertIn("down", p.stop_command)

    def test_stop_command_runs_instead_of_kill(self):
        tmp = Path(tempfile.mkdtemp())
        flag = tmp / "durduruldu"
        runner = ProcessRunner(Settings(stop_grace_seconds=1, command_timeout=5), tmp / "logs", History(tmp / "h.json"))
        # durdurma komutu bir dosya oluşturur ve "sunucuyu" (sleep) kendisi sonlandırır
        plan = plan_for({"type": "command", "target": f"echo $$ > {tmp}/pid; exec sleep 30",
                         "stop_command": f"touch {flag}; kill $(cat {tmp}/pid)"})
        thread = runner.launch(plan)
        deadline = time.time() + 5
        while not (tmp / "pid").exists() and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        runner.stop("x")
        thread.join(8)
        self.assertTrue(flag.exists())
        self.assertFalse(runner.is_running("x"))
