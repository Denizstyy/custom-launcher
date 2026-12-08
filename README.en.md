# Custom Launcher

🇹🇷 [Türkçe](README.md) · 🇬🇧 English · 🌐 [custom-launcher.vercel.app](https://custom-launcher.vercel.app)

A dark-themed, card-based app launcher for dual-boot (Linux + Windows) systems.
Manage your games, development tools, local servers, scripts and web tools from one place.
Each item has separate `linux` / `windows` / `macos` profiles, and the active OS is detected automatically at startup.
**macOS** is supported too, and VR games work with **SteamVR, Monado, WiVRn, ALVR, Meta Quest Link** and **Virtual Desktop**.

![Screenshot](docs/screenshot-en.png)

- **UI:** Python 3.10+ and PySide6 (Qt 6). Runs natively on Wayland, X11, Windows and macOS.
- **Core:** Standard library only. The config, process engine and CLI also work without PySide6.
- **Languages:** English and Turkish. Switch from the 🌐 button in the top bar, with `--lang en`, or with `"language"` in `settings.json`.

### What's new (v1.15.0)
- 🎮 Game mode: background apps you pick are closed and the power plan is raised while you play; everything comes back when the game ends (⚙ → Game mode & performance)
- 📈 Performance log: average / peak CPU, RAM and temperature of each game session; MangoHud overlay on Linux
- 💾 Save backups are also copied to a cloud folder or a disk shared by both operating systems
- 🛒 New stores: Xbox / Game Pass, Amazon Games, itch.io and GOG on Linux (Minigalaxy)
- 📱 From your phone: notifications, volume, screen lock, sleep, shutdown and screenshots; access away from home with Tailscale
- 👥 Profiles: groups can stop other cards first and turn on game mode
- ⏰ Scheduler: start / stop groups and cards, sleep or shut down the computer at set times
- ⌨ Command palette: the Ctrl+K search now finds commands too; on Windows Ctrl+Alt+Space opens it from anywhere
- 🖼 Background: a blurred backdrop from the last played game's cover (Settings → General)
- 🔗 Card sharing: send a card as a link or QR code; add it with ＋ → Add from link
- 🎁 Year in review: see your most played games this year as a shareable image

All versions: [changelog](https://custom-launcher.vercel.app/changelog) · [GitHub Releases](https://github.com/Denizstyy/custom-launcher/releases). In the app: ⚙ → 🎉 What's new.

### Highlights
- **No JSON required:** add items with a form from the **＋** menu, or import installed programs (`.desktop`, flatpak, snap / Start menu) and **Steam, Heroic, Lutris** games in one click. Games on the other OS's disk are added with `${WIN_C}/…` paths.
- **Real icons and Steam covers**, exe icons on Windows.
- **Quick launcher** (`Ctrl+K` or a system shortcut): type, press Enter. The launcher keeps running in the **system tray**.
- **⏻ Switch OS:** sets only the next UEFI boot and restarts into the other operating system.
- **Modes (groups):** start or stop several apps in order with one click, e.g. "Gaming mode".
- **Live CPU/RAM**, a 14-day usage chart, **server health checks** with automatic restarts.
- **Automatic backups**, zip export/import, one shared configuration for both OSes on a shared disk.
- **Light/dark themes**, grid/compact/list views, drag-and-drop ordering, in-app updates.
- **Windows games on Linux:** per-card Wine / Proton / umu-run with a prefix folder; **GameMode, MangoHud, gamescope** with one tick.
- **Schedules** (e.g. start a server every weekday at 08:30, stop it at 23:00), **game save backups** (automatic on exit), **SteamGridDB covers**.
- Scans **Epic, GOG, Ubisoft, EA, Battle.net, Xbox / Game Pass, Amazon Games, itch.io** games (Epic is also found on a Windows disk mounted in Linux; GOG games installed with Minigalaxy on Linux too).
- **Settings window**, **first-run wizard**, **drive detection** (the same disk is matched across both OSes by UUID/serial).
- **Keyboard navigation**, **fuzzy search** (`steem` → Steam, `vsc` → VS Code), **multi-select + bulk actions**, **Ctrl+Z undo**, desktop notifications, log search with ANSI colors, low-disk warning.
- **Launch rules:** start-first dependencies (waits until healthy), close-first, internet check, daily time limit; run as administrator, GPU choice (PRIME / Windows Graphics settings), CPU priority, `.env` files.
- **Server console:** send commands to interactive items from the log panel; log export.
- **Detects apps opened outside the launcher**, **ProtonDB badges** (Steam games on Linux), dual-boot **clock fix**, **start in the tray at login**.
- **Appearance:** accent color (7 choices), card and font size, cover preview, saved filters, 🔔 notification history.
- **Full computer scan:** app menu, Flatpak, Snap, AppImage, Wine prefixes, a mounted Windows disk, the registry, Microsoft Store, game libraries.
- **Big screen (TV) mode:** fullscreen tiles, navigate with a **gamepad** (Linux joystick, Windows XInput) or keyboard. `F11`, the tray menu or `--bigscreen`.
- **Docker, Compose, systemd and SSH cards:** stopping runs `docker stop` / `compose down` / `systemctl stop`; the full scan finds containers, user services and `~/.ssh/config` hosts. Any command card can open in a terminal.
- **Discord "Playing" status** (optional), **plugins** (`plugins/*.py`) and **10 ready-made templates** (＋ → Add from template).
- **🥽 VR support:** headset and runtime detection; before a VR game starts, SteamVR / Monado / WiVRn / ALVR / Quest Link is started and awaited; the Steam scan tags VR games automatically; a "VR games only" filter.
- **📱 Android:** phone remote (pair with a QR code, add to the home screen) and Android apps as cards (adb / Waydroid, screen via scrcpy).
- **🍎 macOS:** scans `.app` apps in `/Applications` (with icons), macOS Steam and Heroic libraries, `/Volumes` drives; installed with the install script (`install.sh`).

Full guide: **[custom-launcher.vercel.app/docs](https://custom-launcher.vercel.app/docs)** · Release history: **[/changelog](https://custom-launcher.vercel.app/changelog)**

---

## 1. Installation

### Linux (one command)
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash
```
Requirements: `git`, Python 3.10+ and `python3-venv`. If anything is missing, the script prints the right install command for your distro.
The app is installed to `~/.local/share/custom-launcher`, and you get a **Custom Launcher** menu entry and a `custom-launcher` terminal command.
Run the same command again to update. To uninstall:
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash -s -- --uninstall
```

### Linux (AppImage)
Download **CustomLauncher-x86_64.AppImage** from the [Releases](https://github.com/Denizstyy/custom-launcher/releases/latest) page, make it executable (`chmod +x`) and open it. No install needed; it updates itself from inside the app.
AUR, Flatpak and winget manifests are ready in [packaging/](packaging/README.md) (not submitted to those repositories yet).

### macOS
A prebuilt `.dmg` is no longer published. The Linux one-liner works on macOS too (Apple Silicon and Intel) (needs `python@3.12` and `git` from Homebrew); it adds a **Custom Launcher** app to `~/Applications`:
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash
```
Notes: on macOS app cards open the `.app` bundle with `open`; **Stop** politely asks the app to quit (it may ask to save documents). The first time you stop an app, macOS may ask to let the launcher control other apps. ⏻ (switch OS) is not available on macOS.

### Windows
From the [Releases](https://github.com/Denizstyy/custom-launcher/releases/latest) page:
- **CustomLauncher-Setup.exe** (recommended): adds Start menu and desktop shortcuts, an optional "start in the tray with Windows", a `Ctrl+Alt+Space` quick-launcher shortcut and an uninstaller. Installs per user, no administrator rights needed.
- **CustomLauncher.exe**: a portable single file, no installation.

No Python needed. The exe is unsigned, so SmartScreen may warn on first launch: **More info → Run anyway**.

### From source (developers)
```bash
git clone https://github.com/Denizstyy/custom-launcher.git && cd custom-launcher
python3 -m pip install -r requirements.txt
python3 launcher.py
```

### Updating
**Updates install automatically.** While it runs, the launcher looks for a new version every 6 hours; when it finds one it downloads and installs it in the background. If it is idle in the tray (nothing running) it switches to the new version quietly; otherwise on the next start or with the **↻ vX ready** button in the top bar. To turn this off use Settings → General → **Install updates automatically** (or `"auto_update": false`); you then only get the green **⬆ Update** button.
- **macOS (.app) and Flatpak:** these installs can't be replaced from inside the app, so you are only notified; download the new version from the releases page.
- **📲 Android app:** the remote screen comes from your computer, so most new features reach the phone on their own. When the app itself changes (checked once a day), a "New version" dialog offers to download the APK.
- **Linux (install script / git):** The program is fast-forwarded to the new release tag with `git`. If tracked files have local changes, the update is skipped so your code is never lost.
- **Windows (exe):** The new `CustomLauncher.exe` is downloaded, its size and SHA-256 digest are verified, and it replaces the old exe. Keep the exe in a folder you can write to (e.g. Documents).
- Your `apps.json`, `settings.json` and usage history are not touched by updates.
- From a terminal: `custom-launcher --update`. To turn off automatic checks, set `"check_updates": false` in `settings.json`.

At most every 6 hours the launcher asks only the GitHub API (`api.github.com`) for the latest release; no personal data is sent.

### Where is the configuration?
| System | Location |
|---|---|
| Linux | `~/.config/custom-launcher/` (`config/apps.json`, `config/settings.json`, `data/`) |
| Windows | `%APPDATA%\CustomLauncher\` |
| macOS | `~/Library/Application Support/CustomLauncher/` |
| Portable | If `config/apps.json` exists in the program folder, that folder is used |

An example configuration is created on first run (in English if your system language isn't Turkish). `custom-launcher --where` prints the location; the `CUSTOM_LAUNCHER_HOME` environment variable changes it.
To share one list between both operating systems, put the configuration on a shared NTFS/exFAT disk and point `CUSTOM_LAUNCHER_HOME` at it.

## 2. Usage

| Command | Description |
|---|---|
| `custom-launcher` | Opens the UI (`CustomLauncher.exe` on Windows) |
| `custom-launcher --dry-run` | Opens the UI in dry-run mode: Launch only shows a preview |
| `custom-launcher --check` | Validates config, drives and paths without the UI (exit code 1 on errors) |
| `custom-launcher --list` | Lists items |
| `custom-launcher --run steam` | Runs one item from the terminal (works with `--dry-run` and `--yes`) |
| `custom-launcher --where` | Prints the configuration directory |
| `custom-launcher --lang en` | Forces the interface language (`tr` / `en`) |
| `custom-launcher --update` | Checks for and installs a new version |
| `custom-launcher --quick` | Opens the quick launcher (hands the request to the running launcher if open) |
| `custom-launcher --reboot-other` | Restarts into the other operating system (`--yes` skips the prompt) |
| `custom-launcher --minimized` | Starts in the system tray without opening the window (for autostart at login) |
| `custom-launcher --bigscreen` | Opens in big screen (TV / gamepad) mode |

**Shortcuts:** `Ctrl+K` quick launcher · `Ctrl+N` new item · `Ctrl+F` search · `Esc` clear search · `F5` reload · `Ctrl+L` log panel · `Ctrl+,` settings · `Ctrl+Z` undo · `F1` all shortcuts.
**On cards:** arrow keys navigate · `Enter` launches (or brings the window to front if running) · `Space` / `Ctrl+click` selects · `F` favorite · `E` edit · `Delete` removes. When several cards are selected, a bulk-action bar appears on top.

**To bind the quick launcher to a global shortcut** (e.g. `Super+Space`), use the command `custom-launcher --quick`:
- KDE: System Settings → Keyboard → Shortcuts → New → Command
- GNOME: Settings → Keyboard → Custom Shortcuts
- Windows: right-click a desktop shortcut → Properties → Shortcut key (target: `CustomLauncher.exe --quick`)

Closing the window keeps the launcher running in the **system tray** (turn this off with `"minimize_to_tray": false`). Choose **Quit** in the tray menu to exit completely.
Right-click a card for: Preview (dry-run), open target folder, favorite, log.

### Card states
| State | Meaning |
|---|---|
| 🟢 Ready | All checks passed. If there's a ⚠, hover the badge to see the warning. |
| 🔵 Running | The process is tracked; the button becomes **Stop** |
| 🟠 Path Not Found | The target, `check_path` or `working_dir` doesn't exist |
| 🟠 Drive Not Mounted | A required disk isn't mounted. If `device` is set, a **⏏ Mount Drive** button appears. |
| ⚪ No Profile | No profile for this OS (hidden by default, see `hide_unsupported`) |
| 🔴 Error | Configuration error, or the last run exited with an error. Use the **Log** button for details. |

## 3. Adding a new app

**Easiest: the ＋ menu in the top bar.**
- **Scan the whole computer…** — finds everything in one go: the application menu (hidden/system entries included), Flatpak, Snap, AppImages, `/opt`, `~/.local/bin`, Wine prefixes, the Start menu and Program Files on a mounted Windows disk, and every game library. On Windows also Microsoft Store apps and the registry. It offers to mount unmounted disks first and merges same-named Linux and Windows programs into one card. System/helper entries are hidden by default and shown with one checkbox.
- **New item…** — a form. When you pick a file on the other OS's disk, the path is turned into `${WIN_C}/…` automatically.
- **Scan installed programs…** — `.desktop` files on Linux (flatpak/snap included), the Start menu on Windows.
- **Scan game libraries…** — Steam (both OSes' disks), Heroic (Epic/GOG), Lutris, with cover art.
- If a scanned program is already in your list from the other OS, no new card is created; that OS's profile is added to the existing card.

Right-click a card for **Edit / Duplicate / Delete**. To edit by hand, the **⚙** menu opens `apps.json` in your editor; the launcher reloads and validates it as soon as you save. The JSON structure:

```jsonc
{
  "id": "minecraft",                 // unique; lowercase letters, digits, - and _
  "name": "Minecraft",
  "description": "via Prism Launcher",
  "category": "Game",                // Game | Tool | Project | Server | Script | Web  (Turkish names also work)
  "tags": ["java", "survival"],
  "favorite": false,
  "os_override": "auto",             // auto | linux | windows → which profile to use
  "icon": "⛏",                       // optional emoji
  "profiles": {
    "linux": {
      "type": "executable",          // executable | command | script | url
      "target": "prismlauncher",     // path, command on PATH, shell command, script or URL
      "args": ["--launch", "Survival"],
      "working_dir": "${HOME}/Games",
      "env": { "MESA_GL_VERSION_OVERRIDE": "4.5" },
      "pre_commands": ["echo preparing"],      // run in order; if one fails the launch is cancelled
      "post_commands": ["echo done"],          // run after the process exits
      "require_mount": "WIN_C",                // drive alias or mount point path
      "check_path": "${WIN_C}/Games/Minecraft",// must exist before launching
      "interpreter": null,                     // e.g. "wine", "python3", "pwsh -File"
      "timeout": null,                         // seconds; the process is terminated when exceeded
      "restart_on_crash": false,               // restart if it exits with an error (up to 3 times)
      "health": {                              // for servers: checks a port or a URL
        "port": 25565, "interval": 10, "grace": 5, "restart": true, "max_restarts": 3
      }
    },
    "windows": {
      "type": "executable",
      "target": "${PROGRAMFILES}/Prism Launcher/prismlauncher.exe"
    }
  }
}
```

**Types:**
- `executable`: Runs the target directly, without a shell; `args` are given separately. On Windows, `.cmd`/`.bat` files are run through `cmd /c` automatically.
- `command`: A shell command (`settings.shell_linux` on Linux, bash by default; cmd on Windows). Pipes, `&&` and variables work.
- `script`: A script file. Relative paths are resolved from the program folder. The interpreter is picked from the extension (`.sh`→bash, `.py`→python3/py, `.ps1`→pwsh/powershell, `.bat`→cmd, `.js`→node); override it with `interpreter`.
- `url`: Opens in the default browser (`http`, `https`, `file`, `steam://`…).

**Tips:**
- In JSON, use `/` instead of `\` in Windows paths (`C:/Games/x.exe`), or write `\\`. A single `\` is a JSON error, and the launcher explains it.
- Fields starting with `_` (`"_note": "..."`) are treated as comments and ignored.
- A broken item is skipped and the rest still load. The **Details** button on the error bar shows exactly which line and field is wrong.
- Every process gets the `LAUNCHER_ITEM_ID`, `LAUNCHER_OS` and `LAUNCHER_LANG` environment variables.
- Items with `"autostart": true` start when the launcher opens (except ones with dangerous commands).
- `"icon"`: an emoji, an image file (`.png/.jpg/.svg/.ico`) or a Linux icon theme name (`org.vinegarhq.Sober`).
- In a Linux profile, Windows programs use `"runner": "wine" | "proton" | "umu"`, `"proton_path"`, `"wine_prefix"`; gaming tools use `"wrappers": ["gamemoderun", "mangohud", "gamescope -f -W 1920 -H 1080"]`.
- At item level: `"schedule": [{"time": "08:30", "action": "start", "days": [0,1,2,3,4]}]` (0 = Monday), `"saves": ["${HOME}/.local/share/Game/saves"]`, `"backup_saves_on_exit": true`.
- All of these are in the editor too: the **Schedule & saves** tab and the bottom of the Linux tab.

**Modes (groups):** ＋ → **New group**, or in `apps.json`:
```json
"groups": [ { "id": "gaming", "name": "Gaming mode", "icon": "🎮", "items": ["discord", "steam", "obs"], "delay": 2 } ]
```
Modes appear in a bar above the cards: click to start the items in order, click again to stop them.

**Switching OS (⏻):** on Linux, `efibootmgr` finds the Windows Boot Manager entry; on Windows, `bcdedit` finds the Linux entry (ubuntu, grub, fedora…). **Only the next boot** is set; the permanent boot order is unchanged. You'll be asked for an administrator password or UAC permission. If no entry is found, put its name in `settings.json` → `"reboot_target"`.
At startup the launcher **detects automatically** whether a second operating system is installed (Linux: EFI entries, the EFI partition, NTFS/Windows partitions; Windows: Linux partition types) and hides the ⏻ button on single-OS computers. Choose "Always show" / "Hide" in Settings → Advanced → **Dual-boot**.

### 🥽 VR games
To make an item a VR game, tick **🥽 VR game** in the editor (or set `"vr": true` / a `"vr"` tag in `apps.json`). The **Steam scan** adds the `vr` tag automatically to games whose folder contains OpenVR / OpenXR / Oculus libraries.

When you launch a VR game, the launcher:
1. Checks whether the VR runtime is running; if not, starts it and **waits until it is ready** (up to 45 s), then launches the game.
   Which runtime: Settings → Advanced → **VR runtime**. "Automatic" picks the one already running, then the active OpenXR runtime (`active_runtime.json` / registry), then the first one found. "Don't start" leaves it alone.
   For Steam games launched through `steam://`, Steam starts SteamVR itself; the launcher only waits.
2. Writes a warning to the log panel if no wired **VR headset** is visible on USB (it does not block the game). Wireless links such as Quest Air Link, ALVR, WiVRn and Virtual Desktop don't show up on USB; the warning can be turned off in Settings.

| Runtime | Linux | Windows |
|---|---|---|
| SteamVR | in the Steam library (app 250820) | in the Steam library |
| Monado / WiVRn / ALVR | `monado-service`, `wivrn-server` (or Flatpak), `alvr_dashboard` | ALVR |
| Meta Quest Link, Virtual Desktop | — | under Program Files |

The **🥽** menu in the top bar shows the headset, the installed runtimes and whether they are running; you can start a runtime by hand and list **VR games only** (the header shows **· 🥽 VR** while the filter is on). VR is off on macOS because SteamVR has no macOS version.

### ⏱ Play time
Steam game cards show total play time, last played and the last two weeks. It is read from Steam's own records (`Steam/userdata/*/config/localconfig.vdf`); no internet or Steam API key is needed and the file is never changed. Other cards use the time measured by the launcher. In the ▦ menu you can sort by **Most played**, **Recently played** and **Not played in a while**.

### 📡 Remote wake (Wake-on-LAN)
- **📡 Wake up card:** pick the **Wake up (Wake-on-LAN)** type and enter the MAC address of the computer to wake (optional `"broadcast": "192.168.1.255"`). Start sends it a wake-up packet. The card shows up in the phone remote too, so a launcher on an always-on computer lets you wake your gaming PC from your phone.
- **⚙ → 📡 Wake this computer remotely:** shows this computer's MAC address and how to turn on Wake-on-LAN (BIOS, Windows driver settings, Linux `nmcli`, macOS "Wake for network access").
- A computer can't wake itself: the packet must come from a Wake-on-LAN app on your phone or another device that is on. It works best over a cable.

### 📱 Android
**Android app (recommended):** download [CustomLauncher-Remote-Android.apk](https://github.com/Denizstyy/custom-launcher/releases/latest/download/CustomLauncher-Remote-Android.apk) on your phone and install it (Android may ask to allow installs from unknown sources), then tap **📷 Scan the QR code**. If the computer can't be reached, the app shows **Try again / Pair again**.

**Phone remote:** ⚙ → **📱 Phone remote** → "Turn on phone remote". Scan the QR code with your phone's camera; the page lists your cards with **Start / Stop**. **Add to Home screen** in the browser menu makes it open like an app. The phone must be on the same Wi-Fi. It works only on your local network and needs a secret key (inside the QR code). **Renew key** cuts off every paired phone. If Windows Firewall asks, allow "Private networks".

**Android apps as cards:** pick the **🤖 Android app** type and enter the package name as the target (e.g. `com.spotify.music`; `package/.Activity` for a specific screen).
| Opens on | Needs | Stop |
|---|---|---|
| Phone / tablet (USB or Wi-Fi) | [Android platform-tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), USB debugging on the phone | `adb shell am force-stop` |
| Show the screen on the computer | [scrcpy](https://github.com/Genymobile/scrcpy) 2.4+ | closes the scrcpy window |
| Waydroid on Linux | [Waydroid](https://waydro.id) | `waydroid app stop` |

With several devices connected, put the serial or `ip:port` in **Device**. **Scan the whole computer** also finds Waydroid apps and the apps on a connected phone.
```json
{ "id": "spotify", "name": "Spotify", "category": "Tool",
  "profiles": { "linux": { "type": "android", "target": "com.spotify.music", "mirror": true } } }
```

## 4. Configuring dual-boot drive paths

In `config/settings.json` → `drives`, define each disk's root path as seen from both operating systems:

```json
"drives": {
  "WIN_C": {
    "label": "Windows (C:)",
    "linux": "/run/media/user/XXXXXXXXXXXXXXXX",
    "windows": "C:\\",
    "device": "/dev/disk/by-uuid/XXXXXXXXXXXXXXXX"
  }
}
```
On macOS add `"macos": "/Volumes/DiskName"` for the same disk (Settings → Drives → **Detect drives** finds disks under `/Volumes`).

Writing `${WIN_C}/Program Files (x86)/Steam/...` in `apps.json` resolves under the mount point on Linux and to `C:\Program Files (x86)\Steam\...` on Windows.
You can also use `${HOME}`, `${LAUNCHER}` (program folder) and any environment variable (`${USERPROFILE}`, `${LOCALAPPDATA}`, `${PROGRAMFILES}`…).

**To add a new disk:**
1. On Linux, find the mount point and UUID:
   ```bash
   lsblk -f -o NAME,FSTYPE,LABEL,UUID,MOUNTPOINTS
   ```
2. Add an alias under `drives`. Put the mount point in `linux` and the drive letter in `windows`. Set `device` to `/dev/disk/by-uuid/<UUID>`; device names like `sdb1` can change between boots, the UUID doesn't. When `device` is set and the disk isn't mounted, the card shows a **⏏ Mount Drive** button (`udisksctl`).
3. On Windows, check the drive letter in File Explorer.
4. Run `custom-launcher --check` to verify. The status bar (bottom right) also shows each drive live.

**Permanent mounting (optional):** udisks only mounts a disk when you click it in the file manager. To mount it at boot, add a line like this to `/etc/fstab` and change the `linux` path to `/mnt/windows`:
```
UUID=XXXXXXXXXXXXXXXX  /mnt/windows  ntfs3  uid=1000,gid=1000,nofail,noatime  0 0
```

**Windows Fast Startup warning:** If Windows shuts down with Fast Startup or hibernation, Linux mounts the NTFS disk read-only or not at all. The launcher shows this in the drive status and as a card warning. To fix it permanently, run `powercfg /h off` as administrator in Windows.

## 5. Safety and resilience

- **Schema validation:** Every field is validated with readable messages, and unknown fields (typos) are caught.
- **Backups:** Every error-free `apps.json` is saved as `apps.json.bak`. If the file breaks, the launcher opens from the backup and the config becomes **read-only**, so your broken file is never overwritten. If there's no backup, `apps.example.json` is used.
- **Atomic writes:** Favorite changes are written to a temp file and moved into place with `os.replace`, so there are never half-written files.
- **Dangerous command confirmation:** Pre, main and post commands are scanned for patterns like `rm -r`, `sudo`, `mkfs`, `dd of=/dev`, `curl | sh`, `format`, `del /s`, `rd /s`, `Remove-Item -Recurse`, `diskpart` and `bcdedit`. If one is found, you're asked to confirm before anything runs (`confirm_dangerous`). This is a warning layer to catch mistakes, not a sandbox.
- **Automatic backups:** whenever `apps.json` changes, a copy is kept in `data/backups/` (last 30). Go back with ⚙ → **Backups / restore**; move your setup with ⚙ → **Export / Import (zip)**.
- **Shared disk:** ⚙ → **Move configuration to a shared disk** moves config and data to a folder (e.g. on an NTFS/exFAT disk both OSes can read). Pick the same folder on the other OS and both systems share one list.
- **Dry-run:** Turn it on with the checkbox in the top bar, the `--dry-run` flag or `settings.dry_run`. Nothing runs; you see the resolved paths, environment variables and steps.

## 6. Logs and statistics

| File | Contents |
|---|---|
| `data/launcher.log` | All events and process output (rotating, 2 MB × 5) |
| `data/logs/<id>.out.log` / `.err.log` | stdout/stderr of each item's last run |
| `data/history.json` | Launch count, last launch, startup time, total run time, last exit code |

Process output is written to files instead of pipes and followed live, so apps you leave running keep working after the launcher closes.
For Steam games, the tracked process is the `steam` command, not the game itself. Steam starts the game in its own process, so the card goes back to **Ready** shortly after.

## 7. Settings (`config/settings.json`)

| Key | Default | Description |
|---|---|---|
| `drives` | `{}` | Dual-boot drive aliases (see section 4) |
| `command_timeout` | `60` | Timeout for pre/post commands (s) |
| `stop_grace_seconds` | `5` | Time to wait between SIGTERM and SIGKILL on Stop |
| `confirm_dangerous` | `true` | Ask before running dangerous commands |
| `dry_run` | `false` | Start the launcher in dry-run mode |
| `recent_limit` | `8` | Number of items in the recent bar |
| `editor` | `""` | e.g. `"kate --line {line} {file}"`. If empty, VS Code is used, or the system default app if VS Code isn't installed |
| `log_max_lines` | `5000` | Lines kept in the log panel |
| `status_refresh_seconds` | `5` | How often path and drive states are refreshed |
| `shell_linux` | `/bin/bash` | Shell for the `command` type and pre/post commands |
| `hide_unsupported` | `true` | Hide cards with no profile for the active OS. The "N hidden" button shows them temporarily. |
| `language` | `"auto"` | `auto` (system language), `tr` or `en` |
| `theme` | `"dark"` | `dark`, `light` or `auto` (system color scheme); also in the ▦ menu |
| `view` | `"grid"` | `grid`, `compact` or `list` |
| `sort` | `"favorites"` | `favorites`, `name`, `usage`, `playtime` (most played), `recent` (recently played), `forgotten` (not played in a while) or `manual` (drag-and-drop) |
| `minimize_to_tray` | `true` | Keep running in the system tray when the window is closed |
| `dual_boot` | `"auto"` | ⏻ button: `auto` (detect), `on` (always show), `off` (hide). There is no button on macOS. |
| `remote_enabled` | `false` | 📱 Phone remote (local network, key required) |
| `remote_port` | `47800` | Phone remote port |
| `vr_runtime` | `"auto"` | Runtime started before VR games: `auto`, `steamvr`, `monado`, `wivrn`, `alvr`, `oculus`, `virtualdesktop` or `none` (don't start) |
| `vr_headset_warning` | `true` | Log a warning when a VR game starts and no headset is visible on USB |
| `reboot_target` | `""` | Boot entry name of the other OS (detected automatically if empty) |
| `animations` | `true` | Splash screen and staggered card fade-in (also toggled in the ▦ menu) |
| `notifications` | `true` | Desktop notifications for crashes, health failures, updates and schedules |
| `steamgriddb_api_key` | `""` | For downloading covers (steamgriddb.com → Preferences → API); only the game name is sent |
| `disk_warn_percent` | `10` | Warn when free space on the system disk drops below this percentage |
| `gamepad` | `true` | Gamepad in big screen mode (Start opens it) |
| `discord_presence` | `false` | "Playing" status on Discord (Game category only) |
| `discord_client_id` | `""` | Discord Developer Portal → Application ID |
| `plugins_enabled` | `false` | Load `plugins/*.py` plugins (only code you trust) |

All of these can also be changed in **⚙ → Settings** (`Ctrl+,`).
| `check_updates` | `true` | Check for a new version (every 6 hours while running) |
| `auto_update` | `true` | Download and install new versions without asking (exe, AppImage, install script) |

## 8. Project layout

```
custom-launcher/
├── install.sh               Linux one-command install / update / uninstall
├── launcher.py              entry point when running from source
├── src/launcher/
│   ├── core/                Qt-free core: models, schema, config, platform, runner, safety, errors, history
│   ├── ui/                  PySide6: main_window, card, log_panel, dialogs, bridge, flow_layout, theme
│   ├── i18n.py              Turkish / English text selection
│   ├── strings.py           UI strings in both languages
│   ├── main.py              arguments, language, GUI/CLI selection
│   ├── paths.py             program directory / user directory split
│   ├── context.py           app context shared by the GUI and CLI
│   └── cli.py               --check / --list / --run
├── config/                  example configs in Turkish and English (personal files are git-ignored)
├── scripts/                 in-place install/run (sh, ps1, bat) + example scripts
├── packaging/               PyInstaller spec (Windows exe)
├── .github/workflows/       tests + a Windows exe release on every v* tag
├── assets/                  icons/, themes/dark.qss
└── tests/                   unittest tests
```

## 9. Tests and releases

```bash
python3 -m unittest discover -s tests -t .
```
**Releases are published automatically:** bump `__version__` in `src/launcher/__init__.py` and merge into `main`. GitHub Actions runs the tests; if the `vX.Y.Z` tag doesn't exist yet it creates the tag and the release, and attaches the Windows (`.exe` + installer), Linux (AppImage) and Android (APK) packages.
Pushing a tag by hand (`git tag v1.2.1 && git push --tags`) still works. If the tag already exists, the automation does nothing.

## Code signing

Windows releases are currently **unsigned**. Signing through [SignPath Foundation](https://signpath.org/) is prepared for later; details and the privacy statement: [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md).
Until signing is enabled the exe is unsigned and SmartScreen may warn.

**Maintainer setup:**
1. Apply at [signpath.org/apply.html](https://signpath.org/apply.html) (MFA required on GitHub and SignPath).
2. After approval, create the `custom-launcher` project and `release-signing` signing policy in SignPath, paste [packaging/signpath-artifact-configuration.xml](packaging/signpath-artifact-configuration.xml) as its artifact configuration, and connect GitHub as a trusted build system.
3. In the GitHub repository, **Settings → Secrets and variables → Actions**: add `SIGNPATH_API_TOKEN` (secret) and `SIGNPATH_ORGANIZATION_ID` (variable). Override slugs with `SIGNPATH_PROJECT_SLUG` / `SIGNPATH_POLICY_SLUG` if they differ.
4. Every following `v*` tag then signs and verifies the exe and the installer; you approve each signing request in SignPath.

## License

MIT — see [LICENSE](LICENSE).
