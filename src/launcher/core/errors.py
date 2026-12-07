"""Hataları kullanıcıya anlaşılır açıklamalara (Türkçe / İngilizce) dönüştürür."""

from __future__ import annotations

import errno
import signal
import subprocess

from ..i18n import _


class LauncherError(Exception):
    """Kullanıcıya gösterilecek, açıklamalı hata.

    title  : kısa başlık ("Çalıştırılabilir dosya bulunamadı")
    detail : ne oldu (yol, komut, çıkış kodu…)
    hint   : nasıl düzeltilir
    code   : makine tarafından okunabilir kısa kod
    """

    def __init__(self, title: str, detail: str = "", hint: str = "", code: str = "generic"):
        super().__init__(title)
        self.title = title
        self.detail = detail
        self.hint = hint
        self.code = code

    def full_text(self) -> str:
        parts = [self.title]
        if self.detail:
            parts.append(self.detail)
        if self.hint:
            parts.append(_("Öneri: {h}", "Hint: {h}", h=self.hint))
        return "\n".join(parts)

    def __str__(self) -> str:
        return f"{self.title}: {self.detail}" if self.detail else self.title


class ConfigError(LauncherError):
    """Yapılandırma okuma/yazma hatası."""


# Windows'a özgü hata numaraları (OSError.winerror): (başlık tr, başlık en, öneri tr, öneri en)
_WINERROR = {
    2: ("Dosya bulunamadı", "File not found",
        "Hedef dosya yolunu kontrol edin.", "Check the target file path."),
    3: ("Klasör yolu bulunamadı", "Folder path not found",
        "Yoldaki klasörlerin var olduğundan emin olun.", "Make sure every folder in the path exists."),
    5: ("Erişim reddedildi", "Access denied",
        "Uygulamayı yönetici olarak çalıştırmak gerekebilir ya da dosya başka bir süreç tarafından kilitli olabilir.",
        "The app may need to run as administrator, or the file may be locked by another process."),
    193: ("Geçerli bir Windows uygulaması değil", "Not a valid Windows application",
          "Hedef bir .exe değilse 'script' veya 'command' türünü kullanın.",
          "If the target is not an .exe, use the 'script' or 'command' type."),
    740: ("Yönetici yetkisi gerekiyor", "Administrator rights required",
          "Uygulama yükseltilmiş izin istiyor; launcher'ı yönetici olarak çalıştırın.",
          "The app requests elevation; run the launcher as administrator."),
}


def explain_exception(exc: BaseException, target: str = "") -> LauncherError:
    """Python istisnasını açıklamalı LauncherError'a çevirir."""
    if isinstance(exc, LauncherError):
        return exc
    where = _("\nHedef: {t}", "\nTarget: {t}", t=target) if target else ""

    winerror = getattr(exc, "winerror", None)
    if winerror in _WINERROR:
        t_tr, t_en, h_tr, h_en = _WINERROR[winerror]
        return LauncherError(_(t_tr, t_en), f"{exc}{where}", _(h_tr, h_en), code=f"winerror_{winerror}")

    if isinstance(exc, FileNotFoundError):
        name = exc.filename or target
        return LauncherError(
            _("Çalıştırılabilir dosya veya komut bulunamadı", "Executable or command not found"),
            _("Bulunamayan: {n}", "Missing: {n}", n=name) + where,
            _("Yolu kontrol edin; komut PATH üzerindeyse tam adını yazın. "
              "Diğer işletim sisteminin diskindeyse sürücünün bağlı olduğundan emin olun.",
              "Check the path; if the command is on PATH, write its exact name. "
              "If it lives on the other OS's disk, make sure that drive is mounted."),
            code="not_found",
        )
    if isinstance(exc, NotADirectoryError):
        return LauncherError(
            _("Çalışma dizini geçersiz", "Invalid working directory"),
            f"{exc.filename or exc}{where}",
            _("'working_dir' alanı bir klasörü göstermeli.", "'working_dir' must point to a folder."),
            code="bad_cwd",
        )
    if isinstance(exc, PermissionError):
        return LauncherError(
            _("İzin hatası", "Permission error"),
            _("Dosya çalıştırılamadı veya erişilemedi: {f}", "Could not run or access the file: {f}",
              f=exc.filename or target),
            _("Linux'ta 'chmod +x <dosya>' ile çalıştırma izni verin. NTFS bölümü 'noexec' "
              "seçeneğiyle bağlıysa dosyayı 'script' türüyle bir yorumlayıcı üzerinden çalıştırın.",
              "On Linux, grant execute permission with 'chmod +x <file>'. If the NTFS partition is mounted "
              "with 'noexec', run the file through an interpreter using the 'script' type."),
            code="permission",
        )
    if isinstance(exc, OSError) and exc.errno == errno.ENOEXEC:
        return LauncherError(
            _("Dosya biçimi çalıştırılamıyor", "Exec format error"),
            _("{t}: sistem bu dosyayı çalıştırılabilir olarak tanımadı.",
              "{t}: the system does not recognise this file as executable.", t=target or exc.filename),
            _("Windows .exe dosyaları Linux'ta doğrudan çalışmaz (wine/Proton kullanın). "
              "Betik ise ilk satırına '#!/bin/bash' gibi bir shebang ekleyin ya da 'interpreter' alanını doldurun.",
              "Windows .exe files don't run directly on Linux (use wine/Proton). "
              "For scripts, add a shebang such as '#!/bin/bash' or set the 'interpreter' field."),
            code="exec_format",
        )
    if isinstance(exc, subprocess.TimeoutExpired):
        return LauncherError(
            _("Zaman aşımı", "Timeout"),
            _("Komut {s:g} saniye içinde tamamlanmadı: {c}", "Command did not finish within {s:g} seconds: {c}",
              s=exc.timeout, c=exc.cmd),
            _("Komutu kontrol edin ya da settings.json'daki 'command_timeout' değerini artırın.",
              "Check the command or increase 'command_timeout' in settings.json."),
            code="timeout",
        )
    if isinstance(exc, ValueError):
        return LauncherError(
            _("Hatalı argüman veya yapılandırma", "Invalid argument or configuration"),
            f"{exc}{where}",
            _("Argüman listesini ve tırnak işaretlerini kontrol edin.", "Check the argument list and quoting."),
            code="bad_args",
        )
    if isinstance(exc, OSError):
        return LauncherError(
            _("İşletim sistemi hatası", "Operating system error"),
            f"{exc.strerror or exc} (errno {exc.errno}){where}",
            code="os_error",
        )
    return LauncherError(_("Beklenmeyen hata", "Unexpected error"), f"{type(exc).__name__}: {exc}{where}",
                         code="unexpected")


_WIN_NTSTATUS = {
    0xC0000005: ("Bellek erişim ihlali (uygulama çöktü)", "Access violation (the app crashed)"),
    0xC0000135: ("Gerekli bir DLL bulunamadı (eksik çalışma zamanı kütüphanesi, ör. Visual C++ Redistributable)",
                 "A required DLL was not found (missing runtime, e.g. Visual C++ Redistributable)"),
    0xC000007B: ("Hatalı görüntü biçimi (32/64 bit uyumsuzluğu olabilir)",
                 "Bad image format (possibly a 32/64-bit mismatch)"),
    0xC0000142: ("DLL başlatılamadı", "DLL initialisation failed"),
    0xC000013A: ("Ctrl+C ile sonlandırıldı", "Terminated with Ctrl+C"),
    0xC0000409: ("Yığın taşması / güvenlik denetimi hatası (çökme)", "Stack buffer overrun / security check failure (crash)"),
}


def explain_exit_code(code: int, os_name: str) -> str:
    """Çıkış kodu için kısa açıklama."""
    if code == 0:
        return _("başarılı", "success")
    if os_name in ("linux", "macos"):
        if code < 0:
            return _signal_text(-code)
        if code == 1:
            return _("genel hata", "general error")
        if code == 2:
            return _("hatalı kullanım veya argüman", "misuse or invalid argument")
        if code == 126:
            return _("komut bulundu ama çalıştırılamadı (izin hatası veya çalıştırılabilir değil)",
                     "command found but could not be executed (permission denied or not executable)")
        if code == 127:
            return _("komut bulunamadı (PATH'te yok ya da yazım hatası)", "command not found (not on PATH or a typo)")
        if 128 < code < 160:
            return _signal_text(code - 128)
        return _("hata ile sonlandı", "exited with an error")
    # Windows
    unsigned = code & 0xFFFFFFFF
    if unsigned in _WIN_NTSTATUS:
        return _(*_WIN_NTSTATUS[unsigned])
    simple = {
        1: ("genel hata", "general error"),
        2: ("sistem belirtilen dosyayı bulamadı", "the system cannot find the file specified"),
        3: ("sistem belirtilen yolu bulamadı", "the system cannot find the path specified"),
        5: ("erişim reddedildi", "access denied"),
        9009: ("komut bulunamadı (cmd)", "command not found (cmd)"),
    }
    if code in simple:
        return _(*simple[code])
    return _("hata ile sonlandı", "exited with an error")


def _signal_text(sig: int) -> str:
    try:
        name = signal.Signals(sig).name
    except ValueError:
        name = f"signal {sig}"
    texts = {
        "SIGKILL": ("zorla sonlandırıldı (bellek yetersizliği / OOM olabilir)", "killed (possibly out of memory / OOM)"),
        "SIGTERM": ("sonlandırma isteğiyle kapandı", "terminated on request"),
        "SIGSEGV": ("bellek hatası nedeniyle çöktü", "crashed with a segmentation fault"),
        "SIGABRT": ("kendini iptal etti (abort)", "aborted"),
        "SIGINT": ("kesme sinyaliyle durduruldu", "interrupted"),
        "SIGHUP": ("terminal/oturum kapandığı için sonlandı", "hung up (terminal/session closed)"),
    }
    extra = _(*texts.get(name, ("sinyal ile sonlandı", "terminated by a signal")))
    return f"{extra} ({name})"
