#!/usr/bin/env bash
# =============================================================================
#  Custom Launcher — Linux kurulum / güncelleme / kaldırma
#
#  Kurulum veya güncelleme:
#    curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash
#  Kaldırma (yapılandırmanız ~/.config/custom-launcher içinde korunur):
#    curl -fsSL https://raw.githubusercontent.com/Denizstyy/custom-launcher/main/install.sh | bash -s -- --uninstall
# =============================================================================
set -euo pipefail

REPO="${CUSTOM_LAUNCHER_REPO:-Denizstyy/custom-launcher}"
BRANCH="${CUSTOM_LAUNCHER_BRANCH:-main}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_HOME="$DATA_HOME/custom-launcher"
BIN="$HOME/.local/bin/custom-launcher"
DESKTOP="$DATA_HOME/applications/custom-launcher.desktop"

c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_dim=$'\e[2m'; c_off=$'\e[0m'
info() { printf '%s»%s %s\n' "$c_dim" "$c_off" "$*"; }
ok()   { printf '%s✔%s %s\n' "$c_ok" "$c_off" "$*"; }
warn() { printf '%s⚠%s %s\n' "$c_warn" "$c_off" "$*"; }
die()  { printf '%s✘ HATA:%s %s\n' "$c_err" "$c_off" "$*" >&2; exit 1; }

pkg_hint() {
    if command -v apt >/dev/null; then echo "sudo apt install $1"
    elif command -v dnf >/dev/null; then echo "sudo dnf install $2"
    elif command -v pacman >/dev/null; then echo "sudo pacman -S $3"
    elif command -v zypper >/dev/null; then echo "sudo zypper install $2"
    else echo "paket yöneticinizle '$1' kurun"; fi
}

uninstall() {
    rm -rf "$APP_HOME" "$BIN" "$DESKTOP"
    command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$DESKTOP")" 2>/dev/null || true
    ok "Custom Launcher kaldırıldı."
    info "Yapılandırmanız silinmedi: ${XDG_CONFIG_HOME:-$HOME/.config}/custom-launcher"
    exit 0
}

[[ "${1:-}" == "--uninstall" ]] && uninstall
[[ "$(uname -s)" == "Linux" ]] || die "Bu betik yalnızca Linux içindir. Windows için Releases sayfasındaki CustomLauncher.exe'yi indirin."

# --- Gereksinimler -----------------------------------------------------------
command -v git >/dev/null || die "git bulunamadı → $(pkg_hint git git git)"
command -v python3 >/dev/null || die "python3 bulunamadı → $(pkg_hint python3 python3 python)"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "Python 3.10 veya üstü gerekli (mevcut: $(python3 -V 2>&1))."
python3 -c 'import venv, ensurepip' 2>/dev/null \
    || die "Python venv modülü eksik → $(pkg_hint python3-venv python3 python)"

# --- Kaynak kodu indir / güncelle -------------------------------------------
mkdir -p "$APP_HOME"
if [[ -d "$APP_HOME/app/.git" ]]; then
    info "Güncelleniyor: $APP_HOME/app"
    git -C "$APP_HOME/app" fetch --depth 1 origin "$BRANCH" -q
    git -C "$APP_HOME/app" reset --hard "origin/$BRANCH" -q
else
    info "İndiriliyor: https://github.com/$REPO"
    rm -rf "$APP_HOME/app"
    git clone --depth 1 --branch "$BRANCH" -q "https://github.com/$REPO.git" "$APP_HOME/app"
fi

# --- Sanal ortam + PySide6 ---------------------------------------------------
if [[ ! -x "$APP_HOME/venv/bin/python" ]]; then
    info "Sanal ortam oluşturuluyor…"
    # Dağıtımın PySide6 paketi (varsa) yeniden indirilmesin diye sistem paketleri görünür.
    python3 -m venv --system-site-packages "$APP_HOME/venv"
fi
PY="$APP_HOME/venv/bin/python"
if "$PY" -c 'import PySide6' 2>/dev/null; then
    ok "PySide6 mevcut ($("$PY" -c 'import PySide6; print(PySide6.__version__)'))"
else
    info "PySide6 kuruluyor (~100 MB, bir kez)…"
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install --quiet -r "$APP_HOME/app/requirements.txt"
fi
if ! QT_QPA_PLATFORM=offscreen "$PY" -c 'from PySide6.QtWidgets import QApplication; QApplication([])' 2>/dev/null; then
    warn "Qt başlatılamadı; X11 için eksik kütüphane olabilir → $(pkg_hint libxcb-cursor0 xcb-util-cursor xcb-util-cursor)"
fi

# --- Komut ve menü kısayolu --------------------------------------------------
mkdir -p "$(dirname "$BIN")" "$(dirname "$DESKTOP")"
cat > "$BIN" <<EOF
#!/usr/bin/env bash
exec "$PY" "$APP_HOME/app/launcher.py" "\$@"
EOF
chmod +x "$BIN" "$APP_HOME/app/scripts/"*.sh

cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Custom Launcher
Comment=Oyunlar, araçlar, sunucular ve scriptler için başlatıcı
Exec=$BIN
Icon=$APP_HOME/app/assets/icons/app.svg
Terminal=false
Categories=Utility;
StartupWMClass=custom-launcher
EOF
command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$DESKTOP")" 2>/dev/null || true

# İlk çalıştırma: ~/.config/custom-launcher içine örnek yapılandırmayı kopyalar
"$BIN" --check >/dev/null 2>&1 || true

echo
ok "Custom Launcher kuruldu."
echo "   Başlat      : uygulama menüsü → Custom Launcher   veya   custom-launcher"
echo "   Yapılandırma: $("$BIN" --where 2>/dev/null)/config/apps.json"
echo "   Güncelle    : aynı kurulum komutunu tekrar çalıştırın"
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) warn "~/.local/bin PATH'te değil. Terminalden çalıştırmak için ~/.bashrc veya ~/.zshrc'ye ekleyin:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
