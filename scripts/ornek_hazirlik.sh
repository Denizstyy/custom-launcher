#!/usr/bin/env bash
# Örnek hazırlık betiği / Example preparation script: sistem durumunu raporlar.
# Launcher şu ortam değişkenlerini sağlar / The launcher provides:
#   LAUNCHER_ITEM_ID, LAUNCHER_OS, LAUNCHER_LANG (+ profildeki env / profile env)
set -euo pipefail

if [[ "${LAUNCHER_LANG:-tr}" == "en" ]]; then
    T_TITLE="System Report"; T_ITEM="Item"; T_DATE="Date"; T_DISK="Disk usage"
    T_MEM="Memory"; T_DRIVES="Mounted NTFS / USB drives"; T_NONE="(none)"
else
    T_TITLE="Sistem Raporu"; T_ITEM="Öğe"; T_DATE="Tarih"; T_DISK="Disk kullanımı"
    T_MEM="Bellek"; T_DRIVES="Bağlı NTFS / USB sürücüler"; T_NONE="(yok)"
fi

echo "=== ${RAPOR_BASLIK:-$T_TITLE} ==="
echo "$T_ITEM: ${LAUNCHER_ITEM_ID:-?}  |  OS: ${LAUNCHER_OS:-?}  |  $T_DATE: $(date '+%Y-%m-%d %H:%M')"
echo
echo "--- $T_DISK ---"
df -h --output=target,size,used,avail,pcent -x tmpfs -x devtmpfs -x squashfs -x efivarfs 2>/dev/null || df -h
echo
echo "--- $T_MEM ---"
if command -v free >/dev/null; then
    free -h
else  # macOS
    vm_stat | head -6
fi
echo
echo "--- $T_DRIVES ---"
if command -v findmnt >/dev/null; then
    findmnt -rn -t ntfs,ntfs3,fuseblk,vfat,exfat -o TARGET,FSTYPE,OPTIONS | sed 's/^/  /' || echo "  $T_NONE"
else  # macOS: /Volumes altındaki NTFS / FAT / exFAT birimleri
    mount | grep -E '\((ntfs|msdos|exfat)' | sed 's/^/  /' || echo "  $T_NONE"
fi
