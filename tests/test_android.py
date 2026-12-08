import json
import shlex
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import android, qr, remote, runner
from launcher.core.models import AppItem, Settings, Status
from launcher.core.platform import PathResolver, check_item
from launcher.core.schema import ITEM_SCHEMA, SETTINGS_SCHEMA, validate

ROOT = Path(__file__).resolve().parents[1]


def _item(**profile):
    prof = {"type": "android", "target": "com.spotify.music", **profile}
    return AppItem.from_dict({"id": "spotify", "name": "Spotify", "category": "Araç", "profiles": {"linux": prof}})


class AndroidCommandTests(unittest.TestCase):
    def test_adb_monkey_and_force_stop(self):
        c = android.commands("com.spotify.music", [], "linux", "adb")
        self.assertEqual(c.argv, ["adb", "shell", "monkey", "-p", "com.spotify.music",
                                  "-c", "android.intent.category.LAUNCHER", "1"])
        self.assertEqual(shlex.split(c.stop_command), ["adb", "shell", "am", "force-stop", "com.spotify.music"])

    def test_device_and_activity(self):
        c = android.commands("com.example.app/.MainActivity", [], "windows", "adb", device="192.168.1.9:5555")
        self.assertEqual(c.argv, ["adb", "-s", "192.168.1.9:5555", "shell", "am", "start", "-n",
                                  "com.example.app/com.example.app.MainActivity"])

    def test_mirror_uses_scrcpy(self):
        c = android.commands("com.spotify.music", ["--max-size=1280"], "macos", "adb", mirror=True)
        self.assertEqual(c.argv, ["scrcpy", "--start-app=com.spotify.music", "--max-size=1280"])
        self.assertEqual(c.tool, "scrcpy")

    def test_waydroid(self):
        c = android.commands("org.mozilla.firefox", [], "linux", "waydroid")
        self.assertEqual(c.argv, ["waydroid", "app", "launch", "org.mozilla.firefox"])
        self.assertIn("waydroid app stop", c.stop_command)

    def test_auto_prefers_adb_unless_only_waydroid(self):
        with mock.patch.object(android.sandbox, "which", side_effect=lambda n: "/usr/bin/" + n):
            self.assertEqual(android.resolve_via("auto", "linux"), "adb")
        with mock.patch.object(android.sandbox, "which", side_effect=lambda n: "/usr/bin/waydroid" if n == "waydroid" else None):
            self.assertEqual(android.resolve_via("auto", "linux"), "waydroid")
        self.assertEqual(android.resolve_via(None, "windows"), "adb")

    def test_plan_and_check(self):
        item = _item(android_via="adb")
        resolver = PathResolver({}, "linux", ROOT)
        plan = runner.build_plan(item, resolver, Settings())
        self.assertEqual([s.argv[0] for s in plan.steps if s.phase == "main"], ["adb"])
        self.assertIn("force-stop", plan.stop_command)
        with mock.patch("launcher.core.android.sandbox.which", return_value=None):
            self.assertEqual(check_item(item, resolver).status, Status.MISSING)
        with mock.patch("launcher.core.android.sandbox.which", return_value="/usr/bin/adb"), \
             mock.patch("launcher.core.platform.sandbox.which", return_value="/usr/bin/adb"):
            self.assertEqual(check_item(item, resolver).status, Status.READY)
        bad = _item(target="not a package")
        self.assertEqual(check_item(bad, resolver).status, Status.ERROR)

    def test_schema(self):
        raw = {"id": "a", "name": "A", "category": "Oyun",
               "profiles": {"linux": {"type": "android", "target": "com.a.b", "android_via": "adb",
                                      "adb_device": "X1", "mirror": True}}}
        self.assertEqual(validate(raw, ITEM_SCHEMA, "a"), [])
        raw["profiles"]["linux"]["android_via"] = "bluetooth"
        self.assertTrue(validate(raw, ITEM_SCHEMA, "a"))


class AndroidParserTests(unittest.TestCase):
    def test_adb_devices(self):
        text = ("List of devices attached\n"
                "R58M123 device usb:1-1 product:a52 model:SM_A525F device:a52q transport_id:1\n"
                "emulator-5554 offline\n192.168.1.9:5555 device product:x model:Pixel_7 transport_id:2\n")
        self.assertEqual(android.parse_adb_devices(text), [("R58M123", "SM A525F"), ("192.168.1.9:5555", "Pixel 7")])

    def test_pm_packages(self):
        self.assertEqual(android.parse_pm_packages("package:com.b\npackage:com.a\nfoo\npackage:\n"), ["com.a", "com.b"])

    def test_waydroid_list(self):
        text = "Name: Firefox\npackageName: org.mozilla.firefox\ncategories:\n\tandroid.intent.category.LAUNCHER\n" \
               "Name: F-Droid\npackageName: org.fdroid.fdroid\n"
        self.assertEqual(android.parse_waydroid_apps(text),
                         [("Firefox", "org.mozilla.firefox"), ("F-Droid", "org.fdroid.fdroid")])

    def test_pretty_and_category(self):
        self.assertEqual(android.pretty_package("com.spotify.music"), "Spotify Music")
        self.assertEqual(android.guess_category("com.supercell.clashroyale"), "Oyun")
        self.assertEqual(android.guess_category("org.telegram.messenger"), "Araç")

    def test_scan_adb(self):
        def fake_run(cmd, timeout=15.0):
            if cmd[:2] == ["adb", "devices"]:
                return "List of devices attached\nABC device model:Pixel_7\n"
            return "package:com.spotify.music\npackage:com.mojang.minecraftpe\n"
        with mock.patch.object(android, "_run", side_effect=fake_run), \
             mock.patch.object(android.sandbox, "which", side_effect=lambda n: "/x/adb" if n == "adb" else None):
            cands = android.scan("windows")
        self.assertEqual({c.profile["target"] for c in cands}, {"com.spotify.music", "com.mojang.minecraftpe"})
        mc = next(c for c in cands if "mojang" in c.profile["target"])
        self.assertEqual((mc.category, mc.profile["adb_device"]), ("Oyun", "ABC"))


class QrTests(unittest.TestCase):
    def test_sizes_and_finder(self):
        for text, ver in (("a", 1), ("x" * 60, 4), ("x" * 200, 10)):
            m = qr.encode(text)
            self.assertEqual(len(m), ver * 4 + 17)
            self.assertTrue(all(m[0][:7]) and all(m[6][:7]))  # sol üst bulucu deseni
        with self.assertRaises(ValueError):
            qr.encode("x" * 400)

    def test_reed_solomon_known_value(self):
        # "HELLO WORLD" örneğinin (sürüm 1-M) bilinen hata düzeltme baytları
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr._rs_remainder(data, qr._rs_divisor(10)), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_decodes_with_opencv(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("opencv yok")
        text = "http://192.168.1.5:47800/#t=AbCdEf0123456789_-xyZ"
        m = qr.encode(text)
        n, s, q = len(m), 6, 4
        img = np.full(((n + 2 * q) * s,) * 2, 255, np.uint8)
        for y in range(n):
            for x in range(n):
                if m[y][x]:
                    img[(y + q) * s:(y + q + 1) * s, (x + q) * s:(x + q + 1) * s] = 0
        self.assertEqual(cv2.QRCodeDetector().detectAndDecode(img)[0], text)


class RemoteServerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        items = [{"id": "steam", "name": "Steam", "available": True}]
        self.srv = remote.RemoteServer(0, "x" * 22, ROOT / "assets" / "remote", provider=lambda: items,
                                       action=lambda i, v: self.calls.append((i, v)) or None, host="127.0.0.1")
        self.srv.start()
        self.base = f"http://127.0.0.1:{self.srv.port}"

    def tearDown(self):
        self.srv.stop()

    def req(self, path, token=None, body=None):
        r = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                   headers={"X-Token": token} if token else {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def test_static_page_needs_no_token(self):
        code, body, headers = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Custom Launcher", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.req("/manifest.webmanifest")[0], 200)
        self.assertEqual(self.req("/../config/settings.json")[0], 404)

    def test_api_requires_token(self):
        self.assertEqual(self.req("/api/items")[0], 401)
        self.assertEqual(self.req("/api/items", token="y" * 22)[0], 401)
        code, body, _ = self.req("/api/items", token="x" * 22)
        self.assertEqual((code, json.loads(body)["items"][0]["id"]), (200, "steam"))

    def test_actions(self):
        tok = "x" * 22
        self.assertEqual(self.req("/api/action", tok, {"id": "steam", "action": "start"})[0], 200)
        self.assertEqual(self.calls, [("steam", "start")])
        self.assertEqual(self.req("/api/action", tok, {"id": "steam", "action": "rm -rf"})[0], 400)
        self.assertEqual(self.req("/api/action", tok, {"id": "yok", "action": "start"})[0], 404)
        self.assertEqual(self.req("/api/action", None, {"id": "steam", "action": "stop"})[0], 401)
        self.assertEqual(self.calls, [("steam", "start")])

    def test_lockout(self):
        for _ in range(remote.MAX_FAILS):
            self.req("/api/items", token="bad")
        self.assertEqual(self.req("/api/items", token="x" * 22)[0], 429)  # doğru anahtar da bir süre engelli

    def test_token_file(self):
        with tempfile.TemporaryDirectory() as d:
            t1 = remote.load_token(Path(d))
            self.assertGreaterEqual(len(t1), 16)
            self.assertEqual(remote.load_token(Path(d)), t1)
            t2 = remote.save_token(Path(d), remote.new_token())
            self.assertNotEqual(t1, t2)
        self.assertEqual(remote.pairing_url("10.0.0.2", 47800, "abc"), "http://10.0.0.2:47800/#t=abc")

    def test_settings(self):
        self.assertFalse(Settings.from_dict({}).remote_enabled)
        self.assertEqual(Settings.from_dict({}).remote_port, 47800)
        self.assertEqual(validate({"remote_enabled": True, "remote_port": 8080}, SETTINGS_SCHEMA, "s"), [])
        self.assertTrue(validate({"remote_port": 80}, SETTINGS_SCHEMA, "s"))


if __name__ == "__main__":
    unittest.main()
