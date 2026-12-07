import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import vr
from launcher.core.models import AppItem, Settings
from launcher.core.schema import ITEM_SCHEMA, SETTINGS_SCHEMA, validate

try:
    import PySide6  # noqa: F401

    HAS_QT = True
except ImportError:
    HAS_QT = False


class HeadsetTests(unittest.TestCase):
    def test_known_and_unknown_ids(self):
        self.assertEqual(vr.headset_name(0x2833, 0x0186), "Meta / Oculus")
        self.assertEqual(vr.headset_name(0x28DE, 0x2300), "Valve Index / Lighthouse")
        self.assertIsNone(vr.headset_name(0x28DE, 0x1142))   # Steam Controller başlık değildir
        self.assertIsNone(vr.headset_name(0x0BB4, 0x0001))   # HTC telefon
        self.assertIsNone(vr.headset_name(0x046D, 0xC52B))   # fare alıcısı

    def test_dedup(self):
        ids = [(0x2833, 1), (0x2833, 2), (0x046D, 3), (0x2D40, 4)]
        self.assertEqual(vr.headsets_from_ids(ids), ["Meta / Oculus", "Pico"])

    def test_sysfs(self):
        with tempfile.TemporaryDirectory() as d:
            for name, vid, pid in (("1-1", "2833", "0186"), ("1-2", "046d", "c52b"), ("usb1", "1d6b", "0002")):
                (Path(d) / name).mkdir()
                (Path(d) / name / "idVendor").write_text(vid + "\n")
                (Path(d) / name / "idProduct").write_text(pid + "\n")
            (Path(d) / "1-0:1.0").mkdir()  # arayüz klasörü: kimlik dosyası yok
            ids = vr.read_sysfs_usb(Path(d))
        self.assertEqual(vr.headsets_from_ids(ids), ["Meta / Oculus"])

    def test_windows_pnp(self):
        text = "USB\\VID_2833&PID_0186\\1WMHH\nHID\\VID_046D&PID_C52B&MI_00\\7&1\nUSB\\ROOT_HUB30\\4&1"
        self.assertEqual(vr.parse_pnp_ids(text), [(0x2833, 0x0186), (0x046D, 0xC52B)])

    def test_ioreg(self):
        text = '+-o Quest\n  "idProduct" = 390\n  "idVendor" = 10291\n'
        text2 = '  "idVendor" = 10291\n  "idProduct" = 390\n'
        self.assertEqual(vr.parse_ioreg(text2), [(10291, 390)])
        self.assertEqual(vr.parse_ioreg(text), [])  # ürün kimliği üreticiden önce: eşleşme yok


class RuntimeTests(unittest.TestCase):
    def test_openxr_manifest(self):
        self.assertEqual(vr.parse_openxr_manifest('{"runtime": {"name": "SteamVR", "library_path": "x.so"}}'), "SteamVR")
        self.assertEqual(vr.parse_openxr_manifest('{"runtime": {"library_path": "../lib/libopenxr_monado.so"}}'),
                         "openxr_monado")
        self.assertIsNone(vr.parse_openxr_manifest("bozuk"))
        self.assertIsNone(vr.parse_openxr_manifest('{"runtime": 3}'))

    def test_runtime_id_from_name(self):
        self.assertEqual(vr.runtime_id_from_name("SteamVR"), "steamvr")
        self.assertEqual(vr.runtime_id_from_name("openxr_monado"), "monado")
        self.assertEqual(vr.runtime_id_from_name("WiVRn"), "wivrn")
        self.assertEqual(vr.runtime_id_from_name("Oculus"), "oculus")
        self.assertIsNone(vr.runtime_id_from_name(None))

    def _status(self, running=(), openxr=None):
        rts = [vr.VRRuntime("steamvr", "SteamVR", ("vrserver",), {"type": "url", "target": "steam://x"}, True),
               vr.VRRuntime("monado", "Monado", ("monado-service",), {"type": "executable", "target": "monado-service"}, True)]
        return vr.VRStatus(True, [], rts, openxr, list(running))

    def test_choose_runtime(self):
        self.assertEqual(vr.choose_runtime("auto", self._status()).id, "steamvr")            # ilk kurulu
        self.assertEqual(vr.choose_runtime("auto", self._status(openxr="Monado")).id, "monado")  # OpenXR etkin
        self.assertEqual(vr.choose_runtime("auto", self._status(running=["monado"], openxr="SteamVR")).id, "monado")
        self.assertEqual(vr.choose_runtime("monado", self._status()).id, "monado")
        self.assertIsNone(vr.choose_runtime("wivrn", self._status()))   # seçilen kurulu değil
        self.assertIsNone(vr.choose_runtime("none", self._status()))
        self.assertIsNone(vr.choose_runtime("auto", vr.VRStatus(False, None, [])))

    def test_runtime_running(self):
        rt = self._status().runtimes[0]
        self.assertTrue(vr.runtime_running(rt, {"bash", "vrserver"}))
        self.assertFalse(vr.runtime_running(rt, {"bash"}))

    def test_steam_handles_runtime(self):
        self.assertTrue(vr.steam_handles_runtime("steam://rungameid/620980"))
        self.assertFalse(vr.steam_handles_runtime("/games/x.sh"))
        self.assertFalse(vr.steam_handles_runtime(None))

    def test_macos_has_no_vr(self):
        st = vr.detect("macos")
        self.assertFalse(st.supported)
        self.assertEqual(st.runtimes, [])

    def test_find_steamvr(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "Steam"
            (root / "steamapps" / "common" / "SteamVR").mkdir(parents=True)
            (root / "steamapps" / f"appmanifest_{vr.STEAMVR_APPID}.acf").write_text("x")
            with mock.patch("launcher.core.games.steam_roots", return_value=[root]), \
                 mock.patch.object(vr.shutil, "which", return_value=None):
                rts = vr.find_runtimes("linux")
        self.assertEqual([r.id for r in rts], ["steamvr"])
        self.assertEqual(rts[0].start["target"], "steam://rungameid/250820")

    def test_start_runtime_argv(self):
        rt = vr.VRRuntime("monado", "Monado", (), {"type": "executable", "target": "monado-service"}, True)
        with mock.patch.object(vr.subprocess, "Popen") as popen:
            vr.start_runtime(rt, "linux")
        self.assertEqual(popen.call_args[0][0], ["monado-service"])
        self.assertTrue(popen.call_args[1]["start_new_session"])
        url = vr.VRRuntime("steamvr", "SteamVR", (), {"type": "url", "target": "steam://rungameid/250820"}, True)
        with mock.patch.object(vr.subprocess, "Popen") as popen:
            vr.start_runtime(url, "linux")
        self.assertEqual(popen.call_args[0][0], ["xdg-open", "steam://rungameid/250820"])
        with self.assertRaises(OSError):
            vr.start_runtime(vr.VRRuntime("x", "X", (), {}, True), "linux")


class VRGameDetectionTests(unittest.TestCase):
    def test_vr_libraries(self):
        with tempfile.TemporaryDirectory() as d:
            game = Path(d) / "Beat"
            (game / "Beat_Data" / "Plugins" / "x86_64").mkdir(parents=True)
            (game / "Beat.exe").write_text("x")
            self.assertFalse(vr.looks_like_vr_game(game))
            (game / "Beat_Data" / "Plugins" / "x86_64" / "openvr_api.dll").write_text("x")
            self.assertTrue(vr.looks_like_vr_game(game))
            other = Path(d) / "Linux"
            (other / "bin").mkdir(parents=True)
            (other / "bin" / "libopenxr_loader.so.1").write_text("x")
            self.assertTrue(vr.looks_like_vr_game(other))

    def test_steam_scan_tags_vr(self):
        from launcher.core import games

        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "Steam"
            apps = root / "steamapps"
            (apps / "common" / "VRGame" / "bin").mkdir(parents=True)
            (apps / "common" / "VRGame" / "bin" / "openxr_loader.dll").write_text("x")
            (apps / "common" / "FlatGame").mkdir(parents=True)
            (apps / "common" / "SteamVR").mkdir(parents=True)
            for appid, name, folder in (("1", "VR Game", "VRGame"), ("2", "Flat Game", "FlatGame"),
                                        (vr.STEAMVR_APPID, "SteamVR", "SteamVR")):
                (apps / f"appmanifest_{appid}.acf").write_text(
                    f'"AppState"\n{{\n "appid" "{appid}"\n "name" "{name}"\n "installdir" "{folder}"\n}}\n')
            with mock.patch.object(games, "steam_roots", return_value=[root]):
                found = {c.name: c for c in games.scan_steam("linux", {})}
        self.assertIn("vr", found["VR Game"].tags)
        self.assertNotIn("vr", found["Flat Game"].tags)
        self.assertIn("vr", found["SteamVR"].tags)
        self.assertEqual(found["SteamVR"].category, "Araç")


class ModelTests(unittest.TestCase):
    def test_item_vr(self):
        base = {"id": "a", "name": "A", "category": "Oyun", "profiles": {"linux": {"type": "command", "target": "x"}}}
        self.assertFalse(AppItem.from_dict(base).is_vr)
        self.assertTrue(AppItem.from_dict({**base, "vr": True}).is_vr)
        self.assertTrue(AppItem.from_dict({**base, "tags": ["VR"]}).is_vr)
        self.assertEqual(validate({**base, "vr": True}, ITEM_SCHEMA, "a"), [])
        self.assertTrue(validate({**base, "vr": "evet"}, ITEM_SCHEMA, "a"))

    def test_settings(self):
        self.assertEqual(Settings.from_dict({}).vr_runtime, "auto")
        self.assertEqual(Settings.from_dict({"vr_runtime": "monado"}).vr_runtime, "monado")
        self.assertEqual(Settings.from_dict({"vr_runtime": "bilinmeyen"}).vr_runtime, "auto")
        self.assertTrue(Settings.from_dict({}).vr_headset_warning)
        self.assertEqual(validate({"vr_runtime": "wivrn", "vr_headset_warning": False}, SETTINGS_SCHEMA, "settings"), [])


@unittest.skipUnless(HAS_QT, "PySide6 gerekli")
class VRLaunchFlowTests(unittest.TestCase):
    """VR oyunu başlatılırken çalışma ortamı açılır, hazır olunca oyun başlar."""

    def _fake(self, status, settings=None):
        from launcher.ui.mw_vr import VRMixin

        class Fake(VRMixin):
            pass

        f = Fake()
        f.ctx = mock.Mock()
        f.ctx.os_name = "linux"
        f.ctx.settings = settings or Settings.from_dict({})
        item = AppItem.from_dict({"id": "beat", "name": "Beat", "category": "Oyun", "vr": True,
                                  "profiles": {"linux": {"type": "command", "target": "beat"}}})
        f.ctx.items_by_id = {"beat": item}
        f._vr_status, f._vr_passed, f._vr_busy = None, set(), set()
        f._skip_prelaunch = set()
        f.log_panel = mock.Mock()
        f.statusBar = mock.Mock()
        f.request_start = mock.Mock()
        f._log_system = mock.Mock()
        f._refresh_vr_status = mock.Mock()
        f._start_deps = lambda it: f._vr_ready(it)
        f._vr_sig = mock.Mock()
        return f, item

    def _rt(self):
        return vr.VRRuntime("monado", "Monado", ("monado-service",), {"type": "executable", "target": "monado-service"}, True)

    def test_non_vr_item_passes(self):
        f, item = self._fake(None)
        item.vr = False
        self.assertTrue(f._vr_ready(item))

    def test_runtime_already_running(self):
        f, item = self._fake(None)
        status = vr.VRStatus(True, ["Meta / Oculus"], [self._rt()], None, ["monado"])
        with mock.patch.object(vr, "start_runtime") as start:
            f._on_vr_checked("beat", status)
        start.assert_not_called()
        f.request_start.assert_called_once_with("beat")
        self.assertIn("beat", f._skip_prelaunch)

    def test_runtime_started_then_game(self):
        f, item = self._fake(None)
        status = vr.VRStatus(True, [], [self._rt()], None, [])
        with mock.patch.object(vr, "start_runtime") as start, mock.patch("threading.Thread") as thread:
            f._on_vr_checked("beat", status)
        start.assert_called_once()
        thread.assert_called_once()           # bekleme arka planda
        f.request_start.assert_not_called()   # ortam hazır olana kadar oyun başlamaz
        warn = [c.args for c in f.log_panel.append.call_args_list if c.args[1] == "error"]
        self.assertTrue(warn)                 # başlık bulunamadı uyarısı
        f._on_vr_ready("beat", "Monado", True)
        f.request_start.assert_called_once_with("beat")

    def test_no_runtime_installed(self):
        f, item = self._fake(None)
        f._on_vr_checked("beat", vr.VRStatus(True, None, [], None, []))
        f.request_start.assert_called_once_with("beat")

    def test_steam_game_lets_steam_start_steamvr(self):
        f, item = self._fake(None)
        item.profiles["linux"].type, item.profiles["linux"].target = "url", "steam://rungameid/620980"
        steamvr = vr.VRRuntime("steamvr", "SteamVR", ("vrserver",), {"type": "url", "target": "steam://x"}, True)
        with mock.patch.object(vr, "start_runtime") as start:
            f._on_vr_checked("beat", vr.VRStatus(True, None, [steamvr], None, []))
        start.assert_not_called()
        f.request_start.assert_called_once_with("beat")

    def test_runtime_none_setting(self):
        f, item = self._fake(None, Settings.from_dict({"vr_runtime": "none"}))
        with mock.patch.object(vr, "start_runtime") as start:
            f._on_vr_checked("beat", vr.VRStatus(True, None, [self._rt()], None, []))
        start.assert_not_called()
        f.request_start.assert_called_once_with("beat")

    def test_macos_skips(self):
        f, item = self._fake(None)
        f.ctx.os_name = "macos"
        self.assertTrue(f._vr_ready(item))


if __name__ == "__main__":
    unittest.main()
