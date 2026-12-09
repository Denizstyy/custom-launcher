"""📱 Telefondan bilgisayar kontrolü: ses, ekranı kilitleme, uyku, kapatma (Qt'den bağımsız).

Kumanda ayarlarında "Bilgisayarı telefondan kontrol et" açık değilse hiçbiri çalışmaz. Kapatma
hemen değil 60 saniye sonra yapılır ve iptal edilebilir (cancel_shutdown).
"""

from __future__ import annotations

import ipaddress
import shutil
import subprocess
import sys
from typing import Callable

ACTIONS = ("volume_up", "volume_down", "mute", "play_pause", "next", "previous", "lock", "sleep", "shutdown",
           "cancel_shutdown")
MEDIA = {"play_pause": (0xB3, "play-pause"), "next": (0xB0, "next"), "previous": (0xB1, "previous")}
SHUTDOWN_DELAY_S = 60

Run = Callable[[list[str]], bool]


def _run(cmd: list[str]) -> bool:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(cmd, capture_output=True, timeout=10, creationflags=flags).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _win_key(vk: int) -> bool:  # pragma: no cover — yalnızca Windows
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        return True
    except (OSError, AttributeError):
        return False


def _linux_volume(action: str, run: Run, which=shutil.which) -> bool:
    if which("wpctl"):
        arg = {"volume_up": ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"],
               "volume_down": ["set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
               "mute": ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]}[action]
        return run(["wpctl", *arg])
    if which("pactl"):
        arg = {"volume_up": ["set-sink-volume", "@DEFAULT_SINK@", "+5%"],
               "volume_down": ["set-sink-volume", "@DEFAULT_SINK@", "-5%"],
               "mute": ["set-sink-mute", "@DEFAULT_SINK@", "toggle"]}[action]
        return run(["pactl", *arg])
    return False


def commands(action: str, os_name: str) -> list[list[str]]:
    """Eylem için denenecek komutlar (sırayla; ilk başarılı olan yeter)."""
    if os_name == "windows":
        return {
            "lock": [["rundll32.exe", "user32.dll,LockWorkStation"]],
            "sleep": [["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]],
            "shutdown": [["shutdown", "/s", "/t", str(SHUTDOWN_DELAY_S), "/c", "Custom Launcher"]],
            "cancel_shutdown": [["shutdown", "/a"]],
        }.get(action, [])
    if os_name == "macos":
        vol = {"volume_up": "set volume output volume ((output volume of (get volume settings)) + 6)",
               "volume_down": "set volume output volume ((output volume of (get volume settings)) - 6)",
               "mute": "set volume output muted not (output muted of (get volume settings))"}
        if action in vol:
            return [["osascript", "-e", vol[action]]]
        return {
            "lock": [["pmset", "displaysleepnow"]],
            "sleep": [["pmset", "sleepnow"]],
            "shutdown": [["sudo", "-n", "shutdown", "-h", f"+{SHUTDOWN_DELAY_S // 60}"],
                         ["osascript", "-e", 'tell app "System Events" to shut down']],
            "cancel_shutdown": [["sudo", "-n", "killall", "shutdown"]],
        }.get(action, [])
    return {
        "lock": [["loginctl", "lock-session"], ["xdg-screensaver", "lock"]],
        "sleep": [["systemctl", "suspend"]],
        "shutdown": [["shutdown", "-h", f"+{SHUTDOWN_DELAY_S // 60}"], ["systemctl", "poweroff"]],
        "cancel_shutdown": [["shutdown", "-c"]],
    }.get(action, [])


def perform(action: str, os_name: str, run: Run = _run, which=shutil.which) -> bool:
    if action not in ACTIONS:
        return False
    if action in MEDIA:
        vk, verb = MEDIA[action]
        if os_name == "windows":
            return _win_key(vk) if sys.platform == "win32" else False
        if os_name == "linux":
            return bool(which("playerctl")) and run(["playerctl", verb])
        if os_name == "macos":
            key = {"play_pause": "playpause", "next": "next track", "previous": "previous track"}[action]
            return run(["osascript", "-e", f'tell application "Music" to {key}'])
        return False
    if action in ("volume_up", "volume_down", "mute"):
        if os_name == "windows":
            vk = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}[action]
            return _win_key(vk) if sys.platform == "win32" else False
        if os_name == "linux":
            return _linux_volume(action, run, which)
    return any(run(cmd) for cmd in commands(action, os_name))


# --------------------------------------------------------------------------- #
# Tailscale: ev dışından erişim
# --------------------------------------------------------------------------- #
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def tailscale_ip(addresses: list[str] | None = None) -> str | None:
    """Bu bilgisayarın Tailscale adresi (100.64.0.0/10). Tailscale yoksa None."""
    if addresses is None:
        addresses = []
        try:
            import psutil

            for _name, addrs in psutil.net_if_addrs().items():
                addresses += [a.address for a in addrs if getattr(a.family, "name", "") == "AF_INET"
                              or a.family == 2]
        except Exception:  # noqa: BLE001
            return None
    for a in addresses:
        try:
            if ipaddress.ip_address(a) in _CGNAT:
                return a
        except ValueError:
            continue
    return None
