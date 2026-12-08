#!/usr/bin/env bash
# winget-pkgs'e yeni paket PR'ı açar. ÇALIŞTIRMADAN ÖNCE: bu, GitHub hesabınızda
# microsoft/winget-pkgs'in bir fork'unu oluşturur ve herkese açık bir PR açar.
#   bash packaging/winget/submit.sh 1.10.0
set -euo pipefail
VER="${1:?sürüm, ör. 1.10.0}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/manifests/d/Denizsty/CustomLauncher/$VER"
[[ -d "$SRC" ]] || { echo "Yok: $SRC" >&2; exit 1; }
WORK="$(mktemp -d)"
gh repo fork microsoft/winget-pkgs --clone=false >/dev/null 2>&1 || true
ME="$(gh api user --jq .login)"
git clone --depth 1 --filter=blob:none --sparse "https://github.com/$ME/winget-pkgs.git" "$WORK/winget-pkgs"
cd "$WORK/winget-pkgs"
git remote add upstream https://github.com/microsoft/winget-pkgs.git
git fetch --depth 1 upstream master
git checkout -b "Denizsty.CustomLauncher-$VER" upstream/master
git sparse-checkout set "manifests/d/Denizsty"
mkdir -p "manifests/d/Denizsty/CustomLauncher/$VER"
cp "$SRC"/*.yaml "manifests/d/Denizsty/CustomLauncher/$VER/"
git add manifests/d/Denizsty
git commit -m "New package: Denizsty.CustomLauncher version $VER"
git push -u origin HEAD
gh pr create -R microsoft/winget-pkgs --head "$ME:Denizsty.CustomLauncher-$VER" \
  --title "New package: Denizsty.CustomLauncher version $VER" --body-file "$HERE/PR.md"
