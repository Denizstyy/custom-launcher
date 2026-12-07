import importlib.util
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher import __version__, whatsnew

ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DataTests(unittest.TestCase):
    def test_latest_is_current_version(self):
        self.assertEqual(whatsnew.RELEASES[0].version, __version__)

    def test_sorted_and_bilingual(self):
        keys = [whatsnew._key(r.version) for r in whatsnew.RELEASES]
        self.assertEqual(keys, sorted(keys, reverse=True))
        for rel in whatsnew.RELEASES:
            self.assertTrue(rel.items)
            for tr, en in (rel.title, *rel.items):
                self.assertTrue(tr.strip() and en.strip())

    def test_markdown(self):
        md = whatsnew.markdown(__version__)
        self.assertIn(f"## Yenilikler — v{__version__}", md)
        self.assertIn(f"## What's new — v{__version__}", md)
        self.assertEqual(whatsnew.markdown("0.0.1"), "")
        self.assertNotIn("What's new", whatsnew.markdown(__version__, "tr"))

    def test_since(self):
        self.assertEqual([r.version for r in whatsnew.since("1.7.0", "1.9.0")], ["1.9.0", "1.8.0"])
        self.assertEqual(whatsnew.since("1.9.0", "1.9.0"), [])


class PendingTests(unittest.TestCase):
    def test_first_run_records_silently(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(whatsnew.pending(Path(d), "1.9.0", first_run=True), [])
            self.assertEqual(whatsnew.last_seen(Path(d)), "1.9.0")
            self.assertEqual(whatsnew.pending(Path(d), "1.9.0", first_run=False), [])

    def test_upgrade_from_before_feature_shows_latest_only(self):
        with tempfile.TemporaryDirectory() as d:
            shown = whatsnew.pending(Path(d), "1.9.0", first_run=False)
        self.assertEqual([r.version for r in shown], ["1.9.0"])

    def test_upgrade_shows_each_missed_version(self):
        with tempfile.TemporaryDirectory() as d:
            whatsnew.mark_seen(Path(d), "1.7.0")
            shown = whatsnew.pending(Path(d), "1.9.0", first_run=False)
        self.assertEqual([r.version for r in shown], ["1.9.0", "1.8.0"])

    def test_corrupt_state(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "whatsnew.json").write_text("bozuk", encoding="utf-8")
            self.assertIsNone(whatsnew.last_seen(Path(d)))


class EverywhereTests(unittest.TestCase):
    """README, AppStream ve winget whatsnew.py ile aynı mı (CI de denetler)."""

    def test_release_notes_check(self):
        self.assertEqual(_load_script().check(), [])

    def test_appstream_is_valid_xml(self):
        import xml.etree.ElementTree as ET

        root = ET.parse(ROOT / "packaging" / "linux" / "io.github.denizsty.CustomLauncher.metainfo.xml").getroot()
        self.assertEqual(root.find("releases/release").get("version"), __version__)


if __name__ == "__main__":
    unittest.main()
