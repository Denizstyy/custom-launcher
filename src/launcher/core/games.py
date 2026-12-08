"""Oyun kütüphanelerini tarar: Steam (iki OS'in diskleri dahil), Heroic (Epic/GOG), Lutris, Epic, GOG,
Ubisoft, EA, Battle.net, Riot, Xbox / Game Pass, Amazon Games, itch.io ve Minigalaxy.

Bulunan oyunlar `steam://rungameid/<id>`, `heroic://launch/...`, `lutris:rungameid/<id>`
URL'leriyle başlatılır; böylece aynı kart hem Linux'ta hem Windows'ta çalışır.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from .models import DriveSpec
from . import vr
from .scanner import Candidate

# Oyun olmayan Steam araçları
_STEAM_SKIP = re.compile(r"proton|steam linux runtime|steamworks|redistributable|soundtrack|dedicated server|sdk$", re.I)


# --------------------------------------------------------------------------- #
# Basit VDF (Valve KeyValues) ayrıştırıcı
# --------------------------------------------------------------------------- #
_VDF_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def parse_vdf(text: str) -> dict[str, Any]:
    stack: list[dict[str, Any]] = [{}]
    key: str | None = None
    for m in _VDF_TOKEN.finditer(text):
        string, brace = m.group(1), m.group(2)
        if brace == "{":
            new: dict[str, Any] = {}
            stack[-1][key or ""] = new
            stack.append(new)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = string.replace("\\\\", "\\")
        else:
            stack[-1][key] = string.replace("\\\\", "\\")
            key = None
    return stack[0]


def to_alias_path(path: str, drives: dict[str, DriveSpec], os_name: str) -> str:
    """'/run/media/u/WIN/Games' → '${WIN_C}/Games' (yol bir sürücü kökünün altındaysa)."""
    norm = path.replace("\\", "/")
    best = None
    for spec in drives.values():
        root = (spec.root_for(os_name) or "").replace("\\", "/").rstrip("/")
        if root and (norm == root or norm.lower().startswith(root.lower() + "/")):
            if best is None or len(root) > len(best[1]):
                best = (spec.name, root)
    if best:
        return "${" + best[0] + "}" + norm[len(best[1]):]
    return norm


# --------------------------------------------------------------------------- #
# Steam
# --------------------------------------------------------------------------- #
def steam_roots(os_name: str, drives: dict[str, DriveSpec]) -> list[Path]:
    home = Path.home()
    roots: list[Path] = []
    if os_name == "linux":
        roots += [home / ".steam/steam", home / ".local/share/Steam",
                  home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    elif os_name == "macos":
        roots.append(home / "Library" / "Application Support" / "Steam")
    else:
        roots.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.insert(0, Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError:
            pass
    # Diğer işletim sisteminin diskindeki Steam (ör. Linux'tan bağlı Windows C:)
    for spec in drives.values():
        root = spec.root_for(os_name)
        if root:
            roots.append(Path(root) / "Program Files (x86)" / "Steam")
    unique, seen = [], set()
    for r in roots:
        try:
            key = r.resolve()
        except OSError:
            continue
        if (r / "steamapps").is_dir() and key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def _steam_cover(root: Path, appid: str) -> str | None:
    cache = root / "appcache" / "librarycache"
    for p in (cache / appid / "library_600x900.jpg", cache / f"{appid}_library_600x900.jpg",
              cache / appid / "header.jpg", cache / f"{appid}_header.jpg"):
        if p.is_file():
            return str(p)
    folder = cache / appid
    if folder.is_dir():  # yeni düzende dosyalar alt klasörlerde (hash adlı) olabilir
        for p in folder.rglob("library_600x900*.jpg"):
            return str(p)
    return None


def scan_steam(os_name: str, drives: dict[str, DriveSpec]) -> list[Candidate]:
    found: dict[str, Candidate] = {}
    for root in steam_roots(os_name, drives):
        libraries = {root / "steamapps"}
        try:
            vdf = parse_vdf((root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
            for entry in (vdf.get("libraryfolders") or {}).values():
                if isinstance(entry, dict) and entry.get("path"):
                    libraries.add(Path(entry["path"]) / "steamapps")
        except OSError:
            pass
        for lib in libraries:
            if not lib.is_dir():
                continue
            for manifest in lib.glob("appmanifest_*.acf"):
                try:
                    state = parse_vdf(manifest.read_text(encoding="utf-8", errors="replace")).get("AppState", {})
                except OSError:
                    continue
                appid, name = state.get("appid"), state.get("name")
                if not appid or not name or appid in found or _STEAM_SKIP.search(name):
                    continue
                install = lib / "common" / state.get("installdir", "")
                profile: dict[str, Any] = {"type": "url", "target": f"steam://rungameid/{appid}"}
                if install.is_dir():
                    profile["check_path"] = to_alias_path(str(install), drives, os_name)
                tags = ["steam"]
                category = "Oyun"
                if appid == vr.STEAMVR_APPID:
                    tags.append("vr")
                    category = "Araç"
                elif install.is_dir() and vr.looks_like_vr_game(install):
                    tags.append("vr")
                cand = Candidate(name=name, category=category, source="steam", os_name=os_name, profile=profile,
                                 description=f"Steam · {lib.parent}", icon=_steam_cover(root, appid), tags=tags)
                cand.key = f"steam|{appid}"
                found[appid] = cand
    return list(found.values())


def list_proton_versions() -> list[tuple[str, str]]:
    """Yüklü Proton sürümleri: (ad, klasör). Steam'in kendi Proton'ları + compatibilitytools.d (GE-Proton…)."""
    home = Path.home()
    found: dict[str, str] = {}
    for root in steam_roots("linux", {}):
        for p in sorted((root / "steamapps" / "common").glob("Proton*")):
            if (p / "proton").is_file():
                found.setdefault(p.name, str(p))
        for p in sorted((root / "compatibilitytools.d").glob("*")):
            if (p / "proton").is_file():
                found.setdefault(p.name, str(p))
    for p in sorted((home / ".local/share/Steam/compatibilitytools.d").glob("*")):
        if (p / "proton").is_file():
            found.setdefault(p.name, str(p))
    return sorted(found.items(), reverse=True)


# --------------------------------------------------------------------------- #
# Heroic (Epic / GOG) ve Lutris
# --------------------------------------------------------------------------- #
def _heroic_dirs(os_name: str) -> list[Path]:
    home = Path.home()
    if os_name == "windows":
        return [Path(os.environ.get("APPDATA", home)) / "heroic"]
    if os_name == "macos":
        return [home / "Library" / "Application Support" / "heroic"]
    return [home / ".config/heroic", home / ".var/app/com.heroicgameslauncher.hgl/config/heroic"]


def scan_heroic(os_name: str) -> list[Candidate]:
    out: list[Candidate] = []
    for base in _heroic_dirs(os_name):
        sources = [
            (base / "legendaryConfig/legendary/installed.json", "legendary", "Epic"),
            (base / "gog_store/installed.json", "gog", "GOG"),
        ]
        for path, runner, store in sources:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            entries = data.get("installed", data) if isinstance(data, dict) else data
            if isinstance(entries, dict):
                entries = [dict(v, appName=k) if isinstance(v, dict) else {"appName": k} for k, v in entries.items()]
            for e in entries or []:
                app = e.get("appName") or e.get("app_name")
                if not app:
                    continue
                name = e.get("title") or e.get("name") or app
                cand = Candidate(name=name, category="Oyun", source="heroic", os_name=os_name,
                                 profile={"type": "url", "target": f"heroic://launch/{runner}/{app}"},
                                 description=f"Heroic · {store}", tags=["heroic", store.lower()])
                cand.key = f"heroic|{runner}|{app}"
                out.append(cand)
    return out


def scan_lutris(os_name: str) -> list[Candidate]:
    if os_name != "linux":
        return []
    home = Path.home()
    out: list[Candidate] = []
    for db in (home / ".local/share/lutris/pga.db", home / ".var/app/net.lutris.Lutris/data/lutris/pga.db"):
        if not db.is_file():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = con.execute("SELECT id, name, runner FROM games WHERE installed = 1").fetchall()
            con.close()
        except sqlite3.Error:
            continue
        for gid, name, runner in rows:
            cand = Candidate(name=name, category="Oyun", source="lutris", os_name="linux",
                             profile={"type": "url", "target": f"lutris:rungameid/{gid}"},
                             description=f"Lutris · {runner or ''}".strip(" ·"), tags=["lutris"])
            cand.key = f"lutris|{gid}"
            out.append(cand)
    return out


# --------------------------------------------------------------------------- #
# Windows mağazaları: Epic, GOG, Ubisoft, EA, Battle.net (#61)
# --------------------------------------------------------------------------- #
def _windows_roots(os_name: str, drives: dict[str, DriveSpec]) -> list[tuple[Path, str | None]]:
    """(Windows sistem diskinin kökü, sürücü takma adı). Linux'tan bağlı Windows diski de taranır."""
    if os_name == "windows":
        return [(Path(os.environ.get("SystemDrive", "C:") + "\\"), None)]
    out = []
    for spec in drives.values():
        root = spec.root_for("linux")
        if root and (Path(root) / "Windows" / "System32").is_dir():
            out.append((Path(root), spec.name))
    return out


def _win_path(path: Path, root: Path, alias: str | None) -> str:
    """Linux'tan okunan Windows yolunu ${ALIAS}/… biçimine çevirir (Windows'ta olduğu gibi bırakır)."""
    if alias is None:
        return str(path).replace("\\", "/")
    return "${" + alias + "}/" + path.relative_to(root).as_posix()


def scan_epic(os_name: str, drives: dict[str, DriveSpec]) -> list[Candidate]:
    out = []
    for root, alias in _windows_roots(os_name, drives):
        manifests = root / "ProgramData" / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
        for item in manifests.glob("*.item"):
            try:
                d = json.loads(item.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            if d.get("bIsIncompleteInstall") or not d.get("AppName"):
                continue
            ns, cat, app = d.get("CatalogNamespace", ""), d.get("CatalogItemId", ""), d["AppName"]
            url = f"com.epicgames.launcher://apps/{ns}%3A{cat}%3A{app}?action=launch&silent=true" if ns and cat \
                else f"com.epicgames.launcher://apps/{app}?action=launch&silent=true"
            profile = {"type": "url", "target": url}
            loc = d.get("InstallLocation", "")
            if loc and alias:
                win_rel = loc.replace("\\", "/").split(":/", 1)[-1]
                profile["check_path"] = "${" + alias + "}/" + win_rel
            cand = Candidate(name=d.get("DisplayName") or app, category="Oyun", source="epic", os_name="windows",
                             profile=profile, description="Epic Games", tags=["epic"])
            cand.key = f"epic|{app}"
            out.append(cand)
    return out


def _registry_rows(paths: list[str]) -> list[tuple[str, dict[str, str]]]:
    """Windows kayıt defterinden (yalnızca Windows'ta) alt anahtar → değerler."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return []
    rows = []
    for full in paths:
        hive_name, _sep, sub_path = full.partition("\\")
        hive = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[hive_name]
        try:
            with winreg.OpenKey(hive, sub_path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, i)
                    values = {}
                    try:
                        with winreg.OpenKey(key, name) as sub:
                            for j in range(winreg.QueryInfoKey(sub)[1]):
                                vname, vdata, _t = winreg.EnumValue(sub, j)
                                values[vname] = str(vdata)
                    except OSError:
                        continue
                    rows.append((name, values))
        except OSError:
            continue
    return rows


def scan_windows_stores(os_name: str) -> list[Candidate]:
    """GOG, Ubisoft Connect, EA ve Battle.net oyunları (Windows kayıt defterinden)."""
    if os_name != "windows":
        return []
    out: list[Candidate] = []
    for gid, v in _registry_rows([r"HKLM\SOFTWARE\WOW6432Node\GOG.com\Games", r"HKLM\SOFTWARE\GOG.com\Games"]):
        exe = v.get("exe") or (os.path.join(v.get("path", ""), v.get("exeFile", "")) if v.get("exeFile") else "")
        if not exe or not v.get("gameName"):
            continue
        profile = {"type": "executable", "target": exe.replace("\\", "/")}
        if v.get("workingDir") or v.get("path"):
            profile["working_dir"] = (v.get("workingDir") or v["path"]).replace("\\", "/")
        cand = Candidate(v["gameName"], "Oyun", "gog", "windows", profile, description="GOG", tags=["gog"])
        cand.key = f"gog|{gid}"
        out.append(cand)
    for uid, v in _registry_rows([r"HKLM\SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"]):
        folder = v.get("InstallDir", "").rstrip("/\\")
        if not folder:
            continue
        cand = Candidate(os.path.basename(folder) or f"Ubisoft {uid}", "Oyun", "ubisoft", "windows",
                         {"type": "url", "target": f"uplay://launch/{uid}/0", "check_path": folder.replace("\\", "/")},
                         description="Ubisoft Connect", tags=["ubisoft"])
        cand.key = f"ubisoft|{uid}"
        out.append(cand)
    # EA ve Battle.net: kaldırma kayıtlarından yayıncıya göre
    uninstall = [r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"]
    publishers = {"electronic arts": "ea", "blizzard entertainment": "battlenet", "riot games": "riot"}
    for key, v in _registry_rows(uninstall):
        pub = (v.get("Publisher") or "").lower()
        store = next((s for p, s in publishers.items() if p in pub), None)
        name = v.get("DisplayName") or ""
        if not store or not name or re.search(r"app|launcher|battle\.net|vanguard|client|uninstall", name, re.I):
            continue
        icon = (v.get("DisplayIcon") or "").split(",")[0].strip('"')
        if not icon.lower().endswith(".exe"):
            continue
        cand = Candidate(name, "Oyun", store, "windows", {"type": "executable", "target": icon.replace("\\", "/")},
                         description={"ea": "EA", "battlenet": "Battle.net", "riot": "Riot"}[store], tags=[store])
        cand.key = f"{store}|{key}"
        out.append(cand)
    return out


# --------------------------------------------------------------------------- #
# Xbox / Game Pass, Amazon Games, itch.io, Minigalaxy (GOG, Linux)
# --------------------------------------------------------------------------- #
_XML_ATTR = r'{tag}[^>]*?\b{attr}="([^"]+)"'


def _xml_attr(text: str, tag: str, attr: str) -> str | None:
    m = re.search(_XML_ATTR.format(tag=re.escape("<" + tag), attr=attr), text)
    return m.group(1) if m else None


def scan_xbox(os_name: str, drives: dict[str, DriveSpec], roots: list[Path] | None = None) -> list[Candidate]:
    """Xbox uygulamasıyla kurulan PC Game Pass oyunları (<disk>/XboxGames/<oyun>/Content/MicrosoftGame.config)."""
    if roots is None:
        if os_name != "windows":
            return []
        roots = [Path(f"{d}:\\") for d in "CDEFGHIJ"]
        roots += [Path(r) for spec in drives.values() if (r := spec.root_for("windows"))]
    out: list[Candidate] = []
    seen: set[Path] = set()
    for root in roots:
        base = root / "XboxGames"
        try:
            if base in seen or not base.is_dir():
                continue
        except OSError:
            continue
        seen.add(base)
        for cfg in base.glob("*/Content/MicrosoftGame.config"):
            try:
                text = cfg.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            exe = _xml_attr(text, "Executable", "Name")
            if not exe:
                continue
            name = (_xml_attr(text, "ShellVisuals", "DefaultDisplayName") or cfg.parent.parent.name).strip()
            if name.startswith("ms-resource:"):
                name = cfg.parent.parent.name
            target = cfg.parent / exe.replace("\\", "/")
            cand = Candidate(name, "Oyun", "xbox", "windows",
                             {"type": "executable", "target": str(target).replace("\\", "/"),
                              "working_dir": str(target.parent).replace("\\", "/")},
                             description="Xbox / Game Pass", tags=["xbox"])
            cand.key = f"xbox|{(_xml_attr(text, 'Identity', 'Name') or name).lower()}"
            out.append(cand)
    return out


def _sqlite_rows(path: Path, query: str) -> list[tuple]:
    """Salt okunur sorgu (dosya kilitliyse / yoksa boş liste)."""
    if not path.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=2)
        try:
            return list(con.execute(query))
        finally:
            con.close()
    except sqlite3.Error:
        return []


def scan_amazon(os_name: str, db: Path | None = None) -> list[Candidate]:
    if db is None:
        if os_name != "windows":
            return []
        db = Path(os.environ.get("LOCALAPPDATA", "")) / "Amazon Games" / "Data" / "Games" / "Sql" / "GameInstallInfo.sqlite"
    out = []
    for gid, title, folder, installed in _sqlite_rows(
            db, "SELECT Id, ProductTitle, InstallDirectory, Installed FROM DbSet"):
        if not installed or not gid or not title:
            continue
        profile = {"type": "url", "target": f"amazon-games://play/{gid}"}
        if folder:
            profile["check_path"] = str(folder).replace("\\", "/")
        cand = Candidate(title, "Oyun", "amazon", "windows", profile, description="Amazon Games", tags=["amazon"])
        cand.key = f"amazon|{gid}"
        out.append(cand)
    return out


def _itch_db(os_name: str) -> Path:
    if os_name == "windows":
        return Path(os.environ.get("APPDATA", "")) / "itch" / "db" / "butler.db"
    if os_name == "macos":
        return Path.home() / "Library" / "Application Support" / "itch" / "db" / "butler.db"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "itch" / "db" / "butler.db"


def scan_itch(os_name: str, db: Path | None = None) -> list[Candidate]:
    out = []
    rows = _sqlite_rows(db or _itch_db(os_name),
                        "SELECT caves.id, games.title, games.classification FROM caves JOIN games ON games.id = caves.game_id")
    for cave_id, title, kind in rows:
        if not cave_id or not title or (kind and kind not in ("game", "tool")):
            continue
        cand = Candidate(title, "Oyun" if kind != "tool" else "Araç", "itch", os_name,
                         {"type": "url", "target": f"itch://caves/{cave_id}/launch"}, description="itch.io", tags=["itch"])
        cand.key = f"itch|{cave_id}"
        out.append(cand)
    return out


def scan_minigalaxy(os_name: str, home: Path | None = None) -> list[Candidate]:
    """Minigalaxy ile Linux'a kurulan GOG oyunları (<kurulum klasörü>/<oyun>/gameinfo + start.sh)."""
    if os_name != "linux":
        return []
    home = home or Path.home()
    install_dirs = [home / "GOG Games"]
    try:
        conf = json.loads((home / ".config" / "minigalaxy" / "config.json").read_text(encoding="utf-8"))
        if isinstance(conf.get("install_dir"), str):
            install_dirs.insert(0, Path(conf["install_dir"]).expanduser())
    except (OSError, ValueError, AttributeError):
        pass
    out = []
    for base in dict.fromkeys(install_dirs):
        for info in base.glob("*/gameinfo"):
            start = info.parent / "start.sh"
            if not start.is_file():
                continue
            try:
                name = info.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
            except (OSError, IndexError):
                name = ""
            name = name or info.parent.name
            cand = Candidate(name, "Oyun", "gog", "linux",
                             {"type": "executable", "target": str(start), "working_dir": str(info.parent)},
                             description="GOG (Minigalaxy)", tags=["gog"])
            cand.key = f"gog-linux|{info.parent.name}"
            out.append(cand)
    return out


def scan_games(os_name: str, drives: dict[str, DriveSpec]) -> list[Candidate]:
    games = (scan_steam(os_name, drives) + scan_heroic(os_name) + scan_lutris(os_name)
             + scan_epic(os_name, drives) + scan_windows_stores(os_name) + scan_xbox(os_name, drives)
             + scan_amazon(os_name) + scan_itch(os_name) + scan_minigalaxy(os_name))
    unique: dict[str, Candidate] = {}
    for g in games:
        unique.setdefault(g.key, g)
    return sorted(unique.values(), key=lambda c: c.name.casefold())


if __name__ == "__main__":  # hızlı elle deneme: python -m launcher.core.games
    from .platform import current_os

    for g in scan_games(current_os(), {}):
        print(g.source, g.name, g.profile, g.icon)
