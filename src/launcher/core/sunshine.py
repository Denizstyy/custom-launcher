"""📺 Telefonda oyna: Sunshine (bilgisayar) + Moonlight (telefon) yardımcıları (Qt'den bağımsız).

Sunshine oyunu sıkıştırıp yerel ağdan (ya da Tailscale ile) telefona yayınlar; telefonda Moonlight
uygulaması oynatır. Launcher Sunshine'ı bulur, açar ve eşleştirme sayfasını gösterir.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

WEB_UI = "https://localhost:47990"
STREAM_PORT = 47989
SUNSHINE_DL = "https://github.com/LizardByte/Sunshine/releases/latest"
MOONLIGHT_ANDROID = "https://play.google.com/store/apps/details?id=com.limelight"
MOONLIGHT_IOS = "https://apps.apple.com/app/moonlight-game-streaming/id1000551566"


def find_sunshine(os_name: str, which=shutil.which) -> list[str] | None:
    """Sunshine'ı başlatacak komut; kurulu değilse None."""
    exe = which("sunshine")
    if exe:
        return [exe]
    if os_name == "windows":
        p = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Sunshine" / "sunshine.exe"
        if p.is_file():
            return [str(p)]
    if os_name == "linux" and which("flatpak"):
        try:
            out = subprocess.run(["flatpak", "info", "dev.lizardbyte.app.Sunshine"], capture_output=True, timeout=5)
            if out.returncode == 0:
                return ["flatpak", "run", "dev.lizardbyte.app.Sunshine"]
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def is_running(host: str = "127.0.0.1", port: int = STREAM_PORT, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def start(cmd: list[str], popen=subprocess.Popen) -> bool:
    try:
        kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True
        popen(cmd, **kwargs)
        return True
    except OSError:
        return False
