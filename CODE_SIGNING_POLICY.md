# Code signing policy / Kod imzalama politikası

> **Status: not active yet.** Windows releases are currently unsigned. This policy describes how releases will be signed once the project is approved by SignPath Foundation.
>
> 🇹🇷 **Durum: henüz etkin değil.** Windows sürümleri şu an imzasızdır. Bu politika, proje SignPath Foundation tarafından onaylandığında sürümlerin nasıl imzalanacağını anlatır.

## What is signed / Neler imzalanır

Only release builds are signed. They are built from this public repository by [GitHub Actions](.github/workflows/release.yml) when a `v*` tag is pushed; nothing is built or signed on a personal computer.

| File | Built by |
|---|---|
| `CustomLauncher.exe` | PyInstaller ([packaging/custom-launcher.spec](packaging/custom-launcher.spec)) |
| `CustomLauncher-Setup.exe` | Inno Setup ([packaging/installer.iss](packaging/installer.iss)) |

The installer contains only the already-signed `CustomLauncher.exe`. Third-party components bundled by PyInstaller (Python runtime, PySide6/Qt, psutil) are open-source and are not signed by this project.

## Team roles / Ekip rolleri

| Role | Members |
|---|---|
| Committers and reviewers | [Denizsty](https://github.com/Denizstyy) |
| Approvers (approve each signing request) | [Denizsty](https://github.com/Denizstyy) |

All members use multi-factor authentication on GitHub and SignPath.

## Privacy policy / Gizlilik

This program does not collect telemetry, analytics or personal data, and it never sends your `apps.json`, settings, usage history or file paths anywhere.

It connects to the internet only in these cases:

| When | Where | What is sent | How to turn it off |
|---|---|---|---|
| Update check (at most every 6 hours) | `api.github.com` | Nothing except a standard HTTPS request | Settings → "Check for updates at startup" / `"check_updates": false` |
| You click **Update** | `github.com` (release download) | Nothing except the download request | — (only on request) |
| ProtonDB badges (Linux, Steam games only) | `www.protondb.com` | The Steam app ID of the game | Settings → ProtonDB / `"protondb": false` |
| You click **Get cover** | `www.steamgriddb.com` | The game name (or Steam app ID) and **your own** API key | — (only on request) |
| An item you marked "Requires an internet connection" is launched | `1.1.1.1`, `8.8.8.8`, `9.9.9.9` (TCP 443) | A connection attempt only, no data | Untick the option on that item |
| A health check you configured | The URL / port **you** entered | A plain HTTP GET or TCP connection | Remove the health check |

Programs you add to the launcher are started by the launcher, but what *they* do on the network is outside this policy.

🇹🇷 Program telemetri veya kişisel veri toplamaz; `apps.json`, ayarlar, kullanım geçmişi ve dosya yolları hiçbir yere gönderilmez. İnternete yalnızca yukarıdaki tabloda yazan durumlarda bağlanır; otomatik olanların (güncelleme denetimi, ProtonDB) her biri ayarlardan kapatılabilir.

## Reporting / Bildirim

If you believe a signed release is malicious or was signed improperly, open an issue at <https://github.com/Denizstyy/custom-launcher/issues> or contact SignPath Foundation via <https://signpath.org/>.
