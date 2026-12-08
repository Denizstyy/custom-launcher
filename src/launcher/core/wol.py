"""Wake-on-LAN: yerel ağdaki kapalı / uykudaki bir bilgisayarı "sihirli paket" göndererek uyandırır.

Kart türü "wol":  {"type": "wol", "target": "AA:BB:CC:DD:EE:FF", "broadcast": "192.168.1.255"}
(broadcast isteğe bağlı; boşsa 255.255.255.255 ve bu bilgisayarın ağlarının yayın adresleri kullanılır.)

Not: Bir bilgisayar kendi kendini uyandıramaz; paket açık olan başka bir cihazdan gider (launcher'ın açık
olduğu başka bir bilgisayar, telefonda bir Wake-on-LAN uygulaması ya da modem).
"""

from __future__ import annotations

import re
import socket
from dataclasses import dataclass

PORTS = (9, 7)
_HEX = re.compile(r"[0-9A-Fa-f]")


def normalize_mac(text: str) -> str:
    """'aa-bb-cc-dd-ee-ff', 'aabb.ccdd.eeff', 'AABBCCDDEEFF' → 'AA:BB:CC:DD:EE:FF'. Geçersizse ValueError."""
    digits = re.sub(r"[\s:\-.]", "", text or "")
    if len(digits) != 12 or not all(_HEX.fullmatch(c) for c in digits):
        raise ValueError(f"Geçersiz MAC adresi: {text!r}")
    if digits.upper() in ("000000000000", "FFFFFFFFFFFF"):
        raise ValueError(f"Geçersiz MAC adresi: {text!r}")
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).upper()


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(normalize_mac(mac).replace(":", ""))
    return b"\xff" * 6 + raw * 16


@dataclass
class Interface:
    name: str
    mac: str
    ipv4: str | None
    broadcast: str | None


def interfaces() -> list[Interface]:
    """Bu bilgisayarın ağ arayüzleri (psutil varsa). Geri döngü ve sanal arayüzler hariç."""
    try:
        import psutil
    except ImportError:
        return []
    link = getattr(psutil, "AF_LINK", None)
    out = []
    for name, addrs in psutil.net_if_addrs().items():
        if name.startswith(("lo", "docker", "veth", "br-", "virbr", "vmnet", "utun", "awdl", "llw", "bridge")):
            continue
        mac = next((a.address for a in addrs if a.family == link), None)
        v4 = next((a for a in addrs if a.family == socket.AF_INET), None)
        try:
            mac = normalize_mac(mac or "")
        except ValueError:
            continue
        out.append(Interface(name, mac, v4.address if v4 else None, getattr(v4, "broadcast", None) if v4 else None))
    return out


def this_computer(lan_ip: str | None = None) -> Interface | None:
    """Yerel ağa çıkan arayüz (MAC'i uyandırmak için gerekir)."""
    ifaces = interfaces()
    if lan_ip:
        hit = next((i for i in ifaces if i.ipv4 == lan_ip), None)
        if hit:
            return hit
    return next((i for i in ifaces if i.ipv4 and not i.ipv4.startswith("169.254.")), None)


def broadcast_addresses(explicit: str | None = None) -> list[str]:
    if explicit:
        return [explicit]
    addrs = ["255.255.255.255"]
    for i in interfaces():
        if i.broadcast and i.broadcast not in addrs:
            addrs.append(i.broadcast)
    return addrs


def send(mac: str, broadcast: str | None = None) -> list[str]:
    """Sihirli paketi gönderir; gönderilen adresleri döndürür. Hiçbirine gönderilemezse OSError."""
    packet = magic_packet(mac)
    sent, last_err = [], None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for addr in broadcast_addresses(broadcast):
            for port in PORTS:
                try:
                    s.sendto(packet, (addr, port))
                    sent.append(f"{addr}:{port}")
                except OSError as exc:
                    last_err = exc
    if not sent:
        raise last_err or OSError("gönderilemedi")
    return sent
