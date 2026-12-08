"""Sistem yardımcıları: sürücü algılama sihirbazı, disk doluluğu, Windows Hızlı Başlatma,
çalışan uygulamanın penceresini öne getirme.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import string
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..i18n import _
from .errors import LauncherError
from .models import DriveSpec


# --------------------------------------------------------------------------- #
# Sürücü algılama (#82)
# --------------------------------------------------------------------------- #
@dataclass
class DetectedDrive:
    alias: str
    label: str
    path: str            # aktif OS'teki kök yol
    fstype: str
    uuid: str            # Linux UUID / Windows birim seri no (eşleştirme için)
    device: str | None   # Linux: /dev/disk/by-uuid/…
    size: str
    is_windows: bool     # içinde Windows klasörü var mı


def _alias_from(label: str, fallback: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").upper() or fallback
    if not base[0].isalpha():
        base = "D_" + base
    alias, n = base, 2
    while alias in taken:
        alias = f"{base}_{n}"
        n += 1
    taken.add(alias)
    return alias


def detect_drives(existing: dict[str, DriveSpec]) -> list[DetectedDrive]:
    """Bağlı NTFS / exFAT / FAT bölümlerini (Linux), sürücü harflerini (Windows) veya /Volumes (macOS) listeler."""
    taken = set(existing)
    if sys.platform.startswith("win"):
        return _detect_windows(taken)
    if sys.platform == "darwin":
        return _detect_macos(taken)
    return _detect_linux(taken)


def parse_diskutil_info(data: dict) -> tuple[str, str, str | None, str]:
    """`diskutil info -plist` → (dosya sistemi, UUID, aygıt, boyut)."""
    fs = str(data.get("FilesystemType") or data.get("FilesystemName") or "").lower()
    uuid = str(data.get("VolumeUUID") or data.get("DiskUUID") or "")
    dev = data.get("DeviceIdentifier") or None
    total = data.get("TotalSize") or data.get("Size") or 0
    size = f"{int(total) / 1000 ** 3:.0f}G" if isinstance(total, int) and total else ""
    return fs, uuid, dev, size


def _detect_macos(taken: set[str]) -> list[DetectedDrive]:
    import plistlib

    out: list[DetectedDrive] = []
    volumes = Path("/Volumes")
    try:
        entries = sorted(volumes.iterdir())
    except OSError:
        return out
    for vol in entries:
        try:
            if vol.is_symlink() or not vol.is_dir():  # "Macintosh HD" → / bağlantısı
                continue
        except OSError:
            continue
        fs, uuid, dev, size = "", "", None, ""
        try:
            cp = subprocess.run(["diskutil", "info", "-plist", str(vol)], capture_output=True, timeout=10)
            if cp.returncode == 0:
                fs, uuid, dev, size = parse_diskutil_info(plistlib.loads(cp.stdout))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        is_win = (vol / "Windows" / "System32").is_dir()
        label = vol.name
        alias = "WIN_C" if is_win and "WIN_C" not in taken else _alias_from(label, "DISK", taken)
        taken.add(alias)
        out.append(DetectedDrive(alias, "Windows (C:)" if is_win else label, str(vol), fs, uuid or label, dev, size, is_win))
    return out


def _detect_linux(taken: set[str]) -> list[DetectedDrive]:
    if not shutil.which("lsblk"):
        return []
    try:
        cp = subprocess.run(["lsblk", "-J", "-o", "NAME,FSTYPE,LABEL,UUID,MOUNTPOINTS,SIZE"],
                            capture_output=True, text=True, timeout=10)
        tree = json.loads(cp.stdout or "{}").get("blockdevices", [])
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    out: list[DetectedDrive] = []

    def walk(nodes):
        for n in nodes:
            fs = (n.get("fstype") or "").lower()
            mounts = [m for m in (n.get("mountpoints") or []) if m]
            if fs in ("ntfs", "ntfs3", "exfat", "vfat") and n.get("uuid"):
                mount = mounts[0] if mounts else ""
                if not mount or mount in ("/boot/efi", "/efi", "/boot"):  # bağlı olmayan / önyükleme bölümleri
                    walk(n.get("children") or [])
                    continue
                is_win = bool(mount) and (Path(mount) / "Windows" / "System32").is_dir()
                label = n.get("label") or ("Windows" if is_win else n.get("name", "disk"))
                alias = "WIN_C" if is_win and "WIN_C" not in taken else _alias_from(label, "DISK", taken)
                taken.add(alias)
                out.append(DetectedDrive(alias, "Windows (C:)" if is_win else label, mount, fs, n["uuid"],
                                         f"/dev/disk/by-uuid/{n['uuid']}", n.get("size") or "", is_win))
            walk(n.get("children") or [])

    walk(tree)
    return out


def _detect_windows(taken: set[str]) -> list[DetectedDrive]:
    import ctypes

    out: list[DetectedDrive] = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = f"{letter}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) not in (2, 3):  # çıkarılabilir / sabit disk
            continue
        name_buf, fs_buf = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        serial = ctypes.c_uint32()
        if not ctypes.windll.kernel32.GetVolumeInformationW(root, name_buf, 261, ctypes.byref(serial), None, None, fs_buf, 261):
            continue
        is_win = letter == os.environ.get("SystemDrive", "C:")[0]
        label = name_buf.value or f"{letter}:"
        alias = "WIN_C" if is_win and "WIN_C" not in taken else _alias_from(label, f"DRIVE_{letter}", taken)
        taken.add(alias)
        try:
            total = shutil.disk_usage(root).total
            size = f"{total / 1024 ** 3:.0f}G"
        except OSError:
            size = ""
        out.append(DetectedDrive(alias, f"Windows ({letter}:)" if is_win else f"{label} ({letter}:)", root,
                                 fs_buf.value.lower(), f"{serial.value:08X}", None, size, is_win))
    return out


def same_volume(uuid_a: str | None, uuid_b: str | None) -> bool:
    """Linux UUID'si ile Windows seri numarası aynı birimi mi gösteriyor?

    NTFS: Linux 16 hane gösterir, Windows son 8 haneyi. FAT/exFAT: 'AB12-CD34' ↔ 'AB12CD34'.
    """
    if not uuid_a or not uuid_b:
        return False
    a = uuid_a.replace("-", "").upper()
    b = uuid_b.replace("-", "").upper()
    return a == b or a.endswith(b) or b.endswith(a)


def merge_detected(drives: dict[str, dict], detected: list[DetectedDrive], os_name: str) -> dict[str, dict]:
    """Algılanan sürücüleri settings.json 'drives' sözlüğüne ekler; aynı birim diğer OS'ten
    zaten tanımlıysa (UUID/seri eşleşmesi) yalnızca bu OS'in yolunu doldurur."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in drives.items()}  # '_not' gibi yorumlar korunur
    for d in detected:
        target = next((k for k, v in out.items() if isinstance(v, dict) and same_volume(v.get("uuid"), d.uuid)), None)
        if target is None:
            target = next((k for k, v in out.items() if isinstance(v, dict) and v.get(os_name) == d.path), None)
        if target is None and d.is_windows:
            # UUID'siz "Windows (C:)" tanımı (ör. örnek ayarlardaki WIN_C) sistem diskiyle eşleşsin
            target = next((k for k, v in out.items() if isinstance(v, dict) and not v.get("uuid")
                           and str(v.get("windows") or "").upper().startswith("C:")), None)
        entry = out.setdefault(target or d.alias, {"label": d.label})
        entry[os_name] = d.path
        entry.setdefault("uuid", d.uuid)
        if d.device and os_name == "linux":
            entry["device"] = d.device
        elif d.device and os_name == "macos":
            entry.setdefault("device", d.device)  # Linux'un udisksctl aygıtını ezme
    return out


# --------------------------------------------------------------------------- #
# Disk doluluğu (#46)
# --------------------------------------------------------------------------- #
def free_percent(path: str) -> tuple[float, int] | None:
    """(boş yüzde, boş bayt) — yol yoksa None."""
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return (usage.free * 100 / usage.total if usage.total else 0.0), usage.free


def system_root() -> str:
    return (os.environ.get("SystemDrive", "C:") + "\\") if sys.platform.startswith("win") else "/"


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# --------------------------------------------------------------------------- #
# Windows Hızlı Başlatma (#42)
# --------------------------------------------------------------------------- #
def fast_startup_enabled() -> bool | None:
    """Windows'ta Hızlı Başlatma açık mı (kayıt defteri okunur, yönetici gerekmez)."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Power") as key:
            return bool(winreg.QueryValueEx(key, "HiberbootEnabled")[0])
    except OSError:
        return None


def disable_fast_startup_command() -> list[str]:
    """Yönetici izniyle (UAC) hazırda bekletmeyi ve Hızlı Başlatma'yı kapatan komut."""
    return ["powershell", "-NoProfile", "-Command",
            "try { $p = Start-Process powercfg -ArgumentList '/h off' -Verb RunAs -Wait -PassThru; exit $p.ExitCode } "
            "catch { exit 1223 }"]


# --------------------------------------------------------------------------- #
# Pencereyi öne getirme (#32)
# --------------------------------------------------------------------------- #
def focus_process_window(pid: int) -> bool:
    """Süreç ağacına ait bir pencereyi öne getirmeye çalışır. Başarılıysa True.

    Windows: EnumWindows + SetForegroundWindow. macOS: System Events (AppleScript).
    Linux: X11/XWayland pencereleri için wmctrl.
    Yerel Wayland pencereleri güvenlik gereği dışarıdan öne getirilemez.
    """
    pids = {pid}
    try:
        import psutil

        pids |= {c.pid for c in psutil.Process(pid).children(recursive=True)}
    except Exception:  # noqa: BLE001
        pass
    if sys.platform.startswith("win"):
        return _focus_windows(pids)
    if sys.platform == "darwin":
        return _focus_macos(pids)
    if shutil.which("wmctrl"):
        try:
            cp = subprocess.run(["wmctrl", "-lp"], capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.SubprocessError):
            return False
        for line in cp.stdout.splitlines():
            parts = line.split(None, 4)
            if len(parts) >= 3 and parts[2].isdigit() and int(parts[2]) in pids:
                subprocess.run(["wmctrl", "-ia", parts[0]], capture_output=True, timeout=3)
                return True
    return False


def _focus_windows(pids: set[int]) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(enum, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return bool(user32.SetForegroundWindow(hwnd))


def explain_fast_startup_failure(rc: int) -> LauncherError:
    if rc == 1223:
        return LauncherError(_("Yönetici izni verilmedi", "Administrator permission was not granted"), "", code="uac")
    return LauncherError(_("Hızlı Başlatma kapatılamadı", "Could not turn off Fast Startup"), f"powercfg exit {rc}")


# --------------------------------------------------------------------------- #
# Launcher dışında açılmış uygulamalar (#33)
# --------------------------------------------------------------------------- #
def find_external(targets: dict[str, str], skip_pids: set[int]) -> dict[str, int]:
    """targets: {öğe kimliği: hedef exe yolu}. Bu exe'lerden çalışan süreçleri bulur → {öğe: pid}.

    macOS uygulama paketi (/Applications/Foo.app) hedefinde paketin içindeki program
    (…/Foo.app/Contents/MacOS/Foo) eşleşir.
    """
    try:
        import psutil
    except ImportError:
        return {}
    wanted: dict[str, str] = {}
    bundles: list[tuple[str, str]] = []   # (paket kökü + "/Contents/", öğe)
    for item_id, path in targets.items():
        try:
            real = os.path.normcase(os.path.realpath(path))
        except OSError:
            continue
        if real.rstrip("/").lower().endswith(".app"):
            bundles.append((real.rstrip("/").lower() + "/contents/", item_id))
        else:
            wanted[real] = item_id
    found: dict[str, int] = {}
    for proc in psutil.process_iter(["pid", "exe"]):
        exe = proc.info.get("exe")
        if not exe or proc.info["pid"] in skip_pids:
            continue
        real_exe = os.path.normcase(os.path.realpath(exe))
        item_id = wanted.get(real_exe)
        if item_id is None:
            low = real_exe.lower()
            item_id = next((iid for prefix, iid in bundles if low.startswith(prefix.lower())), None)
        if item_id and item_id not in found:
            found[item_id] = proc.info["pid"]
    return found


# --------------------------------------------------------------------------- #
# İnternet bağlantısı (#29)
# --------------------------------------------------------------------------- #
def internet_available(timeout: float = 2.0) -> bool:
    """Genel DNS sunucularına TCP bağlantısı dener (veri gönderilmez)."""
    import socket

    for host in (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443)):
        try:
            with socket.create_connection(host, timeout=timeout):
                return True
        except OSError:
            continue
    return False


# --------------------------------------------------------------------------- #
# İki işletim sistemi arasındaki saat farkı (#45)
# --------------------------------------------------------------------------- #
def clock_status() -> tuple[str, bool | None]:
    """(açıklama anahtarı, sorun var mı). Linux: LocalRTC; Windows: RealTimeIsUniversal."""
    if sys.platform.startswith("win"):
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as key:
                utc = bool(winreg.QueryValueEx(key, "RealTimeIsUniversal")[0])
        except OSError:
            utc = False
        return ("windows_utc" if utc else "windows_local"), (not utc)
    if not shutil.which("timedatectl"):
        return "unknown", None
    try:
        cp = subprocess.run(["timedatectl", "show", "-p", "LocalRTC", "--value"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown", None
    local = cp.stdout.strip() == "yes"
    return ("linux_local" if local else "linux_utc"), local


def clock_fix_command() -> list[str]:
    """Saat farkını düzeltir: Linux'ta RTC'yi UTC yapar, Windows'ta Windows'u UTC okumaya ayarlar."""
    if sys.platform.startswith("win"):
        reg = ('add "HKLM\\SYSTEM\\CurrentControlSet\\Control\\TimeZoneInformation" '
               '/v RealTimeIsUniversal /t REG_DWORD /d 1 /f')
        return ["powershell", "-NoProfile", "-Command",
                f"try {{ $p = Start-Process reg -ArgumentList '{reg}' -Verb RunAs -Wait -PassThru; exit $p.ExitCode }} "
                "catch { exit 1223 }"]
    return ["pkexec", "timedatectl", "set-local-rtc", "0"]


# --------------------------------------------------------------------------- #
# Oturum açılınca başlat (#57, #58)
# --------------------------------------------------------------------------- #
def _launch_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    wrapper = Path.home() / ".local" / "bin" / "custom-launcher"
    if wrapper.exists():
        return [str(wrapper)]
    from ..paths import APP_DIR

    exe = sys.executable
    if sys.platform.startswith("win"):
        pyw = Path(exe).with_name("pythonw.exe")
        exe = str(pyw) if pyw.exists() else exe
    return [exe, str(APP_DIR / "launcher.py")]


def _focus_macos(pids: set[int]) -> bool:
    for pid in sorted(pids):
        script = f'tell application "System Events" to set frontmost of (first process whose unix id is {int(pid)}) to true'
        try:
            cp = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return False
        if cp.returncode == 0:
            return True
    return False


MAC_AGENT_LABEL = "io.github.denizsty.CustomLauncher"


def _autostart_agent() -> Path:
    """macOS: oturum açılınca çalışan LaunchAgent tanımı."""
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_AGENT_LABEL}.plist"


def mac_agent_plist(cmd: list[str]) -> bytes:
    import plistlib

    return plistlib.dumps({"Label": MAC_AGENT_LABEL, "ProgramArguments": cmd, "RunAtLoad": True,
                           "ProcessType": "Interactive"})


def _autostart_desktop() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / "custom-launcher.desktop"


def autostart_enabled() -> bool:
    if sys.platform.startswith("win"):
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                winreg.QueryValueEx(key, "CustomLauncher")
                return True
        except OSError:
            return False
    if sys.platform == "darwin":
        return _autostart_agent().exists()
    return _autostart_desktop().exists()


def set_autostart(enabled: bool) -> None:
    """Oturum açılınca launcher'ı sistem tepsisinde (--minimized) başlatır / bunu kapatır."""
    cmd = [*_launch_command(), "--minimized"]
    if sys.platform.startswith("win"):
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                            0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, "CustomLauncher", 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(key, "CustomLauncher")
                except OSError:
                    pass
        return
    if sys.platform == "darwin":
        agent = _autostart_agent()
        if not enabled:
            agent.unlink(missing_ok=True)
            return
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_bytes(mac_agent_plist(cmd))
        return
    path = _autostart_desktop()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    import shlex

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[Desktop Entry]\nType=Application\nName=Custom Launcher\n"
                    f"Exec={shlex.join(cmd)}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n", encoding="utf-8")
