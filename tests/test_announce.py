import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)
from launcher.core import announce

ROOT = Path(__file__).resolve().parents[1]
BASE = {"id": "a1", "title": {"tr": "Başlık", "en": "Title"}, "message": {"tr": "Mesaj", "en": "Message"},
        "url": "https://github.com/Denizstyy/custom-launcher/releases/latest"}


class AnnounceTests(unittest.TestCase):
    def test_parse_language_and_fields(self):
        ann = announce.parse(BASE, "en", "1.14.0")
        self.assertEqual((ann.title, ann.message, ann.url), ("Title", "Message", BASE["url"]))
        self.assertEqual(announce.parse(BASE, "tr", "1.14.0").message, "Mesaj")

    def test_empty_or_invalid_means_no_announcement(self):
        for data in ({}, [], None, {"id": "x"}, {"id": "", "message": "m"}, {"message": "m"}):
            self.assertIsNone(announce.parse(data, "tr", "1.14.0"), data)

    def test_version_window_and_expiry(self):
        d = dict(BASE, min_version="1.14.0", max_version="1.15.9")
        self.assertIsNone(announce.parse(d, "tr", "1.13.0"))
        self.assertIsNone(announce.parse(d, "tr", "1.16.0"))
        self.assertIsNotNone(announce.parse(d, "tr", "1.15.2"))
        d = dict(BASE, until="2027-01-01")
        self.assertIsNotNone(announce.parse(d, "tr", today=dt.date(2026, 12, 31)))
        self.assertIsNone(announce.parse(d, "tr", today=dt.date(2027, 1, 2)))

    def test_only_safe_links_are_kept(self):
        for bad in ("http://github.com/Denizstyy/custom-launcher", "https://evil.example/x",
                    "https://github.com/someone-else/repo", "https://github.com/Denizstyy/custom-launcher-evil",
                    "https://user@github.com/Denizstyy/custom-launcher", "javascript:alert(1)", 5):
            self.assertIsNone(announce.parse(dict(BASE, url=bad), "tr", "1.14.0").url, bad)
        self.assertIsNotNone(announce.safe_url("https://custom-launcher.vercel.app/docs"))

    def test_seen_is_remembered(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(announce, "fetch", return_value=BASE):
            self.assertEqual(announce.pending(Path(d), "tr").id, "a1")
            announce.mark_seen(Path(d), "a1")
            self.assertIsNone(announce.pending(Path(d), "tr"))

    def test_network_error_is_silent(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(announce, "fetch", side_effect=OSError("x")):
            self.assertIsNone(announce.pending(Path(d), "tr"))

    def test_published_file_is_valid(self):
        data = json.loads((ROOT / "website" / "announcement.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        if data.get("url"):
            self.assertIsNotNone(announce.safe_url(data["url"]))


if __name__ == "__main__":
    unittest.main()
