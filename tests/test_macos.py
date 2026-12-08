import os
import plistlib
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher import paths
from launcher.core import dualboot, platform, runner, scanner, system
from launcher.core.errors import explain_exit_code
from launcher.core.models import AppItem, DriveSpec, Settings, Status, is_posix
from launcher.core.platform import PathResolver, check_item, current_os, drive_status, mount_command
from launcher.core.schema import ITEM_SCHEMA, validate


def make_app(base: Path, name: str, info: dict) -> Path:
    app = base / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    with (app / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(info, fh)
    return app


class DetectionTests(unittest.TestCase):
    def test_current_os(self):
        with mock.patch.object(platform.sys, "platform", "darwin"):
            self.assertEqual(current_os(), "macos")
        with mock.patch.object(platform.sys, "platform", "linux"):
            self.assertEqual(current_os(), "linux")
        with mock.patch.object(platform.sys, "platform", "win32"):
            self.assertEqual(current_os(), "windows")

    def test_posix(self):
        self.assertTrue(is_posix("macos"))
        self.assertTrue(is_posix("linux"))
        self.assertFalse(is_posix("windows"))

    def test_user_root(self):
        with mock.patch.object(paths.sys, "platform", "darwin"), mock.patch.dict(os.environ, {}, clear=False) as env:
            env.pop("CUSTOM_LAUNCHER_HOME", None)
            root = paths.user_root()
        self.assertEqual(root, Path.home() / "Library" / "Application Support" / "CustomLauncher")

    def test_exit_codes_are_posix(self):
        self.assertEqual(explain_exit_code(127, "macos"), explain_exit_code(127, "linux"))
        self.assertEqual(explain_exit_code(-9, "macos"), explain_exit_code(-9, "linux"))


class ProfileTests(unittest.TestCase):
    def test_schema_accepts_macos_profile(self):
        raw = {"id": "safari", "name": "Safari", "category": "Web",
               "profiles": {"macos": {"type": "executable", "target": "/Applications/Safari.app"}}}
        self.assertEqual(validate(raw, ITEM_SCHEMA, "safari"), [])
        item = AppItem.from_dict(raw)
        self.assertIsNotNone(item.profile_for("macos"))
        self.assertIsNone(item.profile_for("linux"))

    def test_drive_root(self):
        spec = DriveSpec("GAMES", linux="/mnt/games", windows="D:\\", macos="/Volumes/Games")
        self.assertEqual(spec.root_for("macos"), "/Volumes/Games")
        self.assertEqual(spec.root_for("linux"), "/mnt/games")
        s = Settings.from_dict({"drives": {"GAMES": {"macos": "/Volumes/Games"}}})
        self.assertEqual(s.drives["GAMES"].macos, "/Volumes/Games")
        resolver = PathResolver(s.drives, "macos", Path("/"))
        self.assertEqual(resolver.expand_path("${GAMES}/x"), "/Volumes/Games/x")

    def test_drive_status_and_mount(self):
        with tempfile.TemporaryDirectory() as d:
            vol = Path(d) / "Games"
            spec = DriveSpec("G", macos=str(vol), device="disk4s1")
            self.assertFalse(drive_status(spec, "macos").mounted)
            vol.mkdir()
            (vol / "x").write_text("x")
            self.assertTrue(drive_status(spec, "macos").mounted)
        with mock.patch.object(platform.shutil, "which", return_value="/usr/sbin/diskutil"):
            self.assertEqual(mount_command(spec, "macos"), ["diskutil", "mount", "disk4s1"])
            linux_dev = DriveSpec("G", macos="/Volumes/G", device="/dev/disk/by-uuid/ABCD")
            self.assertIsNone(mount_command(linux_dev, "macos"))  # Linux'un aygıt yolu macOS'te geçersiz


class AppBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.app = make_app(self.base, "Foo Bar", {"CFBundleName": "Foo Bar", "CFBundleIdentifier": "com.example.foo",
                                                   "CFBundleIconFile": "AppIcon",
                                                   "LSApplicationCategoryType": "public.app-category.games"})
        (self.app / "Contents" / "Resources" / "AppIcon.icns").write_bytes(b"icns")

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_uses_open_and_quit(self):
        item = AppItem.from_dict({"id": "foo", "name": "Foo", "category": "Oyun",
                                  "profiles": {"macos": {"type": "executable", "target": str(self.app),
                                                         "args": ["--fullscreen"]}}})
        resolver = PathResolver({}, "macos", self.base)
        self.assertEqual(check_item(item, resolver).status, Status.READY)  # .app klasörü geçerli hedef
        plan = runner.build_plan(item, resolver, Settings())
        main = [s for s in plan.steps if s.phase == "main"][0]
        self.assertEqual(main.argv, ["open", "-W", str(self.app), "--args", "--fullscreen"])
        self.assertEqual(shlex.split(plan.stop_command),
                         ["osascript", "-e", 'tell application id "com.example.foo" to quit'])

    def test_quit_by_name_without_plist_id(self):
        app = make_app(self.base, "Plain", {"CFBundleName": "Plain"})
        _argv, stop = runner.mac_app_commands(str(app), [])
        self.assertIn('tell application "Plain" to quit', stop)

    def test_plain_executable_still_needs_x_bit(self):
        exe = self.base / "tool"
        exe.write_text("#!/bin/sh\n")
        item = AppItem.from_dict({"id": "t", "name": "T", "category": "Araç",
                                  "profiles": {"macos": {"type": "executable", "target": str(exe)}}})
        self.assertEqual(check_item(item, PathResolver({}, "macos", self.base)).status, Status.ERROR)

    def test_parse_app_bundle(self):
        cand = scanner.parse_app_bundle(self.app, "applications")
        self.assertEqual(cand.name, "Foo Bar")
        self.assertEqual(cand.os_name, "macos")
        self.assertEqual(cand.category, "Oyun")
        self.assertEqual(cand.profile, {"type": "executable", "target": str(self.app)})
        self.assertTrue(cand.icon.endswith("AppIcon.icns"))

    def test_background_and_helper_apps_hidden(self):
        bg = make_app(self.base, "Agent", {"CFBundleName": "Agent", "LSUIElement": True})
        self.assertIsNone(scanner.parse_app_bundle(bg, "applications"))
        upd = make_app(self.base, "Foo Updater", {"CFBundleName": "Foo Updater"})
        self.assertIsNone(scanner.parse_app_bundle(upd, "applications"))
        self.assertTrue(scanner.parse_app_bundle(upd, "applications", include_hidden=True).hidden)

    def test_scan_macos(self):
        with mock.patch.object(scanner, "mac_app_dirs", return_value=[(self.base, "applications")]):
            found = scanner.scan_macos()
        self.assertEqual([c.name for c in found], ["Foo Bar"])
        with mock.patch.object(scanner, "scan_macos", return_value=found) as scan:
            self.assertEqual(scanner.scan_installed("macos"), found)
        scan.assert_called_once()


class CommandTests(unittest.TestCase):
    def test_terminal_uses_terminal_app(self):
        warnings: list[str] = []
        argv = runner.terminal_argv(["ssh", "server"], "macos", warnings)
        self.assertEqual(argv[0], "osascript")
        self.assertIn('do script "ssh server"', argv[2])
        self.assertTrue(warnings)

    def test_elevate_uses_admin_prompt(self):
        step = runner.Step("main", "x", argv=["/usr/bin/touch", "/etc/x y"])
        runner._elevate(step, "macos", Settings())
        self.assertEqual(step.argv[:2], ["osascript", "-e"])
        self.assertIn("with administrator privileges", step.argv[2])
        self.assertIn("'/etc/x y'", step.argv[2])

    def test_applescript_escaping(self):
        self.assertEqual(runner._applescript_str('a "b" \\c'), '"a \\"b\\" \\\\c"')

    def test_open_path(self):
        with mock.patch.object(platform.subprocess, "Popen") as popen:
            platform.open_path("/tmp/x", "macos")
        self.assertEqual(popen.call_args[0][0], ["open", "/tmp/x"])


class DualBootAndDrivesTests(unittest.TestCase):
    def test_power_button_hidden(self):
        self.assertFalse(dualboot.detect("macos").detected)
        self.assertFalse(dualboot.resolve("on", None, "macos"))
        self.assertTrue(dualboot.resolve("on", None, "linux"))

    def test_diskutil_info(self):
        fs, uuid, dev, size = system.parse_diskutil_info(
            {"FilesystemType": "ntfs", "VolumeUUID": "AB-CD", "DeviceIdentifier": "disk4s2", "TotalSize": 500_000_000_000})
        self.assertEqual((fs, uuid, dev, size), ("ntfs", "AB-CD", "disk4s2", "500G"))

    def test_merge_keeps_linux_device(self):
        drives = {"GAMES": {"label": "Games", "linux": "/mnt/g", "device": "/dev/disk/by-uuid/AB", "uuid": "AB"}}
        detected = [system.DetectedDrive("GAMES_2", "Games", "/Volumes/Games", "ntfs", "AB", "disk4s1", "", False)]
        out = system.merge_detected(drives, detected, "macos")
        self.assertEqual(out["GAMES"]["macos"], "/Volumes/Games")
        self.assertEqual(out["GAMES"]["device"], "/dev/disk/by-uuid/AB")


class LoginItemTests(unittest.TestCase):
    def test_launch_agent(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(system.sys, "platform", "darwin"), \
                mock.patch.object(system.Path, "home", return_value=Path(d)):
            self.assertFalse(system.autostart_enabled())
            system.set_autostart(True)
            agent = Path(d) / "Library" / "LaunchAgents" / "io.github.denizsty.CustomLauncher.plist"
            data = plistlib.loads(agent.read_bytes())
            self.assertTrue(system.autostart_enabled())
            system.set_autostart(False)
            self.assertFalse(agent.exists())
        self.assertTrue(data["RunAtLoad"])
        self.assertEqual(data["ProgramArguments"][-1], "--minimized")


class ExternalBundleTests(unittest.TestCase):
    def test_process_inside_app_bundle_matches(self):
        class P:
            def __init__(self, pid, exe):
                self.info = {"pid": pid, "exe": exe}
        with tempfile.TemporaryDirectory() as d:
            app = make_app(Path(d), "Foo", {"CFBundleName": "Foo"})
            inner = app / "Contents" / "MacOS" / "Foo"
            inner.write_text("x")
            other = Path(d) / "Bar"
            other.write_text("x")
            procs = [P(10, str(other)), P(11, str(inner))]
            fake = mock.Mock(process_iter=lambda attrs: procs)
            with mock.patch.dict("sys.modules", {"psutil": fake}):
                self.assertEqual(system.find_external({"foo": str(app), "bar": str(other)}, set()),
                                 {"foo": 11, "bar": 10})
                self.assertEqual(system.find_external({"foo": str(app)}, {11}), {})


if __name__ == "__main__":
    unittest.main()
