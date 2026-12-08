"""Bilgisayarı tamamen tarama: kurulu tüm programlar ve oyunlar.

Linux
  * Uygulama menüsü (.desktop) — gizli / sistem / terminal girdileri de ("gizli" işaretli)
  * Flatpak ve Snap uygulamaları
  * AppImage dosyaları (ev klasörü, derinlik sınırlı)
  * ~/.local/bin, ~/Applications, /opt altındaki programlar
  * Wine önekleri (~/.wine*, Bottles, Lutris…): Başlat menüsü kısayolları → Wine ile çalışan kart
  * Bağlı Windows diski: Başlat menüsü kısayolları + Program Files → ${WIN_C}/… yollu Windows profili
Windows
  * Başlat menüsü (+ kaldırma/yardım kısayolları gizli olarak)
  * Microsoft Store uygulamaları (Get-StartApps)
  * Kayıt defteri: kurulu programlar (Uninstall) ve App Paths
  * Program Files / AppData\\Local\\Programs klasörleri
Her iki sistemde: Steam, Epic, GOG, Heroic, Lutris… oyun kütüphaneleri.

Aynı program birden çok kaynaktan bulunursa bir kez listelenir (ilk, en kaliteli kaynak kalır).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .games import _registry_rows, scan_games, to_alias_path
from .models import DriveSpec
from .android import scan as android_scan
from .scanner import Candidate, _guess_windows_category, _split_windows_args, profile_key, scan_linux, scan_macos, scan_windows

Progress = Callable[[str], None]

# Yardımcı / kurulum / güncelleme exe'leri: hiç listelenmez
_JUNK_EXE = re.compile(
    r"unins\d*|uninst|setup|install(er)?|update|updater|patch|crash|report|redist|vcredist|vc_redist|dxsetup|"
    r"dotnet|helper|elevat|service|svc$|daemon|agent|bootstrap|cefsharp|subprocess|notification|squirrel|"
    r"diag|debug|repair|register|regasm|7z|unpack|migrat|benchmark|vulkaninfo|^ue4prereq|prereq|easyanticheat|"
    r"battleye|be_service|eac_|launcherpatcher|webview|renderer|gpu-?process|utility|cleanup|telemetry|feedback",
    re.I,
)
# Gizli işaretlenecek (gösterilir ama varsayılan listede saklı) Windows programları
_HIDDEN_NAME = re.compile(
    r"redistributable|runtime|sdk|driver|update for|hotfix|security update|\bkb\d+|framework|"
    r"visual c\+\+|directx|\.net|webview2|uninstall|kaldır|readme|documentation|help|yardım|license",
    re.I,
)


# Klasör taramasından gelen (en düşük kaliteli) kaynaklar
_FOLDER_SOURCES = {"folder", "windows-folder", "wine-folder"}
# Program klasörü sayılmayacak klasörler
_JUNK_FOLDER = re.compile(r"^@|package cache|application data|playwright|updater|\.update-|cache$|^temp|logs?$|"
                          r"crashpad|squirrel|^pip$|^npm|^pnpm|^uv$|^history$|backup|history|^comms$", re.I)


def _norm_target(c: Candidate) -> str:
    return str(c.profile.get("target", "")).replace("\\", "/").lower()


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    """Yinelenenleri ayıklar; ilk (en temiz kaynaktan) görülen kalır.

    1) Aynı hedef + argüman → tek kayıt.
    2) Klasör taramasıyla bulunan exe, başka bir kaynak (kısayol, kayıt defteri) onu zaten
       bulduysa atlanır.
    3) Aynı işletim sisteminde aynı adı taşıyan ikinci kayıt atlanır (Discord ×3 → 1).
    """
    from .textutil import fold

    out: dict[tuple[str, str], Candidate] = {}
    for c in cands:
        key = (c.os_name, c.key or profile_key(c.profile))
        if key in out:
            if out[key].hidden and not c.hidden:  # görünür kopya gizlisinin yerini alır
                out[key] = c
            continue
        out[key] = c
    result = list(out.values())
    seen_targets = {_norm_target(c) for c in result if c.source not in _FOLDER_SOURCES}
    result = [c for c in result if c.source not in _FOLDER_SOURCES or _norm_target(c) not in seen_targets]
    by_name: dict[tuple[str, str], Candidate] = {}
    final: list[Candidate] = []
    for c in result:
        nk = (c.os_name, fold(c.name).strip())
        prev = by_name.get(nk)
        if prev is None:
            by_name[nk] = c
            final.append(c)
        elif prev.hidden and not c.hidden:
            final[final.index(prev)] = c
            by_name[nk] = c
    return final


def _pretty(stem: str) -> str:
    """'obs-studio_30.1-x86_64' → 'Obs Studio'."""
    stem = re.sub(r"[-_.]?(v?\d+(\.\d+)+.*|x86_64|amd64|x64|linux.*|appimage)$", "", stem, flags=re.I)
    stem = re.sub(r"[-_.]+", " ", stem).strip()
    return stem[:1].upper() + stem[1:] if stem else ""


def _is_exec_file(p: Path) -> bool:
    try:
        return p.is_file() and os.access(p, os.X_OK) and not p.suffix.lower() in (".so", ".dll", ".txt", ".json")
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# .lnk (Windows kısayolu) ayrıştırıcı — Linux'tan Windows diskini / Wine önekini okumak için
# --------------------------------------------------------------------------- #
def parse_lnk(data: bytes) -> dict[str, str] | None:
    """MS-SHLLINK: hedef yol, argümanlar, çalışma dizini. Desteklenmeyen biçimde None."""
    try:
        if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C:
            return None
        flags = struct.unpack_from("<I", data, 0x14)[0]
        unicode = bool(flags & 0x80)
        pos = 0x4C
        if flags & 0x01:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        target = ""
        if flags & 0x02:  # HasLinkInfo
            info = pos
            info_size, header_size, info_flags, _vol, base_off = struct.unpack_from("<IIIII", data, info)
            if info_flags & 0x01:
                if header_size >= 0x24:
                    ubase = struct.unpack_from("<I", data, info + 0x1C)[0]
                    end = data.index(b"\x00\x00", info + ubase)
                    while (end - (info + ubase)) % 2:
                        end = data.index(b"\x00\x00", end + 1)
                    target = data[info + ubase:end].decode("utf-16-le", "replace")
                if not target:
                    end = data.index(b"\x00", info + base_off)
                    target = data[info + base_off:end].decode("mbcs" if sys.platform.startswith("win") else "cp1252", "replace")
            pos += info_size

        def read_str() -> str:
            nonlocal pos
            count = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            size = count * (2 if unicode else 1)
            raw = data[pos:pos + size]
            pos += size
            return raw.decode("utf-16-le" if unicode else "cp1252", "replace")

        strings: dict[str, str] = {}
        for bit, name in ((0x04, "name"), (0x08, "relative"), (0x10, "workdir"), (0x20, "args"), (0x40, "icon")):
            if flags & bit:
                strings[name] = read_str()
        if not target and strings.get("relative"):
            target = strings["relative"]
        if not target:
            return None
        return {"target": target, "args": strings.get("args", ""), "workdir": strings.get("workdir", "")}
    except (struct.error, ValueError, IndexError):
        return None


def _win_to_alias(win_path: str, drives: dict[str, DriveSpec], system_alias: str | None) -> str | None:
    """'C:\\X\\y.exe' → '${WIN_C}/X/y.exe' (sürücü harfi settings.json'daki bir takma ada eşleşmeli)."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", win_path.strip())
    if not m:
        return None
    letter, rest = m.group(1).upper(), m.group(2).replace("\\", "/")
    for spec in drives.values():
        if (spec.windows or "").upper().startswith(f"{letter}:"):
            return "${" + spec.name + "}/" + rest
    if letter == "C" and system_alias:
        return "${" + system_alias + "}/" + rest
    return None


def _alias_to_linux(path: str, drives: dict[str, DriveSpec]) -> Path | None:
    m = re.match(r"^\$\{(\w+)\}/(.*)$", path)
    if not m or m.group(1) not in drives or not drives[m.group(1)].linux:
        return None
    return Path(drives[m.group(1)].linux) / m.group(2)


def _user_dirs(root: Path) -> list[Path]:
    """Windows'ta 'Users', Wine'da 'users' — ikisini de kabul et."""
    out = []
    for name in ("Users", "users"):
        try:
            out.extend(u for u in (root / name).iterdir() if u.is_dir() and u.name not in ("Public", "Default", "All Users", "Default User"))
        except OSError:
            continue
    return out


def _start_menu_dirs(root: Path) -> list[Path]:
    """Bir Windows kökünün (disk veya Wine drive_c) Başlat menüsü klasörleri."""
    dirs = [root / "ProgramData/Microsoft/Windows/Start Menu/Programs"]
    for u in _user_dirs(root):
        dirs.append(u / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs")
    return [d for d in dirs if d.is_dir()]


def _best_exe(folder: Path, depth: int = 2) -> Path | None:
    """Bir program klasöründeki ana exe: adı klasöre benzeyen, yoksa en büyük (yardımcılar hariç)."""
    exes: list[Path] = []
    base_depth = len(folder.parts)
    for root, dirs, files in os.walk(folder):
        if len(Path(root).parts) - base_depth >= depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if not re.search(r"redist|_commonredist|directx|vcredist|support|tools?$|plugins?$|locales?$", d, re.I)]
        for f in files:
            if f.lower().endswith(".exe") and not _JUNK_EXE.search(Path(f).stem):
                exes.append(Path(root) / f)
    if not exes:
        return None
    key = re.sub(r"[^a-z0-9]", "", folder.name.lower())

    def score(p: Path) -> tuple:
        stem = re.sub(r"[^a-z0-9]", "", p.stem.lower())
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        return (stem == key, bool(key) and (stem in key or key in stem), -len(p.parts), size)

    return max(exes, key=score)


def _windows_lnk_candidates(root: Path, make_profile: Callable[[str, str, str], dict | None],
                            os_name: str, source: str) -> list[Candidate]:
    out: list[Candidate] = []
    for d in _start_menu_dirs(root):
        for lnk in d.rglob("*.lnk"):
            try:
                info = parse_lnk(lnk.read_bytes())
            except OSError:
                continue
            if not info or not info["target"].lower().endswith(".exe"):
                continue
            profile = make_profile(info["target"], info["args"], info["workdir"])
            if profile is None:
                continue
            name = lnk.stem
            hidden = bool(_HIDDEN_NAME.search(name) or _JUNK_EXE.search(Path(info["target"].replace("\\", "/")).stem))
            cand = Candidate(name=name, category=_guess_windows_category(name, lnk.parent.name), source=source,
                             os_name=os_name, profile=profile, hidden=hidden)
            cand.key = profile_key(profile)
            out.append(cand)
    return out


def _program_folders(root: Path) -> list[Path]:
    dirs = [root / "Program Files", root / "Program Files (x86)"]
    for u in _user_dirs(root):
        dirs.append(u / "AppData/Local/Programs")
        dirs.append(u / "AppData/Local")  # Roblox, Discord gibi kendi klasörüne kuranlar
    out = []
    for d in dirs:
        try:
            out.extend(p for p in d.iterdir() if p.is_dir() and not p.name.startswith((".", "Common Files", "Microsoft", "Temp",
                       "Packages", "Programs", "CrashDumps", "D3DSCache", "NVIDIA", "Comms", "ConnectedDevicesPlatform",
                       "Windows ", "WindowsApps", "Microsoft.NET", "Reference Assemblies", "MSBuild",
                       "Internet Explorer", "ModifiableWindowsApps", "Uninstall Information")))
        except OSError:
            continue
    return out


def _folder_candidates(root: Path, to_target: Callable[[Path], str | None], os_name: str, source: str,
                       extra: dict | None = None) -> list[Candidate]:
    out = []
    for folder in _program_folders(root):
        if _JUNK_FOLDER.search(folder.name):
            continue
        exe = _best_exe(folder)
        if exe is None:
            continue
        target = to_target(exe)
        if target is None:
            continue
        profile = {"type": "executable", "target": target, **(extra or {})}
        name = folder.name
        # AppData\Local altındaki klasörler gürültülü: exe adı klasöre benzemiyorsa gizli say
        loose = folder.parent.name.lower() == "local" and not re.sub(r"[^a-z0-9]", "", exe.stem.lower()).startswith(
            re.sub(r"[^a-z0-9]", "", name.lower())[:4])
        cand = Candidate(name=name, category=_guess_windows_category(name, ""), source=source, os_name=os_name,
                         profile=profile, hidden=bool(_HIDDEN_NAME.search(name)) or loose)
        cand.key = profile_key(profile)
        out.append(cand)
    return out


# --------------------------------------------------------------------------- #
# Linux
# --------------------------------------------------------------------------- #
_SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", ".venv", "snap", "proc", "Trash", "go", "target"}


def scan_appimages(home: Path, max_depth: int = 4) -> list[Candidate]:
    out = []
    base = len(home.parts)
    for root, dirs, files in os.walk(home):
        if len(Path(root).parts) - base >= max_depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _SKIP_DIRS]
        for f in files:
            if f.lower().endswith(".appimage"):
                p = Path(root) / f
                cand = Candidate(name=_pretty(p.stem) or p.stem, category="Araç", source="appimage", os_name="linux",
                                 profile={"type": "executable", "target": str(p)}, tags=["appimage"])
                cand.key = profile_key(cand.profile)
                out.append(cand)
    return out


def scan_local_bins(home: Path) -> list[Candidate]:
    """~/.local/bin, ~/Applications, ~/bin ve /opt/* altındaki programlar."""
    out = []
    for d in (home / ".local/bin", home / "bin", home / "Applications"):
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for p in entries:
            if _is_exec_file(p) and not p.name.lower().endswith(".appimage") and not _JUNK_EXE.search(p.name):
                cand = Candidate(name=_pretty(p.name) or p.name, category="Araç", source="local-bin", os_name="linux",
                                 profile={"type": "executable", "target": str(p)}, hidden=True)
                cand.key = profile_key(cand.profile)
                out.append(cand)
    opt = Path("/opt")
    try:
        folders = sorted(p for p in opt.iterdir() if p.is_dir())
    except OSError:
        folders = []
    for folder in folders:
        best = None
        key = re.sub(r"[^a-z0-9]", "", folder.name.lower())
        for p in sorted(folder.glob("*")) + sorted(folder.glob("bin/*")):
            if _is_exec_file(p) and not _JUNK_EXE.search(p.name) and not p.name.endswith((".sh", ".py")):
                stem = re.sub(r"[^a-z0-9]", "", p.name.lower())
                if best is None or (stem and (stem in key or key in stem)):
                    best = p
                    if stem == key:
                        break
        if best is not None:
            cand = Candidate(name=_pretty(folder.name) or folder.name, category="Araç", source="opt", os_name="linux",
                             profile={"type": "executable", "target": str(best)})
            cand.key = profile_key(cand.profile)
            out.append(cand)
    return out


def scan_flatpak_snap() -> list[Candidate]:
    out = []
    if shutil.which("flatpak"):
        try:
            cp = subprocess.run(["flatpak", "list", "--app", "--columns=application,name"],
                                capture_output=True, text=True, timeout=20)
            for line in cp.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2 and parts[0] and "." in parts[0]:
                    profile = {"type": "executable", "target": "flatpak", "args": ["run", parts[0]]}
                    cand = Candidate(name=parts[1].strip() or parts[0], category="Araç", source="flatpak",
                                     os_name="linux", profile=profile, icon=parts[0], tags=["flatpak"])
                    cand.key = profile_key(profile)
                    out.append(cand)
        except (OSError, subprocess.SubprocessError):
            pass
    snap_bin = Path("/snap/bin")
    if snap_bin.is_dir():
        for p in sorted(snap_bin.iterdir()):
            if p.is_file() or p.is_symlink():
                profile = {"type": "executable", "target": str(p)}
                cand = Candidate(name=_pretty(p.name) or p.name, category="Araç", source="snap", os_name="linux",
                                 profile=profile, tags=["snap"], hidden=True)  # .desktop'u olanlar zaten görünür gelir
                cand.key = profile_key(profile)
                out.append(cand)
    return out


def wine_prefixes(home: Path) -> list[Path]:
    """drive_c içeren Wine önekleri: ~/.wine*, ~/.local/share/wineprefixes, Bottles, Lutris, ~/Games."""
    cands: list[Path] = [p for p in home.glob(".wine*") if p.is_dir()]
    for base in (home / ".local/share/wineprefixes", home / "Games",
                 home / ".var/app/com.usebottles.bottles/data/bottles/bottles", home / ".local/share/bottles/bottles"):
        try:
            cands.extend(p for p in base.iterdir() if p.is_dir())
        except OSError:
            continue
    return [p for p in cands if (p / "drive_c").is_dir()]


def scan_wine(home: Path) -> list[Candidate]:
    out: list[Candidate] = []
    for prefix in wine_prefixes(home):
        drive_c = prefix / "drive_c"
        pfx = str(prefix).replace(str(home), "${HOME}", 1)

        def make(target: str, args: str, workdir: str, drive_c=drive_c, pfx=pfx) -> dict | None:
            m = re.match(r"^[cC]:[\\/](.*)$", target)
            if not m:
                return None
            linux = drive_c / m.group(1).replace("\\", "/")
            if not linux.exists():
                return None
            profile = {"type": "executable", "target": str(linux).replace(str(home), "${HOME}", 1),
                       "runner": "wine", "wine_prefix": pfx}
            if args.strip():
                profile["args"] = _split_windows_args(args)
            return profile

        for c in _windows_lnk_candidates(drive_c, make, "linux", "wine"):
            c.tags = ["wine"]
            out.append(c)
        extra = {"runner": "wine", "wine_prefix": pfx}
        for c in _folder_candidates(drive_c, lambda exe: str(exe).replace(str(home), "${HOME}", 1), "linux", "wine-folder", extra):
            if c.name.lower() in ("windows nt", "internet explorer", "windows media player", "common files"):
                continue
            c.tags = ["wine"]
            out.append(c)
    return out


def scan_mounted_windows(drives: dict[str, DriveSpec]) -> list[Candidate]:
    """Linux'tan bağlı Windows diskindeki programlar → ${ALIAS}/… yollu Windows profilleri."""
    out: list[Candidate] = []
    for spec in drives.values():
        root = Path(spec.linux) if spec.linux else None
        if root is None or not (root / "Windows" / "System32").is_dir():
            continue

        def make(target: str, args: str, workdir: str, spec=spec) -> dict | None:
            alias = _win_to_alias(target, drives, spec.name)
            if alias is None:
                return None
            linux = _alias_to_linux(alias, drives)
            if linux is not None and not linux.exists():
                return None  # kaldırılmış programın artık kısayolu
            profile = {"type": "executable", "target": alias}
            if args.strip():
                profile["args"] = _split_windows_args(args)
            wd = _win_to_alias(workdir, drives, spec.name) if workdir else None
            if wd:
                profile["working_dir"] = wd
            return profile

        out.extend(_windows_lnk_candidates(root, make, "windows", "windows-disk"))
        out.extend(_folder_candidates(root, lambda exe, spec=spec: to_alias_path(str(exe), {spec.name: spec}, "linux"),
                                      "windows", "windows-folder"))
    return out


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #
_PS_STARTAPPS = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"


def scan_store_apps() -> list[Candidate]:
    """Microsoft Store (UWP) uygulamaları: shell:AppsFolder ile açılır."""
    try:
        cp = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_STARTAPPS],
                            capture_output=True, text=True, timeout=60,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(cp.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(rows, dict):
        rows = [rows]
    out = []
    for r in rows:
        name, appid = (r.get("Name") or "").strip(), (r.get("AppID") or "").strip()
        if not name or "!" not in appid:  # '!' içermeyenler masaüstü programı (Başlat menüsünden gelir)
            continue
        profile = {"type": "command", "target": f'start "" "shell:AppsFolder\\{appid}"'}
        cand = Candidate(name=name, category=_guess_windows_category(name, ""), source="store", os_name="windows",
                         profile=profile, tags=["store"], hidden=bool(_HIDDEN_NAME.search(name)))
        cand.key = f"store|{appid.lower()}"
        out.append(cand)
    return out


def scan_registry() -> list[Candidate]:
    """Kurulu programlar (Uninstall) ve App Paths kayıtları."""
    out: list[Candidate] = []
    uninstall = [r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"]
    for _key, v in _registry_rows(uninstall):
        name = (v.get("DisplayName") or "").strip()
        if not name or v.get("SystemComponent") == "1" or v.get("ParentKeyName"):
            continue
        exe = None
        icon = (v.get("DisplayIcon") or "").split(",")[0].strip().strip('"')
        if icon.lower().endswith(".exe") and not _JUNK_EXE.search(Path(icon).stem) and os.path.isfile(icon):
            exe = icon
        elif v.get("InstallLocation") and os.path.isdir(v["InstallLocation"]):
            best = _best_exe(Path(v["InstallLocation"]))
            exe = str(best) if best else None
        if not exe:
            continue
        profile = {"type": "executable", "target": exe.replace("\\", "/")}
        cand = Candidate(name=name, category=_guess_windows_category(name, v.get("Publisher", "")), source="registry",
                         os_name="windows", profile=profile, description=v.get("Publisher", ""),
                         hidden=bool(_HIDDEN_NAME.search(name)))
        cand.key = profile_key(profile)
        out.append(cand)
    app_paths = [r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
                 r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"]
    for key, v in _registry_rows(app_paths):
        exe = (v.get("") or "").strip().strip('"')
        if not exe.lower().endswith(".exe") or not os.path.isfile(exe) or _JUNK_EXE.search(Path(exe).stem):
            continue
        profile = {"type": "executable", "target": exe.replace("\\", "/")}
        cand = Candidate(name=Path(key).stem, category=_guess_windows_category(key, ""), source="registry",
                         os_name="windows", profile=profile, hidden=True)
        cand.key = profile_key(profile)
        out.append(cand)
    return out


# --------------------------------------------------------------------------- #
# Servisler: Docker, systemd (kullanıcı), SSH sunucuları
# --------------------------------------------------------------------------- #
def scan_services(home: Path, os_name: str) -> list[Candidate]:
    out: list[Candidate] = []

    def add(name: str, profile: dict, source: str, desc: str = "", hidden: bool = False) -> None:
        c = Candidate(name=name, category="Sunucu", source=source, os_name=os_name, profile=profile,
                      description=desc, tags=[source], hidden=hidden)
        c.key = f"{source}|{profile['target'].lower()}"
        out.append(c)

    if shutil.which("docker"):
        try:
            cp = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Image}}"],
                                capture_output=True, text=True, timeout=15)
            for line in cp.stdout.splitlines():
                name, _sep, image = line.partition("\t")
                if name:
                    add(name, {"type": "docker", "target": name}, "docker", f"Docker · {image}")
        except (OSError, subprocess.SubprocessError):
            pass
    if os_name == "linux" and shutil.which("systemctl"):
        try:
            cp = subprocess.run(["systemctl", "--user", "list-unit-files", "--type=service", "--no-legend", "--plain"],
                                capture_output=True, text=True, timeout=15)
            for line in cp.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1] in ("enabled", "disabled") and "@" not in parts[0]:
                    # Kullanıcı servislerinin çoğu masaüstü bileşenidir (pipewire, tracker…) → gizli
                    add(parts[0].removesuffix(".service"), {"type": "systemd", "target": parts[0], "scope": "user"},
                        "systemd", f"systemd --user · {parts[1]}", hidden=True)
        except (OSError, subprocess.SubprocessError):
            pass
    ssh_config = home / ".ssh" / "config"
    if shutil.which("ssh") and ssh_config.is_file():
        try:
            for line in ssh_config.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].lower() == "host":
                    for host in parts[1:]:
                        if not any(ch in host for ch in "*?!"):
                            add(f"SSH: {host}", {"type": "ssh", "target": host}, "ssh", "~/.ssh/config")
        except OSError:
            pass
    return out


# --------------------------------------------------------------------------- #
# Tam tarama
# --------------------------------------------------------------------------- #
def full_scan(os_name: str, drives: dict[str, DriveSpec], progress: Progress | None = None) -> list[Candidate]:
    """Tüm kaynakları sırayla tarar (önce en temiz kaynaklar; yinelenenler ayıklanır)."""
    from ..i18n import _

    def step(tr: str, en: str, fn) -> list[Candidate]:
        if progress:
            progress(_(tr, en))
        try:
            return fn()
        except Exception:  # noqa: BLE001 — bir kaynaktaki hata taramanın geri kalanını durdurmasın
            return []

    home = Path.home()
    results: list[Candidate] = []
    results += step("Oyun kütüphaneleri taranıyor…", "Scanning game libraries…", lambda: scan_games(os_name, drives))
    if os_name == "linux":
        results += step("Uygulama menüsü taranıyor…", "Scanning the application menu…", lambda: scan_linux(True))
        results += step("Flatpak ve Snap taranıyor…", "Scanning Flatpak and Snap…", scan_flatpak_snap)
        results += step("AppImage dosyaları aranıyor…", "Looking for AppImages…", lambda: scan_appimages(home))
        results += step("/opt ve ~/.local/bin taranıyor…", "Scanning /opt and ~/.local/bin…", lambda: scan_local_bins(home))
        results += step("Wine önekleri taranıyor…", "Scanning Wine prefixes…", lambda: scan_wine(home))
        results += step("Windows diski taranıyor…", "Scanning the Windows disk…", lambda: scan_mounted_windows(drives))
    elif os_name == "macos":
        results += step("Uygulamalar klasörü taranıyor…", "Scanning the Applications folder…", lambda: scan_macos(True))
    else:
        results += step("Başlat menüsü taranıyor…", "Scanning the Start menu…", lambda: scan_windows(True))
        results += step("Microsoft Store uygulamaları taranıyor…", "Scanning Microsoft Store apps…", scan_store_apps)
        results += step("Kayıt defteri taranıyor…", "Scanning the registry…", scan_registry)
        root = Path(os.environ.get("SystemDrive", "C:") + "\\")
        results += step("Program Files taranıyor…", "Scanning Program Files…",
                        lambda: _folder_candidates(root, lambda exe: str(exe).replace("\\", "/"), "windows", "folder"))
    results += step("Android uygulamaları taranıyor (Waydroid, bağlı telefon)…",
                    "Scanning Android apps (Waydroid, connected phone)…", lambda: android_scan(os_name))
    results += step("Docker, systemd ve SSH taranıyor…", "Scanning Docker, systemd and SSH…",
                    lambda: scan_services(home, os_name))
    unique = _dedupe(results)
    return sorted(unique, key=lambda c: (c.hidden, c.name.casefold()))


def combine_by_name(cands: list[Candidate]) -> list[dict[str, Any]]:
    """Aynı adlı Linux ve Windows adaylarını tek bir öğede iki profil olarak birleştirir."""
    from .textutil import fold

    groups: dict[str, dict[str, Any]] = {}
    for c in cands:
        key = fold(c.name).strip()
        item = groups.get(key)
        if item is None:
            groups[key] = c.to_item()
        elif c.os_name not in item["profiles"]:
            item["profiles"][c.os_name] = c.profile
            if not item.get("icon") and c.icon:
                item["icon"] = c.icon
    return list(groups.values())
