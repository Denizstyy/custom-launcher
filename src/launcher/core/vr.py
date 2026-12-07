"""VR desteği: başlık (headset) algılama, VR çalışma ortamları (SteamVR, Monado, WiVRn, ALVR,
Meta Quest Link, Virtual Desktop) ve VR oyunlarını tanıma.

Yönetici izni GEREKTİRMEZ; yalnızca okuma yapar.

- Başlık algılama USB üretici/ürün kimliklerine bakar (Linux: /sys/bus/usb, Windows: Get-PnpDevice,
  macOS: ioreg). Kablosuz bağlanan başlıklar (Quest + Air Link, ALVR, WiVRn, Virtual Desktop) USB'de
  görünmez; bu yüzden "bulunamadı" kesin değildir, yalnızca uyarı olarak kullanılır.
- VR oyunu: öğede "vr": true ya da "vr" etiketi. Steam taramasında oyun klasöründe OpenVR / OpenXR /
  Oculus kitaplıkları varsa "vr" etiketi otomatik eklenir (sezgisel: ikisini de destekleyen oyunlar da
  etiketlenir).
- macOS'te SteamVR ve diğer ortamlar yoktur; VR özellikleri macOS'te devre dışıdır.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

STEAMVR_APPID = "250820"

# --------------------------------------------------------------------------- #
# Başlıklar: (üretici kimliği, ürün kimliği kümesi | None = üreticinin tüm ürünleri) → ad
# --------------------------------------------------------------------------- #
_VALVE = 0x28DE
_KNOWN_HEADSETS: list[tuple[int, object, str]] = [
    (0x2833, None, "Meta / Oculus"),                      # Rift, Rift S, Quest (Link kablosu)
    (0x2D40, None, "Pico"),
    (_VALVE, range(0x2000, 0x2400), "Valve Index / Lighthouse"),  # Steam Controller/Deck (0x11xx) hariç
    (0x0BB4, {0x2C87, 0x0306, 0x0309, 0x030A, 0x030B, 0x030C, 0x0313, 0x0178, 0x0B22}, "HTC Vive"),
    (0x045E, {0x0659, 0x0697}, "Windows Mixed Reality"),
    (0x03F0, {0x0C6A, 0x0580, 0x0967}, "HP Reverb"),
    (0x0483, {0x0021, 0x0101}, "Pimax"),
    (0x35BD, None, "Bigscreen Beyond"),
    (0x1BCF, None, "Varjo"),
]


def headset_name(vid: int, pid: int) -> str | None:
    for v, pids, name in _KNOWN_HEADSETS:
        if v == vid and (pids is None or pid in pids):  # type: ignore[operator]
            return name
    return None


def headsets_from_ids(ids) -> list[str]:
    """(vid, pid) çiftlerinden tanınan başlık adları (tekrarsız, sıralı)."""
    found: list[str] = []
    for vid, pid in ids:
        name = headset_name(vid, pid)
        if name and name not in found:
            found.append(name)
    return found


def read_sysfs_usb(root: Path = Path("/sys/bus/usb/devices")) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    try:
        devices = list(root.iterdir())
    except OSError:
        return out
    for dev in devices:
        try:
            vid = int((dev / "idVendor").read_text().strip(), 16)
            pid = int((dev / "idProduct").read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        out.append((vid, pid))
    return out


_PNP_RX = re.compile(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", re.I)


def parse_pnp_ids(text: str) -> list[tuple[int, int]]:
    """Windows aygıt kimlikleri (USB\\VID_2833&PID_0186\\…) → (vid, pid)."""
    return [(int(v, 16), int(p, 16)) for v, p in _PNP_RX.findall(text or "")]


def parse_ioreg(text: str) -> list[tuple[int, int]]:
    """`ioreg -p IOUSB -l` çıktısı: her aygıtta "idVendor" = 10291 ve "idProduct" = 390 satırları."""
    out: list[tuple[int, int]] = []
    vid = None
    for line in (text or "").splitlines():
        m = re.search(r'"(idVendor|idProduct)"\s*=\s*(\d+)', line)
        if not m:
            continue
        if m.group(1) == "idVendor":
            vid = int(m.group(2))
        elif vid is not None:
            out.append((vid, int(m.group(2))))
            vid = None
    return out


# --------------------------------------------------------------------------- #
# Çalışan süreçler
# --------------------------------------------------------------------------- #
def _run(cmd: list[str], timeout: float = 8.0) -> str | None:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return cp.stdout if cp.returncode == 0 else None


def _norm_proc(name: str) -> str:
    name = os.path.basename(name.strip().strip('"')).lower()
    return name[:-4] if name.endswith(".exe") else name


def running_process_names() -> set[str]:
    """Çalışan süreçlerin küçük harfli, uzantısız adları (psutil varsa onunla)."""
    try:
        import psutil

        return {_norm_proc(p.info.get("name") or "") for p in psutil.process_iter(["name"])} - {""}
    except Exception:  # noqa: BLE001 — psutil isteğe bağlı
        pass
    names: set[str] = set()
    if sys.platform.startswith("linux"):
        for comm in Path("/proc").glob("[0-9]*/comm"):
            try:
                names.add(_norm_proc(comm.read_text()))
            except OSError:
                continue
    elif sys.platform.startswith("win"):
        out = _run(["tasklist", "/FO", "CSV", "/NH"]) or ""
        for line in out.splitlines():
            if line.startswith('"'):
                names.add(_norm_proc(line.split('","', 1)[0]))
    else:
        out = _run(["ps", "-axo", "comm="]) or ""
        names.update(_norm_proc(line) for line in out.splitlines())
    return names - {""}


# --------------------------------------------------------------------------- #
# VR çalışma ortamları
# --------------------------------------------------------------------------- #
@dataclass
class VRRuntime:
    id: str
    name: str
    processes: tuple[str, ...]        # biri çalışıyorsa ortam açık sayılır
    start: dict = field(default_factory=dict)   # apps.json profili biçiminde: {"type": "url"|"executable", "target": …}
    installed: bool = False
    location: str = ""


RUNTIME_NAMES = {
    "steamvr": "SteamVR", "monado": "Monado", "wivrn": "WiVRn", "alvr": "ALVR",
    "oculus": "Meta Quest Link", "virtualdesktop": "Virtual Desktop",
}
_PROCESSES = {
    "steamvr": ("vrserver", "vrmonitor", "vrcompositor"),
    "monado": ("monado-service",),
    "wivrn": ("wivrn-server",),
    "alvr": ("alvr_dashboard", "alvr dashboard"),
    "oculus": ("ovrserver_x64", "ovrserver"),
    "virtualdesktop": ("virtualdesktop.streamer",),
}


def _steamvr_dir(os_name: str) -> Path | None:
    from .games import steam_roots

    for root in steam_roots(os_name, {}):
        libs = {root / "steamapps"}
        try:
            from .games import parse_vdf

            vdf = parse_vdf((root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
            for entry in (vdf.get("libraryfolders") or {}).values():
                if isinstance(entry, dict) and entry.get("path"):
                    libs.add(Path(entry["path"]) / "steamapps")
        except OSError:
            pass
        for lib in libs:
            if (lib / f"appmanifest_{STEAMVR_APPID}.acf").is_file() or (lib / "common" / "SteamVR").is_dir():
                return lib / "common" / "SteamVR"
    return None


def _program_files() -> list[Path]:
    keys = ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")
    return [Path(os.environ[k]) for k in keys if os.environ.get(k)] or [Path(r"C:\Program Files")]


def find_runtimes(os_name: str) -> list[VRRuntime]:
    """Bu bilgisayarda kurulu VR çalışma ortamları (öncelik sırasıyla)."""
    if os_name == "macos":
        return []
    out: list[VRRuntime] = []

    def add(rid: str, start: dict, location: str) -> None:
        out.append(VRRuntime(rid, RUNTIME_NAMES[rid], _PROCESSES[rid], start, True, location))

    steamvr = _steamvr_dir(os_name)
    if steamvr is not None:
        add("steamvr", {"type": "url", "target": f"steam://rungameid/{STEAMVR_APPID}"}, str(steamvr))
    if os_name == "linux":
        for rid, exe in (("wivrn", "wivrn-server"), ("monado", "monado-service"), ("alvr", "alvr_dashboard")):
            path = shutil.which(exe)
            if path:
                add(rid, {"type": "executable", "target": exe}, path)
        if not any(r.id == "wivrn" for r in out) and shutil.which("flatpak"):
            fp = Path.home() / ".local/share/flatpak/app/io.github.wivrn.wivrn"
            if fp.is_dir() or Path("/var/lib/flatpak/app/io.github.wivrn.wivrn").is_dir():
                add("wivrn", {"type": "command", "target": "flatpak run io.github.wivrn.wivrn"}, str(fp))
    elif os_name == "windows":
        for pf in _program_files():
            client = pf / "Oculus" / "Support" / "oculus-client" / "OculusClient.exe"
            if client.is_file() and not any(r.id == "oculus" for r in out):
                add("oculus", {"type": "executable", "target": str(client).replace("\\", "/")}, str(client))
            vd = pf / "Virtual Desktop Streamer" / "VirtualDesktop.Streamer.exe"
            if vd.is_file() and not any(r.id == "virtualdesktop" for r in out):
                add("virtualdesktop", {"type": "executable", "target": str(vd).replace("\\", "/")}, str(vd))
            alvr = pf / "ALVR" / "ALVR Dashboard.exe"
            if alvr.is_file() and not any(r.id == "alvr" for r in out):
                add("alvr", {"type": "executable", "target": str(alvr).replace("\\", "/")}, str(alvr))
    return out


# --------------------------------------------------------------------------- #
# OpenXR etkin çalışma ortamı
# --------------------------------------------------------------------------- #
def openxr_manifest_paths(os_name: str) -> list[Path]:
    if os_name == "windows":
        out = _run(["reg", "query", r"HKLM\SOFTWARE\Khronos\OpenXR\1", "/v", "ActiveRuntime"]) or ""
        m = re.search(r"ActiveRuntime\s+REG_\w+\s+(.+)", out)
        return [Path(m.group(1).strip())] if m else []
    if os_name != "linux":
        return []
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    dirs = [config, *(Path(p) for p in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if p),
            Path("/usr/share"), Path("/usr/local/share")]
    return [d / "openxr" / "1" / "active_runtime.json" for d in dirs]


def parse_openxr_manifest(text: str) -> str | None:
    """active_runtime.json → çalışma ortamının adı (name alanı yoksa kitaplık adından)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    rt = data.get("runtime") if isinstance(data, dict) else None
    if not isinstance(rt, dict):
        return None
    name = str(rt.get("name") or "").strip()
    if name:
        return name
    lib = str(rt.get("library_path") or "")
    return Path(lib.replace("\\", "/")).stem.removeprefix("lib") or None


def runtime_id_from_name(name: str | None) -> str | None:
    text = (name or "").lower()
    for key, rid in (("steamvr", "steamvr"), ("steamxr", "steamvr"), ("vrclient", "steamvr"),
                     ("monado", "monado"), ("wivrn", "wivrn"), ("alvr", "alvr"),
                     ("oculus", "oculus"), ("meta", "oculus"), ("virtualdesktop", "virtualdesktop"),
                     ("virtual desktop", "virtualdesktop")):
        if key in text:
            return rid
    return None


def active_openxr_runtime(os_name: str) -> str | None:
    for path in openxr_manifest_paths(os_name):
        try:
            name = parse_openxr_manifest(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if name:
            return name
    return None


# --------------------------------------------------------------------------- #
# Durum
# --------------------------------------------------------------------------- #
@dataclass
class VRStatus:
    supported: bool
    headsets: list[str] | None          # None: anlaşılamadı
    runtimes: list[VRRuntime]
    openxr: str | None = None           # OpenXR etkin ortamın adı
    running: list[str] = field(default_factory=list)   # açık olan ortamların kimlikleri

    def runtime(self, rid: str) -> VRRuntime | None:
        return next((r for r in self.runtimes if r.id == rid), None)


def detect_headsets(os_name: str) -> list[str] | None:
    if os_name == "linux":
        root = Path("/sys/bus/usb/devices")
        return headsets_from_ids(read_sysfs_usb(root)) if root.is_dir() else None
    if os_name == "windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            return None
        out = _run([ps, "-NoProfile", "-NonInteractive", "-Command",
                    "Get-PnpDevice -PresentOnly | Select-Object -ExpandProperty InstanceId"], timeout=15)
        return None if out is None else headsets_from_ids(parse_pnp_ids(out))
    if os_name == "macos" and shutil.which("ioreg"):
        out = _run(["ioreg", "-p", "IOUSB", "-l", "-w", "0"])
        return None if out is None else headsets_from_ids(parse_ioreg(out))
    return None


def detect(os_name: str) -> VRStatus:
    """Ağır olabilir (alt süreç çalıştırır); arayüzde arka plan thread'inde çağrılmalı."""
    if os_name == "macos":
        return VRStatus(False, detect_headsets(os_name), [])
    try:
        runtimes = find_runtimes(os_name)
    except Exception:  # noqa: BLE001 — algılama uygulamayı düşürmemeli
        runtimes = []
    try:
        headsets = detect_headsets(os_name)
    except Exception:  # noqa: BLE001
        headsets = None
    try:
        openxr = active_openxr_runtime(os_name)
    except Exception:  # noqa: BLE001
        openxr = None
    procs = running_process_names()
    running = [rid for rid, names in _PROCESSES.items() if procs.intersection(names)]
    return VRStatus(True, headsets, runtimes, openxr, running)


def choose_runtime(pref: str, status: VRStatus) -> VRRuntime | None:
    """VR oyunundan önce açılacak ortam. pref: ayardaki vr_runtime."""
    if pref == "none" or not status.supported:
        return None
    if pref != "auto":
        return status.runtime(pref)
    for rid in status.running:  # zaten açık olan
        if status.runtime(rid):
            return status.runtime(rid)
    by_openxr = status.runtime(runtime_id_from_name(status.openxr) or "")
    if by_openxr:
        return by_openxr
    return status.runtimes[0] if status.runtimes else None


def runtime_running(rt: VRRuntime, procs: set[str] | None = None) -> bool:
    procs = running_process_names() if procs is None else procs
    return bool(procs.intersection(rt.processes))


def steam_handles_runtime(profile_target: str | None) -> bool:
    """steam:// ile başlatılan VR oyunlarında SteamVR'ı Steam kendisi açar."""
    return bool(profile_target) and str(profile_target).lower().startswith("steam://")


# --------------------------------------------------------------------------- #
# VR oyunu tanıma (Steam taraması)
# --------------------------------------------------------------------------- #
_VR_LIBS = re.compile(r"^(lib)?(openvr_api|openxr_loader|ovrplugin|libovrplatform\w*|ovrplatform\w*)"
                      r"(64)?\.(dll|so(\.\d+)*|dylib)$", re.I)


def looks_like_vr_game(folder: Path, max_depth: int = 4, max_entries: int = 3000) -> bool:
    """Oyun klasöründe OpenVR / OpenXR / Oculus kitaplığı var mı (sığ, sınırlı tarama)."""
    seen = 0
    stack = [(folder, 0)]
    while stack:
        path, depth = stack.pop()
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > max_entries:
                return False
            try:
                if e.is_dir(follow_symlinks=False):
                    if depth < max_depth and e.name.lower() not in ("monobleedingedge", "_commonredist", "redist"):
                        stack.append((Path(e.path), depth + 1))
                elif _VR_LIBS.match(e.name):
                    return True
            except OSError:
                continue
    return False


def start_runtime(rt: VRRuntime, os_name: str) -> None:
    """VR çalışma ortamını launcher'dan bağımsız (ayrık süreç olarak) başlatır. Hata → OSError."""
    kind, target = rt.start.get("type"), str(rt.start.get("target") or "")
    if not target:
        raise OSError(f"{rt.name}: no start command")
    if kind == "url":
        if os_name == "windows":
            os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
            return
        argv = ["open", target] if os_name == "macos" else ["xdg-open", target]
    elif kind == "command":
        import shlex

        argv = shlex.split(target, posix=os_name != "windows")
    else:
        argv = [target]
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os_name == "windows":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(argv, **kwargs)  # noqa: S603 — algılanan çalışma ortamının kendi programı
