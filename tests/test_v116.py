"""v1.16: oyun içi panel, klip, kontrolcü, mağaza rozetleri, Sunshine, kumanda grupları, bulut senkronu,
akıllı koleksiyonlar, grup paylaşımı, GPU ölçümü, sesli komut sayfası."""

import json
import os
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import clips, gamemode, pcctl, remote, share, smartlists, storeinfo, sunshine, sync
from launcher.core.config import ConfigManager
from launcher.core.models import AppItem, Settings
from launcher.core.schema import ITEM_SCHEMA, SETTINGS_SCHEMA, validate

ROOT = Path(__file__).resolve().parents[1]

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False


def _item(id_="oyun", **kw):
    base = {"id": id_, "name": id_.title(), "category": "Oyun",
            "profiles": {"linux": {"type": "executable", "target": "/bin/true"}}}
    base.update(kw)
    return AppItem.from_dict(base)


class _Proc:
    def __init__(self):
        self.signals, self.killed = [], False

    def poll(self):
        return None

    def send_signal(self, sig):
        self.signals.append(sig)

    def wait(self, timeout=None):
        return 0

    def terminate(self):
        self.killed = True


# --------------------------------------------------------------------------- #
class ClipControllerTests(unittest.TestCase):
    def test_linux_replay_buffer(self):
        started = []

        def popen(cmd, **kw):
            started.append(cmd)
            return _Proc()

        rec = clips.ClipRecorder("linux", which=lambda n: "/usr/bin/" + n, popen=popen)
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(clips, "clips_dir", lambda: Path(d)):
            self.assertTrue(rec.start())
            self.assertFalse(rec.start())                  # ikinci oyun yeni kayıt başlatmaz
            self.assertEqual(started[0][0], "gpu-screen-recorder")
            self.assertIn("-r", started[0])
            self.assertTrue(rec.save())
            import signal

            self.assertEqual(rec.proc.signals, [signal.SIGUSR1])
            rec.stop()
            self.assertIsNone(rec.proc)
        self.assertFalse(clips.ClipRecorder("linux", which=lambda n: None).available)
        self.assertFalse(clips.ClipRecorder("linux", which=lambda n: None).save())

    def test_controller_profiles(self):
        launched = []
        with tempfile.TemporaryDirectory() as d:
            prof = Path(d) / "pad.amgp"
            prof.write_text("<gamecontroller/>")
            pads = clips.ControllerProfiles("linux", which=lambda n: "/usr/bin/antimicrox" if n == "antimicrox" else None,
                                            popen=lambda cmd, **kw: launched.append(cmd) or _Proc())
            self.assertIsNone(pads.activate("a", str(prof)))
            self.assertEqual(launched[0], ["/usr/bin/antimicrox", "--hidden", "--profile", str(prof)])
            proc = pads.proc
            pads.deactivate("baska")                       # başka oyun kapanınca profil kalır
            self.assertFalse(proc.killed)
            pads.deactivate("a")
            self.assertTrue(proc.killed)
            self.assertEqual(pads.activate("a", str(Path(d) / "yok.amgp")), "missing")
            none = clips.ControllerProfiles("linux", which=lambda n: None)
            self.assertEqual(none.activate("a", str(prof)), "no_antimicrox")
        self.assertEqual(clips.controller_command("flatpak", "/p")[:3], ["flatpak", "run", "io.github.antimicrox.antimicrox"])

    def test_item_field_and_media_keys(self):
        self.assertEqual(_item(controller_profile="/x.amgp").controller_profile, "/x.amgp")
        self.assertEqual(validate({"id": "a", "name": "A", "category": "Oyun", "controller_profile": "/x",
                                   "profiles": {"linux": {"type": "url", "target": "steam://x"}}}, ITEM_SCHEMA), [])
        ran = []
        self.assertTrue(pcctl.perform("next", "linux", run=lambda c: ran.append(c) or True, which=lambda n: n))
        self.assertEqual(ran, [["playerctl", "next"]])
        self.assertFalse(pcctl.perform("play_pause", "linux", run=lambda c: True, which=lambda n: None))


# --------------------------------------------------------------------------- #
class StoreInfoTests(unittest.TestCase):
    def test_steam_update_flags(self):
        self.assertIsNone(storeinfo.update_state(4))
        self.assertEqual(storeinfo.update_state(6), "update")
        self.assertEqual(storeinfo.update_state(1026), "updating")
        with tempfile.TemporaryDirectory() as d:
            lib = Path(d)
            (lib / "appmanifest_10.acf").write_text('"AppState"\n{\n "appid" "10"\n "StateFlags" "6"\n}\n')
            (lib / "appmanifest_20.acf").write_text('"AppState"\n{\n "appid" "20"\n "StateFlags" "4"\n}\n')
            (lib / "appmanifest_30.acf").write_text('bozuk')
            self.assertEqual(storeinfo.steam_update_states({"10", "20", "30", "40"}, [lib]), {"10": "update"})

    def test_hltb_parse_and_cache(self):
        data = {"data": [{"game_name": "Hades II", "game_id": 2, "comp_main": 90000, "comp_plus": 0, "comp_100": 0},
                         {"game_name": "Hades", "game_id": 1, "comp_main": 81000, "comp_plus": 108000, "comp_100": 345600}]}
        h = storeinfo.parse_hltb(data, "Hades™")
        self.assertEqual((h.name, h.main, h.extra, h.complete), ("Hades", 22.5, 30.0, 96.0))
        self.assertIsNone(storeinfo.parse_hltb({"data": []}, "x"))
        self.assertIsNone(storeinfo.parse_hltb({"oops": 1}, "x"))
        with tempfile.TemporaryDirectory() as d:
            cache = storeinfo.InfoCache(Path(d) / "c.json")
            calls = []
            fetch = lambda name: calls.append(name) or storeinfo.Hltb("Hades", 22.5, 30, 96)  # noqa: E731
            self.assertEqual(storeinfo.hltb_cached(cache, "Hades", fetch).main, 22.5)
            self.assertEqual(storeinfo.hltb_cached(storeinfo.InfoCache(Path(d) / "c.json"), "Hades", fetch).main, 22.5)
            self.assertEqual(calls, ["Hades"])                       # ikincisi önbellekten
            self.assertIsNone(storeinfo.hltb_cached(cache, "Yok", lambda n: None))
            self.assertIsNone(storeinfo.hltb_cached(cache, "Yok", lambda n: self.fail("önbellekte 'yok' da tutulur")))

    def test_achievements(self):
        a = storeinfo.parse_achievements({"playerstats": {"success": True, "achievements": [
            {"achieved": 1}, {"achieved": 0}, {"achieved": 1}, {"achieved": 0}]}})
        self.assertEqual((a.done, a.total, a.percent), (2, 4, 50))
        self.assertIsNone(storeinfo.parse_achievements({"playerstats": {"success": False}}))
        self.assertIsNone(storeinfo.fetch_achievements("10", "", "765"))       # anahtar yok → ağa çıkılmaz
        with tempfile.TemporaryDirectory() as d:
            cache = storeinfo.InfoCache(Path(d) / "c.json")
            got = storeinfo.achievements_cached(cache, "10", "k", "1", lambda *a: storeinfo.Achievements(3, 10))
            self.assertEqual(got.percent, 30)
            boom = lambda *a: (_ for _ in ()).throw(OSError("ağ yok"))  # noqa: E731
            self.assertIsNone(storeinfo.achievements_cached(cache, "20", "k", "1", boom))

    def test_settings_schema(self):
        good = {"overlay_hotkey": "ctrl+alt+o", "clip_hotkey": "", "steam_api_key": "ABCDEF0123", "steam_id": "76561198000000000",
                "collections": [{"id": "c1", "name": "VR", "icon": "🥽", "rule": {"vr": True, "top": 5}}],
                "sync_dir": "~/OneDrive", "home_dashboard": False, "hltb": True, "clips": True}
        self.assertEqual(validate(good, SETTINGS_SCHEMA), [])
        for bad in ({"steam_id": "123"}, {"steam_api_key": "rm -rf"}, {"collections": [{"name": "x", "rule": {"sql": 1}}]}):
            self.assertTrue(validate(bad, SETTINGS_SCHEMA), bad)
        s = Settings.from_dict(good)
        self.assertEqual((s.home_dashboard, s.collections[0]["name"], s.clips), (False, "VR", True))


# --------------------------------------------------------------------------- #
class SunshineRemoteTests(unittest.TestCase):
    def test_find_and_running(self):
        self.assertEqual(sunshine.find_sunshine("linux", which=lambda n: "/usr/bin/sunshine" if n == "sunshine" else None),
                         ["/usr/bin/sunshine"])
        self.assertIsNone(sunshine.find_sunshine("macos", which=lambda n: None))
        self.assertFalse(sunshine.is_running("127.0.0.1", 1))

    def test_group_and_stream_endpoints(self):
        calls = []
        srv = remote.RemoteServer(0, "x" * 22, ROOT / "assets" / "remote", provider=lambda: [], action=lambda i, v: None,
                                  host="127.0.0.1", groups=lambda: [{"id": "oyun", "name": "Oyun"}],
                                  group_action=lambda g, v: calls.append((g, v)) or None,
                                  stream=lambda: calls.append("stream") or None)
        srv.start()
        try:
            def req(path, body=None, token="x" * 22):
                r = urllib.request.Request(f"http://127.0.0.1:{srv.port}{path}",
                                           data=json.dumps(body).encode() if body is not None else None,
                                           headers={"X-Token": token} if token else {})
                try:
                    with urllib.request.urlopen(r, timeout=5) as resp:
                        return resp.status, json.loads(resp.read())
                except urllib.error.HTTPError as e:
                    return e.code, {}

            code, data = req("/api/items")
            self.assertEqual((data["groups"][0]["id"], data["stream"]), ("oyun", True))
            self.assertEqual(req("/api/group", {"id": "oyun", "action": "start"})[0], 200)
            self.assertEqual(req("/api/group", {"id": "yok", "action": "start"})[0], 404)
            self.assertEqual(req("/api/group", {"id": "oyun", "action": "sil"})[0], 400)
            self.assertEqual(req("/api/group", {"id": "oyun", "action": "stop"}, token=None)[0], 401)
            self.assertEqual(req("/api/stream", {})[0], 200)
            self.assertEqual(calls, [("oyun", "start"), "stream"])
        finally:
            srv.stop()

    def test_phone_page(self):
        page = (ROOT / "assets" / "remote" / "index.html").read_text(encoding="utf-8")
        for needle in ("/api/group", "/api/stream", "window.clVoice", "app.listen", "app.computers", "play_pause"):
            self.assertIn(needle, page)

    def test_android_sources(self):
        base = ROOT / "android" / "app" / "src" / "main"
        main = (base / "java/io/github/denizstyy/customlauncher/remote/MainActivity.kt").read_text(encoding="utf-8")
        for needle in ("fun listen(", "fun computers(", "fun openMoonlight(", "object Computers"):
            self.assertIn(needle, main)
        self.assertIn("GroupsWidget", (base / "AndroidManifest.xml").read_text(encoding="utf-8"))
        self.assertTrue((base / "res/xml/groups_widget_info.xml").is_file())
        props = (ROOT / "android" / "version.properties").read_text()
        self.assertIn("versionCode=11600", props)


# --------------------------------------------------------------------------- #
class SyncTests(unittest.TestCase):
    APPS = {"version": 1, "items": [{"id": "a", "name": "A", "category": "Oyun",
                                     "profiles": {"linux": {"type": "url", "target": "steam://x"}}}]}

    def test_decide(self):
        st = {"theme": "dark", "drives": {"X": {"linux": "/mnt/x"}}}
        h = sync.local_digest(self.APPS, st)
        self.assertEqual(sync.decide(None, self.APPS, st, ""), "push")
        r = sync.Remote(self.APPS, {"theme": "dark"}, "pc2", 1, h)
        self.assertEqual(sync.decide(r, self.APPS, st, ""), "none")
        changed = sync.Remote({"version": 1, "items": []}, {}, "pc2", 2, "uzak")
        self.assertEqual(sync.decide(changed, self.APPS, st, h), "pull")         # yalnızca uzak değişti
        self.assertEqual(sync.decide(sync.Remote(self.APPS, {}, "pc2", 1, "eski"), self.APPS, st, "eski"), "push")
        self.assertEqual(sync.decide(changed, self.APPS, st, "baska"), "pull")   # ikisi de değişti → en yeni
        # diskler bilgisayara özgüdür: eşitlenmez, özete girmez
        self.assertEqual(sync.local_digest(self.APPS, {**st, "drives": {}}), h)

    def test_push_read_merge(self):
        with tempfile.TemporaryDirectory() as d:
            digest = sync.push(Path(d), self.APPS, {"theme": "light", "remote_port": 1234, "steam_api_key": "gizli"})
            r = sync.read_remote(Path(d))
            self.assertEqual((r.hash, r.shared), (digest, {"theme": "light"}))     # port / anahtar gitmez
            merged = sync.merged_settings({"theme": "dark", "remote_port": 47800}, r)
            self.assertEqual(merged, {"theme": "light", "remote_port": 47800})
            self.assertIsNone(sync.read_remote(Path(d) / "yok"))

    def test_config_replace_and_group_bundle(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config").mkdir()
            store = ConfigManager(Path(d), ROOT / "config" / "apps.example.json")
            store.load_apps()
            before = store.raw_apps()
            store.replace_apps(self.APPS)
            self.assertEqual([i["id"] for i in store.raw_apps()["items"]], ["a"])
            from launcher.core.errors import LauncherError

            with self.assertRaises(LauncherError):
                store.replace_apps({"oops": True})
            gid = store.add_group_bundle({"id": "oyun", "name": "Oyun", "items": ["a", "b"], "stop": ["x"]},
                                         [{"id": "a", "name": "A2", "category": "Oyun",
                                           "profiles": {"linux": {"type": "url", "target": "steam://y"}}},
                                          {"id": "b", "name": "B", "category": "Araç",
                                           "profiles": {"linux": {"type": "url", "target": "https://b"}}}])
            g = [x for x in store.raw_apps()["groups"] if x["id"] == gid][0]
            self.assertEqual(g["items"], ["a-2", "b"])              # çakışan kimlik yeniden adlandırıldı
            self.assertNotIn("stop", g)                              # bilinmeyen kart atıldı
            self.assertTrue(before)


# --------------------------------------------------------------------------- #
class CollectionsShareTests(unittest.TestCase):
    def test_rules(self):
        now = datetime(2026, 12, 9)
        items = [_item("a", tags=["vr", "coop"], vr=True), _item("b", tags=["rpg"], favorite=True),
                 _item("c", category="Araç"), _item("d")]
        info = {"a": (now - timedelta(days=2), 10.0), "b": (now - timedelta(days=40), 50.0), "c": (now, 1.0)}
        ev = lambda rule: smartlists.evaluate(items, rule, info, now)  # noqa: E731
        self.assertEqual(ev({"played_within": 7}), ["a", "c"])
        self.assertEqual(ev({"category": "Oyun", "not_played_for": 30}), ["b", "d"])
        self.assertEqual(ev({"category": "Oyun", "never_played": True}), ["d"])
        self.assertEqual(ev({"tags_all": ["VR", "coop"]}), ["a"])
        self.assertEqual(ev({"tags_any": ["rpg", "yok"]}), ["b"])
        self.assertEqual(ev({"min_hours": 0.01, "top": 2}), ["b", "a"])
        self.assertEqual(ev({"favorite": True}), ["b"])
        self.assertEqual([c.id for c in smartlists.builtin("en")], ["recent", "forgotten", "never", "top10"])
        self.assertEqual([c.name for c in smartlists.from_settings([{"name": "X", "rule": {}}, {"rule": {}}, "bozuk"])], ["X"])

    def test_group_share_roundtrip(self):
        group = {"id": "oyun", "name": "Oyun", "items": ["a"], "game_mode": True, "_not": "x"}
        item = {"id": "a", "name": "A", "category": "Oyun", "autostart": True,
                "profiles": {"linux": {"type": "url", "target": "steam://x"}}}
        url = share.encode_group(group, [item])
        g, items = share.decode_any(url)
        self.assertEqual((g["name"], g["game_mode"], "_not" in g), ("Oyun", True, False))
        self.assertNotIn("autostart", items[0])
        g2, items2 = share.decode_any(share.encode(item))
        self.assertIsNone(g2)
        self.assertEqual(items2[0]["id"], "a")
        from launcher.core.errors import LauncherError

        with self.assertRaises(LauncherError):
            share.decode(url)          # tek kart bekleyen eski çağrı grubu reddeder
        bad = share._token({"v": 1, "group": {"id": "x"}, "items": [item]})
        with self.assertRaises(LauncherError):
            share.decode_any(bad)


# --------------------------------------------------------------------------- #
class GpuPresetTests(unittest.TestCase):
    def test_gpu_sample_nvidia(self):
        out = SimpleNamespace(stdout="57, 71\n")
        self.assertEqual(gamemode.gpu_sample(run=lambda c: out, which=lambda n: "/usr/bin/nvidia-smi", linux=False), (57.0, 71.0))
        self.assertEqual(gamemode.gpu_sample(run=lambda c: out, which=lambda n: None, linux=False), (None, None))

    def test_perf_gpu_summary_and_lhm(self):
        p = gamemode.SessionPerf()
        p.add(10, 100)
        p.add_gpu(80, 70)
        p.add_gpu(60, None)
        s = p.summary()
        self.assertEqual((s["avg_gpu"], s["peak_gpu"], s["peak_gpu_temp"]), (70.0, 80.0, 70.0))
        lhm = lambda c: SimpleNamespace(stdout="54,5\n61.0\n200\n")  # noqa: E731
        self.assertEqual(gamemode.lhm_cpu_temperature(run=lhm), 61.0)

    def test_presets(self):
        for os_name in ("windows", "linux", "macos"):
            names = gamemode.parse_names("\n".join(gamemode.PRESETS[os_name]))
            self.assertTrue(names)
            self.assertFalse(set(names) & gamemode.PROTECTED)


@unittest.skipUnless(HAS_QT, "PySide6 gerekli")
class OverlayTests(unittest.TestCase):
    def test_overlay_actions(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from launcher.ui.overlay import GameOverlay

        app = QApplication.instance() or QApplication([])  # noqa: F841
        ov = GameOverlay()
        got = []
        ov.action.connect(got.append)
        ov.set_game("Hades", None)
        ov.toggle()
        self.assertTrue(ov.isVisible())
        self.assertIn("Hades", ov.game.text())
        from PySide6.QtWidgets import QPushButton

        clip = [b for b in ov.findChildren(QPushButton) if b.text() == "🎬"][0]
        clip.click()
        self.assertEqual(got, ["clip"])
        ov.toggle()
        self.assertFalse(ov.isVisible())
        ov.deleteLater()


if __name__ == "__main__":
    unittest.main()
