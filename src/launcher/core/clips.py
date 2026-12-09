"""🎬 "Son 30 saniyeyi kaydet" ve 🎮 kontrolcü profilleri (Qt'den bağımsız).

Klip:
  * Windows: Xbox Game Bar'ın "son anları kaydet" kısayolu (Win+Alt+G) gönderilir. Game Bar'da
    "Arka planda kaydet" açık olmalıdır (Ayarlar → Oyun → Yakalamalar).
  * Linux: gpu-screen-recorder "replay" modunda oyun boyunca son N saniyeyi bellekte tutar;
    kaydet denince SIGUSR1 ile dosyaya yazar (~/Videos/Clips).

Kontrolcü profili: oyun başlarken AntiMicroX bir profil (.amgp) yükler, oyun bitince kapatılır
(Windows ve Linux). Steam oyunlarında Steam Input zaten oyuna göre profil seçer.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Callable

REPLAY_SECONDS = 30


def clips_dir() -> Path:
    base = Path.home() / "Videos"
    if not base.is_dir() and (Path.home() / "Videolar").is_dir():
        base = Path.home() / "Videolar"
    return base / "Clips"


def _win_combo(keys: list[int]) -> bool:  # pragma: no cover — yalnızca Windows
    try:
        import ctypes

        user32 = ctypes.windll.user32
        for k in keys:
            user32.keybd_event(k, 0, 0, 0)
        for k in reversed(keys):
            user32.keybd_event(k, 0, 2, 0)
        return True
    except (OSError, AttributeError):
        return False


class ClipRecorder:
    """Linux'ta oyun açıkken replay arabelleğini tutar; Windows'ta Game Bar'a devreder."""

    def __init__(self, os_name: str, which: Callable[[str], str | None] = shutil.which, popen=subprocess.Popen):
        self.os_name, self.which, self.popen = os_name, which, popen
        self.proc = None

    @property
    def available(self) -> bool:
        if self.os_name == "windows":
            return True
        return self.os_name == "linux" and bool(self.which("gpu-screen-recorder"))

    def command(self, out_dir: Path, seconds: int = REPLAY_SECONDS) -> list[str]:
        return ["gpu-screen-recorder", "-w", "screen", "-f", "60", "-a", "default_output",
                "-c", "mp4", "-r", str(seconds), "-o", str(out_dir)]

    def start(self) -> bool:
        """Oyun başlarken: Linux'ta replay arabelleğini başlat."""
        if self.os_name != "linux" or self.proc is not None or not self.available:
            return False
        out = clips_dir()
        out.mkdir(parents=True, exist_ok=True)
        try:
            self.proc = self.popen(self.command(out), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            self.proc = None
            return False

    def save(self) -> bool:
        if self.os_name == "windows":
            return _win_combo([0x5B, 0x12, 0x47]) if sys.platform == "win32" else False  # Win + Alt + G
        if self.proc is None or self.proc.poll() is not None:
            return False
        try:
            self.proc.send_signal(signal.SIGUSR1)
            return True
        except (OSError, ProcessLookupError):
            return False

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.send_signal(signal.SIGINT)
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except Exception:  # noqa: BLE001
                pass
        self.proc = None


# --------------------------------------------------------------------------- #
# Kontrolcü profilleri (AntiMicroX)
# --------------------------------------------------------------------------- #
def antimicrox_exe(os_name: str, which=shutil.which) -> str | None:
    exe = which("antimicrox")
    if exe:
        return exe
    if os_name == "windows":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
            p = Path(base) / "AntiMicroX" / "bin" / "antimicrox.exe"
            if p.is_file():
                return str(p)
    if os_name == "linux" and which("flatpak"):
        return "flatpak"
    return None


def controller_command(exe: str, profile: str) -> list[str]:
    if exe == "flatpak":
        return ["flatpak", "run", "io.github.antimicrox.antimicrox", "--hidden", "--profile", profile]
    return [exe, "--hidden", "--profile", profile]


class ControllerProfiles:
    """Oyun → profil; aynı anda bir profil yüklüdür (son başlayan oyunun)."""

    def __init__(self, os_name: str, which=shutil.which, popen=subprocess.Popen):
        self.os_name, self.which, self.popen = os_name, which, popen
        self.owner: str | None = None
        self.proc = None

    def activate(self, item_id: str, profile: str) -> str | None:
        """Profil yüklenirse None, yoksa hata metni."""
        if not profile:
            return "no_profile"
        if not Path(profile).expanduser().is_file():
            return "missing"
        exe = antimicrox_exe(self.os_name, self.which)
        if exe is None:
            return "no_antimicrox"
        self.deactivate(self.owner)
        try:
            self.proc = self.popen(controller_command(exe, str(Path(profile).expanduser())),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except OSError as exc:
            return str(exc)
        self.owner = item_id
        return None

    def deactivate(self, item_id: str | None) -> None:
        if self.proc is None or item_id != self.owner:
            return
        try:
            self.proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        self.proc, self.owner = None, None
