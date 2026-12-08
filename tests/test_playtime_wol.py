import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import playtime, runner, wol
from launcher.core.models import AppItem, Settings, Status
from launcher.core.platform import PathResolver, check_item
from launcher.core.schema import ITEM_SCHEMA, SETTINGS_SCHEMA, validate

ROOT = Path(__file__).resolve().parents[1]

LOCALCONFIG = '''"UserLocalConfigStore"
{
	"Software"
	{
		"Valve"
		{
			"Steam"
			{
				"apps"
				{
					"620"
					{
						"LastPlayed"		"1796000000"
						"Playtime"		"754"
						"Playtime2wks"		"95"
						"cloud" { "last_sync_state" "synchronized" }
					}
					"440"
					{
						"Playtime"		"12"
					}
					"999"
					{
						"cloud" { "quota" "1" }
					}
				}
			}
		}
	}
}
'''


class SteamPlaytimeTests(unittest.TestCase):
    def test_parse(self):
        data = playtime.parse_localconfig(LOCALCONFIG)
        self.assertEqual(set(data), {"620", "440"})   # süresi/tarihi olmayan uygulama atlanır
        self.assertEqual((data["620"].minutes, data["620"].recent_minutes), (754, 95))
        self.assertEqual(data["620"].last_played, datetime.fromtimestamp(1796000000))
        self.assertIsNone(data["440"].last_played)
        self.assertEqual(playtime.parse_localconfig("bozuk"), {})

    def test_case_insensitive_keys(self):
        self.assertIn("620", playtime.parse_localconfig(LOCALCONFIG.replace('"apps"', '"Apps"')))

    def test_merge_accounts(self):
        a = playtime.parse_localconfig(LOCALCONFIG)
        b = {"620": playtime.SteamPlay(800, 5, datetime(2020, 1, 1)), "10": playtime.SteamPlay(3, 0, None)}
        m = playtime.merge(a, b)
        self.assertEqual(m["620"].minutes, 800)
        self.assertEqual(m["620"].recent_minutes, 95)
        self.assertEqual(m["620"].last_played, datetime.fromtimestamp(1796000000))  # daha yeni olan
        self.assertIn("10", m)

    def test_load_from_steam_dir(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "userdata" / "123" / "config"
            cfg.mkdir(parents=True)
            (cfg / "localconfig.vdf").write_text(LOCALCONFIG)
            with mock.patch("launcher.core.games.steam_roots", return_value=[Path(d)]):
                self.assertEqual(playtime.load_steam("linux")["620"].minutes, 754)

    def test_combine(self):
        steam = playtime.SteamPlay(120, 30, datetime(2026, 12, 1))
        info = playtime.combine(60.0, datetime(2026, 11, 1), steam)
        self.assertEqual((info.seconds, info.from_steam, info.recent_minutes), (7200, True, 30))
        self.assertEqual(info.last_played, datetime(2026, 12, 1))
        own = playtime.combine(9000.0, datetime(2026, 12, 5), steam)
        self.assertEqual((own.seconds, own.from_steam, own.last_played), (9000.0, False, datetime(2026, 12, 5)))
        self.assertEqual(playtime.combine(0, None, None).seconds, 0)

    def test_format(self):
        self.assertEqual(playtime.format_hours(45 * 3600), "45 sa")
        self.assertEqual(playtime.format_hours(5400), "1,5 sa")
        self.assertEqual(playtime.format_hours(5400, "en"), "1.5 h")
        self.assertEqual(playtime.format_hours(600, "en"), "10 min")

    def test_sort_setting(self):
        for value in ("playtime", "recent", "forgotten"):
            self.assertEqual(validate({"sort": value}, SETTINGS_SCHEMA, "s"), [])


class WakeOnLanTests(unittest.TestCase):
    def test_normalize(self):
        for text in ("aa:bb:cc:dd:ee:ff", "AA-BB-CC-DD-EE-FF", "aabb.ccdd.eeff", "AABBCCDDEEFF"):
            self.assertEqual(wol.normalize_mac(text), "AA:BB:CC:DD:EE:FF")
        for bad in ("", "AA:BB:CC", "GG:BB:CC:DD:EE:FF", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
            with self.assertRaises(ValueError):
                wol.normalize_mac(bad)

    def test_magic_packet(self):
        p = wol.magic_packet("01:23:45:67:89:ab")
        self.assertEqual(len(p), 102)
        self.assertEqual(p[:6], b"\xff" * 6)
        self.assertEqual(p[6:12], bytes.fromhex("0123456789ab"))
        self.assertEqual(p[6:], bytes.fromhex("0123456789ab") * 16)

    def test_send_uses_broadcast(self):
        sock = mock.MagicMock()
        with mock.patch.object(wol.socket, "socket") as factory:
            factory.return_value.__enter__.return_value = sock
            sent = wol.send("01:23:45:67:89:ab", "192.168.1.255")
        self.assertEqual(sent, ["192.168.1.255:9", "192.168.1.255:7"])
        sock.setsockopt.assert_called_with(wol.socket.SOL_SOCKET, wol.socket.SO_BROADCAST, 1)
        self.assertEqual(sock.sendto.call_args_list[0].args, (wol.magic_packet("0123456789ab"), ("192.168.1.255", 9)))

    def test_send_really_reaches_a_listener(self):
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rx:
            rx.bind(("127.0.0.1", 0))
            rx.settimeout(2)
            port = rx.getsockname()[1]
            with mock.patch.object(wol, "PORTS", (port,)):
                wol.send("01:23:45:67:89:ab", "127.0.0.1")
            data, _ = rx.recvfrom(200)
        self.assertEqual(data, wol.magic_packet("01:23:45:67:89:ab"))

    def _item(self, target="AA:BB:CC:DD:EE:FF", **extra):
        return AppItem.from_dict({"id": "oyun-pc", "name": "Oyun PC", "category": "Araç",
                                  "profiles": {"linux": {"type": "wol", "target": target, **extra}}})

    def test_plan_check_schema(self):
        resolver = PathResolver({}, "linux", ROOT)
        item = self._item(broadcast="192.168.1.255")
        plan = runner.build_plan(item, resolver, Settings())
        self.assertEqual(plan.wol, ("AA:BB:CC:DD:EE:FF", "192.168.1.255"))
        self.assertIsNone(plan.main)
        self.assertIn("Wake-on-LAN", plan.describe())
        self.assertEqual(check_item(item, resolver).status, Status.READY)
        self.assertEqual(check_item(self._item("yanlis"), resolver).status, Status.ERROR)
        raw = {"id": "a", "name": "A", "category": "Araç",
               "profiles": {"linux": {"type": "wol", "target": "AA:BB:CC:DD:EE:FF", "broadcast": "10.0.0.255"}}}
        self.assertEqual(validate(raw, ITEM_SCHEMA, "a"), [])

    def test_runner_sends_packet(self):
        from tests.test_runner import Recorder

        rec = Recorder()
        with tempfile.TemporaryDirectory() as d:
            from launcher.core.history import History

            r = runner.ProcessRunner(Settings(), Path(d) / "logs", History(Path(d) / "h.json"), rec.callbacks())
            plan = runner.build_plan(self._item(), PathResolver({}, "linux", ROOT), Settings())
            with mock.patch.object(wol, "send", return_value=["255.255.255.255:9"]) as send:
                r.launch(plan).join(5)
        send.assert_called_once_with("AA:BB:CC:DD:EE:FF", None)
        self.assertIn("AA:BB:CC:DD:EE:FF", rec.text("info"))
        self.assertFalse(rec.errors)
        self.assertEqual(rec.finished, [0])


if __name__ == "__main__":
    unittest.main()
