"""Bilgisayarda ikinci bir işletim sistemi (dual-boot) olup olmadığını otomatik algılar.

Yönetici izni GEREKTİRMEZ; yalnızca okuma yapar. Sırayla şu ipuçlarına bakılır:

Linux  : 1) `efibootmgr` önyükleme kayıtlarında "Windows Boot Manager"
         2) EFI bölümünde `EFI/Microsoft/Boot/bootmgfw.efi`
         3) `lsblk` ile NTFS / BitLocker bölümü ya da Microsoft tür GUID'li bölüm
Windows: 1) `Get-Partition` ile Linux bölüm tür GUID'leri (dosya sistemi, swap, LVM, root…)
         2) Başka bir diskte/bölümde Linux EFI klasörü (ubuntu, fedora…) — yalnızca harf
            atanmış bölümler okunabildiği için zayıf ipucu

Hiçbir yöntem çalışmazsa sonuç `None` (bilinmiyor) olur; arayüz bu durumda düğmeyi gösterir.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .bootswitch import DEFAULT_LINUX_PATTERN, DEFAULT_WINDOWS_PATTERN, parse_efibootmgr

MODES = ("auto", "on", "off")

# GPT bölüm tür GUID'leri (küçük harf)
LINUX_PART_TYPES = {
    "0fc63daf-8483-4772-8e79-3d69d8477de4",  # Linux dosya sistemi
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f",  # Linux swap
    "e6d6d379-f507-44c2-a23c-238f2a3df928",  # Linux LVM
    "a19d880f-05fc-4d3b-a006-743f0f84911e",  # Linux RAID
    "4f68bce3-e8cd-4db1-96e7-fbcaf984b709",  # Linux root (x86-64)
    "933ac7e1-2eb4-4f13-b844-0e14e2aef915",  # Linux /home
    "bc13c2ff-59e6-4262-a352-b275fd6f7172",  # Linux /boot (XBOOTLDR)
    "ca7d7ccb-63ed-4c53-861c-1742536059cc",  # LUKS
}
WINDOWS_PART_TYPES = {
    "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",  # Microsoft basic data
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",  # Microsoft reserved (MSR)
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",  # Windows recovery
}
# MBR bölüm türleri
LINUX_MBR_TYPES = {"0x83", "0x82", "0x8e", "83", "82", "8e"}

_ESP_DIRS = ("/boot/efi", "/efi", "/boot")


@dataclass
class DualBootInfo:
    detected: bool | None   # True: var, False: yok, None: anlaşılamadı
    other_os: str           # "windows" | "linux"
    reason: str = ""        # hangi ipucuyla bulunduğu (günlük/ayar ekranı için)


# --------------------------------------------------------------------------- #
# Saf ayrıştırıcılar (test edilebilir)
# --------------------------------------------------------------------------- #
def efibootmgr_has(text: str, pattern: str) -> str | None:
    """efibootmgr çıktısında, şu an açılan kayıt dışında desene uyan kaydın adını döndürür."""
    current, entries = parse_efibootmgr(text)
    rx = re.compile(pattern, re.I)
    for e in entries:
        if e.entry_id != current and rx.search(e.label):
            return e.label
    return None


def lsblk_windows_hint(text: str) -> str | None:
    """`lsblk -J -o NAME,FSTYPE,PARTTYPE,RM,HOTPLUG` çıktısında Windows bölümü arar."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return None

    def walk(nodes, parent_removable=False):
        for n in nodes or []:
            if parent_removable:
                n = {**n, "rm": True}
            yield n
            yield from walk(n.get("children"), removable(n))

    def removable(n) -> bool:
        return any(str(n.get(k)).lower() in ("1", "true") for k in ("rm", "hotplug"))

    for n in walk(data.get("blockdevices")):
        if removable(n):  # NTFS biçimli USB bellek/harici disk dual-boot sayılmaz
            continue
        fstype = (n.get("fstype") or "").lower()
        ptype = (n.get("parttype") or "").lower()
        if fstype in ("ntfs", "bitlocker"):
            return f"{n.get('name')}: {fstype}"
        if ptype in WINDOWS_PART_TYPES - {"ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"}:
            # "basic data" exFAT/FAT USB bellekler için de kullanılır; MSR / kurtarma kesin ipucu
            return f"{n.get('name')}: {ptype}"
    return None


def partitions_linux_hint(text: str) -> str | None:
    """PowerShell `Get-Partition | Select GptType,MbrType,DiskNumber,PartitionNumber` JSON çıktısı."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return None
    if isinstance(data, dict):
        data = [data]
    for p in data or []:
        gpt = str(p.get("GptType") or "").strip("{}").lower()
        mbr = p.get("MbrType")
        mbr = hex(mbr) if isinstance(mbr, int) else str(mbr or "").lower()
        if gpt in LINUX_PART_TYPES or (mbr and mbr in LINUX_MBR_TYPES):
            return f"Disk {p.get('DiskNumber')} / {p.get('PartitionNumber')}: {gpt or mbr}"
    return None


# --------------------------------------------------------------------------- #
# Algılama
# --------------------------------------------------------------------------- #
def _run(cmd: list[str], timeout: float = 5.0) -> str | None:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return cp.stdout if cp.returncode == 0 else None


def _detect_on_linux() -> DualBootInfo:
    tried = False
    if shutil.which("efibootmgr"):
        out = _run(["efibootmgr"])
        if out is not None:
            tried = True
            hit = efibootmgr_has(out, DEFAULT_WINDOWS_PATTERN)
            if hit:
                return DualBootInfo(True, "windows", f"efibootmgr: {hit}")
    for esp in _ESP_DIRS:
        base = Path(esp) / "EFI"
        try:
            if base.is_dir():
                tried = True
                for d in base.iterdir():
                    if d.name.lower() == "microsoft" and any(
                            p.name.lower() == "bootmgfw.efi" for p in (d / "Boot").glob("*")):
                        return DualBootInfo(True, "windows", f"{d}/Boot/bootmgfw.efi")
        except OSError:
            continue
    if shutil.which("lsblk"):
        out = _run(["lsblk", "-J", "-o", "NAME,FSTYPE,PARTTYPE,RM,HOTPLUG"])
        if out is not None:
            tried = True
            hit = lsblk_windows_hint(out)
            if hit:
                return DualBootInfo(True, "windows", f"lsblk: {hit}")
    return DualBootInfo(False if tried else None, "windows")


def _detect_on_windows() -> DualBootInfo:
    tried = False
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if ps:
        out = _run([ps, "-NoProfile", "-NonInteractive", "-Command",
                    "Get-Partition | Select-Object DiskNumber,PartitionNumber,GptType,MbrType "
                    "| ConvertTo-Json -Compress"], timeout=10)
        if out is not None:
            tried = True
            hit = partitions_linux_hint(out)
            if hit:
                return DualBootInfo(True, "linux", f"Get-Partition: {hit}")
    rx = re.compile(DEFAULT_LINUX_PATTERN, re.I)
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        efi = Path(f"{letter}:/EFI")
        try:
            if efi.is_dir():
                for d in efi.iterdir():
                    if d.is_dir() and d.name.lower() not in ("boot", "microsoft") and rx.search(d.name):
                        return DualBootInfo(True, "linux", str(d))
        except OSError:
            continue
    return DualBootInfo(False if tried else None, "linux")


def detect(os_name: str) -> DualBootInfo:
    """Ağır olabilir (alt süreç çalıştırır); arayüzde arka plan thread'inde çağrılmalı."""
    if os_name == "macos":
        # Boot Camp geçişi launcher'dan yapılmaz (⏻ düğmesi macOS'te her zaman gizli)
        return DualBootInfo(False, "windows", "macos")
    if os.environ.get("FLATPAK_ID"):
        # Kum havuzunda diskler/EFI görünmez; yanlış "yok" dememek için bilinmiyor
        return DualBootInfo(None, "windows" if os_name == "linux" else "linux", "flatpak")
    try:
        return _detect_on_windows() if os_name == "windows" else _detect_on_linux()
    except Exception as exc:  # algılama hiçbir zaman uygulamayı düşürmemeli
        return DualBootInfo(None, "windows" if os_name == "linux" else "linux", repr(exc))


def resolve(mode: str, info: DualBootInfo | None, os_name: str = "") -> bool:
    """Ayar + algılama sonucuna göre ⏻ düğmesinin gösterilip gösterilmeyeceği."""
    if os_name == "macos":
        return False  # yeniden başlatma komutları yalnızca Linux (efibootmgr) ve Windows (bcdedit) için
    if mode == "on":
        return True
    if mode == "off":
        return False
    return info is None or info.detected is not False
