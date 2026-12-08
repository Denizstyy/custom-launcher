"""v1.15: mağazalar, save aynası, oyun modu, performans, kumanda (bildirim / PC / ekran / Tailscale),
profiller, zamanlayıcı, kart paylaşımı, yıllık özet, kısayol ve komut paleti."""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import gamemode, games, pcctl, remote, saves, share, wrapped
from launcher.core.history import History
from launcher.core.models import AppItem, Group, Settings
from launcher.core.platform import PathResolver
from launcher.core.schema import GROUP_SCHEMA, SETTINGS_SCHEMA, validate

ROOT = Path(__file__).resolve().parents[1]

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False


def _item(**kw):
    base = {"id": "oyun", "name": "Oyun", "category": "Oyun",
            "profiles": {"linux": {"type": "executable", "target": "/bin/true"}}}
    base.update(kw)
    return AppItem.from_dict(base)


# --------------------------------------------------------------------------- #
# 1. Mağazalar
# --------------------------------------------------------------------------- #
class StoreTests(unittest.TestCase):
    def test_xbox(self):
        with tempfile.TemporaryDirectory() as d:
            game = Path(d) / "XboxGames" / "Forza" / "Content"
            game.mkdir(parents=True)
            (game / "MicrosoftGame.config").write_text(
                '<Game><Identity Name="Microsoft.Forza" Publisher="CN=x"/><ExecutableList>'
                '<Executable Name="ForzaHorizon5.exe" Id="Game"/></ExecutableList>'
                '<ShellVisuals DefaultDisplayName="Forza Horizon 5"/></Game>', encoding="utf-8")
            (Path(d) / "XboxGames" / "Bozuk" / "Content").mkdir(parents=True)
            found = games.scan_xbox("windows", {}, roots=[Path(d)])
        self.assertEqual([c.name for c in found], ["Forza Horizon 5"])
        self.assertTrue(found[0].profile["target"].endswith("Content/ForzaHorizon5.exe"))
        self.assertEqual(found[0].key, "xbox|microsoft.forza")
        self.assertEqual(games.scan_xbox("linux", {}), [])

    def test_amazon_and_itch(self):
        with tempfile.TemporaryDirectory() as d:
            amazon = Path(d) / "a.sqlite"
            con = sqlite3.connect(amazon)
            con.execute("CREATE TABLE DbSet (Id TEXT, ProductTitle TEXT, InstallDirectory TEXT, Installed INT)")
            con.executemany("INSERT INTO DbSet VALUES (?,?,?,?)",
                            [("amzn1.x", "Fallout 3", "C:\\Amazon\\F3", 1), ("amzn1.y", "Kurulu değil", "", 0)])
            con.commit()
            con.close()
            itch = Path(d) / "butler.db"
            con = sqlite3.connect(itch)
            con.execute("CREATE TABLE games (id INT, title TEXT, classification TEXT)")
            con.execute("CREATE TABLE caves (id TEXT, game_id INT)")
            con.executemany("INSERT INTO games VALUES (?,?,?)", [(1, "Celeste", "game"), (2, "Soundtrack", "soundtrack")])
            con.executemany("INSERT INTO caves VALUES (?,?)", [("cave-1", 1), ("cave-2", 2)])
            con.commit()
            con.close()
            am = games.scan_amazon("windows", db=amazon)
            it = games.scan_itch("linux", db=itch)
        self.assertEqual([(c.name, c.profile["target"]) for c in am], [("Fallout 3", "amazon-games://play/amzn1.x")])
        self.assertEqual(am[0].profile["check_path"], "C:/Amazon/F3")
        self.assertEqual([(c.name, c.profile["target"]) for c in it], [("Celeste", "itch://caves/cave-1/launch")])
        self.assertEqual(games.scan_amazon("linux"), [])
        self.assertEqual(games.scan_itch("linux", db=Path("/yok/butler.db")), [])

    def test_minigalaxy(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            g = home / "Oyunlar" / "Stardew"
            g.mkdir(parents=True)
            (g / "gameinfo").write_text("Stardew Valley\n1.5\n", encoding="utf-8")
            (g / "start.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (home / "Oyunlar" / "Eksik").mkdir()
            (home / "Oyunlar" / "Eksik" / "gameinfo").write_text("Eksik\n", encoding="utf-8")
            (home / ".config" / "minigalaxy").mkdir(parents=True)
            (home / ".config" / "minigalaxy" / "config.json").write_text(json.dumps({"install_dir": str(home / "Oyunlar")}))
            found = games.scan_minigalaxy("linux", home=home)
        self.assertEqual([c.name for c in found], ["Stardew Valley"])
        self.assertTrue(found[0].profile["target"].endswith("Stardew/start.sh"))
        self.assertEqual(games.scan_minigalaxy("windows"), [])


# --------------------------------------------------------------------------- #
# 2. Save aynası
# --------------------------------------------------------------------------- #
class SaveMirrorTests(unittest.TestCase):
    def test_backup_is_mirrored_and_listed_once(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            save_dir = d / "save"
            save_dir.mkdir()
            (save_dir / "slot1.sav").write_text("x")
            item = _item(saves=[str(save_dir)])
            resolver = PathResolver({}, "linux", d)
            mirror = d / "bulut"
            path = saves.backup_saves(item, resolver, d / "data", mirror)
            self.assertTrue((mirror / "oyun" / path.name).is_file())
            self.assertFalse(list((mirror / "oyun").glob("*.part")))
            # öbür işletim sisteminden gelen (yalnızca aynada olan) yedek de listelenir
            other = mirror / "oyun" / "20990101-000000.zip"
            with zipfile.ZipFile(other, "w") as zf:
                zf.writestr("0/.source", str(save_dir))
            listed = saves.list_save_backups("oyun", d / "data", mirror)
            self.assertEqual([b.path.name for b in listed], ["20990101-000000.zip", path.name])
            self.assertEqual(len(saves.list_save_backups("oyun", d / "data")), 1)

    def test_resolve_mirror(self):
        resolver = PathResolver({}, "linux", Path("/"))
        self.assertIsNone(saves.resolve_mirror("", resolver))
        self.assertIsNone(saves.resolve_mirror("goreli/yol", resolver))
        self.assertEqual(saves.resolve_mirror("~/Dropbox/Kayit", resolver), Path.home() / "Dropbox" / "Kayit")

    def test_mirror_failure_does_not_break_backup(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "save").mkdir()
            (d / "save" / "a").write_text("1")
            blocker = d / "dosya"
            blocker.write_text("klasör değil")
            path = saves.backup_saves(_item(saves=[str(d / "save")]), PathResolver({}, "linux", d), d / "data", blocker)
            self.assertTrue(path.is_file())


# --------------------------------------------------------------------------- #
# 3–4. Oyun modu ve performans
# --------------------------------------------------------------------------- #
class _Proc:
    def __init__(self, pid, name, cmd):
        self.info = {"pid": pid, "name": name, "cmdline": cmd, "cwd": "/"}
        self.terminated = False

    def terminate(self):
        self.terminated = True


class GameModeTests(unittest.TestCase):
    def test_is_game_and_names(self):
        self.assertTrue(gamemode.is_game(_item()))
        self.assertTrue(gamemode.is_game(_item(category="Araç", tags=["game"])))
        self.assertFalse(gamemode.is_game(_item(category="Araç")))
        self.assertEqual(gamemode.parse_names("Discord, OneDrive.exe\nexplorer.exe\n\nchrome;discord"),
                         ["discord", "onedrive", "chrome"])

    def test_close_only_exact_names_and_never_protected(self):
        procs = [_Proc(10, "Discord.exe", ["C:/D/Discord.exe"]), _Proc(11, "Discord.exe", ["C:/D/Discord.exe", "--type=gpu"]),
                 _Proc(12, "DiscordPTB.exe", ["x"]), _Proc(13, "explorer.exe", ["explorer"]), _Proc(os.getpid(), "discord", ["me"])]
        closed = gamemode.close_processes(["discord", "explorer"], set(), procs=procs)
        self.assertEqual([c.cmdline for c in closed], [["C:/D/Discord.exe"]])  # bir kez yeniden açılır
        self.assertEqual([p.terminated for p in procs], [True, True, False, False, False])

    def test_enter_leave_power_and_reopen(self):
        calls = []

        def run(cmd):
            calls.append(cmd)
            return (0, "Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)") if "/getactivescheme" in cmd else (0, "")

        reopened = []
        gm = gamemode.GameMode("windows", run=run, closer=lambda names, keep: [gamemode.Closed("discord", ["d.exe"])],
                               opener=lambda closed: reopened.extend(closed) or len(closed))
        st = gm.enter("a", ["discord"], power=True)
        self.assertTrue(st.power_changed)
        self.assertIn(["powercfg", "/setactive", gamemode.HIGH_PERF_GUID], calls)
        gm.enter("b", [], power=True)
        self.assertIsNone(gm.leave("a"))           # ikinci oyun hâlâ açık
        self.assertEqual(reopened, [])
        done = gm.leave("b")
        self.assertIsNotNone(done)
        self.assertEqual([c.name for c in reopened], ["discord"])
        self.assertEqual(calls[-1], ["powercfg", "/setactive", "381b4222-f694-41f0-9685-ff5bb260df2e"])
        self.assertFalse(gm.on)

    def test_linux_power(self):
        calls = []
        run = lambda cmd: (calls.append(cmd), (0, "balanced\n"))[1]  # noqa: E731
        gm = gamemode.GameMode("linux", run=run, closer=lambda n, k: [], opener=lambda c: 0)
        gm.enter("x", [], power=True)
        gm.leave("x")
        self.assertEqual(calls, [["powerprofilesctl", "get"], ["powerprofilesctl", "set", "performance"],
                                 ["powerprofilesctl", "set", "balanced"]])

    def test_perf_and_mangohud(self):
        p = gamemode.SessionPerf()
        self.assertIsNone(p.summary())
        p.add(20, 500 * 1024 * 1024, 60)
        p.add(40, 800 * 1024 * 1024, None)
        self.assertEqual(p.summary(), {"avg_cpu": 30.0, "peak_cpu": 40.0, "peak_ram_mb": 800, "samples": 2, "peak_temp": 60.0})
        self.assertEqual(gamemode.mangohud_env("linux", "executable", True), {"MANGOHUD": "1"})
        self.assertEqual(gamemode.mangohud_env("linux", "url", True), {})
        self.assertEqual(gamemode.mangohud_env("windows", "executable", True), {})

    def test_history_perf_and_yearly(self):
        with tempfile.TemporaryDirectory() as d:
            h = History(Path(d) / "h.json")
            h.record_start("a", 10)
            h.record_exit("a", 0, 7200)
            h.record_perf("a", {"avg_cpu": 12})
            h2 = History(Path(d) / "h.json")
            year = datetime.now().strftime("%Y")
            secs, runs, days = h2.year(year)
            self.assertEqual((secs, runs, len(days)), ({"a": 7200.0}, {"a": 1}, 1))
            self.assertEqual(h2.get("a").last_perf, {"avg_cpu": 12})
            self.assertEqual(h2.years(), [year])

    def test_history_backfills_yearly_from_daily(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.json"
            p.write_text(json.dumps({"version": 1, "items": {}, "daily": {"2025-03-01": {"a": 100.0}, "2025-03-02": {"a": 50.0}}}))
            self.assertEqual(History(p).year("2025"), ({"a": 150.0}, {}, ["03-01", "03-02"]))


# --------------------------------------------------------------------------- #
# 5–7. Kumanda: bildirimler, bilgisayar kontrolü, ekran, Tailscale
# --------------------------------------------------------------------------- #
class RemoteV115Tests(unittest.TestCase):
    def setUp(self):
        self.pc_calls = []
        self.srv = remote.RemoteServer(0, "x" * 22, ROOT / "assets" / "remote", provider=lambda: [],
                                       action=lambda i, v: None, host="127.0.0.1",
                                       pc=lambda a: self.pc_calls.append(a) or None, screen=lambda: b"\xff\xd8jpeg")
        self.srv.start()
        self.base = f"http://127.0.0.1:{self.srv.port}"

    def tearDown(self):
        self.srv.stop()

    def req(self, path, token="x" * 22, body=None):
        r = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                   headers={"X-Token": token} if token else {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_events(self):
        code, body = self.req("/api/items")
        self.assertEqual(json.loads(body)["seq"], 0)
        self.assertTrue(json.loads(body)["pc"])
        self.srv.push_event("Steam", "çöktü", "error")
        self.srv.push_event("Oyun", "bitti")
        code, body = self.req("/api/events?since=1")
        data = json.loads(body)
        self.assertEqual((code, data["seq"], [e["title"] for e in data["events"]]), (200, 2, ["Oyun"]))
        self.assertEqual(self.req("/api/events?since=0", token=None)[0], 401)

    def test_pc_and_screen(self):
        self.assertEqual(self.req("/api/pc", body={"action": "volume_up"})[0], 200)
        self.assertEqual(self.req("/api/pc", body={"action": "format c:"})[0], 400)
        self.assertEqual(self.req("/api/pc", token=None, body={"action": "shutdown"})[0], 401)
        self.assertEqual(self.pc_calls, ["volume_up"])
        code, body = self.req("/api/screen")
        self.assertEqual((code, body[:2]), (200, b"\xff\xd8"))
        self.assertEqual(self.req("/api/screen", token=None)[0], 401)

    def test_disabled_by_default(self):
        srv = remote.RemoteServer(0, "y" * 22, ROOT / "assets" / "remote", provider=lambda: [],
                                  action=lambda i, v: None, host="127.0.0.1")
        srv.start()
        try:
            base = f"http://127.0.0.1:{srv.port}"
            for path, body in (("/api/pc", {"action": "lock"}), ("/api/screen", None)):
                r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None,
                                           headers={"X-Token": "y" * 22})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(r, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
        finally:
            srv.stop()

    def test_pcctl(self):
        ran = []
        self.assertTrue(pcctl.perform("lock", "linux", run=lambda c: ran.append(c) or True))
        self.assertEqual(ran, [["loginctl", "lock-session"]])
        self.assertFalse(pcctl.perform("rm", "linux", run=lambda c: True))
        self.assertIn("/t", pcctl.commands("shutdown", "windows")[0])
        ran.clear()
        pcctl.perform("volume_up", "linux", run=lambda c: ran.append(c) or True, which=lambda n: n == "pactl")
        self.assertEqual(ran[0][0], "pactl")
        self.assertFalse(pcctl.perform("mute", "linux", run=lambda c: True, which=lambda n: None))

    def test_tailscale(self):
        self.assertEqual(pcctl.tailscale_ip(["192.168.1.4", "100.101.2.3"]), "100.101.2.3")
        self.assertIsNone(pcctl.tailscale_ip(["100.200.1.1", "10.0.0.1", "bozuk"]))  # 100.200 CGNAT dışında

    def test_page_has_new_controls(self):
        page = (ROOT / "assets" / "remote" / "index.html").read_text(encoding="utf-8")
        for needle in ("/api/events", "/api/pc", "/api/screen", "app.notify"):
            self.assertIn(needle, page)


# --------------------------------------------------------------------------- #
# 8–9. Profiller ve zamanlayıcı
# --------------------------------------------------------------------------- #
class ProfileScheduleTests(unittest.TestCase):
    def test_group_profile_fields(self):
        raw = {"id": "oyun", "name": "Oyun", "items": ["steam"], "stop": ["slack"], "game_mode": True}
        self.assertEqual(validate(raw, GROUP_SCHEMA), [])
        g = Group.from_dict(raw)
        self.assertEqual((g.stop, g.game_mode), (["slack"], True))
        self.assertEqual(Group.from_dict({"id": "a", "name": "A", "items": []}).stop, [])

    def test_due_rules(self):
        rules = [{"time": "09:00", "action": "start_group", "target": "is"},
                 {"time": "09:00", "action": "shutdown", "days": [5, 6]},
                 {"time": "09:00", "action": "sleep", "enabled": False},
                 {"time": "09:00", "action": "rm"}, "bozuk"]
        monday = datetime(2026, 12, 7, 9, 0)
        self.assertEqual(saves.due_rules(rules, monday), [("start_group", "is")])
        self.assertEqual(saves.due_rules(rules, datetime(2026, 12, 12, 9, 0)), [("start_group", "is"), ("shutdown", "")])
        self.assertEqual(saves.due_rules(rules, datetime(2026, 12, 7, 9, 1)), [])

    def test_settings_schema_and_defaults(self):
        data = {"game_mode": True, "game_mode_close": ["discord"], "background": "cover", "quick_hotkey": "ctrl+alt+space",
                "schedules": [{"time": "23:30", "action": "shutdown"}], "remote_pc": True, "save_mirror": "~/x"}
        self.assertEqual(validate(data, SETTINGS_SCHEMA), [])
        self.assertTrue(validate({"quick_hotkey": "rm -rf"}, SETTINGS_SCHEMA))
        self.assertTrue(validate({"schedules": [{"time": "25:00", "action": "sleep"}]}, SETTINGS_SCHEMA))
        s = Settings.from_dict(data)
        self.assertEqual((s.game_mode, s.background, s.schedules[0]["action"]), (True, "cover", "shutdown"))
        d = Settings.from_dict({"background": "neon"})
        self.assertEqual((d.background, d.remote_pc, d.remote_screen, d.game_mode), ("none", False, False, False))


# --------------------------------------------------------------------------- #
# 10. Kısayol ve komut paleti
# --------------------------------------------------------------------------- #
@unittest.skipUnless(HAS_QT, "PySide6 gerekli")
class HotkeyPaletteTests(unittest.TestCase):
    def test_parse(self):
        from launcher.ui.hotkey import parse

        self.assertEqual(parse("ctrl+alt+space"), (0x0003, 0x20))
        self.assertEqual(parse("ctrl+shift+k"), (0x0006, ord("K")))
        self.assertEqual(parse("win+f5"), (0x0008, 0x74))
        for bad in ("", "space", "ctrl+", "hyper+k", "ctrl+çç"):
            self.assertIsNone(parse(bad), bad)

    def test_palette_lists_commands(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from launcher.ui.quick import QuickLauncher

        app = QApplication.instance() or QApplication([])  # noqa: F841
        q = QuickLauncher(None)
        hits = []
        q.open([], [], {}, "linux", lambda i: None, commands=[("⏰ Zamanlayıcı", lambda: hits.append(1))])
        self.assertEqual(q.list.count(), 0)                 # boş aramada komut yok
        q.input.setText("> zaman")
        self.assertEqual(q.list.count(), 1)
        q._activate()
        self.assertEqual(hits, [1])
        q.deleteLater()


# --------------------------------------------------------------------------- #
# 12. Kart paylaşımı
# --------------------------------------------------------------------------- #
class ShareTests(unittest.TestCase):
    RAW = {"id": "hades", "name": "Hades", "category": "Oyun", "favorite": True, "autostart": True,
           "schedule": [{"time": "08:00", "action": "start"}], "requires": ["x"], "_not": "gizli",
           "profiles": {"windows": {"type": "executable", "target": "C:/Hades.exe", "pre_commands": ["echo hi"]}}}

    def test_roundtrip_strips_risky_fields(self):
        url = share.encode(self.RAW)
        self.assertTrue(url.startswith("https://custom-launcher.vercel.app/add#c="))
        item = share.decode(f"bak şuna: {url} !")
        self.assertEqual(item["name"], "Hades")
        for k in ("favorite", "autostart", "schedule", "requires", "_not"):
            self.assertNotIn(k, item)
        self.assertEqual(share.decode(url.split("#c=")[1])["id"], "hades")
        desc = dict(share.describe(item))
        self.assertIn("[pre] echo hi", desc["windows"])

    def test_bad_links(self):
        from launcher.core.errors import LauncherError

        for bad in ("", "https://custom-launcher.vercel.app/add#c=@@@", "abc", "https://x/add#c=AAAAAAAAAAAA"):
            with self.assertRaises(LauncherError):
                share.decode(bad)
        import base64
        import zlib

        evil = base64.urlsafe_b64encode(zlib.compress(json.dumps({"v": 1, "item": {"id": "x", "name": "x"}}).encode())).decode()
        with self.assertRaises(LauncherError):
            share.decode("#c=" + evil.rstrip("="))         # şemaya uymayan kart reddedilir

    def test_site_page(self):
        self.assertIn("add.js", (ROOT / "website" / "add.html").read_text(encoding="utf-8"))
        self.assertIn('DecompressionStream("deflate")', (ROOT / "website" / "add.js").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# 13. Yıllık özet
# --------------------------------------------------------------------------- #
class WrappedTests(unittest.TestCase):
    def test_build(self):
        w = wrapped.build("2026", {"a": 7200, "b": 3600, "c": 30, "araç": 9999}, {"a": 3, "b": 1, "c": 1},
                          ["01-01", "01-02", "01-03", "02-10", "02-11"], {"a": "Elden Ring", "b": "Hades"},
                          only={"a", "b", "c"})
        self.assertEqual(w.total_s, 10830)
        self.assertEqual(w.sessions, 5)
        self.assertEqual([t[0] for t in w.top], ["Elden Ring", "Hades", "c"])
        self.assertEqual((w.days, w.longest_streak, w.busiest_month), (5, 3, "01"))
        self.assertEqual(wrapped.build("2026", {}, {}, [], {}).top, [])

    @unittest.skipUnless(HAS_QT, "PySide6 gerekli")
    def test_render(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from launcher.ui.mw_play import render_wrapped

        app = QApplication.instance() or QApplication([])  # noqa: F841
        img = render_wrapped(wrapped.build("2026", {"a": 3600}, {"a": 1}, ["03-04"], {"a": "Hades"}))
        self.assertEqual((img.width(), img.height()), (1080, 1350))


if __name__ == "__main__":
    unittest.main()
