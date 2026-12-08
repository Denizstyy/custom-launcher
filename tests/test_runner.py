import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.helpers import ROOT

from launcher.core.history import History
from launcher.core.models import AppItem, Settings, Status
from launcher.core.platform import PathResolver
from launcher.core.runner import ProcessRunner, RunnerCallbacks, build_plan

PY = sys.executable


class Recorder:
    def __init__(self):
        self.lines: list[tuple[str, str]] = []
        self.statuses: list[Status] = []
        self.errors = []
        self.finished: list[int | None] = []

    def callbacks(self) -> RunnerCallbacks:
        return RunnerCallbacks(
            on_output=lambda i, s, t: self.lines.append((s, t)),
            on_status=lambda i, st, m: self.statuses.append(st),
            on_error=lambda i, e: self.errors.append(e),
            on_finished=lambda i, rc, rt: self.finished.append(rc),
        )

    def text(self, stream: str | None = None) -> str:
        return "\n".join(t for s, t in self.lines if stream is None or s == stream)


def make(profile: dict) -> AppItem:
    return AppItem.from_dict({"id": "t", "name": "Test", "category": "Script", "profiles": {"linux": profile}})


@unittest.skipIf(sys.platform.startswith("win"), "Linux süreç testleri")
class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = Settings(command_timeout=5, stop_grace_seconds=1)
        self.resolver = PathResolver({}, "linux", ROOT)
        self.history = History(self.tmp / "history.json")
        self.rec = Recorder()
        self.runner = ProcessRunner(self.settings, self.tmp / "logs", self.history, self.rec.callbacks())

    def run_item(self, profile: dict, timeout: float = 10) -> None:
        plan = build_plan(make(profile), self.resolver, self.settings)
        self.runner.launch(plan).join(timeout)

    def test_stdout_stderr_and_exit_code(self):
        self.run_item({"type": "executable", "target": PY,
                       "args": ["-c", "import sys; print('çıktı'); print('hata', file=sys.stderr)"]})
        self.assertIn("çıktı", self.rec.text("stdout"))
        self.assertIn("hata", self.rec.text("stderr"))
        self.assertEqual(self.rec.finished, [0])
        self.assertEqual(self.rec.statuses[-1], Status.READY)
        self.assertEqual(self.history.get("t").count, 1)
        self.assertTrue((self.tmp / "logs" / "t.out.log").exists())

    def test_nonzero_exit_reports_turkish_error(self):
        self.run_item({"type": "command", "target": "exit 127"})
        self.assertEqual(self.rec.statuses[-1], Status.ERROR)
        self.assertIn("komut bulunamadı", self.rec.errors[0].detail)

    def test_pre_command_failure_aborts(self):
        self.run_item({"type": "command", "target": "echo ANA", "pre_commands": ["echo once", "false"]})
        self.assertNotIn("ANA", self.rec.text())
        self.assertIn("once", self.rec.text())
        self.assertEqual(self.rec.errors[0].code, "pre_failed")
        self.assertEqual(self.history.get("t").failures, 1)

    def test_post_commands_run_after_exit(self):
        self.run_item({"type": "command", "target": "echo ana", "post_commands": ["echo sonra"]})
        out = self.rec.text()
        self.assertLess(out.index("ana"), out.index("sonra"))

    def test_env_and_working_dir(self):
        self.run_item({"type": "command", "target": "echo \"$OZEL:$LAUNCHER_ITEM_ID:$(pwd)\"",
                       "env": {"OZEL": "deger"}, "working_dir": str(self.tmp)})
        # macOS'ta /var → /private/var bağlantısı: pwd gerçek yolu yazar
        self.assertIn(f"deger:t:{os.path.realpath(self.tmp)}", self.rec.text("stdout"))

    def test_missing_binary(self):
        self.run_item({"type": "executable", "target": "/yok/boyle/bir/program"})
        self.assertEqual(self.rec.errors[0].code, "not_found")
        self.assertIn("bulunamadı", self.rec.errors[0].title)

    def test_timeout_kills(self):
        self.run_item({"type": "executable", "target": PY, "args": ["-c", "import time; time.sleep(30)"],
                       "timeout": 0.5})
        self.assertEqual(self.rec.errors[0].code, "timeout")

    def test_stop(self):
        plan = build_plan(make({"type": "executable", "target": PY, "args": ["-c", "import time; time.sleep(30)"]}),
                          self.resolver, self.settings)
        thread = self.runner.launch(plan)
        deadline = time.time() + 5
        while self.runner.pid_of("t") is None and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.runner.stop("t"))
        thread.join(5)
        self.assertFalse(self.runner.is_running("t"))
        self.assertEqual(self.rec.statuses[-1], Status.READY)
        self.assertEqual(self.rec.errors, [])

    def test_double_launch_rejected(self):
        plan = build_plan(make({"type": "executable", "target": PY, "args": ["-c", "import time; time.sleep(2)"]}),
                          self.resolver, self.settings)
        thread = self.runner.launch(plan)
        with self.assertRaises(Exception):
            self.runner.launch(plan)
        self.runner.stop("t")
        thread.join(5)

    def test_script_interpreter_by_extension(self):
        script = self.tmp / "betik.sh"
        script.write_text("echo betik-calisti\n")  # çalıştırma izni yok: bash ile çalışmalı
        self.run_item({"type": "script", "target": str(script)})
        self.assertIn("betik-calisti", self.rec.text("stdout"))

    def test_callback_exception_does_not_break_run(self):
        def boom(*_):
            raise BrokenPipeError
        runner = ProcessRunner(self.settings, self.tmp / "logs", self.history,
                               RunnerCallbacks(on_output=boom, on_finished=self.rec.callbacks().on_finished))
        plan = build_plan(make({"type": "command", "target": "echo x"}), self.resolver, self.settings)
        runner.launch(plan).join(10)
        self.assertEqual(self.rec.finished, [0])


class HistoryTests(unittest.TestCase):
    def test_recent_order_and_corrupt_file(self):
        tmp = Path(tempfile.mkdtemp())
        path = tmp / "history.json"
        path.write_text("{bozuk")
        h = History(path)
        self.assertIsNotNone(h.load_warning)
        h.record_start("a", 10)
        time.sleep(1.1)
        h.record_start("b", 20)
        self.assertEqual(h.recent(5), ["b", "a"])
        self.assertEqual(History(path).get("b").count, 1)

    def test_thread_safety(self):
        h = History(Path(tempfile.mkdtemp()) / "h.json")
        threads = [threading.Thread(target=h.record_start, args=("x", 1)) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(h.get("x").count, 20)


if __name__ == "__main__":
    unittest.main()
