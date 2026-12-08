# Paketleme / Packaging

| Paket | Dosyalar | Nasıl üretilir | Durum |
|---|---|---|---|
| Windows exe + kurulum | `custom-launcher.spec`, `installer.iss` | GitHub Actions, her `v*` etiketinde | Otomatik |
| AppImage (Linux) | `linux/build-appimage.sh` | GitHub Actions, her `v*` etiketinde | Otomatik |
| macOS .app + .dmg (Apple Silicon) | `custom-launcher.spec`, `macos/build-dmg.sh` | GitHub Actions, her `v*` etiketinde | Otomatik (imzasız, notarize edilmemiş) |
| AUR | `aur/PKGBUILD` | Elle gönderilir | Hazır, gönderilmedi |
| Flatpak / Flathub | `flatpak/io.github.denizsty.CustomLauncher.yml` | Elle gönderilir | Hazır, gönderilmedi |
| winget | `winget/manifests/…/1.10.0/`, `winget/submit.sh` | `submit.sh` ile PR | Hazır ve doğrulandı, gönderilmedi |

Ortak masaüstü dosyaları `linux/` altındadır: `.desktop` (hızlı başlatıcı ve büyük ekran kısayollarıyla) ve AppStream `metainfo.xml`.

## macOS (.app / .dmg)

```bash
pip install -r requirements.txt pyinstaller pillow
bash packaging/macos/build-dmg.sh          # → dist/Custom Launcher.app, dist/CustomLauncher-macOS-<arch>.dmg
```

The bundle is ad-hoc signed only. Without an Apple Developer ID and notarization, Gatekeeper asks users to
right-click → Open the first time. The in-app updater does not replace the `.app`; it links to the release page.

## AppImage

```bash
pip install -r requirements.txt pyinstaller
bash packaging/linux/build-appimage.sh     # → dist/CustomLauncher-x86_64.AppImage
```

The app updates itself from inside the AppImage: it downloads `CustomLauncher-x86_64.AppImage` from the latest release and replaces the file named by `$APPIMAGE`.

## AUR

1. Make sure the `vX.Y.Z` release exists on GitHub.
2. Update `pkgver` and run `updpkgsums` (this replaces `SKIP` with the real checksum).
3. Run `makepkg -si` to test, then `makepkg --printsrcinfo > .SRCINFO`.
4. Push `PKGBUILD` and `.SRCINFO` to `ssh://aur@aur.archlinux.org/custom-launcher.git`. You need an AUR account with an SSH key.

## Flatpak / Flathub

```bash
flatpak-builder --user --install --force-clean build-flatpak packaging/flatpak/io.github.denizsty.CustomLauncher.yml
flatpak run io.github.denizsty.CustomLauncher
```

- Inside the sandbox, programs are started on the host with `flatpak-spawn --host` (`core/sandbox.py`). This needs `--talk-name=org.freedesktop.Flatpak`.
- Flathub reviewers ask for a reason for that permission and for `--filesystem=host`. The reason is that the app is a launcher for programs and dual-boot disks on the host.
- Not available inside Flatpak: detecting apps started outside the launcher, because the sandbox cannot see host processes.
- Before submitting, check `runtime-version` / `base-version` against the current `io.qt.PySide.BaseApp` branch.
- To submit: open a PR to <https://github.com/flathub/flathub> on the `new-pr` branch.

## winget

Manifests (schema 1.12.0, `en-US` + `tr-TR`) are in `winget/manifests/d/Denizsty/CustomLauncher/<version>/`. They are checked against the official JSON schemas, and `InstallerSha256` is taken from the release asset.

- To test on Windows: `winget validate --manifest <folder>`, then `winget install --manifest <folder>`.
- To submit, run `bash packaging/winget/submit.sh 1.10.0`. It forks `microsoft/winget-pkgs` on your GitHub account and opens a public PR with the text in `winget/PR.md`.
- For each new version: copy the folder, update `PackageVersion`, `InstallerUrl`, `InstallerSha256` and `ReleaseDate`, then open a PR titled "New version". `wingetcreate update` can do this for you.

> Note: the Windows exe is currently unsigned, so the winget bot may raise a SmartScreen / reputation warning. The PR is usually still accepted.

## Mağazalara otomatik gönderim / Automatic store submission

`.github/workflows/release.yml` her yeni sürümde (ya da Actions → **Test ve Sürüm** → **Run workflow** →
"publish_stores" işaretliyken) winget ve AUR'a gönderir. Gizli anahtar yoksa ilgili adım atlanır.

| Gizli anahtar (Settings → Secrets and variables → Actions) | Ne için | Nasıl alınır |
|---|---|---|
| `WINGET_TOKEN` | `microsoft/winget-pkgs`'e PR | GitHub → Settings → Developer settings → Personal access tokens (classic) → **public_repo** |
| `AUR_SSH_PRIVATE_KEY` | `aur.archlinux.org` deposuna gönderim | `ssh-keygen -t ed25519 -f aur`; `aur.pub` → AUR hesabı → My Account → SSH Public Key; `aur` (özel anahtar) → bu gizli anahtar |

- winget: tanımlar `scripts/winget_manifests.py` ile en yeni şablon klasöründen üretilir; kurulum özeti yayınlanan
  `CustomLauncher-Setup.exe` dosyasından hesaplanır, sürüm notları `src/launcher/whatsnew.py`'den gelir.
  İlk gönderim "New package", sonrakiler "New version" PR'ı açar (wingetcreate).
- AUR: `packaging/aur/PKGBUILD` sürüm numarası ve özetleri güncellenerek gönderilir (ilk gönderim paketi oluşturur).

## Android kumanda uygulaması / Android remote app

`android/` — WebView + QR okuyucu (zxing-android-embedded). GitHub Actions her sürümde
`CustomLauncher-Remote-Android.apk` üretir ve sürüme ekler (`gradle -p android assembleRelease -PappVersion=X.Y.Z`).

İmza: `ANDROID_KEYSTORE_B64` ve `ANDROID_KEYSTORE_PASSWORD` gizli anahtarları tanımlıysa kalıcı anahtarla
imzalanır (anahtar adı `customlauncher`). Tanımlı değilse her derleme farklı bir hata ayıklama anahtarıyla imzalanır;
o durumda telefondaki eski sürümü kaldırmadan yenisi kurulamaz. Kalıcı anahtar oluşturmak için:

```bash
keytool -genkeypair -v -keystore release.jks -alias customlauncher -keyalg RSA -keysize 4096 -validity 36500
base64 -w0 release.jks   # → ANDROID_KEYSTORE_B64 (keystore ve anahtar için aynı parola → ANDROID_KEYSTORE_PASSWORD)
```
Anahtar dosyasını güvenli bir yerde saklayın; kaybolursa mevcut kurulumlar yeni sürüme güncellenemez.
