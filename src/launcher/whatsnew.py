"""Yenilikler: her sürümün değişiklik listesi (Türkçe, İngilizce). TEK KAYNAK.

Buradan beslenenler:
- Uygulama içi "🎉 Yenilikler" penceresi (güncellemeden sonra bir kez kendiliğinden açılır, ⚙ menüsünde de var)
- GitHub sürüm notları (scripts/release_notes.py → .github/workflows/release.yml)
- README'lerdeki "Yenilikler" bölümü, AppStream metainfo ve winget ReleaseNotes (scripts/release_notes.py --check
  bunların güncel olduğunu denetler; testler de çalıştırır)

Yeni sürümde: __init__.py'deki __version__ ile aynı sürüm numaralı girdiyi listenin EN BAŞINA ekleyin.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Release:
    version: str
    date: str
    title: tuple[str, str]
    items: tuple[tuple[str, str], ...]


RELEASES: tuple[Release, ...] = (
    Release("1.16.0", "2026-12-09", ("Oyun içi panel, telefonda oyna, bulut senkronu", "In-game panel, play on phone, cloud sync"), (
        ("🕹 Oyun içi panel: oyunun üstünde ses, müzik, klip, ekran görüntüsü ve \"oyunu kapat\" (Windows'ta Ctrl+Alt+O)",
         "🕹 In-game panel: volume, music, clips, screenshots and \"quit game\" over your game (Ctrl+Alt+O on Windows)"),
        ("🎬 Son 30 saniyeyi kaydet: Windows'ta Xbox Game Bar, Linux'ta gpu-screen-recorder ile (Ctrl+Alt+R)",
         "🎬 Save the last 30 seconds: Xbox Game Bar on Windows, gpu-screen-recorder on Linux (Ctrl+Alt+R)"),
        ("🎮 Kontrolcü profilleri: oyun açıkken AntiMicroX profili yüklenir, oyun bitince kapanır",
         "🎮 Controller profiles: an AntiMicroX profile is loaded while the game runs and removed when it ends"),
        ("⬆ Steam'de güncelleme bekleyen oyunlar kartta işaretlenir",
         "⬆ Games with a pending Steam update are marked on the card"),
        ("⏱ HowLongToBeat süreleri ve 🏆 Steam başarım yüzdesi kartta (başarımlar için Steam API anahtarı gerekir)",
         "⏱ HowLongToBeat times and 🏆 Steam achievement percentage on the card (achievements need a Steam API key)"),
        ("📺 Telefonda oyna: Sunshine'ı başlatıp Moonlight ile bilgisayardaki oyunu telefonda oynayın",
         "📺 Play on your phone: start Sunshine and play your computer's games on the phone with Moonlight"),
        ("📲 Android: ana ekran widget'ı, sesli komut (\"Steam'i aç\"), birden çok bilgisayar, telefondan gruplar",
         "📲 Android: home screen widget, voice commands (\"start Steam\"), multiple computers, groups from the phone"),
        ("☁ Bulut senkronu: kartlar, gruplar ve ortak ayarlar OneDrive / Dropbox / Drive klasörüyle eşitlenir",
         "☁ Cloud sync: cards, groups and shared settings sync through a OneDrive / Dropbox / Drive folder"),
        ("🗂 Akıllı koleksiyonlar: \"son 7 günde oynananlar\", \"hiç oynanmamış\" gibi kendiliğinden güncellenen listeler",
         "🗂 Smart collections: self-updating lists like \"played in the last 7 days\" and \"never played\""),
        ("🏠 Ana sayfa paneli: kaldığın yerden devam et, haftalık süre, sıradaki zamanlayıcı kuralı",
         "🏠 Home panel: continue where you left off, weekly play time, next scheduled rule"),
        ("📈 Performans kaydına GPU kullanımı ve sıcaklığı eklendi; oyun moduna hazır uygulama listesi; gruplar da paylaşılabilir",
         "📈 GPU usage and temperature in the performance log; a ready-made app list for game mode; groups can be shared too"),
    )),
    Release("1.15.0", "2026-12-08", ("Oyun modu, zamanlayıcı ve paylaşım", "Game mode, scheduler and sharing"), (
        ("🎮 Oyun modu: oyun başlarken seçtiğiniz arka plan uygulamaları kapanır, güç planı yükselir; oyun bitince "
         "hepsi geri gelir (⚙ → Oyun modu ve performans)",
         "🎮 Game mode: background apps you pick are closed and the power plan is raised while you play; everything "
         "comes back when the game ends (⚙ → Game mode & performance)"),
        ("📈 Performans kaydı: oyun oturumunun ortalama / en yüksek CPU, RAM ve sıcaklığı; Linux'ta MangoHud katmanı",
         "📈 Performance log: average / peak CPU, RAM and temperature of each game session; MangoHud overlay on Linux"),
        ("💾 Save yedekleri bulut klasörüne ya da iki işletim sisteminin ortak diskine de kopyalanır",
         "💾 Save backups are also copied to a cloud folder or a disk shared by both operating systems"),
        ("🛒 Yeni mağazalar: Xbox / Game Pass, Amazon Games, itch.io ve Linux'ta GOG (Minigalaxy)",
         "🛒 New stores: Xbox / Game Pass, Amazon Games, itch.io and GOG on Linux (Minigalaxy)"),
        ("📱 Telefondan: bildirimler, ses, ekran kilidi, uyku, kapatma ve ekran görüntüsü; Tailscale ile ev dışından erişim",
         "📱 From your phone: notifications, volume, screen lock, sleep, shutdown and screenshots; access away from "
         "home with Tailscale"),
        ("👥 Profiller: gruplar başlamadan önce başka kartları durdurabilir ve oyun modunu açabilir",
         "👥 Profiles: groups can stop other cards first and turn on game mode"),
        ("⏰ Zamanlayıcı: belirli saatlerde grup / kart başlat-durdur, bilgisayarı uyut ya da kapat",
         "⏰ Scheduler: start / stop groups and cards, sleep or shut down the computer at set times"),
        ("⌨ Komut paleti: Ctrl+K'daki arama artık komutları da bulur; Windows'ta Ctrl+Alt+Space ile her yerden açılır",
         "⌨ Command palette: the Ctrl+K search now finds commands too; on Windows Ctrl+Alt+Space opens it from anywhere"),
        ("🖼 Arka plan: son oynanan oyunun kapağından bulanık arka plan (Ayarlar → Genel)",
         "🖼 Background: a blurred backdrop from the last played game's cover (Settings → General)"),
        ("🔗 Kart paylaşımı: kartı bağlantı ya da QR kod olarak gönderin; ＋ → Bağlantıdan ekle ile eklenir",
         "🔗 Card sharing: send a card as a link or QR code; add it with ＋ → Add from link"),
        ("🎁 Yıllık özet: bu yıl en çok oynadıklarınızı paylaşılabilir bir görsel olarak görün",
         "🎁 Year in review: see your most played games this year as a shareable image"),
    )),
    Release("1.14.0", "2026-12-08", ("Duyurular", "Announcements"), (
        ("📣 Duyuru ekranı: önemli haberler (ör. elle yapılması gereken bir adım) yeni sürüm beklemeden "
         "launcher'da bir kez gösterilir; yalnızca metin ve güvenli bir bağlantı içerir",
         "📣 Announcement screen: important news (e.g. a step you must do by hand) is shown once in the launcher "
         "without waiting for a new version; it only contains text and a safe link"),
        ("🍎 Hazır macOS .dmg paketi artık yayınlanmıyor; macOS'ta kurulum betiği (install.sh) kullanılır",
         "🍎 The prebuilt macOS .dmg is no longer published; use the install script (install.sh) on macOS"),
    )),
    Release("1.13.0", "2026-12-08", ("Otomatik güncelleme", "Automatic updates"), (
        ("⬇ Güncellemeler otomatik kurulur: yeni sürüm arka planda indirilir, launcher tepside boştayken ya da bir "
         "sonraki açılışta yeni sürüme geçer (Ayarlar → Genel'den kapatılabilir)",
         "⬇ Updates install automatically: new versions download in the background and the launcher switches when "
         "it is idle in the tray or on the next start (can be turned off in Settings → General)"),
        ("Yeni sürüm denetimi yalnızca açılışta değil, launcher açık kaldıkça 6 saatte bir yapılır",
         "New versions are checked every 6 hours while the launcher runs, not only at startup"),
        ("📲 Android uygulaması kendi güncellemesini denetler ve yeni APK'yı indirmeyi önerir",
         "📲 The Android app checks for its own updates and offers to download the new APK"),
    )),
    Release("1.12.0", "2026-12-08", ("Android uygulaması", "Android app"), (
        ("📲 Android uygulaması (APK): telefona kurun, QR kodu uygulamanın kamerasıyla okutun, kartları başlatın / "
         "durdurun; her sürümle birlikte yayınlanır",
         "📲 Android app (APK): install it on your phone, scan the QR code with the app's camera, start / stop your "
         "cards; published with every release"),
        ("Bilgisayara ulaşılamazsa uygulama \"Tekrar dene / Yeniden eşleştir\" ekranı gösterir",
         "If the computer can't be reached, the app shows a \"Try again / Pair again\" screen"),
        ("Telefondan kumanda penceresinde Android uygulamasının indirme bağlantısı",
         "The phone remote window links to the Android app download"),
    )),
    Release("1.11.0", "2026-12-08", ("Oynama süresi, uzaktan açma, winget ve AUR", "Play time, remote wake, winget and AUR"), (
        ("⏱ Steam oyunlarının toplam oynama süresi, son oynanma ve son 2 hafta kartlarda (Steam'in kendi kaydından, "
         "internet gerekmez)",
         "⏱ Total play time, last played and the last 2 weeks for Steam games on the cards (from Steam's own records, "
         "no internet needed)"),
        ("Yeni sıralamalar: en çok oynanan, son oynanan, uzun süredir açılmayan",
         "New sort orders: most played, recently played, not played in a while"),
        ("📡 Uyandır kartı (Wake-on-LAN): evdeki başka bir bilgisayarı uyandırın; telefondan kumandada da çalışır",
         "📡 Wake up card (Wake-on-LAN): wake another computer at home; works from the phone remote too"),
        ("📡 ⚙ → Bu bilgisayarı uzaktan aç: MAC adresi ve Wake-on-LAN'ı açma adımları",
         "📡 ⚙ → Wake this computer remotely: MAC address and steps to turn on Wake-on-LAN"),
        ("📦 winget ve AUR: yeni sürümler bu mağazalara kendiliğinden gönderilebilir",
         "📦 winget and AUR: new versions can be submitted to these stores automatically"),
    )),
    Release("1.10.0", "2026-12-08", ("Android", "Android"), (
        ("📱 Telefondan kumanda: Android telefonun tarayıcısından kartları görüp başlatın ve durdurun "
         "(⚙ → 📱 Telefondan kumanda, QR kodla eşleşme; ana ekrana uygulama gibi eklenebilir)",
         "📱 Phone remote: see, start and stop your cards from your Android phone's browser "
         "(⚙ → 📱 Phone remote, pair with a QR code; add it to the home screen like an app)"),
        ("🤖 Android uygulamaları kart olarak: USB/Wi-Fi ile bağlı telefonda (adb) ya da Linux'ta Waydroid'de "
         "açılır; istenirse ekran scrcpy ile bilgisayarda gösterilir",
         "🤖 Android apps as cards: they open on a phone connected over USB/Wi-Fi (adb) or in Waydroid on Linux; "
         "optionally mirrored to the computer with scrcpy"),
        ("🤖 Tam taramada Waydroid uygulamaları ve bağlı telefondaki uygulamalar da bulunur",
         "🤖 The full scan also finds Waydroid apps and the apps on a connected phone"),
        ("Site telefonda artık yana taşmıyor; eksik kalan sürüm paketleri (ör. macOS .dmg) sonradan eklenir",
         "The website no longer overflows on phones; missing release packages (e.g. the macOS .dmg) are added later"),
    )),
    Release("1.9.0", "2026-12-07", ("macOS ve VR", "macOS and VR"), (
        ("🍎 macOS desteği: kartlarda macOS profili, /Applications taraması (ikonlarla), macOS Steam ve Heroic, "
         "/Volumes diskleri, Terminal, bildirimler, oturum açılışında başlatma",
         "🍎 macOS support: a macOS profile on cards, /Applications scan (with icons), macOS Steam and Heroic, "
         "/Volumes disks, Terminal, notifications, start at login"),
        ("🍎 Apple Silicon için .dmg paketi; kurulum betiği (install.sh) macOS'ta da çalışır",
         "🍎 A .dmg package for Apple Silicon; the install script (install.sh) works on macOS too"),
        ("🥽 VR oyunları: VR oyunundan önce SteamVR, Monado, WiVRn, ALVR, Meta Quest Link veya Virtual Desktop "
         "açılır ve hazır olması beklenir",
         "🥽 VR games: SteamVR, Monado, WiVRn, ALVR, Meta Quest Link or Virtual Desktop starts and is awaited "
         "before a VR game"),
        ("🥽 VR başlığı algılama, Steam taramasında VR oyunlarını otomatik etiketleme, üst çubukta 🥽 menüsü ve "
         "\"yalnızca VR oyunları\" süzgeci",
         "🥽 VR headset detection, automatic VR tagging in the Steam scan, a 🥽 menu in the top bar and a "
         "\"VR games only\" filter"),
        ("⏻ Dual-boot otomatik algılama: tek işletim sistemli bilgisayarlarda ⏻ düğmesi gizlenir "
         "(Ayarlar → Gelişmiş → Dual-boot)",
         "⏻ Automatic dual-boot detection: the ⏻ button is hidden on single-OS computers "
         "(Settings → Advanced → Dual-boot)"),
        ("🎉 Bu \"Yenilikler\" penceresi: güncellemeden sonra bir kez açılır, ⚙ menüsünde de var",
         "🎉 This \"What's new\" window: opens once after an update and lives in the ⚙ menu"),
        ("Proje yeni GitHub hesabına taşındı: Denizstyy/custom-launcher; yeni sürümler otomatik yayınlanır",
         "The project moved to a new GitHub account: Denizstyy/custom-launcher; new versions are published "
         "automatically"),
    )),
    Release("1.8.0", "2026-12-06", ("Büyük ekran, servisler, eklentiler", "Big screen, services, plugins"), (
        ("📺 Büyük ekran (TV) modu: tam ekran karolar, oyun kolu veya klavyeyle gezinme (F11, --bigscreen)",
         "📺 Big screen (TV) mode: fullscreen tiles, navigate with a gamepad or keyboard (F11, --bigscreen)"),
        ("🐳 Docker, Compose, systemd ve SSH kartları; durdurunca doğru komut çalışır",
         "🐳 Docker, Compose, systemd and SSH cards; stopping runs the right command"),
        ("Her komut kartı için terminalde aç seçeneği ve özel durdurma komutu",
         "Open in terminal option and a custom stop command for every command card"),
        ("Discord \"Oynuyor\" durumu (isteğe bağlı)", "Discord \"Playing\" status (optional)"),
        ("🧩 Eklentiler (plugins/*.py) ve 10 hazır şablon", "🧩 Plugins (plugins/*.py) and 10 ready-made templates"),
        ("Linux AppImage; uygulama içinden kendini günceller", "Linux AppImage that updates itself in the app"),
    )),
    Release("1.7.0", "2026-12-06", ("Bilgisayarı tamamen tara", "Full computer scan"), (
        ("Linux: uygulama menüsü, Flatpak, Snap, AppImage, /opt, Wine önekleri ve bağlı Windows diski",
         "Linux: app menu, Flatpak, Snap, AppImage, /opt, Wine prefixes and a mounted Windows disk"),
        ("Windows: Başlat menüsü, Microsoft Store, kayıt defteri ve Program Files",
         "Windows: Start menu, Microsoft Store, registry and Program Files"),
        ("Aynı adlı Linux + Windows programları tek kartta iki profil olur",
         "Linux + Windows programs with the same name become one card with two profiles"),
    )),
)


def _key(version: str) -> tuple[int, ...]:
    out = []
    for part in version.lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits or 0))
    return tuple(out)


def get(version: str) -> Release | None:
    return next((r for r in RELEASES if r.version == version.lstrip("v")), None)


def since(previous: str | None, current: str) -> list[Release]:
    """`previous` (hariç) ile `current` (dahil) arasındaki sürümler, yeniden eskiye."""
    lo = _key(previous) if previous else (-1,)
    hi = _key(current)
    return [r for r in RELEASES if lo < _key(r.version) <= hi]


def text(item: tuple[str, str], lang: str) -> str:
    return item[1] if lang == "en" else item[0]


def markdown(version: str, lang: str | None = None) -> str:
    """Sürüm notu (GitHub sürümü için). lang=None → Türkçe + İngilizce."""
    rel = get(version)
    if rel is None:
        return ""
    langs = [lang] if lang else ["tr", "en"]
    parts: list[str] = []
    for i, lg in enumerate(langs):
        if i:
            parts.append("\n---\n")
        heading = "Yenilikler" if lg == "tr" else "What's new"
        parts.append(f"## {heading} — v{rel.version}: {text(rel.title, lg)}\n")
        parts.extend(f"- {text(it, lg)}" for it in rel.items)
    return "\n".join(parts) + "\n"


# --------------------------------------------------------------------------- #
# Son görülen sürüm (uygulama içi pencere bir kez açılsın)
# --------------------------------------------------------------------------- #
def _state_file(data_dir: Path) -> Path:
    return data_dir / "whatsnew.json"


def last_seen(data_dir: Path) -> str | None:
    try:
        return json.loads(_state_file(data_dir).read_text(encoding="utf-8")).get("last_seen") or None
    except (OSError, ValueError, AttributeError):
        return None


def mark_seen(data_dir: Path, version: str) -> None:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        _state_file(data_dir).write_text(json.dumps({"last_seen": version}), encoding="utf-8")
    except OSError:
        pass


def pending(data_dir: Path, current: str, first_run: bool) -> list[Release]:
    """Gösterilecek sürümler. İlk kurulumda (ve sürüm zaten görüldüyse) boş; yalnızca kaydedilir."""
    seen = last_seen(data_dir)
    if seen is None:
        if first_run:
            mark_seen(data_dir, current)
            return []
        rel = get(current)  # bu özellikten önceki bir sürümden güncellendi: yalnızca son sürümü göster
        return [rel] if rel else []
    if seen == current:
        return []
    return since(seen, current)
