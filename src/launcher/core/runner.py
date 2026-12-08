"""Süreç yürütme motoru.

Akış: build_plan() → (dry-run ise yalnızca plan.describe()) → ProcessRunner.launch()
  1. pre_commands sırayla, zaman aşımıyla çalışır; biri başarısız olursa başlatma iptal.
  2. Ana süreç ayrı bir süreç grubunda başlatılır. stdout/stderr data/logs/<id>.*.log
     dosyalarına yazılır ve canlı olarak izlenir (tail). Böylece launcher kapansa
     bile süreç SIGPIPE ile ölmez ve son çalıştırmanın çıktısı diskte kalır.
  3. Süreç bitince çıkış kodu yakalanır, Türkçe açıklanır, post_commands çalışır.

Tüm geri bildirimler RunnerCallbacks ile iletilir; callback'ler işçi
thread'lerden çağrılır (arayüz katmanı bunları Qt sinyallerine köprüler).
"""

from __future__ import annotations

import locale
import logging
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import android, sandbox
from .errors import LauncherError, explain_exception, explain_exit_code
from .history import History
from .models import OS_LABELS, AppItem, Settings, Status, is_posix
from .platform import PathResolver, _looks_like_path, _split, is_app_bundle
from ..i18n import _, get_language
from .safety import Finding, phase_label, scan_command

log = logging.getLogger("launcher.runner")
out_log = logging.getLogger("launcher.output")

SYSTEM_LOG_ID = "_sistem"


# --------------------------------------------------------------------------- #
# Plan
# --------------------------------------------------------------------------- #
@dataclass
class Step:
    phase: str                     # pre | main | post
    display: str                   # kullanıcıya gösterilecek komut metni
    argv: list[str] | None = None  # shell=False ile çalıştırılır
    shell_cmd: str | None = None   # Windows'ta shell=True ile çalıştırılır

    @property
    def is_shell(self) -> bool:
        return self.shell_cmd is not None


@dataclass
class LaunchPlan:
    item_id: str
    item_name: str
    os_name: str
    profile_os: str
    profile_type: str
    cwd: str | None
    env: dict[str, str]
    steps: list[Step]
    url: str | None = None
    wol: tuple[str, str | None] | None = None   # (MAC, yayın adresi): Wake-on-LAN kartı
    timeout: float | None = None
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    interactive: bool = False         # stdin açık (sunucu konsolu)
    priority: str | None = None       # süreç başladıktan sonra uygulanır
    gpu_exe: str | None = None        # Windows: GPU tercihi kaydedilecek exe
    gpu: str | None = None
    stop_command: str | None = None   # Durdur'da çalıştırılacak kabuk komutu

    @property
    def main(self) -> Step | None:
        return next((s for s in self.steps if s.phase == "main"), None)

    def phase_steps(self, phase: str) -> list[Step]:
        return [s for s in self.steps if s.phase == phase]

    def describe(self) -> str:
        """Dry-run önizlemesi için okunabilir Türkçe plan."""
        os_label = OS_LABELS.get(self.os_name, self.os_name)
        prof_label = OS_LABELS.get(self.profile_os, self.profile_os)
        cwd = self.cwd or _("(launcher dizini)", "(launcher directory)")
        timeout = f"{self.timeout:g} " + _("sn", "s") if self.timeout else _("yok", "none")
        lines = [
            _("Öğe              : {n} ({i})", "Item             : {n} ({i})", n=self.item_name, i=self.item_id),
            _("Aktif OS         : {o}", "Active OS        : {o}", o=os_label),
            _("Kullanılan profil: {p} · tür: {t}", "Profile used     : {p} · type: {t}", p=prof_label, t=self.profile_type),
            _("Çalışma dizini   : {c}", "Working dir      : {c}", c=cwd),
        ]
        if self.env:
            lines.append(_("Ortam değişkenleri:", "Environment variables:"))
            lines.extend(f"    {k}={v}" for k, v in self.env.items())
        lines.append(_("Çalışacak adımlar:", "Steps to run:"))
        n = 0
        for step in self.steps:
            n += 1
            lines.append(f"  {n}. [{phase_label(step.phase)}] {step.display}")
        if self.url:
            n += 1
            lines.append(f"  {n}. [{phase_label('main')}] " + _("Varsayılan tarayıcıda aç → {u}", "Open in default browser → {u}", u=self.url))
        if self.wol:
            n += 1
            lines.append(f"  {n}. [{phase_label('main')}] " + _("Uyandırma paketi gönder (Wake-on-LAN) → {m}",
                                                               "Send a wake-up packet (Wake-on-LAN) → {m}", m=self.wol[0]))
        lines.append(_("Zaman aşımı      : {t}", "Timeout          : {t}", t=timeout))
        if self.warnings:
            lines.append("")
            lines.append(_("⚠ Uyarılar:", "⚠ Warnings:"))
            lines.extend(f"  • {w}" for w in self.warnings)
        if self.findings:
            lines.append("")
            lines.append(_("⛔ Tehlikeli olabilecek komutlar:", "⛔ Potentially dangerous commands:"))
            lines.extend(f"  • {f}" for f in self.findings)
        return "\n".join(lines)


def _join_cmd(argv: list[str], os_name: str) -> str:
    return subprocess.list2cmdline(argv) if os_name == "windows" else shlex.join(argv)


def default_interpreter(path: str, os_name: str) -> list[str]:
    """Betik uzantısına göre varsayılan yorumlayıcı."""
    ext = os.path.splitext(path)[1].lower()
    if os_name == "windows":
        if ext == ".ps1":
            return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        if ext in (".bat", ".cmd"):
            return ["cmd.exe", "/c"]
        if ext in (".py", ".pyw"):
            return ["py"] if sandbox.which("py") else ["python"]
        if ext == ".sh":
            return ["bash"]
        if ext in (".js", ".mjs"):
            return ["node"]
        return []
    if ext == ".sh":
        return ["bash"]
    if ext == ".py":
        return ["python3"]
    if ext == ".ps1":
        return ["pwsh", "-NoProfile", "-File"]
    if ext in (".js", ".mjs"):
        return ["node"]
    return []  # doğrudan çalıştır (shebang + chmod +x gerekir)


def default_prefix(item_id: str) -> str:
    """Proton/umu için öğeye özel varsayılan önek klasörü."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "custom-launcher", "prefixes", item_id)


def _runner_prefix(item: AppItem, profile, exp, env: dict[str, str], warnings: list[str]) -> list[str]:
    """Linux'ta Windows programları için wine / Proton / umu-run komut öneki ve ortamı."""
    prefix_dir = os.path.expanduser(exp(profile.wine_prefix)) if profile.wine_prefix else None
    if profile.runner == "wine":
        if prefix_dir:
            env.setdefault("WINEPREFIX", prefix_dir)
        if not sandbox.which("wine"):
            warnings.append(_("wine bulunamadı (sudo apt install wine).", "wine not found (sudo apt install wine)."))
        return ["wine"]
    if profile.runner == "proton":
        proton = os.path.expanduser(exp(profile.proton_path)) if profile.proton_path else ""
        script = os.path.join(proton, "proton")
        if not proton or not os.path.isfile(script):
            warnings.append(_("Proton klasörü bulunamadı: {p}", "Proton folder not found: {p}", p=proton or "-"))
        env.setdefault("STEAM_COMPAT_DATA_PATH", prefix_dir or default_prefix(item.id))
        steam_root = os.path.expanduser("~/.steam/steam")
        env.setdefault("STEAM_COMPAT_CLIENT_INSTALL_PATH", steam_root)
        return [script, "run"]
    if profile.runner == "umu":
        env.setdefault("WINEPREFIX", prefix_dir or default_prefix(item.id))
        env.setdefault("GAMEID", "umu-0")
        if profile.proton_path:
            env.setdefault("PROTONPATH", os.path.expanduser(exp(profile.proton_path)))
        if not sandbox.which("umu-run"):
            warnings.append(_("umu-run bulunamadı (umu-launcher kurun).", "umu-run not found (install umu-launcher)."))
        return ["umu-run"]
    return []


def _wrapper_argv(profile, os_name: str, warnings: list[str]) -> list[str]:
    """gamemoderun / mangohud / gamescope gibi sarmalayıcılar (yalnızca Linux)."""
    if os_name != "linux" or not profile.wrappers:
        return []
    out: list[str] = []
    for wrapper in profile.wrappers:
        parts = shlex.split(wrapper)
        if not parts:
            continue
        if not sandbox.which(parts[0]):
            warnings.append(_("'{w}' bulunamadı; kurulu değilse başlatma başarısız olur.",
                              "'{w}' not found; the launch will fail if it isn't installed.", w=parts[0]))
        if parts[0] == "gamescope" and "--" not in parts:
            parts.append("--")
        out.extend(parts)
    return out


def parse_env_file(text: str) -> dict[str, str]:
    """.env biçimi: KEY=değer, # yorum, isteğe bağlı 'export ', tırnaklı değerler."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            out[key] = value
    return out


def gpu_env(choice: str, os_name: str) -> dict[str, str]:
    """Hibrit grafikte hangi GPU'nun kullanılacağı (Linux: PRIME ortam değişkenleri)."""
    if os_name != "linux":
        return {}
    if choice == "integrated":
        return {"DRI_PRIME": "0"}
    env = {"DRI_PRIME": "1"}
    if os.path.exists("/proc/driver/nvidia"):  # NVIDIA sürücüsü yoksa bu değişkenler OpenGL'i bozar
        env.update({"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
                    "__VK_LAYER_NV_optimus": "NVIDIA_only"})
    return env


def _applescript_str(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def app_bundle_id(app: str) -> str | None:
    """macOS .app paketinin CFBundleIdentifier değeri (Info.plist)."""
    import plistlib

    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
            ident = plistlib.load(fh).get("CFBundleIdentifier")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return ident if isinstance(ident, str) and ident else None


def mac_app_commands(app: str, args: list[str]) -> tuple[list[str], str]:
    """macOS uygulama paketi: (başlatma argv'si, durdurma komutu).

    `open -W` uygulama kapanana kadar bekler; böylece kart 'Çalışıyor' kalır. (`-n` kullanılmaz:
    Steam gibi tek kopya çalışan uygulamalar ikinci kez açılmasın.)
    Durdurma, uygulamaya AppleScript ile kibarca 'quit' gönderir (kaydetme sorabilir).
    """
    argv = ["open", "-W", app]
    if args:
        argv += ["--args", *args]
    ident = app_bundle_id(app)
    spec = f"application id {_applescript_str(ident)}" if ident else \
        f"application {_applescript_str(os.path.basename(app.rstrip('/'))[:-4])}"
    return argv, shlex.join(["osascript", "-e", f"tell {spec} to quit"])


def _elevate(step: "Step", os_name: str, settings: Settings) -> None:
    """Ana adımı yönetici yetkisiyle çalışacak şekilde sarar."""
    if os_name == "macos":
        inner = shlex.join(step.argv) if step.argv else (step.shell_cmd or step.display)
        script = f"do shell script {_applescript_str(inner)} with administrator privileges"
        step.argv = ["osascript", "-e", script]
        step.shell_cmd = None
        step.display = f"[sudo] {inner}"
    elif os_name == "linux":
        keep = [f"{k}={os.environ[k]}" for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")
                if os.environ.get(k)]
        inner = step.argv if step.argv else [settings.shell_linux, "-c", step.shell_cmd or step.display]
        step.argv = ["pkexec", "env", *keep, *inner]
        step.shell_cmd = None
        step.display = _join_cmd(step.argv, os_name)
    else:
        if step.argv:
            exe, args = step.argv[0], step.argv[1:]
        else:
            exe, args = "cmd.exe", ["/c", step.shell_cmd or step.display]

        def q(s: str) -> str:
            return "'" + s.replace("'", "''") + "'"

        arglist = f" -ArgumentList {','.join(q(a) for a in args)}" if args else ""
        ps = f"$p = Start-Process -FilePath {q(exe)}{arglist} -Verb RunAs -Wait -PassThru; exit $p.ExitCode"
        step.argv = ["powershell", "-NoProfile", "-Command", ps]
        step.shell_cmd = None
        step.display = f"[UAC] {_join_cmd([exe, *args], os_name)}"


SERVICE_TYPES = ("docker", "compose", "systemd", "ssh")

# Linux terminal öykünücüleri: (komut, komutu çalıştırma bayrağı)
_TERMINALS = [("x-terminal-emulator", ["-e"]), ("konsole", ["-e"]), ("gnome-terminal", ["--"]),
              ("kgx", ["--"]), ("kitty", []), ("alacritty", ["-e"]), ("wezterm", ["start", "--"]),
              ("foot", []), ("xfce4-terminal", ["-x"]), ("tilix", ["-e"]), ("xterm", ["-e"])]


def terminal_argv(argv: list[str], os_name: str, warnings: list[str]) -> list[str]:
    """Komutu yeni bir terminal penceresinde çalıştıran argv."""
    if os_name == "windows":
        if sandbox.which("wt"):
            return ["wt", "new-tab", *argv]
        return ["cmd.exe", "/c", "start", '""', "/wait", *argv]
    if os_name == "macos":
        # Terminal.app yeni pencerede çalıştırır; launcher pencere kapanana kadar izleyemez
        warnings.append(_("macOS'te komut Terminal penceresinde açılır; durdurma ve çıktı izleme o pencereden yapılır.",
                          "On macOS the command opens in a Terminal window; stop it and read its output there."))
        return ["osascript", "-e", f'tell application "Terminal" to do script {_applescript_str(shlex.join(argv))}',
                "-e", 'tell application "Terminal" to activate']
    term = os.environ.get("TERMINAL")
    if term and sandbox.which(term):
        return [term, "-e", *argv]
    for name, flag in _TERMINALS:
        if sandbox.which(name):
            return [name, *flag, *argv]
    warnings.append(_("Terminal öykünücüsü bulunamadı; komut terminalsiz çalışacak.",
                      "No terminal emulator found; the command will run without one."))
    return argv


def service_commands(kind: str, target: str, scope: str, args: list[str], os_name: str
                     ) -> tuple[list[str], str | None, str | None, str | None]:
    """Servis kartları: (ana argv, önce başlatma komutu, durdurma komutu, çalışma dizini).

    docker : 'docker start -a AD' konteynerin çıktısını izler; Durdur → 'docker stop AD'
    compose: 'docker compose -f DOSYA up'; Durdur → '... down'
    systemd: servis başlatılır, 'journalctl -f' ile günlüğü izlenir; Durdur → 'systemctl stop'
    ssh    : terminalde 'ssh SUNUCU'
    """
    q = (lambda s: subprocess.list2cmdline([s])) if os_name == "windows" else shlex.quote
    if kind == "docker":
        return ["docker", "start", "-a", target, *args], None, f"docker stop {q(target)}", None
    if kind == "compose":
        base = ["docker", "compose", "-f", target]
        return [*base, "up", *args], None, f"docker compose -f {q(target)} down", os.path.dirname(target) or None
    if kind == "systemd":
        if scope == "system":
            return (["journalctl", "-f", "-n", "50", "-u", target], f"pkexec systemctl start {q(target)}",
                    f"pkexec systemctl stop {q(target)}", None)
        return (["journalctl", "--user", "-f", "-n", "50", "-u", target], f"systemctl --user start {q(target)}",
                f"systemctl --user stop {q(target)}", None)
    return ["ssh", *args, target], None, None, None


def build_plan(item: AppItem, resolver: PathResolver, settings: Settings) -> LaunchPlan:
    """Bir öğenin aktif OS'te nasıl çalışacağını hesaplar (hiçbir şey çalıştırmaz)."""
    os_name = resolver.os_name
    profile = item.profile_for(os_name)
    profile_os = item.effective_os(os_name)
    if profile is None:
        raise LauncherError(
            _("Bu işletim sistemi için profil yok", "No profile for this operating system"),
            _("'{n}' öğesinde '{o}' profili tanımlı değil.", "'{n}' has no '{o}' profile.", n=item.name, o=profile_os),
            _("apps.json'da öğenin 'profiles' bölümüne bu işletim sistemini ekleyin.",
              "Add this operating system under the item's 'profiles' in apps.json."),
            code="no_profile",
        )
    exp = resolver.expand_text
    base = str(resolver.launcher_root)

    def abs_path(text: str) -> str:
        p = resolver.expand_path(text)
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(cwd or base, p))

    cwd = resolver.expand_path(profile.working_dir) if profile.working_dir else None
    if cwd and not os.path.isabs(cwd):
        cwd = os.path.normpath(os.path.join(base, cwd))
    env: dict[str, str] = {}
    warnings: list[str] = []
    if profile.env_file:  # .env önce yüklenir, profildeki env üzerine yazar
        env_path = resolver.expand_path(profile.env_file)
        if not os.path.isabs(env_path):
            env_path = os.path.join(cwd or base, env_path)
        try:
            env.update(parse_env_file(Path(env_path).read_text(encoding="utf-8")))
        except OSError:
            warnings.append(_(".env dosyası okunamadı: {p}", "Could not read .env file: {p}", p=env_path))
    env.update({k: exp(v) for k, v in profile.env.items()})
    if profile.gpu:
        env.update({k: v for k, v in gpu_env(profile.gpu, os_name).items() if k not in env})
    args = [exp(a) for a in profile.args]

    def shell_step(phase: str, cmd: str) -> Step:
        if os_name == "windows":
            return Step(phase, cmd, shell_cmd=cmd)
        return Step(phase, cmd, argv=[settings.shell_linux, "-c", cmd])

    steps = [shell_step("pre", exp(c)) for c in profile.pre_commands]
    url = None

    stop_command = exp(profile.stop_command) if profile.stop_command else None
    wol_target = None
    if profile.type == "url":
        url = exp(profile.target)
    elif profile.type == "wol":
        wol_target = (exp(profile.target), exp(profile.broadcast) if profile.broadcast else None)
    elif profile.type == "android":
        cmds = android.commands(exp(profile.target), args, os_name, profile.android_via,
                                exp(profile.adb_device) if profile.adb_device else None, profile.mirror)
        steps.append(Step("main", _join_cmd(cmds.argv, os_name), argv=cmds.argv))
        stop_command = stop_command or cmds.stop_command
    elif profile.type in SERVICE_TYPES:
        main_argv, start_cmd, default_stop, svc_cwd = service_commands(profile.type, exp(profile.target), profile.scope,
                                                                         args, os_name)
        if start_cmd:
            steps.append(shell_step("pre", start_cmd))
        if svc_cwd and not cwd:
            cwd = svc_cwd
        if profile.terminal or profile.type == "ssh":
            main_argv = terminal_argv(main_argv, os_name, warnings)
        steps.append(Step("main", _join_cmd(main_argv, os_name), argv=main_argv))
        stop_command = stop_command or default_stop
    elif profile.type == "command":
        cmd = exp(profile.target)
        if args:
            cmd = f"{cmd} {_join_cmd(args, os_name)}"
        wrap = _wrapper_argv(profile, os_name, warnings)
        if wrap:
            cmd = f"{_join_cmd(wrap, os_name)} {cmd}"
        if profile.terminal:
            argv = terminal_argv(([settings.shell_linux, "-c", cmd] if is_posix(os_name) else ["cmd.exe", "/k", cmd]),
                                 os_name, warnings)
            steps.append(Step("main", _join_cmd(argv, os_name), argv=argv))
        else:
            steps.append(shell_step("main", cmd))
    else:
        if profile.type == "script" or _looks_like_path(profile.target):
            target = abs_path(profile.target)
        else:
            target = sandbox.which(profile.target) or profile.target
        if profile.interpreter:
            prefix = _split(exp(profile.interpreter), os_name)
        elif profile.type == "script":
            prefix = default_interpreter(target, os_name)
        else:
            prefix = []
        if os_name == "windows" and not prefix and target.lower().endswith((".cmd", ".bat")):
            prefix = ["cmd.exe", "/c"]  # .cmd dosyaları CreateProcess ile doğrudan çalışmaz
        if profile.runner and not prefix and (os_name == "linux" or (os_name == "macos" and profile.runner == "wine")):
            prefix = _runner_prefix(item, profile, exp, env, warnings)
        if is_posix(os_name) and target.lower().endswith(".exe") and not prefix:
            warnings.append(_("Windows .exe dosyası {o}'ta doğrudan çalışmaz; editörde Wine/Proton seçin.",
                              "Windows .exe files don't run directly on {o}; pick Wine/Proton in the editor.",
                              o=OS_LABELS[os_name]))
        if os_name == "macos" and not prefix and is_app_bundle(target):
            argv, quit_cmd = mac_app_commands(target, args)
            stop_command = stop_command or quit_cmd
        else:
            argv = [*_wrapper_argv(profile, os_name, warnings), *prefix, target, *args]
        if profile.terminal:
            argv = terminal_argv(argv, os_name, warnings)
        steps.append(Step("main", _join_cmd(argv, os_name), argv=argv))

    steps.extend(shell_step("post", exp(c)) for c in profile.post_commands)

    if profile.run_as_admin:
        main = next((st for st in steps if st.phase == "main"), None)
        if main is not None:
            _elevate(main, os_name, settings)
            warnings.append(_("Yönetici olarak çalışacak: parola / UAC izni istenecek; çıktı ve durdurma sınırlı olabilir.",
                              "Runs as administrator: a password / UAC prompt will appear; output and stopping may be limited."))
    gpu_exe = None
    if profile.gpu and os_name == "windows":
        main = next((st for st in steps if st.phase == "main"), None)
        if main is not None and main.argv:
            gpu_exe = next((a for a in main.argv if a.lower().endswith(".exe") and os.path.isabs(a)), None)

    findings: list[Finding] = []
    for step in steps:
        findings.extend(scan_command(step.display, step.phase))

    return LaunchPlan(
        item_id=item.id,
        item_name=item.name,
        os_name=os_name,
        profile_os=profile_os,
        profile_type=profile.type,
        cwd=cwd,
        env=env,
        steps=steps,
        url=url,
        wol=wol_target,
        timeout=profile.timeout,
        interactive=profile.interactive and url is None,
        priority=profile.priority,
        gpu_exe=gpu_exe,
        gpu=profile.gpu,
        stop_command=stop_command,
        findings=findings,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- #
# Yürütme
# --------------------------------------------------------------------------- #
def _noop(*_args) -> None:
    return None


@dataclass
class RunnerCallbacks:
    on_output: Callable[[str, str, str], None] = _noop        # item_id, akış, metin
    on_status: Callable[[str, Status, str], None] = _noop     # item_id, durum, mesaj
    on_error: Callable[[str, LauncherError], None] = _noop    # item_id, hata
    on_finished: Callable[[str, int | None, float], None] = _noop  # item_id, çıkış kodu, süre
    on_utility_done: Callable[[str, int, str], None] = _noop  # anahtar, çıkış kodu, çıktı


def set_windows_gpu_preference(exe: str, choice: str) -> None:
    """Windows 'Grafik ayarları' ile aynı kayıt: HKCU/Software/Microsoft/DirectX/UserGpuPreferences."""
    if not sys.platform.startswith("win") or choice not in ("discrete", "integrated"):
        return
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\DirectX\UserGpuPreferences") as key:
            winreg.SetValueEx(key, exe.replace("/", "\\"), 0, winreg.REG_SZ,
                              f"GpuPreference={2 if choice == 'discrete' else 1};")
    except OSError:
        pass


class _SafeCallbacks:
    """Callback'lerdeki hataların süreç takibini bozmasını engeller."""

    def __init__(self, inner: RunnerCallbacks):
        self._inner = inner

    def __getattr__(self, name: str):
        fn = getattr(self._inner, name)

        def safe(*args):
            try:
                fn(*args)
            except Exception:  # noqa: BLE001
                log.exception("Callback hatası (%s)", name)

        return safe


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode(locale.getpreferredencoding(False) or "latin-1", errors="replace")


class _FileTail:
    """Alt sürecin yazdığı log dosyasını satır satır izler."""

    def __init__(self, path: Path, stream: str):
        self.stream = stream
        self._fh = open(path, "rb")  # noqa: SIM115 — thread boyunca açık kalır
        self._buf = b""

    def poll(self) -> list[str]:
        data = self._fh.read()
        if not data:
            return []
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        return [_decode(line).rstrip("\r") for line in lines]

    def close(self) -> list[str]:
        rest = self.poll()
        if self._buf:
            rest.append(_decode(self._buf).rstrip("\r"))
            self._buf = b""
        self._fh.close()
        return rest


@dataclass
class _Run:
    plan: LaunchPlan
    proc: subprocess.Popen | None = None
    started: float = 0.0
    stop_requested: bool = False
    thread: threading.Thread | None = None


class ProcessRunner:
    def __init__(self, settings: Settings, logs_dir: Path, history: History,
                 callbacks: RunnerCallbacks | None = None):
        self.settings = settings
        self.logs_dir = logs_dir
        self.history = history
        self.cb = _SafeCallbacks(callbacks or RunnerCallbacks())
        self._runs: dict[str, _Run] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Durum sorguları
    # ------------------------------------------------------------------ #
    def is_running(self, item_id: str) -> bool:
        with self._lock:
            return item_id in self._runs

    def running_ids(self) -> list[str]:
        with self._lock:
            return list(self._runs)

    def pid_of(self, item_id: str) -> int | None:
        with self._lock:
            run = self._runs.get(item_id)
            return run.proc.pid if run and run.proc else None

    # ------------------------------------------------------------------ #
    # Başlatma / durdurma
    # ------------------------------------------------------------------ #
    def launch(self, plan: LaunchPlan) -> threading.Thread:
        with self._lock:
            if plan.item_id in self._runs:
                raise LauncherError(
                    _("Zaten çalışıyor", "Already running"),
                    _("'{n}' şu anda çalışıyor.", "'{n}' is already running.", n=plan.item_name),
                    _("Yeniden başlatmak için önce durdurun.", "Stop it first to restart."),
                    code="already_running",
                )
            run = _Run(plan)
            self._runs[plan.item_id] = run
        thread = threading.Thread(target=self._worker, args=(run,), daemon=True,
                                  name=f"run-{plan.item_id}")
        run.thread = thread
        thread.start()
        return thread

    def wait(self, item_id: str, timeout: float | None = None) -> None:
        with self._lock:
            run = self._runs.get(item_id)
        if run and run.thread:
            run.thread.join(timeout)

    def stop(self, item_id: str) -> bool:
        with self._lock:
            run = self._runs.get(item_id)
        if run is None:
            return False
        run.stop_requested = True
        if run.proc is not None:
            threading.Thread(target=self._terminate, args=(run,), daemon=True).start()
        else:
            self._emit(item_id, "info", _("Başlatma iptal ediliyor (hazırlık adımı bitince durdurulacak)…",
                                          "Cancelling launch (will stop after the current preparation step)…"))
        return True

    def send_input(self, item_id: str, text: str) -> bool:
        """Etkileşimli sürecin stdin'ine bir satır gönderir (ör. sunucu konsolu komutu)."""
        with self._lock:
            run = self._runs.get(item_id)
        proc = run.proc if run else None
        if proc is None or proc.stdin is None or proc.poll() is not None:
            return False
        try:
            proc.stdin.write((text + "\n").encode("utf-8"))
            proc.stdin.flush()
        except (OSError, ValueError):
            return False
        self._emit(item_id, "info", f"> {text}")
        return True

    def is_interactive(self, item_id: str) -> bool:
        with self._lock:
            run = self._runs.get(item_id)
        return bool(run and run.plan.interactive and run.proc and run.proc.stdin)

    def _apply_priority(self, plan: "LaunchPlan", pid: int) -> None:
        if plan.gpu_exe:
            set_windows_gpu_preference(plan.gpu_exe, plan.gpu or "")
        if not plan.priority:
            return
        try:
            import psutil

            proc = psutil.Process(pid)
            if plan.os_name == "windows":
                value = {"low": psutil.IDLE_PRIORITY_CLASS, "below": psutil.BELOW_NORMAL_PRIORITY_CLASS,
                         "above": psutil.ABOVE_NORMAL_PRIORITY_CLASS, "high": psutil.HIGH_PRIORITY_CLASS}[plan.priority]
            else:
                value = {"low": 15, "below": 5, "above": -5, "high": -10}[plan.priority]
            proc.nice(value)
        except Exception as exc:  # noqa: BLE001 — öncelik yükseltmek Linux'ta yetki ister
            self._emit(plan.item_id, "error", _("Öncelik ayarlanamadı ({e}). Yükseltmek için yetki gerekebilir.",
                                               "Could not set priority ({e}). Raising it may need extra permissions.", e=exc))

    def stop_all(self, wait: bool = False) -> None:
        ids = self.running_ids()
        for item_id in ids:
            self.stop(item_id)
        if wait:
            deadline = time.monotonic() + self.settings.stop_grace_seconds + 3
            for item_id in ids:
                self.wait(item_id, max(0.1, deadline - time.monotonic()))

    # ------------------------------------------------------------------ #
    # Yardımcılar
    # ------------------------------------------------------------------ #
    def _emit(self, item_id: str, stream: str, text: str) -> None:
        out_log.debug("[%s][%s] %s", item_id, stream, text)
        self.cb.on_output(item_id, stream, text)

    def _platform_kwargs(self, os_name: str) -> dict:
        if os_name == "windows":
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            return {"creationflags": flags}
        return {"start_new_session": True}

    def _env(self, plan: LaunchPlan) -> dict[str, str]:
        env = os.environ.copy()
        env.setdefault("PYTHONUNBUFFERED", "1")
        env["LAUNCHER_ITEM_ID"] = plan.item_id
        env["LAUNCHER_OS"] = plan.os_name
        env["LAUNCHER_LANG"] = get_language()
        env.update(plan.env)
        return env

    def _run_aux(self, plan: LaunchPlan, step: Step, env: dict[str, str], idx: int,
                 must_succeed: bool) -> None:
        """pre/post komutunu çalıştırır, çıktısını loglar."""
        label = phase_label(step.phase)
        item_id = plan.item_id
        self._emit(item_id, "info", f"▶ [{label} {idx}] {step.display}")
        kwargs = dict(cwd=plan.cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                      timeout=self.settings.command_timeout)
        if plan.os_name == "windows":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            if step.is_shell:
                cmd, shell = sandbox.wrap_shell(step.shell_cmd, plan.cwd, plan.env)
                cp = subprocess.run(cmd, shell=shell, **kwargs)  # noqa: S602
            else:
                cp = subprocess.run(sandbox.wrap_argv(step.argv, plan.cwd, plan.env), **kwargs)  # noqa: S603
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            err = explain_exception(exc, step.display)
            if must_succeed:
                err.title = _("{l} komutu çalıştırılamadı: {t}", "{l} command could not run: {t}", l=label, t=err.title)
                raise err from exc
            self._emit(item_id, "error", _("{l} komutu çalıştırılamadı: {t}", "{l} command could not run: {t}",
                                           l=label, t=err.full_text()))
            return
        for line in _decode(cp.stdout).splitlines():
            self._emit(item_id, "stdout", line)
        for line in _decode(cp.stderr).splitlines():
            self._emit(item_id, "stderr", line)
        if cp.returncode != 0:
            why = explain_exit_code(cp.returncode, plan.os_name)
            if must_succeed:
                raise LauncherError(
                    _("Hazırlık komutu başarısız oldu, başlatma iptal edildi", "Pre-command failed, launch cancelled"),
                    _("Komut: {c}\nÇıkış kodu {r}: {w}", "Command: {c}\nExit code {r}: {w}",
                      c=step.display, r=cp.returncode, w=why),
                    _("Komutu terminalde elle çalıştırıp çıktısını kontrol edin; ayrıntılar log panelinde.",
                      "Run the command manually in a terminal and check its output; details are in the log panel."),
                    code="pre_failed",
                )
            self._emit(item_id, "error", _("{l} komutu başarısız (çıkış kodu {r}: {w})", "{l} command failed (exit code {r}: {w})",
                                           l=label, r=cp.returncode, w=why))

    def _run_posts(self, plan: LaunchPlan, env: dict[str, str]) -> None:
        for i, step in enumerate(plan.phase_steps("post"), 1):
            self._run_aux(plan, step, env, i, must_succeed=False)

    def _spawn(self, plan: LaunchPlan, step: Step, env: dict[str, str]):
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        for key in ("STEAM_COMPAT_DATA_PATH", "WINEPREFIX"):
            if plan.env.get(key):
                os.makedirs(plan.env[key], exist_ok=True)
        out_path = self.logs_dir / f"{plan.item_id}.out.log"
        err_path = self.logs_dir / f"{plan.item_id}.err.log"
        out_f = open(out_path, "wb")  # noqa: SIM115
        err_f = open(err_path, "wb")  # noqa: SIM115
        try:
            kwargs = dict(cwd=plan.cwd, env=env, stdin=subprocess.PIPE if plan.interactive else subprocess.DEVNULL, stdout=out_f,
                          stderr=err_f, **self._platform_kwargs(plan.os_name))
            if step.is_shell:
                cmd, shell = sandbox.wrap_shell(step.shell_cmd, plan.cwd, plan.env)
                proc = subprocess.Popen(cmd, shell=shell, **kwargs)  # noqa: S602
            else:
                proc = subprocess.Popen(sandbox.wrap_argv(step.argv, plan.cwd, plan.env), **kwargs)  # noqa: S603
        finally:
            out_f.close()
            err_f.close()
        return proc, [_FileTail(out_path, "stdout"), _FileTail(err_path, "stderr")]

    def _terminate(self, run: _Run) -> None:
        proc = run.proc
        if proc is None or proc.poll() is not None:
            return
        item_id = run.plan.item_id
        windows = run.plan.os_name == "windows"
        self._emit(item_id, "info", _("■ Durduruluyor…", "■ Stopping…"))
        if run.plan.stop_command:
            # Servis kartları (docker, systemd…) kendi durdurma komutuyla kapatılır
            self._emit(item_id, "info", f"▶ {run.plan.stop_command}")
            try:
                cmd, shell = sandbox.wrap_shell(run.plan.stop_command, run.plan.cwd, run.plan.env)
                cp = subprocess.run(cmd, shell=shell, capture_output=True,  # noqa: S602
                                    timeout=self.settings.command_timeout, env=self._env(run.plan))
                for line in _decode(cp.stdout + cp.stderr).splitlines():
                    self._emit(item_id, "stdout" if cp.returncode == 0 else "stderr", line)
            except (OSError, subprocess.SubprocessError) as exc:
                self._emit(item_id, "error", str(exc))
            try:
                proc.wait(self.settings.stop_grace_seconds)
                return
            except subprocess.TimeoutExpired:
                pass  # aşağıdaki normal sonlandırmaya düş
        try:
            if windows:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T"], capture_output=True)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except PermissionError:
            self._emit(item_id, "error", _("Süreç durdurulamadı: yönetici olarak çalışıyor. Kendi penceresinden kapatın.",
                                           "Could not stop the process: it runs as administrator. Close it from its own window."))
            return
        except (ProcessLookupError, OSError):
            return
        try:
            proc.wait(self.settings.stop_grace_seconds)
        except subprocess.TimeoutExpired:
            self._emit(item_id, "error",
                       _("Süreç {s:g} sn içinde kapanmadı; zorla sonlandırılıyor.",
                         "Process did not exit within {s:g} s; killing it.", s=self.settings.stop_grace_seconds))
            try:
                if windows:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass

    # ------------------------------------------------------------------ #
    # İşçi thread
    # ------------------------------------------------------------------ #
    def _worker(self, run: _Run) -> None:
        plan = run.plan
        item_id = plan.item_id
        t0 = time.monotonic()
        final_status, final_msg = Status.READY, ""
        error: LauncherError | None = None
        exit_code: int | None = None
        runtime = 0.0
        finished = False

        self.cb.on_status(item_id, Status.STARTING, Status.STARTING.label)
        log.info("Başlatılıyor: %s [%s/%s]", item_id, plan.profile_os, plan.profile_type)
        env = self._env(plan)
        try:
            for i, step in enumerate(plan.phase_steps("pre"), 1):
                if run.stop_requested:
                    raise LauncherError(_("Başlatma iptal edildi", "Launch cancelled"),
                                        _("Kullanıcı durdurdu.", "Stopped by user."), code="cancelled")
                self._run_aux(plan, step, env, i, must_succeed=True)
            if run.stop_requested:
                raise LauncherError(_("Başlatma iptal edildi", "Launch cancelled"),
                                    _("Kullanıcı durdurdu.", "Stopped by user."), code="cancelled")

            if plan.wol is not None:
                from . import wol

                try:
                    sent = wol.send(*plan.wol)
                except (OSError, ValueError) as exc:
                    raise LauncherError(_("Uyandırma paketi gönderilemedi", "Could not send the wake-up packet"),
                                        str(exc), _("MAC adresini ve ağ bağlantısını kontrol edin.",
                                                    "Check the MAC address and the network connection."),
                                        code="wol") from exc
                self._emit(item_id, "info", _("📡 Uyandırma paketi gönderildi: {m} → {a}",
                                              "📡 Wake-up packet sent: {m} → {a}",
                                              m=wol.normalize_mac(plan.wol[0]), a=", ".join(sent)))
                self.history.record_start(item_id, (time.monotonic() - t0) * 1000)
                self._run_posts(plan, env)
                exit_code, finished = 0, True
                final_msg = _("Uyandırma paketi gönderildi; bilgisayarın açılması 10-60 sn sürebilir.",
                              "Wake-up packet sent; the computer may take 10-60 s to start.")
                return

            if plan.url is not None:
                self._emit(item_id, "info", _("🌐 Tarayıcıda açılıyor: {u}", "🌐 Opening in browser: {u}", u=plan.url))
                if not webbrowser.open(plan.url):
                    raise LauncherError(
                        _("Tarayıcı açılamadı", "Could not open the browser"),
                        f"URL: {plan.url}",
                        _("Sistemde varsayılan bir tarayıcı tanımlı olduğundan emin olun.",
                          "Make sure a default browser is configured."),
                        code="browser",
                    )
                self.history.record_start(item_id, (time.monotonic() - t0) * 1000)
                self._run_posts(plan, env)
                exit_code, finished = 0, True
                final_msg = _("URL açıldı.", "URL opened.")
                return

            main = plan.main
            assert main is not None
            proc, tails = self._spawn(plan, main, env)
            run.proc = proc
            self._apply_priority(plan, proc.pid)
            run.started = time.monotonic()
            launch_ms = (run.started - t0) * 1000
            self.history.record_start(item_id, launch_ms)
            self.cb.on_status(item_id, Status.RUNNING, f"PID {proc.pid}")
            self._emit(item_id, "info", _("▶ Süreç başladı (PID {p}, açılış {m:.0f} ms)", "▶ Process started (PID {p}, startup {m:.0f} ms)",
                                          p=proc.pid, m=launch_ms))
            log.info("Başladı: %s PID=%s", item_id, proc.pid)

            timed_out = False
            while True:
                for tail in tails:
                    for line in tail.poll():
                        self._emit(item_id, tail.stream, line)
                rc = proc.poll()
                if rc is not None:
                    break
                if plan.timeout and not timed_out and time.monotonic() - run.started > plan.timeout:
                    timed_out = True
                    self._emit(item_id, "error", _("⏱ Zaman aşımı ({t:g} sn) — süreç sonlandırılıyor.",
                                                   "⏱ Timeout ({t:g} s) — terminating process.", t=plan.timeout))
                    threading.Thread(target=self._terminate, args=(run,), daemon=True).start()
                time.sleep(0.15)
            for tail in tails:
                for line in tail.close():
                    self._emit(item_id, tail.stream, line)

            exit_code = rc
            runtime = time.monotonic() - run.started
            finished = True
            why = explain_exit_code(rc, plan.os_name)
            self.history.record_exit(item_id, rc, runtime)
            self._emit(item_id, "info", _("■ Süreç sonlandı — çıkış kodu {r} ({w}), süre {d:.1f} sn",
                                          "■ Process exited — code {r} ({w}), ran {d:.1f} s", r=rc, w=why, d=runtime))
            log.info("Bitti: %s rc=%s süre=%.1fs", item_id, rc, runtime)

            self._run_posts(plan, env)

            if run.stop_requested:
                final_msg = _("Kullanıcı tarafından durduruldu.", "Stopped by user.")
            elif timed_out:
                error = LauncherError(
                    _("Zaman aşımı", "Timeout"),
                    _("'{n}' {t:g} saniye içinde bitmediği için sonlandırıldı.", "'{n}' was terminated after {t:g} seconds.",
                      n=plan.item_name, t=plan.timeout),
                    _("apps.json'daki 'timeout' değerini artırın veya kaldırın.", "Increase or remove 'timeout' in apps.json."),
                    code="timeout",
                )
            elif rc != 0:
                error = LauncherError(
                    _("Uygulama hata koduyla kapandı ({r})", "Application exited with an error ({r})", r=rc),
                    f"{why}.\n" + _("Komut: {c}", "Command: {c}", c=main.display),
                    _("Ayrıntılar için log panelindeki stderr çıktısına bakın.", "See the stderr output in the log panel for details."),
                    code="exit_code",
                )
            else:
                final_msg = _("Son çalıştırma başarıyla tamamlandı.", "Last run completed successfully.")
        except Exception as exc:  # noqa: BLE001 — tüm hatalar kullanıcıya açıklanmalı
            target = plan.main.display if plan.main else (plan.url or (plan.wol[0] if plan.wol else ""))
            error = explain_exception(exc, target)
            if run.proc is None:
                self.history.record_failure(item_id)
            log.error("Başlatma hatası: %s: %s", item_id, error.full_text().replace("\n", " | "))
        finally:
            with self._lock:
                self._runs.pop(item_id, None)
            if error is not None:
                if error.code == "cancelled":
                    final_status, final_msg = Status.READY, _("Başlatma iptal edildi.", "Launch cancelled.")
                    self._emit(item_id, "info", final_msg)
                else:
                    final_status, final_msg = Status.ERROR, error.title
                    self._emit(item_id, "error", error.full_text())
                    self.cb.on_error(item_id, error)
            self.cb.on_status(item_id, final_status, final_msg)
            if finished:
                self.cb.on_finished(item_id, exit_code, runtime)

    # ------------------------------------------------------------------ #
    # Yardımcı komutlar (ör. sürücü bağlama)
    # ------------------------------------------------------------------ #
    def run_utility(self, key: str, argv: list[str]) -> None:
        def work() -> None:
            self._emit(SYSTEM_LOG_ID, "info", f"▶ {_join_cmd(argv, 'linux')}")
            try:
                cp = subprocess.run(argv, capture_output=True, timeout=self.settings.command_timeout,
                                    stdin=subprocess.DEVNULL)
                text = (_decode(cp.stdout) + _decode(cp.stderr)).strip()
                rc = cp.returncode
            except (OSError, subprocess.SubprocessError) as exc:
                text, rc = explain_exception(exc, argv[0]).full_text(), -1
            for line in text.splitlines():
                self._emit(SYSTEM_LOG_ID, "stdout" if rc == 0 else "stderr", line)
            self.cb.on_utility_done(key, rc, text)

        threading.Thread(target=work, daemon=True, name=f"util-{key}").start()
