"""Android uygulamaları kart olarak: Waydroid (Linux'ta Android) veya adb ile bağlı telefon / tablet.

Profil türü "android":
    {"type": "android", "target": "com.spotify.music",       # paket adı (isteğe bağlı: "paket/.Etkinlik")
     "android_via": "auto" | "waydroid" | "adb",              # varsayılan auto: Linux'ta Waydroid, yoksa adb
     "adb_device": "R58M12345",                               # birden çok cihaz bağlıysa seri no / ip:port
     "mirror": true}                                          # adb: ekranı scrcpy penceresinde göster

- adb      : `adb shell monkey -p PAKET -c android.intent.category.LAUNCHER 1` uygulamayı açar;
             Durdur → `adb shell am force-stop PAKET`.
- mirror   : `scrcpy --start-app=PAKET` (scrcpy 2.4+) uygulamayı açıp ekranı bir pencerede gösterir;
             pencere açık kaldıkça kart "Çalışıyor"dur, Durdur pencereyi kapatır ve uygulamayı durdurur.
- waydroid : `waydroid app launch PAKET`; Durdur → `waydroid app stop PAKET` (yeni Waydroid sürümleri).
"""

from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass

from . import sandbox

VIAS = ("auto", "waydroid", "adb")
PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+(/[A-Za-z0-9_.$]+)?$")


@dataclass
class AndroidCommands:
    argv: list[str]
    stop_command: str | None
    tool: str          # PATH'te olması gereken program (adb / scrcpy / waydroid)
    via: str


def split_target(target: str) -> tuple[str, str | None]:
    """'paket' veya 'paket/.Etkinlik' → (paket, tam etkinlik adı | None)."""
    pkg, _, activity = target.strip().partition("/")
    if activity.startswith("."):
        activity = pkg + activity
    return pkg, activity or None


def resolve_via(via: str | None, os_name: str) -> str:
    via = via or "auto"
    if via != "auto":
        return via
    # Linux'ta Waydroid kuruluysa ve adb yoksa Waydroid; diğer her durumda adb (telefon / tablet / emülatör)
    if os_name == "linux" and sandbox.which("waydroid") and not sandbox.which("adb"):
        return "waydroid"
    return "adb"


def commands(target: str, args: list[str], os_name: str, via: str | None = None,
             device: str | None = None, mirror: bool = False) -> AndroidCommands:
    pkg, activity = split_target(target)
    q = shlex.quote
    mode = resolve_via(via, os_name)
    if mode == "waydroid":
        return AndroidCommands(["waydroid", "app", "launch", pkg], f"waydroid app stop {q(pkg)}", "waydroid", mode)
    sel = ["-s", device] if device else []
    stop = shlex.join(["adb", *sel, "shell", "am", "force-stop", pkg])
    if mirror:
        return AndroidCommands(["scrcpy", *sel, f"--start-app={pkg}", *args], stop, "scrcpy", "adb")
    if activity:
        argv = ["adb", *sel, "shell", "am", "start", "-n", f"{pkg}/{activity}", *args]
    else:
        argv = ["adb", *sel, "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"]
    return AndroidCommands(argv, stop, "adb", "adb")


# --------------------------------------------------------------------------- #
# Cihazlar ve uygulama listeleri
# --------------------------------------------------------------------------- #
def _run(cmd: list[str], timeout: float = 15.0) -> str | None:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return cp.stdout if cp.returncode == 0 else None


def parse_adb_devices(text: str) -> list[tuple[str, str]]:
    """`adb devices -l` → [(seri no, model)] (yalnızca 'device' durumundakiler)."""
    out = []
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            model = next((p.split(":", 1)[1] for p in parts[2:] if p.startswith("model:")), parts[0])
            out.append((parts[0], model.replace("_", " ")))
    return out


def adb_devices() -> list[tuple[str, str]]:
    if not sandbox.which("adb"):
        return []
    return parse_adb_devices(_run(["adb", "devices", "-l"], 8) or "")


def parse_pm_packages(text: str) -> list[str]:
    """`pm list packages -3` → paket adları."""
    return sorted({line.split(":", 1)[1].strip() for line in (text or "").splitlines()
                   if line.startswith("package:") and line.split(":", 1)[1].strip()})


def parse_waydroid_apps(text: str) -> list[tuple[str, str]]:
    """`waydroid app list` → [(ad, paket)]."""
    apps, name = [], None
    for line in (text or "").splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "name":
            name = value
        elif key == "packagename" and value:
            apps.append((name or value, value))
            name = None
    return apps


def pretty_package(pkg: str) -> str:
    """com.spotify.music → Spotify Music (en anlamlı son parçalar)."""
    skip = {"com", "org", "net", "io", "app", "android", "apps", "mobile", "de", "tr", "uk", "co", "me", "en"}
    parts = [p for p in pkg.split(".") if p.lower() not in skip] or pkg.split(".")[-1:]
    return " ".join(p.replace("_", " ").title() for p in parts[-2:])


_GAME_HINT = re.compile(r"game|games|oyun|play|puzzle|racing|chess|minecraft|roblox|pubg|supercell|rovio|"
                        r"king\.|gameloft|ea\.|miniclip|kiloo|halfbrick|mojang|epicgames|riot", re.I)


def guess_category(pkg: str, name: str = "") -> str:
    return "Oyun" if _GAME_HINT.search(f"{pkg} {name}") else "Araç"


def scan(os_name: str) -> list:
    """Waydroid uygulamaları ve bağlı (adb) cihazlardaki kullanıcı uygulamaları → tarama adayları."""
    from .scanner import Candidate

    out = []
    if os_name == "linux" and sandbox.which("waydroid"):
        for name, pkg in parse_waydroid_apps(_run(["waydroid", "app", "list"], 20) or ""):
            cand = Candidate(name=name, category=guess_category(pkg, name), source="waydroid", os_name=os_name,
                             profile={"type": "android", "target": pkg, "android_via": "waydroid"},
                             description=f"Waydroid · {pkg}", tags=["android", "waydroid"])
            cand.key = f"android|waydroid|{pkg}"
            out.append(cand)
    for serial, model in adb_devices():
        pkgs = parse_pm_packages(_run(["adb", "-s", serial, "shell", "pm", "list", "packages", "-3"], 20) or "")
        for pkg in pkgs:
            profile = {"type": "android", "target": pkg, "android_via": "adb", "adb_device": serial}
            cand = Candidate(name=pretty_package(pkg), category=guess_category(pkg), source="adb", os_name=os_name,
                             profile=profile, description=f"📱 {model} · {pkg}", tags=["android"])
            cand.key = f"android|adb|{serial}|{pkg}"
            out.append(cand)
    return out
