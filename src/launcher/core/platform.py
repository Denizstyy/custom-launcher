"""İşletim sistemi algılama, dual-boot yol çözümü ve sürücü/yol doğrulama."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from . import sandbox
from ..i18n import _
from .errors import LauncherError
from .models import OS_LABELS, AppItem, DriveSpec, Profile, Status, is_posix

PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def current_os() -> str:
    """Aktif işletim sistemini 'linux', 'windows' veya 'macos' olarak döndürür."""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def is_app_bundle(path: str) -> bool:
    """macOS uygulama paketi (.app klasörü) mi?"""
    return path.rstrip("/").lower().endswith(".app")


# --------------------------------------------------------------------------- #
# Yol çözümü
# --------------------------------------------------------------------------- #
class PathResolver:
    """`${WIN_C}/Games/x.exe` gibi yer tutucuları aktif OS'e göre çözer.

    Öncelik: settings.json'daki sürücü takma adları → HOME / LAUNCHER →
    ortam değişkenleri. Sonra `~` genişletilir.
    """

    def __init__(self, drives: dict[str, DriveSpec], os_name: str, launcher_root: Path):
        self.drives = drives
        self.os_name = os_name
        self.launcher_root = launcher_root

    def referenced_drives(self, text: str | None) -> list[DriveSpec]:
        if not text:
            return []
        return [self.drives[n] for n in PLACEHOLDER_RE.findall(text) if n in self.drives]

    def expand_text(self, text: str) -> str:
        """Yer tutucuları çözer; yol ayırıcılarına dokunmaz (komut ve argümanlar için)."""

        def repl(m: re.Match[str]) -> str:
            name = m.group(1)
            if name in self.drives:
                root = self.drives[name].root_for(self.os_name)
                if not root:
                    raise LauncherError(
                        _("'{n}' sürücüsünün {o} yolu tanımlı değil", "Drive '{n}' has no {o} path",
                          n=name, o=OS_LABELS[self.os_name]),
                        _("settings.json → drives.{n}.{o} alanı boş.", "settings.json → drives.{n}.{o} is empty.",
                          n=name, o=self.os_name),
                        _("Bu sürücünün bu işletim sisteminden görünen kök yolunu settings.json'a ekleyin.",
                          "Add this drive's root path as seen from this OS to settings.json."),
                        code="drive_undefined",
                    )
                return root.rstrip("/\\")
            if name == "HOME":
                return str(Path.home())
            if name == "LAUNCHER":
                return str(self.launcher_root)
            if name in os.environ:
                return os.environ[name]
            raise LauncherError(
                _("Bilinmeyen yer tutucu: {p}", "Unknown placeholder: {p}", p="${" + name + "}"),
                _("Ne bir sürücü takma adı ne de bir ortam değişkeni.", "Neither a drive alias nor an environment variable."),
                _("settings.json'daki 'drives' bölümüne ekleyin veya yazımı kontrol edin.",
                  "Add it under 'drives' in settings.json or check the spelling."),
                code="unknown_placeholder",
            )

        expanded = PLACEHOLDER_RE.sub(repl, text)
        if expanded.startswith("~"):
            expanded = os.path.expanduser(expanded)
        return expanded

    def expand_path(self, text: str) -> str:
        """Yer tutucuları çözer ve yolu aktif OS'e göre normalleştirir."""
        expanded = self.expand_text(text)
        if self.os_name == "windows":
            expanded = expanded.replace("/", "\\")
        return os.path.normpath(expanded)


# --------------------------------------------------------------------------- #
# Sürücü durumu
# --------------------------------------------------------------------------- #
@dataclass
class DriveStatus:
    spec: DriveSpec
    root: str | None
    mounted: bool
    read_only: bool = False
    hibernated: bool = False

    @property
    def message(self) -> str:
        name = self.spec.display
        if self.root is None:
            return _("{n}: bu işletim sistemi için yol tanımlı değil", "{n}: no path defined for this OS", n=name)
        if not self.mounted:
            return _("{n}: bağlı değil ({r})", "{n}: not mounted ({r})", n=name, r=self.root)
        if self.hibernated:
            return (
                _("{n}: salt-okunur bağlı — Windows hızlı başlatma/hazırda bekletme açık "
                  "(Windows'ta 'powercfg /h off' ile kapatabilirsiniz)",
                  "{n}: mounted read-only — Windows Fast Startup/hibernation is on "
                  "(disable it in Windows with 'powercfg /h off')", n=name)
            )
        if self.read_only:
            return _("{n}: salt-okunur bağlı ({r})", "{n}: mounted read-only ({r})", n=name, r=self.root)
        return _("{n}: bağlı ({r})", "{n}: mounted ({r})", n=name, r=self.root)


def _linux_mount_options(path: str) -> set[str]:
    """Verilen yolu içeren bağlama noktasının seçeneklerini /proc/mounts'tan okur."""
    best, opts = "", set()
    try:
        with open("/proc/mounts", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 4:
                    continue
                mnt = parts[1].replace("\\040", " ")
                if (path == mnt or path.startswith(mnt.rstrip("/") + "/")) and len(mnt) > len(best):
                    best, opts = mnt, set(parts[3].split(","))
    except OSError:
        pass
    return opts


def drive_status(spec: DriveSpec, os_name: str) -> DriveStatus:
    root = spec.root_for(os_name)
    if not root:
        return DriveStatus(spec, None, mounted=False)
    p = Path(root)
    if os_name == "linux":
        # Bağlı olmayan bağlama noktası klasörü genelde ya yoktur ya da boştur.
        mounted = False
        if p.is_dir():
            if os.path.ismount(root):
                mounted = True
            else:
                try:
                    mounted = any(p.iterdir())
                except OSError:
                    mounted = False
        read_only = mounted and "ro" in _linux_mount_options(str(p.resolve()))
    elif os_name == "macos":
        # /Volumes/AD: bağlı değilse klasör yoktur; kök diskin kendisi ('/') her zaman bağlıdır
        mounted = p.is_dir() and (os.path.ismount(root) or root.rstrip("/") == "" or _nonempty(p))
        read_only = mounted and not os.access(root, os.W_OK)
    else:
        mounted = p.exists()
        read_only = mounted and not os.access(root, os.W_OK)
    hibernated = read_only and (p / "hiberfil.sys").exists()
    return DriveStatus(spec, root, mounted, read_only, hibernated)


def _nonempty(p: Path) -> bool:
    try:
        return any(p.iterdir())
    except OSError:
        return False


def mount_command(spec: DriveSpec, os_name: str) -> list[str] | None:
    """Sürücüyü bağlamak için çalıştırılacak komut (Linux: udisksctl, macOS: diskutil)."""
    if not spec.device:
        return None
    if os_name == "macos" and shutil.which("diskutil") and not spec.device.startswith("/dev/disk/by-"):
        return ["diskutil", "mount", spec.device]
    if os_name != "linux" or not shutil.which("udisksctl"):
        return None
    return ["udisksctl", "mount", "-b", spec.device]


# --------------------------------------------------------------------------- #
# Öğe doğrulama
# --------------------------------------------------------------------------- #
@dataclass
class CheckResult:
    status: Status
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    unmounted_drive: DriveSpec | None = None

    @property
    def ok(self) -> bool:
        return self.status == Status.READY


def resolve_executable(path_or_name: str, os_name: str) -> str | None:
    """Tam yol ise var olup olmadığını, sadece isim ise PATH'te olup olmadığını kontrol eder."""
    has_sep = "/" in path_or_name or (os_name == "windows" and "\\" in path_or_name)
    if has_sep or os.path.isabs(path_or_name):
        return path_or_name if sandbox.exists(path_or_name) else None
    return sandbox.which(path_or_name)


def check_item(item: AppItem, resolver: PathResolver) -> CheckResult:
    """Bir öğenin aktif OS'te başlatılabilir olup olmadığını kontrol eder."""
    os_name = resolver.os_name
    profile = item.profile_for(os_name)
    if profile is None:
        eff = item.effective_os(os_name)
        return CheckResult(
            Status.NO_PROFILE,
            _("Bu öğe için {o} profili tanımlı değil.", "This item has no {o} profile.", o=OS_LABELS.get(eff, eff)),
        )
    try:
        return _check_profile(profile, resolver)
    except LauncherError as exc:
        return CheckResult(Status.ERROR, exc.full_text())


def _check_profile(profile: Profile, resolver: PathResolver) -> CheckResult:
    os_name = resolver.os_name
    warnings: list[str] = []

    # 1) Referans verilen tüm sürücüler bağlı mı?
    texts = [profile.target, profile.working_dir, profile.check_path, *profile.args]
    drives: list[DriveSpec] = []
    for t in texts:
        drives.extend(resolver.referenced_drives(t))
    if profile.require_mount:
        if profile.require_mount in resolver.drives:
            drives.append(resolver.drives[profile.require_mount])
        else:
            mp = resolver.expand_path(profile.require_mount)
            if not (os.path.ismount(mp) if is_posix(os_name) else os.path.exists(mp)):
                return CheckResult(
                    Status.UNMOUNTED,
                    _("Gerekli bağlama noktası bağlı değil: {m}", "Required mount point is not mounted: {m}", m=mp),
                )
    seen: set[str] = set()
    for spec in drives:
        if spec.name in seen:
            continue
        seen.add(spec.name)
        ds = drive_status(spec, os_name)
        if not ds.mounted:
            return CheckResult(
                Status.UNMOUNTED,
                _("'{d}' sürücüsü bağlı değil veya erişilemiyor.\nBeklenen konum: {r}",
                  "Drive '{d}' is not mounted or not accessible.\nExpected at: {r}",
                  d=spec.display, r=ds.root or _("(tanımsız)", "(undefined)")),
                unmounted_drive=spec,
            )
        if ds.hibernated:
            warnings.append(ds.message)

    # 2) Ek kontrol yolu
    if profile.check_path:
        cp = resolver.expand_path(profile.check_path)
        if not os.path.exists(cp):
            return CheckResult(Status.MISSING, _("Kontrol yolu bulunamadı:\n{p}", "Check path not found:\n{p}", p=cp), warnings)

    # 3) Çalışma dizini
    if profile.working_dir:
        wd = resolver.expand_path(profile.working_dir)
        if not os.path.isdir(wd):
            return CheckResult(Status.MISSING, _("Çalışma dizini bulunamadı:\n{p}", "Working directory not found:\n{p}", p=wd), warnings)

    # 4) Hedef
    if profile.type == "url":
        url = resolver.expand_text(profile.target)
        parsed = urlparse(url)
        # http(s) için alan adı şart; steam://, heroic://, lutris:, mailto: gibi şemalar serbest.
        if not re.fullmatch(r"[a-z][a-z0-9+.-]*", parsed.scheme or "") or (
            parsed.scheme in ("http", "https") and not parsed.netloc
        ) or len(parsed.scheme) == 1 or (  # "C:" gibi sürücü harfleri URL değildir
            not parsed.netloc and parsed.path.isdigit()  # "localhost:8000" → şema eksik
        ):
            return CheckResult(Status.ERROR, _("Geçersiz URL: {u}", "Invalid URL: {u}", u=url), warnings)
    elif profile.type in ("executable", "script"):
        target = resolver.expand_path(profile.target) if _looks_like_path(profile.target) else profile.target
        resolved = resolve_executable(target, os_name)
        if resolved is None:
            return CheckResult(Status.MISSING, _("Hedef bulunamadı:\n{p}", "Target not found:\n{p}", p=target), warnings)
        if os.path.isdir(resolved) and not (os_name == "macos" and is_app_bundle(resolved)):
            return CheckResult(Status.ERROR, _("Hedef bir klasör, dosya olmalı:\n{p}", "Target is a folder; it must be a file:\n{p}", p=resolved), warnings)
        if is_posix(os_name) and profile.type == "executable" and not is_app_bundle(resolved):
            if resolved.lower().endswith((".exe", ".msi", ".bat")) and not profile.runner:
                warnings.append(
                    _("Windows dosyası {o}'ta doğrudan çalışmayabilir; wine/Proton ile 'command' türü önerilir.",
                      "Windows files may not run directly on {o}; use the 'command' type with wine/Proton.",
                      o=OS_LABELS[os_name])
                )
            elif not profile.runner and not os.access(resolved, os.X_OK):
                return CheckResult(
                    Status.ERROR,
                    _("Dosyanın çalıştırma izni yok:\n{p}\nÇözüm: chmod +x \"{p}\"",
                      "File is not executable:\n{p}\nFix: chmod +x \"{p}\"", p=resolved),
                    warnings,
                )
        if profile.interpreter:
            interp = _split(profile.interpreter, os_name)[0]
            if resolve_executable(interp, os_name) is None:
                return CheckResult(Status.MISSING, _("Yorumlayıcı bulunamadı: {i}", "Interpreter not found: {i}", i=interp), warnings)
    elif profile.type == "wol":
        from . import wol

        try:
            wol.normalize_mac(resolver.expand_text(profile.target))
        except ValueError:
            return CheckResult(Status.ERROR, _("Geçersiz MAC adresi: {m} (ör. AA:BB:CC:DD:EE:FF)",
                                               "Invalid MAC address: {m} (e.g. AA:BB:CC:DD:EE:FF)", m=profile.target),
                               warnings)
    elif profile.type == "android":
        from . import android

        pkg, _activity = android.split_target(resolver.expand_text(profile.target))
        if not android.PACKAGE_RE.match(profile.target.strip()):
            return CheckResult(Status.ERROR, _("Geçersiz Android paket adı: {p} (ör. com.spotify.music)",
                                               "Invalid Android package name: {p} (e.g. com.spotify.music)",
                                               p=profile.target), warnings)
        tool = android.commands(pkg, [], os_name, profile.android_via, profile.adb_device, profile.mirror).tool
        if sandbox.which(tool) is None:
            hint = {"adb": _("Android platform-tools'u kurun (adb).", "Install Android platform-tools (adb)."),
                    "scrcpy": _("scrcpy'yi kurun ya da 'ekranı göster'i kapatın.",
                                "Install scrcpy or turn off 'show screen'."),
                    "waydroid": _("Waydroid'i kurun (yalnızca Linux).", "Install Waydroid (Linux only).")}[tool]
            return CheckResult(Status.MISSING, _("'{c}' bulunamadı. {h}", "'{c}' not found. {h}", c=tool, h=hint),
                               warnings)
    elif profile.type in ("docker", "compose", "systemd", "ssh"):
        need = {"docker": "docker", "compose": "docker", "systemd": "systemctl", "ssh": "ssh"}[profile.type]
        if profile.type == "systemd" and os_name != "linux":
            return CheckResult(Status.ERROR, _("systemd yalnızca Linux'ta var.", "systemd is only available on Linux."), warnings)
        if sandbox.which(need) is None:
            return CheckResult(Status.MISSING, _("'{c}' komutu bulunamadı (kurulu değil).", "'{c}' command not found (not installed).",
                                                 c=need), warnings)
        if profile.type == "compose":
            path = resolver.expand_path(profile.target)
            if not os.path.isfile(path):
                return CheckResult(Status.MISSING, _("Compose dosyası bulunamadı:\n{p}", "Compose file not found:\n{p}", p=path),
                                   warnings)
    elif profile.type == "command":
        try:
            first = _split(resolver.expand_text(profile.target), os_name)[0]
        except (ValueError, IndexError):
            return CheckResult(Status.ERROR, _("Komut ayrıştırılamadı (kapanmamış tırnak?)", "Could not parse the command (unclosed quote?)"), warnings)
        if not _is_shell_word(first) and resolve_executable(first, os_name) is None:
            warnings.append(_("'{f}' PATH üzerinde bulunamadı (kabuk komutu/alias değilse başlatma başarısız olur).",
                              "'{f}' was not found on PATH (launch will fail unless it is a shell builtin/alias).", f=first))

    return CheckResult(Status.READY, _("Başlatmaya hazır.", "Ready to launch."), warnings)


_SHELL_WORDS = {
    "cd", "echo", "export", "set", "source", ".", "exec", "if", "for", "while",
    "start", "call", "cmd", "true", "false", "test", "[", "pushd", "popd",
}


def _is_shell_word(word: str) -> bool:
    return word in _SHELL_WORDS or "=" in word


def _looks_like_path(text: str) -> bool:
    return any(c in text for c in "/\\") or text.startswith(("~", "${"))


def _split(text: str, os_name: str) -> list[str]:
    parts = shlex.split(text, posix=os_name != "windows")
    if os_name == "windows":
        parts = [p.strip('"') for p in parts]
    return parts


# --------------------------------------------------------------------------- #
# Dosya / klasör açma (Qt'den bağımsız)
# --------------------------------------------------------------------------- #
def open_path(path: str, os_name: str) -> None:
    """Dosya veya klasörü sistemin varsayılan uygulamasıyla açar."""
    if os_name == "windows":
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
    elif os_name == "macos":
        subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def open_in_editor(path: Path, line: int, editor: str, os_name: str) -> str:
    """Dosyayı (mümkünse ilgili satırda) düzenleyicide açar; kullanılan yöntemi döndürür.

    editor ayarı örn. "kate --line {line} {file}" veya "code -g {file}:{line}".
    """
    file = str(path)
    if editor:
        cmd = editor.replace("{file}", f'"{file}"').replace("{line}", str(line))
        if os_name == "windows":
            subprocess.Popen(cmd, shell=True)  # noqa: S602 — kullanıcının kendi ayarı
        else:
            subprocess.Popen(shlex.split(cmd), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return cmd
    code = shutil.which("code")
    if code:
        argv = [code, "-g", f"{file}:{line}"]
        if os_name == "windows":
            subprocess.Popen(subprocess.list2cmdline(argv), shell=True)  # noqa: S602
        else:
            subprocess.Popen(argv, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "VS Code"
    open_path(file, os_name)
    return _("varsayılan uygulama", "default application")
