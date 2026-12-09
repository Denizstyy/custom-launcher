"""🎮 Oyun modu ve performans kaydı (Qt'den bağımsız).

Oyun modu: bir oyun başlarken kullanıcının seçtiği arka plan uygulamalarını (ör. Discord güncelleyici,
tarayıcı, OneDrive) kapatır ve güç planını "yüksek performans"a alır; son oyun kapanınca kapatılan
uygulamaları aynı komutla yeniden açar ve güç planını eski haline getirir.

Güvenlik: yalnızca adı listede TAM eşleşen süreçler kapatılır; sistem süreçleri, launcher'ın kendisi ve
o an başlatılan oyunun süreç ağacı hiçbir zaman kapatılmaz.

Performans: çalışan oyunun CPU / bellek kullanımı ve (destekleniyorsa) CPU sıcaklığı örneklenir; oturum
sonunda ortalama ve en yüksek değerler geçmişe yazılır. Linux'ta isteğe bağlı MangoHud katmanı açılır.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

from .models import AppItem

# Asla kapatılmayacak süreçler (küçük harf, .exe'siz)
PROTECTED = frozenset({
    "explorer", "dwm", "winlogon", "csrss", "lsass", "services", "smss", "wininit", "svchost", "system",
    "sihost", "fontdrvhost", "ctfmon", "runtimebroker", "taskmgr", "audiodg", "searchhost", "startmenuexperiencehost",
    "systemd", "init", "kthreadd", "xorg", "xwayland", "gnome-shell", "kwin_wayland", "kwin_x11", "plasmashell",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio", "dbus-daemon", "dbus-broker", "sddm", "gdm", "login",
    "sshd", "bash", "zsh", "fish", "sh", "python", "python3", "pythonw", "customlauncher", "custom-launcher",
    "steam", "steamwebhelper", "loginwindow", "windowserver", "finder", "dock", "launchd",
})

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

Run = Callable[[list[str]], tuple[int, str]]


def _run(cmd: list[str]) -> tuple[int, str]:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10, creationflags=flags)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def is_game(item: AppItem) -> bool:
    tags = {t.casefold() for t in item.tags}
    return item.category == "Oyun" or item.is_vr or bool(tags & {"oyun", "game", "games", "steam"})


def norm_name(name: str) -> str:
    name = name.strip().casefold()
    return name[:-4] if name.endswith(".exe") else name


def parse_names(text: str) -> list[str]:
    """'Discord, OneDrive.exe\nchrome' → ['discord', 'onedrive', 'chrome'] (korunanlar atılır)."""
    out = []
    for part in re.split(r"[,;\n]+", text or ""):
        n = norm_name(part)
        if n and n not in PROTECTED and n not in out:
            out.append(n)
    return out


# --------------------------------------------------------------------------- #
# Güç planı
# --------------------------------------------------------------------------- #
def get_power(os_name: str, run: Run = _run) -> str | None:
    if os_name == "windows":
        rc, out = run(["powercfg", "/getactivescheme"])
        m = _GUID.search(out) if rc == 0 else None
        return m.group(0).lower() if m else None
    if os_name == "linux" and (run is not _run or shutil.which("powerprofilesctl")):
        rc, out = run(["powerprofilesctl", "get"])
        return out.strip() or None if rc == 0 else None
    return None


def set_power(os_name: str, value: str, run: Run = _run) -> bool:
    if os_name == "windows":
        return run(["powercfg", "/setactive", value])[0] == 0
    if os_name == "linux":
        return run(["powerprofilesctl", "set", value])[0] == 0
    return False


def performance_value(os_name: str) -> str | None:
    return {"windows": HIGH_PERF_GUID, "linux": "performance"}.get(os_name)


# --------------------------------------------------------------------------- #
# Oyun modu
# --------------------------------------------------------------------------- #
@dataclass
class Closed:
    name: str
    cmdline: list[str]
    cwd: str | None = None


@dataclass
class GameModeState:
    closed: list[Closed] = field(default_factory=list)
    power_before: str | None = None
    power_changed: bool = False


def _protected_pids(keep_pids: set[int]) -> set[int]:
    out = {os.getpid(), *keep_pids}
    if psutil is None:
        return out
    for pid in list(out):
        try:
            out.update(c.pid for c in psutil.Process(pid).children(recursive=True))
            out.update(p.pid for p in psutil.Process(pid).parents())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


def close_processes(names: list[str], keep_pids: set[int] | None = None, procs=None, grace: float = 3.0) -> list[Closed]:
    """Adı listedeki süreçleri kibarca kapatır; yeniden açmak için komut satırlarını döndürür."""
    wanted = {n for n in (norm_name(x) for x in names) if n and n not in PROTECTED}
    if not wanted or (psutil is None and procs is None):
        return []
    keep = _protected_pids(keep_pids or set())
    victims, closed, seen = [], [], set()
    for p in (procs if procs is not None else psutil.process_iter(["pid", "name", "cmdline", "cwd"])):
        try:
            info = p.info
            n = norm_name(info.get("name") or "")
            if n not in wanted or info["pid"] in keep:
                continue
            victims.append(p)
            cmd = list(info.get("cmdline") or [])
            # Aynı uygulamanın onlarca alt süreci olabilir (Chrome, Discord): yalnızca bir kez yeniden aç
            if cmd and n not in seen:
                seen.add(n)
                closed.append(Closed(n, cmd, info.get("cwd")))
        except Exception:  # noqa: BLE001 — süreç o arada kapanmış olabilir
            continue
    for p in victims:
        try:
            p.terminate()
        except Exception:  # noqa: BLE001
            pass
    if psutil is not None and procs is None and victims:
        _gone, alive = psutil.wait_procs(victims, timeout=grace)
        for p in alive:
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass
    return closed


def reopen(closed: list[Closed], popen=subprocess.Popen) -> int:
    n = 0
    for c in closed:
        try:
            kwargs = {"cwd": c.cwd or None, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                      "stdin": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            else:
                kwargs["start_new_session"] = True
            popen(c.cmdline, **kwargs)
            n += 1
        except (OSError, ValueError):
            continue
    return n


class GameMode:
    """Açık oyun sayısını izler: ilk oyunda açılır, son oyun kapanınca geri alınır."""

    def __init__(self, os_name: str, run: Run = _run, closer=close_processes, opener=reopen):
        self.os_name = os_name
        self.run, self.closer, self.opener = run, closer, opener
        self.active: set[str] = set()
        self.state: GameModeState | None = None

    @property
    def on(self) -> bool:
        return self.state is not None

    def enter(self, key: str, names: list[str], power: bool, keep_pids: set[int] | None = None) -> GameModeState:
        self.active.add(key)
        if self.state is None:
            st = GameModeState()
            if power and (target := performance_value(self.os_name)):
                st.power_before = get_power(self.os_name, self.run)
                if st.power_before and st.power_before != target:
                    st.power_changed = set_power(self.os_name, target, self.run)
            self.state = st
        if names:
            self.state.closed += self.closer(names, keep_pids or set())
        return self.state

    def leave(self, key: str) -> GameModeState | None:
        """Son oyun kapandıysa geri alınan durumu döndürür, yoksa None."""
        self.active.discard(key)
        if self.active or self.state is None:
            return None
        st, self.state = self.state, None
        if st.power_changed and st.power_before:
            set_power(self.os_name, st.power_before, self.run)
        self.opener(st.closed)
        return st


# --------------------------------------------------------------------------- #
# Performans
# --------------------------------------------------------------------------- #
def lhm_cpu_temperature(run=None) -> float | None:
    """Windows: LibreHardwareMonitor açıksa onun WMI sensörlerinden en sıcak CPU değeri."""
    if sys.platform != "win32" and run is None:
        return None
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=6,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
    ps = ("Get-CimInstance -Namespace root/LibreHardwareMonitor -ClassName Sensor -ErrorAction SilentlyContinue | "
          "Where-Object { $_.SensorType -eq 'Temperature' -and $_.Identifier -match 'cpu' } | "
          "ForEach-Object { $_.Value }")
    try:
        out = run(["powershell", "-NoProfile", "-Command", ps])
        vals = [float(x.replace(",", ".")) for x in (out.stdout or "").split() if x.strip()]
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None
    vals = [v for v in vals if 0 < v < 130]
    return max(vals) if vals else None


def cpu_temperature() -> float | None:
    """En sıcak CPU sensörü (°C). Windows'ta LibreHardwareMonitor açıksa ondan, macOS'te yok → None."""
    if sys.platform == "win32":
        return lhm_cpu_temperature()
    if psutil is None or not hasattr(psutil, "sensors_temperatures"):
        return None
    try:
        temps = psutil.sensors_temperatures() or {}
    except Exception:  # noqa: BLE001
        return None
    best = None
    for chip, entries in temps.items():
        if not re.search(r"coretemp|k10temp|zenpower|cpu|acpitz|soc", chip, re.I):
            continue
        for e in entries:
            if e.current and 0 < e.current < 130:
                best = max(best or 0.0, float(e.current))
    return best


@dataclass
class SessionPerf:
    samples: int = 0
    cpu_sum: float = 0.0
    cpu_peak: float = 0.0
    rss_peak: int = 0
    temp_peak: float | None = None
    gpu_sum: float = 0.0
    gpu_samples: int = 0
    gpu_peak: float = 0.0
    gpu_temp_peak: float | None = None

    def add_gpu(self, util: float | None, temp: float | None) -> None:
        if util is not None:
            self.gpu_samples += 1
            self.gpu_sum += util
            self.gpu_peak = max(self.gpu_peak, util)
        if temp is not None:
            self.gpu_temp_peak = max(self.gpu_temp_peak or 0.0, temp)

    def add(self, cpu: float, rss: int, temp: float | None = None) -> None:
        self.samples += 1
        self.cpu_sum += cpu
        self.cpu_peak = max(self.cpu_peak, cpu)
        self.rss_peak = max(self.rss_peak, rss)
        if temp is not None:
            self.temp_peak = max(self.temp_peak or 0.0, temp)

    def summary(self) -> dict | None:
        if not self.samples:
            return None
        out = {"avg_cpu": round(self.cpu_sum / self.samples, 1), "peak_cpu": round(self.cpu_peak, 1),
               "peak_ram_mb": round(self.rss_peak / (1024 * 1024)), "samples": self.samples}
        if self.temp_peak is not None:
            out["peak_temp"] = round(self.temp_peak, 1)
        if self.gpu_samples:
            out["avg_gpu"] = round(self.gpu_sum / self.gpu_samples, 1)
            out["peak_gpu"] = round(self.gpu_peak, 1)
        if self.gpu_temp_peak is not None:
            out["peak_gpu_temp"] = round(self.gpu_temp_peak, 1)
        return out


# Oyun modunda sık kapatılan arka plan uygulamaları (hazır seçim)
PRESETS = {
    "windows": ["OneDrive", "Dropbox", "GoogleDriveFS", "Teams", "ms-teams", "Slack", "Zoom", "chrome", "msedge",
                "firefox", "Spotify", "EpicGamesLauncher", "EADesktop", "upc", "Battle.net", "AdobeCollabSync",
                "CCXProcess", "PhoneExperienceHost"],
    "linux": ["dropbox", "insync", "teams-for-linux", "slack", "zoom", "chrome", "chromium", "firefox", "spotify",
              "baloo_file", "tracker-miner-fs-3", "packagekitd"],
    "macos": ["Dropbox", "Slack", "zoom.us", "Google Chrome", "Spotify"],
}


def gpu_sample(run=None, which=shutil.which, linux: bool | None = None) -> tuple[float | None, float | None]:
    """(GPU kullanımı %, GPU sıcaklığı °C). NVIDIA (nvidia-smi, iki OS) ya da Linux'ta AMD/Intel (sysfs)."""
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=4,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
    if which("nvidia-smi"):
        try:
            out = run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"])
            line = (out.stdout or "").strip().splitlines()[0]
            util, temp = (float(x) for x in line.split(",")[:2])
            return util, temp
        except (OSError, subprocess.SubprocessError, ValueError, IndexError, AttributeError):
            pass
    if sys.platform.startswith("linux") if linux is None else linux:
        from pathlib import Path

        for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
            dev = card / "device"
            try:
                util = float((dev / "gpu_busy_percent").read_text().strip())
            except (OSError, ValueError):
                continue
            temp = None
            for t in dev.glob("hwmon/hwmon*/temp1_input"):
                try:
                    temp = float(t.read_text().strip()) / 1000
                    break
                except (OSError, ValueError):
                    pass
            return util, temp
    return None, None


def mangohud_env(os_name: str, profile_type: str, enabled: bool) -> dict[str, str]:
    """Linux'ta doğrudan başlatılan (Steam URL'si olmayan) oyunlara MangoHud katmanı."""
    if not enabled or os_name != "linux" or profile_type in ("url", "android", "wol"):
        return {}
    return {"MANGOHUD": "1"}
