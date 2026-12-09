"""Veri modelleri: apps.json öğeleri, OS profilleri ve ayarlar."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ..i18n import _

CATEGORIES = ("Oyun", "Araç", "Proje", "Sunucu", "Script", "Web")
# apps.json'da İngilizce kategori adları da kabul edilir; içeride Türkçe karşılığına çevrilir.
CATEGORY_EN = {"Oyun": "Game", "Araç": "Tool", "Proje": "Project", "Sunucu": "Server", "Script": "Script", "Web": "Web"}
CATEGORY_ALIASES = {en: tr for tr, en in CATEGORY_EN.items()}
ALL_CATEGORY_NAMES = (*CATEGORIES, *(c for c in CATEGORY_ALIASES if c not in CATEGORIES))


def normalize_category(name: str) -> str:
    return CATEGORY_ALIASES.get(name, name)


def category_label(name: str) -> str:
    """Kategorinin aktif dildeki görünen adı."""
    return _(name, CATEGORY_EN.get(name, name))
PROFILE_TYPES = ("executable", "command", "url", "script", "docker", "compose", "systemd", "ssh", "android", "wol")
OS_NAMES = ("linux", "windows", "macos")
POSIX_OS = ("linux", "macos")
OS_OVERRIDES = ("auto", *OS_NAMES)

CATEGORY_ICONS = {
    "Oyun": "🎮",
    "Araç": "🛠",
    "Proje": "📁",
    "Sunucu": "🖥",
    "Script": "📜",
    "Web": "🌐",
}

OS_LABELS = {"linux": "Linux", "windows": "Windows", "macos": "macOS"}
VR_RUNTIME_CHOICES = ("auto", "steamvr", "monado", "wivrn", "alvr", "oculus", "virtualdesktop", "none")
OS_ICONS = {"linux": "🐧", "windows": "🪟", "macos": "🍎"}


def is_posix(os_name: str) -> bool:
    """Linux ve macOS: POSIX kabuğu, sinyaller, çalıştırma izni, '/' ayırıcı."""
    return os_name in POSIX_OS


class Status(str, Enum):
    """Bir kartın canlı durumu."""

    READY = "ready"
    STARTING = "starting"
    RUNNING = "running"
    MISSING = "missing"          # yol / dosya bulunamadı
    UNMOUNTED = "unmounted"      # gereken sürücü bağlı değil
    NO_PROFILE = "no_profile"    # aktif OS için profil yok
    ERROR = "error"

    @property
    def label(self) -> str:
        tr, en = STATUS_LABELS[self]
        return _(tr, en)


STATUS_LABELS = {
    Status.READY: ("Hazır", "Ready"),
    Status.STARTING: ("Başlatılıyor…", "Starting…"),
    Status.RUNNING: ("Çalışıyor", "Running"),
    Status.MISSING: ("Yol Bulunamadı", "Path Not Found"),
    Status.UNMOUNTED: ("Sürücü Bağlı Değil", "Drive Not Mounted"),
    Status.NO_PROFILE: ("Profil Yok", "No Profile"),
    Status.ERROR: ("Hata", "Error"),
}


@dataclass
class Profile:
    """Bir öğenin belirli bir işletim sistemindeki çalıştırma tanımı."""

    type: str
    target: str
    args: list[str] = field(default_factory=list)
    working_dir: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    pre_commands: list[str] = field(default_factory=list)
    post_commands: list[str] = field(default_factory=list)
    require_mount: str | None = None
    check_path: str | None = None
    interpreter: str | None = None
    timeout: float | None = None
    restart_on_crash: bool = False
    health: dict[str, Any] | None = None   # {"url"|"host"+"port", "interval", "grace", "restart", "max_restarts"}
    runner: str | None = None              # Linux'ta .exe için: "wine" | "proton" | "umu"
    wine_prefix: str | None = None         # WINEPREFIX / Proton compatdata klasörü
    proton_path: str | None = None         # Proton klasörü (içinde "proton" betiği olan)
    wrappers: list[str] = field(default_factory=list)  # ["gamemoderun", "mangohud", "gamescope -f --"]
    env_file: str | None = None            # .env dosyası (KEY=değer satırları)
    gpu: str | None = None                 # "discrete" | "integrated" (hibrit grafikte)
    priority: str | None = None            # "low" | "below" | "above" | "high"
    run_as_admin: bool = False             # Linux: pkexec, Windows: UAC
    interactive: bool = False              # stdin açık: log panelinden komut gönderilebilir (sunucu konsolu)
    stop_command: str | None = None        # Durdur'da süreci öldürmek yerine çalıştırılır (ör. docker stop x)
    terminal: bool = False                 # komutu bir terminal penceresinde aç
    scope: str = "user"                    # systemd: user | system
    android_via: str | None = None         # android: auto | waydroid | adb
    adb_device: str | None = None          # android: adb seri no / ip:port (birden çok cihaz bağlıysa)
    mirror: bool = False                   # android: ekranı scrcpy penceresinde göster
    broadcast: str | None = None           # wol: yayın adresi (boşsa otomatik)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        return cls(
            type=data["type"],
            target=data["target"],
            args=list(data.get("args") or []),
            working_dir=data.get("working_dir") or None,
            env=dict(data.get("env") or {}),
            pre_commands=list(data.get("pre_commands") or []),
            post_commands=list(data.get("post_commands") or []),
            require_mount=data.get("require_mount") or None,
            check_path=data.get("check_path") or None,
            interpreter=data.get("interpreter") or None,
            timeout=data.get("timeout"),
            restart_on_crash=bool(data.get("restart_on_crash", False)),
            health=dict(data["health"]) if data.get("health") else None,
            runner=data.get("runner") or None,
            wine_prefix=data.get("wine_prefix") or None,
            proton_path=data.get("proton_path") or None,
            wrappers=list(data.get("wrappers") or []),
            env_file=data.get("env_file") or None,
            gpu=data.get("gpu") or None,
            priority=data.get("priority") or None,
            run_as_admin=bool(data.get("run_as_admin", False)),
            interactive=bool(data.get("interactive", False)),
            stop_command=data.get("stop_command") or None,
            terminal=bool(data.get("terminal", False)),
            scope=data.get("scope") or "user",
            android_via=data.get("android_via") or None,
            adb_device=data.get("adb_device") or None,
            mirror=bool(data.get("mirror", False)),
            broadcast=data.get("broadcast") or None,
        )


@dataclass
class AppItem:
    """apps.json içindeki tek bir kart."""

    id: str
    name: str
    category: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    favorite: bool = False
    os_override: str = "auto"
    icon: str | None = None
    autostart: bool = False
    vr: bool = False                                        # VR oyunu: önce VR çalışma ortamı açılır
    schedule: list[dict[str, Any]] = field(default_factory=list)  # [{"time": "08:30", "days": [0..6], "action": "start"}]
    saves: list[str] = field(default_factory=list)                # oyun kayıt klasörleri (yer tutuculu)
    backup_saves_on_exit: bool = False
    requires: list[str] = field(default_factory=list)       # önce başlatılacak öğeler
    close_before: list[str] = field(default_factory=list)   # başlatmadan önce durdurulacak öğeler
    requires_network: bool = False
    daily_limit_minutes: int = 0                            # 0 = sınırsız
    controller_profile: str = ""                            # 🎮 AntiMicroX profili (.amgp), oyun açıkken yüklenir
    profiles: dict[str, Profile] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppItem":
        return cls(
            id=data["id"],
            name=data["name"],
            category=normalize_category(data["category"]),
            description=data.get("description", ""),
            tags=list(data.get("tags") or []),
            favorite=bool(data.get("favorite", False)),
            os_override=data.get("os_override", "auto"),
            icon=data.get("icon"),
            autostart=bool(data.get("autostart", False)),
            vr=bool(data.get("vr", False)),
            schedule=list(data.get("schedule") or []),
            saves=list(data.get("saves") or []),
            backup_saves_on_exit=bool(data.get("backup_saves_on_exit", False)),
            requires=list(data.get("requires") or []),
            close_before=list(data.get("close_before") or []),
            requires_network=bool(data.get("requires_network", False)),
            daily_limit_minutes=int(data.get("daily_limit_minutes") or 0),
            controller_profile=str(data.get("controller_profile") or ""),
            profiles={
                os_name: Profile.from_dict(p)
                for os_name, p in (data.get("profiles") or {}).items()
                if not os_name.startswith("_")
            },
        )

    @property
    def is_vr(self) -> bool:
        """'vr': true ya da 'vr' etiketi."""
        return self.vr or any(t.casefold() == "vr" for t in self.tags)

    def effective_os(self, current_os: str) -> str:
        """Hangi profilin kullanılacağını belirler (os_override 'auto' ise aktif OS)."""
        return current_os if self.os_override == "auto" else self.os_override

    def profile_for(self, current_os: str) -> Profile | None:
        return self.profiles.get(self.effective_os(current_os))


@dataclass
class Group:
    """Birlikte başlatılan öğeler (ör. "Oyun modu": Discord + Steam + OBS)."""

    id: str
    name: str
    items: list[str] = field(default_factory=list)
    icon: str | None = None
    delay: float = 1.0   # öğeler arası bekleme (sn)
    stop: list[str] = field(default_factory=list)   # profil: başlamadan önce durdurulacak öğeler
    game_mode: bool = False                          # profil: grup açıkken oyun modu

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Group":
        return cls(id=data["id"], name=data["name"], items=list(data.get("items") or []),
                   icon=data.get("icon"), delay=float(data.get("delay", 1.0)),
                   stop=[str(x) for x in data.get("stop") or []], game_mode=bool(data.get("game_mode", False)))


@dataclass
class DriveSpec:
    """Dual-boot sürücü tanımı: aynı diskin her OS'teki kök yolu."""

    name: str
    label: str = ""
    linux: str | None = None
    windows: str | None = None
    macos: str | None = None   # macOS'te kök yol (ör. /Volumes/Oyunlar)
    device: str | None = None  # Linux'ta udisksctl ile bağlamak için blok aygıtı
    uuid: str | None = None    # bölüm UUID'si / birim seri no (iki OS'te aynı diski eşleştirmek için)

    def root_for(self, os_name: str) -> str | None:
        return {"linux": self.linux, "windows": self.windows, "macos": self.macos}.get(os_name)

    @property
    def display(self) -> str:
        return self.label or self.name


@dataclass
class Settings:
    """config/settings.json içeriği (varsayılanlarla birleştirilmiş)."""

    drives: dict[str, DriveSpec] = field(default_factory=dict)
    command_timeout: float = 60.0
    stop_grace_seconds: float = 5.0
    confirm_dangerous: bool = True
    dry_run: bool = False
    recent_limit: int = 8
    editor: str = ""
    log_max_lines: int = 5000
    status_refresh_seconds: float = 5.0
    shell_linux: str = "/bin/bash"
    hide_unsupported: bool = True  # aktif OS için profili olmayan kartları gizle
    language: str = "auto"         # auto | tr | en
    check_updates: bool = True     # açılışta GitHub'da yeni sürüm denetle
    auto_update: bool = True       # yeni sürümü sormadan indirip kur (exe / AppImage / git kurulumları)
    theme: str = "dark"            # dark | light | auto
    view: str = "grid"             # grid | compact | list
    sort: str = "favorites"        # favorites | name | usage | manual
    minimize_to_tray: bool = True  # pencere kapatılınca sistem tepsisinde çalışmaya devam et
    remote_enabled: bool = False   # 📱 telefondan kumanda (yerel ağ)
    remote_port: int = 47800
    vr_runtime: str = "auto"       # VR oyunlarından önce açılacak ortam: auto | steamvr | monado | wivrn | alvr | oculus | virtualdesktop | none
    vr_headset_warning: bool = True  # VR oyununda başlık bağlı görünmüyorsa günlüğe uyarı yaz
    dual_boot: str = "auto"        # auto | on | off — ⏻ düğmesi (auto: diskler/EFI kayıtlarından algılanır)
    reboot_target: str = ""        # diğer OS'in önyükleme kaydı adı (boşsa otomatik bulunur)
    animations: bool = True        # açılış ekranı ve kart animasyonları
    notifications: bool = True     # çökme, sağlık hatası, güncelleme için masaüstü bildirimi
    steamgriddb_api_key: str = ""  # kapak indirmek için (steamgriddb.com → Preferences → API)
    setup_done: bool = True        # ilk açılış sihirbazı tamamlandı mı
    disk_warn_percent: int = 10    # boş alan bu yüzdenin altına düşünce uyar
    card_scale: float = 1.0        # kart boyutu çarpanı (0.8 – 1.4)
    font_scale: float = 1.0        # yazı boyutu çarpanı (0.85 – 1.4)
    accent: str = "purple"         # vurgu rengi: purple | blue | green | orange | pink | red | teal
    saved_filters: list[dict[str, Any]] = field(default_factory=list)
    detect_external: bool = True   # launcher dışında açılmış uygulamaları algıla
    protondb: bool = True          # Linux'ta Steam oyunları için ProtonDB rozeti
    gamepad: bool = True           # büyük ekran modunda oyun kolu ile gezinme
    discord_presence: bool = False # Discord'da "Oynuyor" durumu göster
    discord_client_id: str = ""    # Discord Developer Portal → Applications → Application ID
    plugins_enabled: bool = False  # <kök>/plugins/*.py eklentilerini yükle (güvendiğiniz kod olmalı)
    game_mode: bool = False        # 🎮 oyun başlarken arka plan uygulamalarını kapat, güç planını yükselt
    game_mode_close: list[str] = field(default_factory=list)  # kapatılacak süreç adları (ör. "OneDrive", "chrome")
    game_mode_power: bool = True   # oyun modunda "yüksek performans" güç planı
    mangohud: bool = False         # Linux: oyunlarda MangoHud FPS katmanı
    perf_stats: bool = True        # oyun oturumunun CPU / RAM / sıcaklık özetini kaydet
    save_mirror: str = ""          # save yedeklerinin kopyası (bulut klasörü ya da ${DISK}/…)
    background: str = "none"       # none | cover — son oynanan oyunun kapağından bulanık arka plan
    remote_pc: bool = False        # 📱 telefondan ses / kilit / uyku / kapatma
    remote_screen: bool = False    # 📱 telefondan ekran görüntüsü
    remote_notify: bool = True     # 📱 bildirimleri telefona da gönder
    quick_hotkey: str = "ctrl+alt+space"  # komut paletini her yerden açan kısayol (Windows; boş = kapalı)
    schedules: list[dict[str, Any]] = field(default_factory=list)  # ⏰ genel zamanlayıcı kuralları
    overlay_hotkey: str = "ctrl+alt+o"   # 🕹 oyun içi panel (Windows'ta her yerden; boş = kapalı)
    clips: bool = False            # 🎬 Linux: oyun boyunca son 30 sn'yi bellekte tut (gpu-screen-recorder)
    clip_hotkey: str = "ctrl+alt+r"      # 🎬 son 30 sn'yi kaydet (Windows'ta her yerden)
    hltb: bool = True              # ⏱ HowLongToBeat sürelerini kartta göster
    steam_api_key: str = ""        # 🏆 Steam başarımları için (steamcommunity.com/dev/apikey)
    steam_id: str = ""             # 🏆 SteamID64 (17 haneli)
    sync_dir: str = ""             # ☁ kartları ve ortak ayarları bu klasörle eşitle
    collections: list[dict[str, Any]] = field(default_factory=list)  # 🗂 akıllı koleksiyonlar
    home_dashboard: bool = True    # 🏠 kartların üstünde "kaldığın yerden devam et" paneli

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        drives = {
            name: DriveSpec(
                name=name,
                label=spec.get("label", ""),
                linux=spec.get("linux"),
                windows=spec.get("windows"),
                macos=spec.get("macos"),
                device=spec.get("device"),
                uuid=spec.get("uuid"),
            )
            for name, spec in (data.get("drives") or {}).items()
            if not name.startswith("_")
        }
        defaults = cls()
        return cls(
            drives=drives,
            command_timeout=float(data.get("command_timeout", defaults.command_timeout)),
            stop_grace_seconds=float(data.get("stop_grace_seconds", defaults.stop_grace_seconds)),
            confirm_dangerous=bool(data.get("confirm_dangerous", defaults.confirm_dangerous)),
            dry_run=bool(data.get("dry_run", defaults.dry_run)),
            recent_limit=int(data.get("recent_limit", defaults.recent_limit)),
            editor=data.get("editor", defaults.editor) or "",
            log_max_lines=int(data.get("log_max_lines", defaults.log_max_lines)),
            status_refresh_seconds=float(
                data.get("status_refresh_seconds", defaults.status_refresh_seconds)
            ),
            shell_linux=data.get("shell_linux", defaults.shell_linux) or "/bin/bash",
            hide_unsupported=bool(data.get("hide_unsupported", defaults.hide_unsupported)),
            language=data.get("language", defaults.language) or "auto",
            check_updates=bool(data.get("check_updates", defaults.check_updates)),
            auto_update=bool(data.get("auto_update", defaults.auto_update)),
            theme=data.get("theme", defaults.theme) or "dark",
            view=data.get("view", defaults.view) or "grid",
            sort=data.get("sort", defaults.sort) or "favorites",
            minimize_to_tray=bool(data.get("minimize_to_tray", defaults.minimize_to_tray)),
            remote_enabled=bool(data.get("remote_enabled", defaults.remote_enabled)),
            remote_port=int(data.get("remote_port") or defaults.remote_port),
            vr_runtime=data.get("vr_runtime") if data.get("vr_runtime") in VR_RUNTIME_CHOICES else defaults.vr_runtime,
            vr_headset_warning=bool(data.get("vr_headset_warning", defaults.vr_headset_warning)),
            dual_boot=data.get("dual_boot", defaults.dual_boot) if data.get("dual_boot") in ("auto", "on", "off") else defaults.dual_boot,
            reboot_target=data.get("reboot_target", defaults.reboot_target) or "",
            animations=bool(data.get("animations", defaults.animations)),
            notifications=bool(data.get("notifications", defaults.notifications)),
            steamgriddb_api_key=data.get("steamgriddb_api_key", "") or "",
            setup_done=bool(data.get("setup_done", defaults.setup_done)),
            disk_warn_percent=int(data.get("disk_warn_percent", defaults.disk_warn_percent)),
            card_scale=float(data.get("card_scale", defaults.card_scale)),
            font_scale=float(data.get("font_scale", defaults.font_scale)),
            accent=data.get("accent", defaults.accent) or "purple",
            saved_filters=list(data.get("saved_filters") or []),
            detect_external=bool(data.get("detect_external", defaults.detect_external)),
            protondb=bool(data.get("protondb", defaults.protondb)),
            gamepad=bool(data.get("gamepad", defaults.gamepad)),
            discord_presence=bool(data.get("discord_presence", defaults.discord_presence)),
            discord_client_id=str(data.get("discord_client_id", "") or ""),
            plugins_enabled=bool(data.get("plugins_enabled", defaults.plugins_enabled)),
            game_mode=bool(data.get("game_mode", defaults.game_mode)),
            game_mode_close=[str(x) for x in data.get("game_mode_close") or []],
            game_mode_power=bool(data.get("game_mode_power", defaults.game_mode_power)),
            mangohud=bool(data.get("mangohud", defaults.mangohud)),
            perf_stats=bool(data.get("perf_stats", defaults.perf_stats)),
            save_mirror=str(data.get("save_mirror", "") or ""),
            background=data.get("background") if data.get("background") in ("none", "cover") else defaults.background,
            remote_pc=bool(data.get("remote_pc", defaults.remote_pc)),
            remote_screen=bool(data.get("remote_screen", defaults.remote_screen)),
            remote_notify=bool(data.get("remote_notify", defaults.remote_notify)),
            quick_hotkey=str(data.get("quick_hotkey", defaults.quick_hotkey) or ""),
            schedules=[r for r in data.get("schedules") or [] if isinstance(r, dict)],
            overlay_hotkey=str(data.get("overlay_hotkey", defaults.overlay_hotkey) or ""),
            clips=bool(data.get("clips", defaults.clips)),
            clip_hotkey=str(data.get("clip_hotkey", defaults.clip_hotkey) or ""),
            hltb=bool(data.get("hltb", defaults.hltb)),
            steam_api_key=str(data.get("steam_api_key", "") or ""),
            steam_id=str(data.get("steam_id", "") or ""),
            sync_dir=str(data.get("sync_dir", "") or ""),
            collections=[c for c in data.get("collections") or [] if isinstance(c, dict)],
            home_dashboard=bool(data.get("home_dashboard", defaults.home_dashboard)),
        )
