"""Kurulu programları tarayıp apps.json öğesi önerileri üretir.

Linux  : XDG .desktop dosyaları (sistem, kullanıcı, flatpak, snap).
Windows: Başlat menüsü kısayolları (.lnk); hedefleri tek bir PowerShell çağrısıyla çözülür.
macOS  : /Applications, ~/Applications ve /System/Applications içindeki .app paketleri (Info.plist).
"""

from __future__ import annotations

import configparser
import json
import os
import plistlib
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import slugify

# .desktop Categories → launcher kategorisi
_CATEGORY_MAP = [
    ("Game", "Oyun"),
    ("Development", "Proje"), ("IDE", "Proje"), ("Graphics", "Proje"), ("3DGraphics", "Proje"),
    ("Network", "Araç"), ("WebBrowser", "Araç"), ("AudioVideo", "Araç"), ("Office", "Araç"),
]
_SKIP_CATEGORIES = {"Settings", "System", "Screensaver", "DesktopSettings", "HardwareSettings"}
_FIELD_CODE = re.compile(r"\s*%[fFuUdDnNickvm]")


@dataclass
class Candidate:
    name: str
    category: str
    source: str                      # desktop | flatpak | snap | startmenu | steam | heroic | lutris
    os_name: str
    profile: dict[str, Any]
    description: str = ""
    icon: str | None = None
    tags: list[str] = field(default_factory=list)
    key: str = ""                    # yinelenenleri ayıklamak için (hedef + argümanlar)
    hidden: bool = False             # sistem / ayar / terminal / yardımcı program (varsayılan listede gizli)

    def to_item(self) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": slugify(self.name) or "oge",
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "tags": self.tags,
            "profiles": {self.os_name: self.profile},
        }
        if self.icon:
            item["icon"] = self.icon
        return item


def _guess_category(categories: str) -> str:
    cats = set(filter(None, categories.split(";")))
    for key, value in _CATEGORY_MAP:
        if key in cats:
            return value
    return "Araç"


def profile_key(profile: dict[str, Any]) -> str:
    """İki profilin aynı programı başlatıp başlatmadığını karşılaştırmak için anahtar."""
    target = str(profile.get("target", "")).strip().lower()
    args = " ".join(profile.get("args") or []).strip().lower()
    return f"{profile.get('type')}|{os.path.basename(target)}|{args}"


# --------------------------------------------------------------------------- #
# Linux
# --------------------------------------------------------------------------- #
def desktop_dirs() -> list[tuple[Path, str]]:
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    dirs = [(data_home / "applications", "desktop")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            src = "flatpak" if "flatpak" in d else "snap" if "snapd" in d else "desktop"
            dirs.append((Path(d) / "applications", src))
    dirs += [
        (data_home / "flatpak/exports/share/applications", "flatpak"),
        (Path("/var/lib/flatpak/exports/share/applications"), "flatpak"),
        (Path("/var/lib/snapd/desktop/applications"), "snap"),
    ]
    seen, unique = set(), []
    for path, src in dirs:
        if path.is_dir() and path.resolve() not in seen:
            seen.add(path.resolve())
            unique.append((path, src))
    return unique


def parse_desktop_file(path: Path, source: str = "desktop", include_hidden: bool = False) -> Candidate | None:
    parser = configparser.RawConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # anahtarların büyük/küçük harfini koru
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError, OSError):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    e = parser["Desktop Entry"]
    if e.get("Type", "Application") != "Application":
        return None
    if e.get("Hidden", "false").lower() == "true":
        return None  # "silinmiş" girdi
    categories = e.get("Categories", "")
    hidden = (e.get("NoDisplay", "false").lower() == "true"
              or e.get("Terminal", "false").lower() == "true"
              or bool(set(filter(None, categories.split(";"))) & _SKIP_CATEGORIES))
    if hidden and not include_hidden:
        return None
    exec_line = e.get("Exec", "").strip()
    name = e.get("Name", "").strip()
    if not exec_line or not name:
        return None
    exec_line = _FIELD_CODE.sub("", exec_line).replace("%%", "%").strip()
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        return None
    # "env A=B prog" → env değişkenlerini ayır
    env: dict[str, str] = {}
    if parts and parts[0] == "env":
        parts = parts[1:]
        while parts and "=" in parts[0] and not parts[0].startswith("-"):
            k, v = parts.pop(0).split("=", 1)
            env[k] = v
    if not parts:
        return None
    profile: dict[str, Any] = {"type": "executable", "target": parts[0]}
    if parts[1:]:
        profile["args"] = parts[1:]
    if env:
        profile["env"] = env
    if e.get("Path"):
        profile["working_dir"] = e["Path"]
    if parts[0] == "flatpak":
        source = "flatpak"
    elif parts[0].startswith("/snap/"):
        source = "snap"
    cand = Candidate(
        name=name,
        category=_guess_category(categories),
        source=source,
        os_name="linux",
        profile=profile,
        description=e.get("Comment", "").strip(),
        icon=e.get("Icon") or None,
        tags=[source] if source in ("flatpak", "snap") else [],
        hidden=hidden,
    )
    cand.key = profile_key(profile)
    return cand


def scan_linux(include_hidden: bool = False) -> list[Candidate]:
    found: dict[str, Candidate] = {}
    for directory, source in desktop_dirs():
        for path in sorted(directory.glob("*.desktop")):
            cand = parse_desktop_file(path, source, include_hidden)
            if cand and cand.key not in found and path.stem != "custom-launcher":
                found[cand.key] = cand
    return sorted(found.values(), key=lambda c: c.name.casefold())


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #
_PS_RESOLVE = r"""
$sh = New-Object -ComObject WScript.Shell
$dirs = @("$env:ProgramData\Microsoft\Windows\Start Menu\Programs", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")
$out = foreach ($d in $dirs) { if (Test-Path $d) { Get-ChildItem $d -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {
  try { $l = $sh.CreateShortcut($_.FullName)
        [pscustomobject]@{ name = $_.BaseName; lnk = $_.FullName; target = $l.TargetPath; args = $l.Arguments;
                           cwd = $l.WorkingDirectory; desc = $l.Description; folder = $_.Directory.Name } } catch {} } } }
$out | ConvertTo-Json -Compress
"""
_WIN_SKIP = re.compile(r"uninstall|kaldır|readme|help|yardım|documentation|website|license|lisans|release notes", re.I)


def scan_windows(include_hidden: bool = False) -> list[Candidate]:
    try:
        cp = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_RESOLVE],
                            capture_output=True, text=True, timeout=60,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(cp.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(rows, dict):
        rows = [rows]
    found: dict[str, Candidate] = {}
    for r in rows:
        name, target = (r.get("name") or "").strip(), (r.get("target") or "").strip()
        if not name:
            continue
        skip = bool(_WIN_SKIP.search(name))
        if skip and not include_hidden:
            continue
        if target.lower().endswith(".exe"):
            profile: dict[str, Any] = {"type": "executable", "target": target.replace("\\", "/")}
            args = (r.get("args") or "").strip()
            if args:
                profile["args"] = _split_windows_args(args)
            if r.get("cwd"):
                profile["working_dir"] = r["cwd"].replace("\\", "/")
        else:
            # UWP / Store uygulamaları gibi hedefi olmayan kısayollar kısayolun kendisiyle açılır.
            profile = {"type": "command", "target": f'start "" "{r.get("lnk")}"'}
        cand = Candidate(name=name, category=_guess_windows_category(name, r.get("folder", "")),
                         source="startmenu", os_name="windows", profile=profile,
                         description=(r.get("desc") or "").strip(), hidden=skip)
        cand.key = profile_key(profile)
        found.setdefault(cand.key, cand)
    return sorted(found.values(), key=lambda c: c.name.casefold())


def _split_windows_args(text: str) -> list[str]:
    return [a.strip('"') for a in re.findall(r'"[^"]*"|\S+', text)]


def _guess_windows_category(name: str, folder: str) -> str:
    text = f"{name} {folder}".lower()
    if re.search(r"game|oyun|steam|epic|riot|battle\.net|ubisoft|ea app|gog", text):
        return "Oyun"
    if re.search(r"visual studio|code|git|python|node|android studio|jetbrains|intellij|pycharm|unity|godot|blender", text):
        return "Proje"
    return "Araç"


# --------------------------------------------------------------------------- #
# macOS
# --------------------------------------------------------------------------- #
# LSApplicationCategoryType → launcher kategorisi
_MAC_CATEGORY = [
    ("games", "Oyun"),
    ("developer-tools", "Proje"), ("graphics-design", "Proje"), ("video", "Araç"),
]
# Ayarlar, yardımcı ve sistem bileşenleri (varsayılan listede gizli)
_MAC_HIDDEN = re.compile(r"uninstall|kaldır|updater|helper|crash ?reporter|installer|migration assistant|"
                         r"boot camp|system information|feedback assistant|ticket viewer", re.I)


def mac_app_dirs() -> list[tuple[Path, str]]:
    home = Path.home()
    return [(Path("/Applications"), "applications"), (home / "Applications", "user-applications"),
            (Path("/System/Applications"), "system"), (Path("/Applications/Utilities"), "utilities"),
            (Path("/System/Applications/Utilities"), "system")]


def read_info_plist(app: Path) -> dict[str, Any]:
    try:
        with (app / "Contents" / "Info.plist").open("rb") as fh:
            data = plistlib.load(fh)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}
    return data if isinstance(data, dict) else {}


def mac_app_icon(app: Path, info: dict[str, Any]) -> str | None:
    """CFBundleIconFile → Contents/Resources/<ad>.icns (Qt'nin icns eklentisi okur)."""
    name = str(info.get("CFBundleIconFile") or info.get("CFBundleIconName") or "").strip()
    if not name:
        return None
    res = app / "Contents" / "Resources"
    for cand in (res / name, res / f"{name}.icns"):
        if cand.is_file():
            return str(cand)
    return None


def _mac_category(info: dict[str, Any], name: str) -> str:
    kind = str(info.get("LSApplicationCategoryType") or "").rsplit(".", 1)[-1]
    if kind.endswith("-games") or kind == "games":
        return "Oyun"
    for key, value in _MAC_CATEGORY:
        if kind == key:
            return value
    return _guess_windows_category(name, "")


def parse_app_bundle(app: Path, source: str, include_hidden: bool = False) -> Candidate | None:
    info = read_info_plist(app)
    if info.get("LSUIElement") in (True, "1", 1) or info.get("LSBackgroundOnly") in (True, "1", 1):
        return None  # menü çubuğu / arka plan bileşeni
    name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem).strip() or app.stem
    hidden = bool(_MAC_HIDDEN.search(name)) or source == "utilities"
    if hidden and not include_hidden:
        return None
    profile: dict[str, Any] = {"type": "executable", "target": str(app)}
    home = str(Path.home())
    if profile["target"].startswith(home + "/"):
        profile["target"] = "${HOME}" + profile["target"][len(home):]
    cand = Candidate(name=name, category=_mac_category(info, name), source="macapp", os_name="macos",
                     profile=profile, description=str(info.get("CFBundleIdentifier") or ""),
                     icon=mac_app_icon(app, info), hidden=hidden)
    cand.key = profile_key(profile)
    return cand


def scan_macos(include_hidden: bool = False) -> list[Candidate]:
    found: dict[str, Candidate] = {}
    for directory, source in mac_app_dirs():
        try:
            apps = sorted(p for p in directory.iterdir() if p.suffix.lower() == ".app" and p.is_dir())
        except OSError:
            continue
        for app in apps:
            if app.stem == "Custom Launcher":
                continue
            cand = parse_app_bundle(app, source, include_hidden)
            if cand and cand.key not in found:
                found[cand.key] = cand
    return sorted(found.values(), key=lambda c: c.name.casefold())


def scan_installed(os_name: str) -> list[Candidate]:
    if os_name == "windows":
        return scan_windows()
    if os_name == "macos":
        return scan_macos()
    return scan_linux()
