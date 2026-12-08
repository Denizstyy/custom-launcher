#!/usr/bin/env python3
"""winget tanımlarını yeni sürüm için üretir (şablon: packaging/winget/.../<en yeni sürüm>/).

  python3 scripts/winget_manifests.py --version 1.11.0 --sha256 <kurulum özeti> --out <klasör> [--date 2026-12-09]

Değiştirilenler: PackageVersion, InstallerUrl, InstallerSha256, ReleaseDate, ReleaseNotesUrl ve
ReleaseNotes (src/launcher/whatsnew.py'den, Türkçe + İngilizce). Geri kalan her şey şablondan aynen gelir.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from launcher import whatsnew  # noqa: E402

BASE = ROOT / "packaging" / "winget" / "manifests" / "d" / "Denizsty" / "CustomLauncher"


def _key(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", v))


def template_dir() -> Path:
    dirs = [d for d in BASE.iterdir() if d.is_dir() and re.fullmatch(r"\d+(\.\d+)*", d.name)]
    return max(dirs, key=lambda d: _key(d.name))


def render(text: str, old: str, version: str, sha256: str, day: str, locale: str | None) -> str:
    text = text.replace(f"PackageVersion: {old}", f"PackageVersion: {version}")
    text = re.sub(r"releases/download/v[^/]+/", f"releases/download/v{version}/", text)
    text = re.sub(r"releases/tag/v\S+", f"releases/tag/v{version}", text)
    text = re.sub(r"InstallerSha256: \S+", f"InstallerSha256: {sha256.upper()}", text)
    text = re.sub(r"ReleaseDate: \S+", f"ReleaseDate: {day}", text)
    rel = whatsnew.get(version)
    if rel is not None and locale is not None and "ReleaseNotes:" in text:
        idx = 0 if locale.startswith("tr") else 1
        notes = "ReleaseNotes: |-\n" + "\n".join("  - " + it[idx].replace('"', "'") for it in rel.items) + "\n"
        text = re.sub(r"ReleaseNotes: \|-\n(?:  .*\n)+", lambda _m: notes, text)
    return text


def generate(version: str, sha256: str, out: Path, day: str | None = None) -> list[Path]:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
        raise SystemExit("--sha256 64 haneli onaltılık olmalı")
    src = template_dir()
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for f in sorted(src.glob("*.yaml")):
        m = re.search(r"\.locale\.([A-Za-z-]+)\.yaml$", f.name)
        text = render(f.read_text(encoding="utf-8"), src.name, version, sha256, day or date.today().isoformat(),
                      m.group(1) if m else None)
        target = out / f.name
        target.write_text(text, encoding="utf-8")
        written.append(target)
    return written


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--date")
    a = ap.parse_args(argv)
    for p in generate(a.version.lstrip("v"), a.sha256, a.out, a.date):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
