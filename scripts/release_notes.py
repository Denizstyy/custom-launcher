#!/usr/bin/env python3
"""Sürüm notları (tek kaynak: src/launcher/whatsnew.py).

  python3 scripts/release_notes.py 1.9.0          → GitHub sürüm notu (Markdown, Türkçe + İngilizce)
  python3 scripts/release_notes.py --appstream    → metainfo.xml için <release> öğeleri
  python3 scripts/release_notes.py --check        → sürüm numarası, README, AppStream ve winget güncel mi?
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from launcher import __version__, whatsnew  # noqa: E402

METAINFO = ROOT / "packaging" / "linux" / "io.github.denizsty.CustomLauncher.metainfo.xml"
WINGET = ROOT / "packaging" / "winget" / "manifests" / "d" / "Denizsty" / "CustomLauncher"


def appstream(limit: int = 5) -> str:
    out = []
    for rel in whatsnew.RELEASES[:limit]:
        items = "".join(f"\n          <li>{escape(it[1])}</li>" for it in rel.items)
        out.append(f'    <release version="{rel.version}" date="{rel.date}">\n      <description>\n'
                   f'        <ul>{items}\n        </ul>\n      </description>\n    </release>')
    return "\n".join(out)


def check() -> list[str]:
    errors = []
    latest = whatsnew.RELEASES[0]
    if latest.version != __version__:
        errors.append(f"whatsnew.py'deki ilk sürüm ({latest.version}) __version__ ({__version__}) ile aynı değil")
    for rel in whatsnew.RELEASES:
        if not rel.items or any(not tr.strip() or not en.strip() for tr, en in rel.items):
            errors.append(f"{rel.version}: boş ya da tek dilli madde var")
    meta = METAINFO.read_text(encoding="utf-8")
    if appstream() not in meta:
        errors.append(f"{METAINFO.name} güncel değil → python3 scripts/release_notes.py --appstream")
    for readme, head in (("README.md", f"### Yenilikler (v{__version__})"),
                         ("README.en.md", f"### What's new (v{__version__})")):
        if head not in (ROOT / readme).read_text(encoding="utf-8"):
            errors.append(f"{readme}: '{head}' bölümü yok")
    locale = WINGET / __version__ / "Denizsty.CustomLauncher.locale.en-US.yaml"
    if locale.exists() and "ReleaseNotes:" not in locale.read_text(encoding="utf-8"):
        errors.append(f"winget {__version__}: ReleaseNotes yok")
    return errors


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--check":
        errors = check()
        for e in errors:
            print("✘", e, file=sys.stderr)
        return 1 if errors else 0
    if argv and argv[0] == "--appstream":
        print(appstream())
        return 0
    version = (argv[0] if argv else __version__).lstrip("v")
    notes = whatsnew.markdown(version)
    if not notes:
        print(f"whatsnew.py'de {version} yok", file=sys.stderr)
        return 1
    print(notes, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
