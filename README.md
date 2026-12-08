# Custom Launcher

🇹🇷 Türkçe · 🇬🇧 [English](README.en.md) · 🌐 [custom-launcher.vercel.app](https://custom-launcher.vercel.app)

Dual-boot (Linux + Windows) sistemler için karanlık temalı, kart tabanlı uygulama başlatıcı.
Oyunları, geliştirme ortamlarını, yerel sunucuları, scriptleri ve web araçlarını tek yerden yönetir.
Her öğe için ayrı `linux` / `windows` / `macos` profili tanımlanır; açılışta aktif işletim sistemi otomatik algılanır.
**macOS** da desteklenir; VR oyunları için **SteamVR, Monado, WiVRn, ALVR, Meta Quest Link** ve **Virtual Desktop** ile çalışır.

![Ekran görüntüsü](docs/screenshot.png)

- **Arayüz:** Python 3.10+ ve PySide6 (Qt 6). Wayland, X11, Windows ve macOS'ta yerel çalışır.
- **Çekirdek:** Yalnızca standart kütüphane. Config, süreç motoru ve CLI, PySide6 olmadan da çalışır.
- **İki dil:** Türkçe ve İngilizce. Üst çubuktaki 🌐 butonundan, `--lang en` ile ya da `settings.json` → `"language"` ile değiştirilir.

### Yenilikler (v1.15.0)
- 🎮 Oyun modu: oyun başlarken seçtiğiniz arka plan uygulamaları kapanır, güç planı yükselir; oyun bitince hepsi geri gelir (⚙ → Oyun modu ve performans)
- 📈 Performans kaydı: oyun oturumunun ortalama / en yüksek CPU, RAM ve sıcaklığı; Linux'ta MangoHud katmanı
- 💾 Save yedekleri bulut klasörüne ya da iki işletim sisteminin ortak diskine de kopyalanır
- 🛒 Yeni mağazalar: Xbox / Game Pass, Amazon Games, itch.io ve Linux'ta GOG (Minigalaxy)
- 📱 Telefondan: bildirimler, ses, ekran kilidi, uyku, kapatma ve ekran görüntüsü; Tailscale ile ev dışından erişim
- 👥 Profiller: gruplar başlamadan önce başka kartları durdurabilir ve oyun modunu açabilir
- ⏰ Zamanlayıcı: belirli saatlerde grup / kart başlat-durdur, bilgisayarı uyut ya da kapat
- ⌨ Komut paleti: Ctrl+K'daki arama artık komutları da bulur; Windows'ta Ctrl+Alt+Space ile her yerden açılır
- 🖼 Arka plan: son oynanan oyunun kapağından bulanık arka plan (Ayarlar → Genel)
- 🔗 Kart paylaşımı: kartı bağlantı ya da QR kod olarak gönderin; ＋ → Bağlantıdan ekle ile eklenir
- 🎁 Yıllık özet: bu yıl en çok oynadıklarınızı paylaşılabilir bir görsel olarak görün

Tüm sürümler: [sürüm geçmişi](https://custom-launcher.vercel.app/changelog) · [GitHub Releases](https://github.com/Denizstyy/custom-launcher/releases). Uygulamada: ⚙ → 🎉 Yenilikler.

### Öne çıkanlar
- **JSON yazmadan ekleme:** **＋** menüsünden form ile öğe ekleyin; kurulu programları (`.desktop`, flatpak, snap / Başlat menüsü) veya **Steam, Heroic, Lutris** oyunlarını tek tıkla içe aktarın. Diğer işletim sisteminin diskindeki oyunlar `${WIN_C}/…` yoluyla eklenir.
- **Gerçek ikonlar ve Steam kapakları**, Windows'ta exe ikonları.
- **Hızlı başlatıcı** (`Ctrl+K` veya sistem kısayolu): yazın, Enter'a basın. Launcher **sistem tepsisinde** çalışmaya devam eder.
- **⏻ Diğer işletim sistemine geç:** UEFI'de yalnızca bir sonraki açılışı ayarlayıp yeniden başlatır.
- **Modlar (gruplar):** "Oyun modu" gibi birden çok uygulamayı sırayla tek tıkla başlatın / durdurun.
- **Canlı CPU/RAM**, 14 günlük kullanım grafiği, **sunucu sağlık kontrolü** ve otomatik yeniden başlatma.
- **Otomatik yedekler**, zip ile dışa/içe aktarma, yapılandırmayı iki işletim sisteminin ortak diskinde kullanma.
- **Açık/koyu tema**, ızgara/kompakt/liste görünümü, sürükle-bırak sıralama, uygulama içi güncelleme.
- **Linux'ta Windows oyunları:** kart başına Wine / Proton / umu-run seçimi ve önek klasörü; **GameMode, MangoHud, gamescope** tek tıkla.
- **Zamanlama** (ör. sunucuyu her hafta içi 08:30'da başlat, 23:00'te durdur), **oyun kaydı yedekleme** (çıkışta otomatik), **SteamGridDB kapakları**.
- **Epic, GOG, Ubisoft, EA, Battle.net, Xbox / Game Pass, Amazon Games, itch.io** oyunlarını tarama (Epic, Linux'tan bağlı Windows diskinden de bulunur; Linux'ta Minigalaxy ile kurulan GOG oyunları da).
- **Ayarlar penceresi**, **ilk açılış sihirbazı**, **sürücü algılama** (aynı disk iki OS'te UUID/seri numarasıyla eşleşir).
- **Klavyeyle gezinme**, **bulanık arama** (`steem` → Steam, `vsc` → VS Code), **çoklu seçim + toplu işlem**, **Ctrl+Z geri al**, masaüstü bildirimleri, log'da arama ve ANSI renkleri, disk doluluk uyarısı.
- **Başlatma kuralları:** önce başlat (bağımlılık, sağlıklı olana kadar bekler), önce kapat, internet kontrolü, günlük süre sınırı; yönetici olarak çalıştırma, GPU seçimi (PRIME / Windows Grafik ayarları), işlemci önceliği, `.env` dosyası.
- **Sunucu konsolu:** etkileşimli öğelere log panelinden komut gönderme; log dışa aktarma.
- **Launcher dışında açılmış uygulamaları algılama**, **ProtonDB rozeti** (Linux'ta Steam oyunları), iki OS arası **saat farkı düzeltmesi**, **oturum açılınca tepside başlatma**.
- **Görünüm:** vurgu rengi (7 renk), kart ve yazı boyutu, kapak önizleme, kayıtlı filtreler, 🔔 bildirim geçmişi.
- **Bilgisayarı tamamen tara:** uygulama menüsü, Flatpak, Snap, AppImage, Wine önekleri, bağlı Windows diski, kayıt defteri, Microsoft Store, oyun kütüphaneleri.
- **Büyük ekran (TV) modu:** tam ekran karolar, **oyun kolu** (Linux joystick, Windows XInput) veya klavyeyle gezinme. `F11`, tepsi menüsü veya `--bigscreen`.
- **Docker, Compose, systemd ve SSH kartları:** durdurunca `docker stop` / `compose down` / `systemctl stop` çalışır; tam taramada kapsayıcılar, kullanıcı servisleri ve `~/.ssh/config` sunucuları bulunur. Her komut kartı terminalde açılabilir.
- **Discord "Oynuyor" durumu** (isteğe bağlı), **eklentiler** (`plugins/*.py`) ve **10 hazır şablon** (＋ → Şablondan ekle).
- **🥽 VR desteği:** VR başlığı ve çalışma ortamı algılama, VR oyunundan önce SteamVR / Monado / WiVRn / ALVR / Quest Link'i açıp hazır olmasını bekleme, Steam taramasında VR oyunlarını otomatik etiketleme, "yalnızca VR oyunları" süzgeci.
- **📱 Android:** telefondan kumanda (QR kodla eşleşme, ana ekrana eklenebilir) ve Android uygulamalarını kart olarak açma (adb / Waydroid, scrcpy ile ekran).
- **🍎 macOS:** `/Applications` içindeki `.app` uygulamalarını tarama ve ikonları, macOS Steam ve Heroic kütüphaneleri, `/Volumes` sürücüleri; kurulum betiği (`install.sh`) ile kurulur.

Ayrıntılı kılavuz: **[custom-launcher.vercel.app/docs](https://custom-launcher.vercel.app/docs)** · Sürüm geçmişi: **[/changelog](https://custom-launcher.vercel.app/changelog)**

---

## 1. Kurulum

### Linux (tek komut)
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash
```
Gereksinimler: `git`, Python 3.10+ ve `python3-venv`. Eksik olanlar varsa betik dağıtımına uygun kurulum komutunu söyler.
Program `~/.local/share/custom-launcher` içine kurulur. Uygulama menüsüne **Custom Launcher** ve terminale `custom-launcher` komutu eklenir.
Güncellemek için aynı komutu tekrar çalıştırın. Kaldırmak için:
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash -s -- --uninstall
```

### Linux (AppImage)
[Releases](https://github.com/Denizstyy/custom-launcher/releases/latest) sayfasından **CustomLauncher-x86_64.AppImage** dosyasını indirin, çalıştırılabilir yapın (`chmod +x`) ve açın. Kurulum istemez, uygulamanın içinden kendini günceller.
AUR, Flatpak ve winget tanımları [packaging/](packaging/README.md) klasöründe hazırdır (henüz bu depolara gönderilmedi).

### macOS
Hazır `.dmg` paketi artık yayınlanmıyor. Linux'taki tek komut macOS'ta da çalışır (Apple Silicon ve Intel) (Homebrew ile `python@3.12` ve `git` gerekir); `~/Applications` içine **Custom Launcher** uygulaması eklenir:
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash
```
Notlar: macOS'te uygulama kartları `.app` paketini `open` ile açar; **Durdur** uygulamaya kibarca "çık" der (kaydedilmemiş belge varsa uygulama sorar). İlk durdurmada macOS, launcher'ın uygulamaları kontrol etmesine izin isteyebilir. ⏻ (diğer işletim sistemine geçiş) macOS'te yoktur.

### Windows
[Releases](https://github.com/Denizstyy/custom-launcher/releases/latest) sayfasından:
- **CustomLauncher-Setup.exe** (önerilen): Başlat menüsü ve masaüstü kısayolu, isteğe bağlı "Windows açılınca tepside başlat", `Ctrl+Alt+Space` hızlı başlatıcı kısayolu ve kaldırıcı ekler. Kullanıcı klasörüne kurulur, yönetici izni istemez.
- **CustomLauncher.exe**: Kurulumsuz, taşınabilir tek dosya.

Python gerekmez. İmzasız olduğu için SmartScreen ilk açılışta uyarı verebilir: **Ek bilgi → Yine de çalıştır**.

### Kaynak koddan (geliştiriciler)
```bash
git clone https://github.com/Denizstyy/custom-launcher.git && cd custom-launcher
python3 -m pip install -r requirements.txt
python3 launcher.py
```

### Güncelleme
**Güncellemeler otomatik kurulur.** Launcher açık kaldığı sürece 6 saatte bir yeni sürüme bakar; bulursa arka planda indirip kurar. Launcher tepside boştayken (hiçbir uygulama çalışmıyorken) sessizce yeni sürüme geçer; kullanırken ise bir sonraki açılışta ya da üst çubuktaki **↻ vX hazır** düğmesiyle. Kapatmak için Ayarlar → Genel → **Güncellemeleri otomatik kur** (ya da `"auto_update": false`); o zaman yeni sürüm yalnızca yeşil **⬆ Güncelle** düğmesiyle haber verilir.
- **macOS (.app) ve Flatpak:** Bu kurulumlar uygulama içinden değiştirilemediği için yalnızca haber verilir; yeni sürümü sürüm sayfasından indirin.
- **📲 Android uygulaması:** Kumanda ekranı bilgisayardan geldiği için yeni özelliklerin çoğu telefona kendiliğinden ulaşır. Uygulamanın kendisi değiştiğinde (günde bir denetlenir) "Yeni sürüm" penceresi çıkar ve APK'yı indirmeyi önerir.
- **Linux (kurulum betiği / git):** Program `git` ile yeni sürüm etiketine ilerletilir. İzlenen dosyalarda yerel değişiklik varsa güncelleme yapılmaz, kodunuz silinmez.
- **Windows (exe):** Yeni `CustomLauncher.exe` indirilir, boyutu ve SHA-256 özeti doğrulanır, eski exe'nin yerine konur. Exe'yi yazma izniniz olan bir klasörde (ör. Belgeler) tutun.
- `apps.json`, `settings.json` ve kullanım geçmişiniz güncellemeden etkilenmez.
- Terminalden: `custom-launcher --update`. Otomatik denetimi kapatmak için `settings.json` → `"check_updates": false`.

Launcher en fazla 6 saatte bir yalnızca GitHub API'sine (`api.github.com`) son sürümü sorar; hiçbir kişisel veri gönderilmez.

### Yapılandırma nerede?
| Sistem | Konum |
|---|---|
| Linux | `~/.config/custom-launcher/` (`config/apps.json`, `config/settings.json`, `data/`) |
| Windows | `%APPDATA%\CustomLauncher\` |
| macOS | `~/Library/Application Support/CustomLauncher/` |
| Taşınabilir | Program klasöründe `config/apps.json` varsa o klasör kullanılır |

İlk çalıştırmada örnek bir yapılandırma oluşturulur. `custom-launcher --where` konumu yazdırır, `CUSTOM_LAUNCHER_HOME` ortam değişkeni konumu değiştirir.
İki işletim sisteminin aynı listeyi kullanmasını istiyorsanız yapılandırmayı ortak bir NTFS/exFAT diske koyup `CUSTOM_LAUNCHER_HOME` ile gösterin.

## 2. Çalıştırma

| Komut | Açıklama |
|---|---|
| `custom-launcher` | Arayüzü açar (Windows'ta `CustomLauncher.exe`) |
| `custom-launcher --dry-run` | Arayüz dry-run modunda açılır: Başlat sadece önizleme gösterir |
| `custom-launcher --check` | Arayüz açmadan config, sürücü ve yol doğrulaması yapar (hata varsa çıkış kodu 1) |
| `custom-launcher --list` | Öğeleri listeler |
| `custom-launcher --run steam` | Tek öğeyi terminalden çalıştırır (`--dry-run`, `--yes` ile birlikte kullanılabilir) |
| `custom-launcher --where` | Yapılandırma dizinini yazdırır |
| `custom-launcher --lang en` | Arayüz dilini zorlar (`tr` / `en`) |
| `custom-launcher --update` | Yeni sürümü denetler ve kurar |
| `custom-launcher --quick` | Hızlı başlatıcıyı açar (launcher açıksa isteği ona iletir) |
| `custom-launcher --reboot-other` | Diğer işletim sistemine yeniden başlatır (`--yes` ile onay sormaz) |
| `custom-launcher --minimized` | Pencereyi açmadan sistem tepsisinde başlar (oturum açılışında otomatik başlatma için) |
| `custom-launcher --bigscreen` | Büyük ekran (TV / oyun kolu) modunda açar |

**Kısayollar:** `Ctrl+K` hızlı başlatıcı · `Ctrl+N` yeni öğe · `Ctrl+F` arama · `Esc` aramayı temizle · `F5` yeniden yükle · `Ctrl+L` log paneli · `Ctrl+,` ayarlar · `Ctrl+Z` geri al · `F1` tüm kısayollar.
**Kartlarda:** ok tuşları gezinir · `Enter` başlatır (çalışıyorsa penceresini öne getirir) · `Boşluk` / `Ctrl+tık` seçer · `F` favori · `E` düzenle · `Delete` sil. Birden çok kart seçilince üstte toplu işlem çubuğu çıkar.

**Hızlı başlatıcıyı genel bir kısayola atamak** (ör. `Super+Space`) için komut olarak `custom-launcher --quick` girin:
- KDE: Sistem Ayarları → Klavye → Kısayollar → Yeni → Komut
- GNOME: Ayarlar → Klavye → Özel Kısayollar
- Windows: masaüstü kısayoluna sağ tık → Özellikler → Kısayol tuşu (hedef: `CustomLauncher.exe --quick`)

Pencereyi kapatınca launcher **sistem tepsisinde** çalışmaya devam eder (`"minimize_to_tray": false` ile kapatılır). Tamamen çıkmak için tepsi menüsünden **Çıkış**'ı seçin.
Kartlara sağ tıklayınca şu seçenekler çıkar: Önizle (dry-run), hedef klasörünü aç, favori, log.

### Kart durumları
| Durum | Anlamı |
|---|---|
| 🟢 Hazır | Tüm kontroller geçti. ⚠ işareti varsa uyarıyı görmek için rozetin üzerine gelin. |
| 🔵 Çalışıyor | Süreç takip ediliyor; buton **Durdur** olur |
| 🟠 Yol Bulunamadı | Hedef, `check_path` veya `working_dir` yok |
| 🟠 Sürücü Bağlı Değil | Gereken disk bağlı değil. `device` tanımlıysa **⏏ Sürücüyü Bağla** butonu çıkar. |
| ⚪ Profil Yok | Bu işletim sistemi için profil tanımlı değil |
| 🔴 Hata | Yapılandırma hatası veya son çalıştırma hata koduyla bitti. Ayrıntı için **Log** butonuna bakın. |

## 3. Yeni uygulama ekleme

**En kolayı, üst çubuktaki ＋ menüsü:**
- **Bilgisayarı tamamen tara…** — her şeyi tek seferde bulur: uygulama menüsü (gizli/sistem girdileri dahil), Flatpak, Snap, AppImage, `/opt`, `~/.local/bin`, Wine önekleri, bağlı Windows diskindeki Başlat menüsü ve Program Files, tüm oyun kütüphaneleri. Windows'ta ayrıca Microsoft Store uygulamaları ve kayıt defteri. Bağlı olmayan diskleri taramadan önce bağlamayı önerir; aynı adlı Linux ve Windows programlarını tek kartta birleştirir. Sistem/yardımcı girdiler varsayılan olarak gizlidir, bir kutucukla gösterilir.
- **Yeni öğe…** — form. Dosya seçerken diğer işletim sisteminin diskindeki yollar otomatik olarak `${WIN_C}/…` biçimine çevrilir.
- **Kurulu programları tara…** — Linux'ta `.desktop` dosyaları (flatpak/snap dahil), Windows'ta Başlat menüsü.
- **Oyun kütüphanelerini tara…** — Steam (iki sistemin diskleri dahil), Heroic (Epic/GOG), Lutris; kapak görselleriyle.
- Listede zaten olan bir program diğer işletim sisteminden taranırsa yeni kart açılmaz, mevcut karta o sistemin profili eklenir.

Kartlara sağ tıklayıp **Düzenle / Çoğalt / Sil** seçilebilir. Elle düzenlemek isterseniz **⚙** menüsü `apps.json`'u düzenleyicide açar; kaydettiğiniz anda launcher yeniden yükler ve doğrular. JSON yapısı:

```jsonc
{
  "id": "minecraft",                 // benzersiz; küçük harf, rakam, - ve _
  "name": "Minecraft",
  "description": "Prism Launcher ile",
  "category": "Oyun",                // Oyun | Araç | Proje | Sunucu | Script | Web  (İngilizce adlar da geçerli)
  "tags": ["java", "survival"],
  "favorite": false,
  "os_override": "auto",             // auto | linux | windows → hangi profil kullanılsın
  "icon": "⛏",                       // isteğe bağlı emoji
  "profiles": {
    "linux": {
      "type": "executable",          // executable | command | script | url
      "target": "prismlauncher",     // yol, PATH'teki komut, kabuk komutu, betik veya URL
      "args": ["--launch", "Survival"],
      "working_dir": "${HOME}/Games",
      "env": { "MESA_GL_VERSION_OVERRIDE": "4.5" },
      "pre_commands": ["echo hazırlanıyor"],   // sırayla çalışır, biri hata verirse başlatma iptal
      "post_commands": ["echo kapandı"],       // süreç bittikten sonra çalışır
      "require_mount": "WIN_C",                // sürücü takma adı veya bağlama noktası yolu
      "check_path": "${WIN_C}/Games/Minecraft",// başlatmadan önce var olması gereken yol
      "interpreter": null,                     // ör. "wine", "python3", "pwsh -File"
      "timeout": null,                         // saniye; aşılırsa süreç sonlandırılır
      "restart_on_crash": false,               // hata koduyla kapanırsa yeniden başlat (en fazla 3 kez)
      "health": {                              // sunucular için: port veya url denetlenir
        "port": 25565, "interval": 10, "grace": 5, "restart": true, "max_restarts": 3
      }
    },
    "windows": {
      "type": "executable",
      "target": "${WIN_C}/Program Files/Prism Launcher/prismlauncher.exe"
    }
  }
}
```

**Türler:**
- `executable`: Doğrudan çalıştırır, kabuk kullanmaz. `args` ayrı ayrı verilir. Windows'ta `.cmd`/`.bat` otomatik olarak `cmd /c` ile çalıştırılır.
- `command`: Kabuk komutu (Linux'ta `settings.shell_linux`, varsayılan bash; Windows'ta cmd). Boru, `&&` ve değişkenler kullanılabilir.
- `script`: Betik dosyası. Göreli yollar launcher klasörüne göre çözülür. Yorumlayıcı uzantıdan seçilir (`.sh`→bash, `.py`→python3/py, `.ps1`→pwsh/powershell, `.bat`→cmd, `.js`→node). Gerekirse `interpreter` ile değiştirin.
- `url`: Varsayılan tarayıcıda açar (`http`, `https`, `file`, `steam://`…).

**İpuçları:**
- JSON içinde Windows yollarında `\` yerine `/` kullanın (`C:/Games/x.exe`). Ters bölü kullanacaksanız `\\` yazın. Tek `\` JSON hatası verir ve launcher bunu Türkçe açıklar.
- `_` ile başlayan alanlar (`"_not": "..."`) yorum kabul edilir ve yok sayılır.
- Hatalı bir öğe atlanır, diğerleri yüklenir. Hata şeridindeki **Ayrıntılar** butonu satır ve alan bazında ne yanlış olduğunu gösterir.
- Launcher, `LAUNCHER_ITEM_ID`, `LAUNCHER_OS` ve `LAUNCHER_LANG` ortam değişkenlerini her sürece verir.
- `"autostart": true` olan öğeler launcher açılınca başlatılır (tehlikeli komut içerenler hariç).
- `"icon"`: emoji, resim dosyası (`.png/.jpg/.svg/.ico`) veya Linux ikon teması adı (`org.vinegarhq.Sober`).
- Linux profilinde Windows programları için `"runner": "wine" | "proton" | "umu"`, `"proton_path"`, `"wine_prefix"`; oyun araçları için `"wrappers": ["gamemoderun", "mangohud", "gamescope -f -W 1920 -H 1080"]`.
- Öğe düzeyinde `"schedule": [{"time": "08:30", "action": "start", "days": [0,1,2,3,4]}]` (0 = Pazartesi), `"saves": ["${HOME}/.local/share/Oyun/saves"]`, `"backup_saves_on_exit": true`.
- Hepsi editörde de var: **Zamanlama ve kayıtlar** sekmesi ve Linux sekmesinin altı.

**Modlar (gruplar):** ＋ → **Yeni grup** ile ya da `apps.json`'da:
```json
"groups": [ { "id": "oyun-modu", "name": "Oyun modu", "icon": "🎮", "items": ["discord", "steam", "obs"], "delay": 2 } ]
```
Modlar kartların üstündeki bantta görünür: tıklayınca öğeleri sırayla başlatır, çalışıyorsa durdurur.

**Diğer işletim sistemine geçiş (⏻):** Linux'ta `efibootmgr` ile Windows Boot Manager kaydı, Windows'ta `bcdedit` ile Linux kaydı (ubuntu, grub, fedora…) bulunur ve **yalnızca bir sonraki açılış** ayarlanır; kalıcı önyükleme sırası değişmez. Yönetici parolası veya UAC izni istenir. Kayıt bulunamazsa `settings.json` → `"reboot_target"` alanına kaydın adını yazın.
Launcher açılışta bilgisayarda ikinci bir işletim sistemi olup olmadığını **otomatik algılar** (Linux: EFI kayıtları, EFI bölümü, NTFS/Windows bölümleri; Windows: Linux bölüm türleri) ve tek işletim sistemli bilgisayarlarda ⏻ düğmesini gizler. Ayarlar → Gelişmiş → **Dual-boot** ile "Her zaman göster" / "Gizle" seçilebilir.

### 🥽 VR oyunları
Bir öğeyi VR oyunu yapmak için düzenleyicide **🥽 VR oyunu** kutusunu işaretleyin (ya da `apps.json`'da `"vr": true` veya `"vr"` etiketi). **Steam taraması**, oyun klasöründe OpenVR / OpenXR / Oculus kitaplıkları bulunan oyunlara `vr` etiketini kendiliğinden ekler.

VR oyununu başlattığınızda launcher:
1. VR çalışma ortamının açık olup olmadığına bakar; kapalıysa açar ve **hazır olmasını bekler** (en fazla 45 sn), sonra oyunu başlatır.
   Hangi ortamın açılacağı: Ayarlar → Gelişmiş → **VR çalışma ortamı**. "Otomatik" önce açık olanı, sonra OpenXR'da etkin olanı (`active_runtime.json` / kayıt defteri), yoksa ilk bulduğunu seçer. "Açma" seçilirse launcher karışmaz.
   `steam://` ile başlatılan Steam oyunlarında SteamVR'ı Steam kendisi açar; launcher yalnızca bekler.
2. Kablolu bir **VR başlığı** USB'de görünmüyorsa log paneline uyarı yazar (oyunu engellemez). Quest Air Link, ALVR, WiVRn ve Virtual Desktop gibi kablosuz bağlantılar USB'de görünmez; bu uyarı Ayarlar'dan kapatılabilir.

| Ortam | Linux | Windows |
|---|---|---|
| SteamVR | Steam kütüphanesinde (uygulama 250820) | Steam kütüphanesinde |
| Monado / WiVRn / ALVR | `monado-service`, `wivrn-server` (veya Flatpak), `alvr_dashboard` | ALVR |
| Meta Quest Link, Virtual Desktop | — | Program Files altında |

Üst çubuktaki **🥽** menüsü başlığı, kurulu ortamları ve çalışıp çalışmadıklarını gösterir; ortamı elle başlatabilir ve **yalnızca VR oyunlarını** listeleyebilirsiniz (süzgeç açıkken başlıkta **· 🥽 VR** görünür). VR, SteamVR'ın macOS sürümü olmadığı için macOS'te kapalıdır.

### ⏱ Oynama süresi
Steam oyunlarının kartında toplam oynama süresi, son oynanma ve son iki haftadaki süre görünür. Bilgi Steam'in kendi kaydından okunur (`Steam/userdata/*/config/localconfig.vdf`); internet ya da Steam hesabı anahtarı gerekmez, dosya değiştirilmez. Diğer kartlarda launcher'ın ölçtüğü süre kullanılır. ▦ menüsünden **En çok oynanan**, **Son oynanan** ve **Uzun süredir açılmayan** sıralamaları seçilebilir.

### 📡 Uzaktan açma (Wake-on-LAN)
- **📡 Uyandır kartı:** tür olarak **Uyandır (Wake-on-LAN)** seçip hedefe uyandırılacak bilgisayarın MAC adresini yazın (isteğe bağlı `"broadcast": "192.168.1.255"`). Başlat'a basınca o bilgisayara uyandırma paketi gider. Bu kart telefondan kumandada da görünür; her zaman açık bir bilgisayardaki launcher'dan, telefonla evdeki oyun bilgisayarını uyandırabilirsiniz.
- **⚙ → 📡 Bu bilgisayarı uzaktan aç:** bu bilgisayarın MAC adresini ve Wake-on-LAN'ı açma adımlarını (BIOS, Windows sürücü ayarları, Linux `nmcli`, macOS "Ağ erişimi için uyandır") gösterir.
- Bir bilgisayar kendi kendini uyandıramaz: paketi telefondaki bir Wake-on-LAN uygulaması ya da açık olan başka bir cihaz göndermelidir. En iyi sonuç kablolu bağlantıda alınır.

### 📱 Android
**Android uygulaması (önerilen):** [CustomLauncher-Remote-Android.apk](https://github.com/Denizstyy/custom-launcher/releases/latest/download/CustomLauncher-Remote-Android.apk) dosyasını telefona indirip kurun (Android "bilinmeyen kaynaklardan yükleme" izni isteyebilir), açınca **📷 QR kodu okut** deyin. Bilgisayara ulaşılamazsa uygulama **Tekrar dene / Yeniden eşleştir** ekranı gösterir.

**Telefondan kumanda:** ⚙ → **📱 Telefondan kumanda** → "Telefondan kumandayı aç". Telefonun kamerasıyla QR kodu okutun; açılan sayfada kartları görür, **Başlat / Durdur** dersiniz. Tarayıcı menüsünden **Ana ekrana ekle** ile uygulama gibi açılır. Telefon bilgisayarla aynı Wi-Fi'da olmalı. Bağlantı yalnızca yerel ağdadır ve gizli bir anahtar ister (QR kodun içinde). **Anahtarı yenile** eşleşmiş tüm telefonların erişimini keser. Windows güvenlik duvarı sorarsa "Özel ağlar"a izin verin.

**Android uygulamaları kart olarak:** tür olarak **🤖 Android uygulaması** seçip hedefe paket adını yazın (ör. `com.spotify.music`; belirli bir ekran için `paket/.Etkinlik`).
| Nerede açılır | Gerekenler | Durdur |
|---|---|---|
| Telefon / tablet (USB veya Wi-Fi) | [Android platform-tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), telefonda USB hata ayıklama | `adb shell am force-stop` |
| Ekranı bilgisayarda göster | [scrcpy](https://github.com/Genymobile/scrcpy) 2.4+ | scrcpy penceresini kapatır |
| Linux'ta Waydroid | [Waydroid](https://waydro.id) | `waydroid app stop` |

Birden çok cihaz bağlıysa **Cihaz** alanına seri numarasını ya da `ip:port` yazın. **Bilgisayarı tamamen tara**, Waydroid uygulamalarını ve bağlı telefondaki uygulamaları da bulur.
```json
{ "id": "spotify", "name": "Spotify", "category": "Araç",
  "profiles": { "linux": { "type": "android", "target": "com.spotify.music", "mirror": true } } }
```

## 4. Dual-boot disk yollarını yapılandırma

`config/settings.json` → `drives` bölümünde her disk için iki işletim sistemindeki kök yol tanımlanır:

```json
"drives": {
  "WIN_C": {
    "label": "Windows (C:)",
    "linux": "/run/media/kullanici/XXXXXXXXXXXXXXXX",
    "windows": "C:\\",
    "device": "/dev/disk/by-uuid/XXXXXXXXXXXXXXXX"
  }
}
```
macOS'te aynı disk için `"macos": "/Volumes/DiskAdı"` eklenir (Ayarlar → Sürücüler → **Sürücüleri algıla** `/Volumes` altındaki diskleri bulur).

`apps.json` içinde `${WIN_C}/Program Files (x86)/Steam/...` yazdığınızda yol Linux'ta bağlama noktasının altına, Windows'ta `C:\Program Files (x86)\Steam\...` olarak çözülür.
Ayrıca `${HOME}`, `${LAUNCHER}` (program klasörü) ve tüm ortam değişkenleri (`${USERPROFILE}`, `${LOCALAPPDATA}`, `${PROGRAMFILES}`…) kullanılabilir.

**Yeni bir disk eklemek için:**
1. Linux'ta bağlama noktasını ve UUID'yi bulun:
   ```bash
   lsblk -f -o NAME,FSTYPE,LABEL,UUID,MOUNTPOINTS
   ```
2. `drives` altına yeni bir takma ad ekleyin. `linux` alanına bağlama noktasını, `windows` alanına sürücü harfini yazın. `device` alanına `/dev/disk/by-uuid/<UUID>` yazın; aygıt adı (`sdb1`) yeniden başlatmada değişebilir, UUID değişmez. `device` doluysa disk bağlı değilken kartta **⏏ Sürücüyü Bağla** butonu çıkar (`udisksctl`).
3. Windows'ta sürücü harfini Dosya Gezgini'nden kontrol edin.
4. Kontrol için `custom-launcher --check` çalıştırın. Durum çubuğu (sağ alt) da her diski canlı gösterir.

**Kalıcı bağlama (isteğe bağlı):** udisks diski yalnızca dosya yöneticisinden tıklanınca bağlar. Açılışta otomatik bağlansın istiyorsanız `/etc/fstab`'a şuna benzer bir satır ekleyin ve `linux` yolunu `/mnt/windows` yapın:
```
UUID=XXXXXXXXXXXXXXXX  /mnt/windows  ntfs3  uid=1000,gid=1000,nofail,noatime  0 0
```

**Windows hızlı başlatma uyarısı:** Windows "Hızlı Başlatma" veya hazırda bekletme ile kapatılırsa Linux NTFS diskini salt-okunur bağlar ya da hiç bağlamaz. Launcher bunu sürücü durumunda ve kart uyarısında gösterir. Kalıcı çözüm için Windows'ta yönetici olarak `powercfg /h off` çalıştırın.

## 5. Güvenlik ve dayanıklılık

- **Şema doğrulaması:** Her alan Türkçe mesajlarla doğrulanır. Bilinmeyen alanlar (yazım hataları) da yakalanır.
- **Yedekleme:** Hatasız yüklenen her `apps.json`, `apps.json.bak` olarak saklanır. Dosya bozulursa yedekten açılır ve config **salt-okunur** olur (bozuk dosyanızın üzerine yazılmaz). Yedek de yoksa `apps.example.json` kullanılır.
- **Atomik yazma:** Favori değişiklikleri geçici dosya + `os.replace` ile yazılır, yarım kalan dosya oluşmaz.
- **Tehlikeli komut onayı:** `rm -r`, `sudo`, `mkfs`, `dd of=/dev`, `curl | sh`, `format`, `del /s`, `rd /s`, `Remove-Item -Recurse`, `diskpart`, `bcdedit` ve benzeri kalıplar pre/ana/post komutlarında aranır. Bulunursa çalıştırmadan önce açık onay istenir (`confirm_dangerous`). Bu yanlışlıkları yakalamak için bir uyarı katmanıdır, sandbox değildir.
- **Otomatik yedekler:** `apps.json` her değiştiğinde `data/backups/` altına bir kopya alınır (son 30). ⚙ → **Yedekler / geri yükle** ile eski bir hâle dönülür; ⚙ → **Dışa / İçe aktar (zip)** ile taşınır.
- **Ortak disk:** ⚙ → **Yapılandırmayı ortak diske taşı** ile config ve veriler bir klasöre (ör. iki sistemin de okuyabildiği NTFS/exFAT disk) taşınır. Diğer işletim sisteminde de aynı klasör seçilirse iki sistem aynı listeyi kullanır.
- **Dry-run:** Üst çubuktaki onay kutusu, `--dry-run` bayrağı ya da `settings.dry_run` ile açılır. Hiçbir şey çalıştırılmaz; çözülmüş yollar, ortam değişkenleri ve adımlar gösterilir.

## 6. Loglar ve istatistikler

| Dosya | İçerik |
|---|---|
| `data/launcher.log` | Tüm olaylar ve süreç çıktıları (2 MB × 5 dönen dosya) |
| `data/logs/<id>.out.log` / `.err.log` | Her öğenin son çalıştırmasındaki stdout/stderr çıktısı |
| `data/history.json` | Kullanım sayısı, son çalıştırma, açılış süresi, toplam süre, son çıkış kodu |

Süreç çıktısı pipe yerine dosyaya yazılır ve canlı izlenir. Bu yüzden launcher kapatılsa bile açık bırakılan uygulamalar çalışmaya devam eder.
Steam ile başlatılan oyunlarda takip edilen süreç `steam` komutudur, oyunun kendisi değil. Steam oyunu kendi sürecinde açar, bu yüzden kart kısa süre sonra yeniden **Hazır** olur.

## 7. Ayarlar (`config/settings.json`)

| Anahtar | Varsayılan | Açıklama |
|---|---|---|
| `drives` | `{}` | Dual-boot disk takma adları (bkz. bölüm 4) |
| `command_timeout` | `60` | pre/post komutları için zaman aşımı (sn) |
| `stop_grace_seconds` | `5` | Durdur'da SIGTERM'den sonra SIGKILL'e kadar beklenecek süre |
| `confirm_dangerous` | `true` | Tehlikeli komutlarda onay iste |
| `dry_run` | `false` | Launcher dry-run modunda açılsın |
| `recent_limit` | `8` | Son kullanılanlar bandındaki öğe sayısı |
| `editor` | `""` | Örn. `"kate --line {line} {file}"`. Boşsa VS Code, o da yoksa sistemin varsayılan uygulaması |
| `log_max_lines` | `5000` | Log panelinde tutulacak satır sayısı |
| `status_refresh_seconds` | `5` | Yol ve sürücü durumlarının yenilenme aralığı |
| `shell_linux` | `/bin/bash` | `command` türü ve pre/post komutları için kabuk |
| `hide_unsupported` | `true` | Aktif OS için profili olmayan kartları gizle. Üst çubuktaki "N gizli" butonu geçici olarak gösterir. |
| `language` | `"auto"` | `auto` (sistem dili), `tr` veya `en` |
| `theme` | `"dark"` | `dark`, `light` veya `auto` (sistem renk şeması); ▦ menüsünden de değişir |
| `view` | `"grid"` | `grid`, `compact` veya `list` |
| `sort` | `"favorites"` | `favorites`, `name`, `usage`, `playtime` (en çok oynanan), `recent` (son oynanan), `forgotten` (uzun süredir açılmayan) veya `manual` (sürükle-bırak) |
| `minimize_to_tray` | `true` | Pencere kapatılınca sistem tepsisinde çalışmaya devam et |
| `dual_boot` | `"auto"` | ⏻ düğmesi: `auto` (algıla), `on` (her zaman göster), `off` (gizle). macOS'te düğme yoktur. |
| `remote_enabled` | `false` | 📱 Telefondan kumanda (yerel ağ, anahtarla) |
| `remote_port` | `47800` | Telefondan kumanda bağlantı noktası |
| `vr_runtime` | `"auto"` | VR oyunlarından önce açılacak ortam: `auto`, `steamvr`, `monado`, `wivrn`, `alvr`, `oculus`, `virtualdesktop` veya `none` (açma) |
| `vr_headset_warning` | `true` | VR oyununda başlık USB'de görünmüyorsa log'a uyarı yaz |
| `reboot_target` | `""` | Diğer işletim sisteminin önyükleme kaydı adı (boşsa otomatik bulunur) |
| `animations` | `true` | Açılış ekranı ve kartların kademeli belirme animasyonu (▦ menüsünden de kapatılır) |
| `notifications` | `true` | Çökme, sağlık hatası, güncelleme ve zamanlama için masaüstü bildirimi |
| `steamgriddb_api_key` | `""` | Kapak indirmek için (steamgriddb.com → Preferences → API); yalnızca oyun adı gönderilir |
| `disk_warn_percent` | `10` | Sistem diskinde boş alan bu yüzdenin altına inince uyar |
| `gamepad` | `true` | Büyük ekran modunda oyun kolu (Start ile açılır) |
| `discord_presence` | `false` | Discord'da "Oynuyor" durumu (yalnızca Oyun kategorisi) |
| `discord_client_id` | `""` | Discord Developer Portal → Application ID |
| `plugins_enabled` | `false` | `plugins/*.py` eklentilerini yükle (yalnızca güvendiğiniz kod) |

Bu ayarların hepsi **⚙ → Ayarlar** (`Ctrl+,`) penceresinden de değiştirilebilir.
| `check_updates` | `true` | Yeni sürümü denetle (açık kaldıkça 6 saatte bir) |
| `auto_update` | `true` | Yeni sürümü sormadan indirip kur (exe, AppImage, kurulum betiği) |

## 8. Klasör yapısı

```
custom-launcher/
├── install.sh               Linux tek komut kurulum / güncelleme / kaldırma
├── launcher.py              kaynak koddan çalıştırma giriş noktası
├── src/launcher/
│   ├── core/                Qt'siz çekirdek: models, schema, config, platform, runner, safety, errors, history
│   ├── ui/                  PySide6: main_window, card, log_panel, dialogs, bridge, flow_layout, theme
│   ├── i18n.py              Türkçe / İngilizce metin seçimi
│   ├── strings.py           arayüz metinleri (iki dil)
│   ├── main.py              argümanlar, dil, GUI/CLI seçimi
│   ├── paths.py             program dizini / kullanıcı dizini ayrımı
│   ├── context.py           GUI ve CLI'nin paylaştığı uygulama bağlamı
│   └── cli.py               --check / --list / --run
├── config/                  Türkçe ve İngilizce örnek config'ler (kişisel dosyalar git dışında)
├── scripts/                 yerinde kurulum/çalıştırma (sh, ps1, bat) + örnek betikler
├── packaging/               PyInstaller tanımı (Windows exe)
├── .github/workflows/       testler + her v* etiketinde Windows exe sürümü
├── assets/                  icons/, themes/dark.qss
└── tests/                   unittest testleri
```

## 9. Testler ve sürüm çıkarma

```bash
python3 -m unittest discover -s tests -t .
```
**Yeni sürüm otomatik yayınlanır:** `src/launcher/__init__.py` içindeki `__version__` değerini artırıp `main`'e birleştirin. GitHub Actions testleri çalıştırır; `vX.Y.Z` etiketi yoksa etiketi ve sürümü oluşturur, Windows (`.exe` + kurulum), Linux (AppImage) ve Android (APK) paketlerini Releases sayfasına ekler.
Etiketi elle göndermek (`git tag v1.2.1 && git push --tags`) de hâlâ çalışır. Etiket zaten varsa otomasyon hiçbir şey yapmaz.

## Kod imzalama

Windows sürümleri şu an **imzasızdır**. İleride [SignPath Foundation](https://signpath.org/) ile imzalamak için altyapı hazır; ayrıntılar ve gizlilik beyanı: [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md).
İmzalama etkinleşene kadar exe imzasızdır ve SmartScreen uyarı verebilir.

**Bakımcı için kurulum:**
1. [signpath.org/apply.html](https://signpath.org/apply.html) adresinden projeyi başvurun (GitHub ve SignPath'te iki aşamalı doğrulama gerekir).
2. Onaydan sonra SignPath'te `custom-launcher` projesini ve `release-signing` imzalama politikasını oluşturun; yapılandırma olarak [packaging/signpath-artifact-configuration.xml](packaging/signpath-artifact-configuration.xml) dosyasını yapıştırın; GitHub'ı "trusted build system" olarak bağlayın.
3. GitHub deposunda **Settings → Secrets and variables → Actions**: `SIGNPATH_API_TOKEN` (secret) ve `SIGNPATH_ORGANIZATION_ID` (variable) ekleyin. Slug'lar farklıysa `SIGNPATH_PROJECT_SLUG` / `SIGNPATH_POLICY_SLUG` değişkenleriyle değiştirin.
4. Bundan sonraki her `v*` etiketinde exe ve kurulum dosyası imzalanıp doğrulanır; imza isteğini SignPath'te onaylamanız gerekir.

## Lisans

MIT — bkz. [LICENSE](LICENSE).
