"""Uygulama içi güncelleme (Qt'den bağımsız).

Kurulum türüne göre iki yol:
  * git     : Kaynak koddan / Linux kurulum betiğiyle kurulmuş (APP_DIR bir git deposu).
              `git fetch` + `git merge --ff-only <etiket>` ile güncellenir. İzlenen dosyalarda
              yerel değişiklik varsa güncelleme reddedilir (kullanıcının kodu silinmez).
  * exe     : PyInstaller ile paketlenmiş tek dosya (Windows'ta CustomLauncher.exe,
              Linux'ta CustomLauncher-x86_64.AppImage — $APPIMAGE dosyasının kendisi değiştirilir).
              Yeni exe indirilir, boyutu ve SHA-256 özeti doğrulanır; çalışan exe
              yeniden adlandırılır (Windows buna izin verir), yenisi yerine konur.
  * manual  : Diğer durumlar; kullanıcı sürüm sayfasına yönlendirilir.

Ağa yalnızca GitHub API'sine ve sürüm dosyasına gidilir; hiçbir kişisel veri gönderilmez.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import __version__
from ..i18n import _
from .errors import LauncherError

REPO = "Denizstyy/custom-launcher"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"
EXE_ASSET = "CustomLauncher.exe"
APPIMAGE_ASSET = "CustomLauncher-x86_64.AppImage"
USER_AGENT = f"custom-launcher/{__version__}"
CHECK_INTERVAL_S = 6 * 3600


@dataclass
class ReleaseInfo:
    version: str           # "1.2.0"
    tag: str               # "v1.2.0"
    url: str               # sürüm sayfası
    notes: str
    asset_url: str | None = None
    asset_size: int | None = None
    asset_sha256: str | None = None

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.0' → (1, 2, 0). Sayı olmayan ekler yok sayılır."""
    nums = re.findall(r"\d+", text.split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def _http_json(url: str, timeout: float) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — sabit https adresi
        return json.loads(resp.read().decode("utf-8"))


def fetch_latest(timeout: float = 10) -> ReleaseInfo:
    """GitHub'daki son sürümü sorgular."""
    try:
        data = _http_json(API_LATEST, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise LauncherError(
                _("GitHub istek sınırına takıldı", "GitHub rate limit reached"),
                _("Kısa bir süre sonra tekrar deneyin.", "Try again in a little while."),
                code="rate_limit") from exc
        raise LauncherError(_("Güncelleme bilgisi alınamadı", "Could not get update information"),
                            f"HTTP {exc.code}", code="http") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise LauncherError(
            _("Güncelleme bilgisi alınamadı", "Could not get update information"),
            str(getattr(exc, "reason", exc)),
            _("İnternet bağlantınızı kontrol edin.", "Check your internet connection."),
            code="network") from exc

    tag = data.get("tag_name") or ""
    info = ReleaseInfo(version=tag.lstrip("vV"), tag=tag, url=data.get("html_url") or RELEASES_URL,
                       notes=(data.get("body") or "").strip())
    wanted = asset_name()
    for asset in data.get("assets") or []:
        if asset.get("name") == wanted:
            info.asset_url = asset.get("browser_download_url")
            info.asset_size = asset.get("size")
            digest = asset.get("digest") or ""
            if digest.startswith("sha256:"):
                info.asset_sha256 = digest.split(":", 1)[1].lower()
    return info


# --------------------------------------------------------------------------- #
# Önbellekli otomatik kontrol
# --------------------------------------------------------------------------- #
def cached_check(cache_file: Path, force: bool = False, timeout: float = 10) -> ReleaseInfo | None:
    """En fazla CHECK_INTERVAL_S'de bir ağa çıkar; arada önbellekteki sonucu döndürür."""
    if not force:
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
            if time.time() - cache.get("checked_at", 0) < CHECK_INTERVAL_S and cache.get("release"):
                return ReleaseInfo(**cache["release"])
        except (OSError, ValueError, TypeError):
            pass
    info = fetch_latest(timeout)
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"checked_at": time.time(), "release": info.to_dict()}), encoding="utf-8")
    except OSError:
        pass
    return info


# --------------------------------------------------------------------------- #
# Kurulum türü
# --------------------------------------------------------------------------- #
def appimage_path() -> Path | None:
    """AppImage içinden çalışıyorsak dışarıdaki .AppImage dosyası (çalışma zamanı $APPIMAGE'ı ayarlar)."""
    path = os.environ.get("APPIMAGE")
    return Path(path) if path and getattr(sys, "frozen", False) and os.path.isfile(path) else None


def asset_name() -> str:
    return APPIMAGE_ASSET if appimage_path() else EXE_ASSET


def self_binary() -> Path:
    """Güncellemede değiştirilecek dosya: AppImage'ın kendisi ya da exe."""
    return appimage_path() or Path(sys.executable)


def install_mode(app_dir: Path) -> str:
    if getattr(sys, "frozen", False):
        # AppImage'ın içindeki salt okunur kopya değil, dışarıdaki .AppImage dosyası güncellenir
        return "exe" if os.name == "nt" or appimage_path() else "manual"
    if (app_dir / ".git").exists() and shutil.which("git"):
        return "git"
    return "manual"


def _git(app_dir: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(app_dir), *args], capture_output=True, text=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)


OLD_REPOS = ("Denizsty/custom-launcher",)


def migrate_remote(app_dir: Path) -> bool:
    """Proje taşındı: origin hâlâ eski depoyu gösteriyorsa yeni depoya çevirir. Çevirdiyse True."""
    url = _git(app_dir, "remote", "get-url", "origin").stdout.strip()
    path = url.split("github.com", 1)[-1].lstrip(":/").removesuffix(".git").rstrip("/")
    if path.lower() not in (r.lower() for r in OLD_REPOS):
        return False
    return _git(app_dir, "remote", "set-url", "origin", f"https://github.com/{REPO}.git").returncode == 0


def update_git(app_dir: Path, tag: str) -> str:
    """Git deposunu verilen sürüm etiketine ileri sarar; özet metin döndürür."""
    status = _git(app_dir, "status", "--porcelain", "--untracked-files=no")
    if status.returncode != 0:
        raise LauncherError(_("Git deposu okunamadı", "Could not read the git repository"),
                            status.stderr.strip(), code="git")
    if status.stdout.strip():
        raise LauncherError(
            _("Yerel değişiklikler var, güncelleme yapılmadı", "Local changes found, update skipped"),
            status.stdout.strip(),
            _("Değişikliklerinizi commit'leyin veya geri alın; ya da kurulum komutunu yeniden çalıştırın.",
              "Commit or discard your changes, or re-run the install command."),
            code="dirty")
    migrate_remote(app_dir)
    fetch = _git(app_dir, "fetch", "--quiet", "--tags", "origin")
    if fetch.returncode != 0:
        raise LauncherError(_("Sürüm indirilemedi (git fetch)", "Could not download the release (git fetch)"),
                            fetch.stderr.strip(), _("İnternet bağlantınızı kontrol edin.", "Check your internet connection."),
                            code="git_fetch")
    before = _git(app_dir, "rev-parse", "--short", "HEAD").stdout.strip()
    merge = _git(app_dir, "merge", "--ff-only", "--quiet", tag)
    if merge.returncode != 0:
        # Kurulum betiğinin sığ (--depth 1) klonlarında ortak geçmiş olmadığı için ff başarısız
        # olabilir; yalnızca o durumda doğrudan etikete geçilir. Tam klonlarda yerel commit'ler
        # kaybolmasın diye asla reset yapılmaz.
        shallow = _git(app_dir, "rev-parse", "--is-shallow-repository").stdout.strip() == "true"
        if shallow:
            merge = _git(app_dir, "reset", "--keep", tag)
        if merge.returncode != 0:
            raise LauncherError(
                _("Güncelleme uygulanamadı", "Could not apply the update"),
                merge.stderr.strip(),
                _("Yerel dalınız ayrışmış olabilir. Linux'ta kurulum komutunu yeniden çalıştırmak her zaman günceller.",
                  "Your local branch may have diverged. Re-running the install command on Linux always updates."),
                code="git_merge")
    after = _git(app_dir, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"{before} → {after} ({tag})"


def update_exe(info: ReleaseInfo, progress: Callable[[int, int], None] | None = None,
               exe: Path | None = None) -> Path:
    """Yeni exe'yi indirir, doğrular ve çalışan exe'nin yerine koyar; exe yolunu döndürür."""
    if not info.asset_url:
        raise LauncherError(_("Bu sürümde indirilebilir exe yok", "This release has no downloadable exe"),
                            info.url, code="no_asset")
    exe = exe or self_binary()
    new = exe.with_name(f"{exe.stem}.new{exe.suffix}")
    old = exe.with_name(f"{exe.stem}.old{exe.suffix}")

    sha = hashlib.sha256()
    done = 0
    try:
        req = urllib.request.Request(info.asset_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp, open(new, "wb") as fh:  # noqa: S310
            total = int(resp.headers.get("Content-Length") or info.asset_size or 0)
            while chunk := resp.read(256 * 1024):
                fh.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except PermissionError as exc:
        raise LauncherError(
            _("Exe klasörüne yazılamıyor", "Cannot write to the exe folder"), str(exc.filename or exc),
            _("CustomLauncher.exe'yi yazma izniniz olan bir klasöre (ör. Belgeler) taşıyın.",
              "Move CustomLauncher.exe to a folder you can write to (e.g. Documents)."),
            code="permission") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        new.unlink(missing_ok=True)
        raise LauncherError(_("İndirme başarısız", "Download failed"), str(getattr(exc, "reason", exc)),
                            _("İnternet bağlantınızı kontrol edin.", "Check your internet connection."),
                            code="download") from exc

    if info.asset_size and done != info.asset_size:
        new.unlink(missing_ok=True)
        raise LauncherError(_("İndirilen dosya eksik", "Downloaded file is incomplete"),
                            f"{done} / {info.asset_size} bytes", code="size")
    if info.asset_sha256 and sha.hexdigest() != info.asset_sha256:
        new.unlink(missing_ok=True)
        raise LauncherError(_("Dosya doğrulaması başarısız (SHA-256 uyuşmuyor)", "Verification failed (SHA-256 mismatch)"),
                            _("Güncelleme uygulanmadı.", "The update was not applied."), code="checksum")

    # Çalışan exe silinemez ama yeniden adlandırılabilir.
    try:
        old.unlink(missing_ok=True)
    except OSError:
        old = exe.with_name(f"{exe.stem}.old-{int(time.time())}{exe.suffix}")
    try:
        exe.rename(old)
        try:
            new.rename(exe)
        except OSError:
            old.rename(exe)  # geri al
            raise
    except OSError as exc:
        new.unlink(missing_ok=True)
        raise LauncherError(_("Exe değiştirilemedi", "Could not replace the exe"), str(exc),
                            _("Launcher'ı yazma izniniz olan bir klasöre taşıyıp tekrar deneyin.",
                              "Move the launcher to a folder you can write to and try again."),
                            code="replace") from exc
    if os.name != "nt":
        exe.chmod(0o755)
    return exe


def cleanup_old_exe(exe: Path | None = None) -> None:
    """Önceki güncellemeden kalan *.old.exe dosyalarını siler (açılışta çağrılır)."""
    if not getattr(sys, "frozen", False) and exe is None:
        return
    exe = exe or self_binary()
    for leftover in exe.parent.glob(f"{exe.stem}.old*{exe.suffix}"):
        try:
            leftover.unlink()
        except OSError:
            pass
