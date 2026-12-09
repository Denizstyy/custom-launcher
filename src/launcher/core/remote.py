"""📱 Telefondan kumanda: aynı ağdaki telefonun tarayıcısından kartları görüp başlatma / durdurma.

Qt'den bağımsız küçük bir HTTP sunucusu (standart kütüphane). Güvenlik:
- Kapalı gelir (settings.json → "remote_enabled"). Açıkken yerel ağdan erişilir.
- Her API isteği rastgele bir anahtar ister (QR kodla telefona geçer; adresin # kısmında durur,
  böylece sunucu günlüklerine / yönlendiricilere gitmez). Anahtar sabit zamanlı karşılaştırılır.
- Yanlış anahtarla çok deneme yapan adres bir süre engellenir.
- Sayfanın kendisi (HTML/CSS) gizli bilgi içermez; anahtar olmadan yalnızca boş arayüz görünür.
"""

from __future__ import annotations

import collections
import hmac
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

DEFAULT_PORT = 47800
MAX_FAILS = 20            # bu kadar yanlış anahtardan sonra
LOCK_SECONDS = 600        # 10 dk engelle
ACTIONS = ("start", "stop")
MAX_EVENTS = 50

_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
}


# --------------------------------------------------------------------------- #
# Anahtar ve adres
# --------------------------------------------------------------------------- #
def new_token() -> str:
    return secrets.token_urlsafe(16)


def load_token(data_dir: Path) -> str:
    path = data_dir / "remote.json"
    try:
        token = json.loads(path.read_text(encoding="utf-8")).get("token")
        if isinstance(token, str) and len(token) >= 16:
            return token
    except (OSError, ValueError, AttributeError):
        pass
    return save_token(data_dir, new_token())


def save_token(data_dir: Path, token: str) -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "remote.json"
    path.write_text(json.dumps({"token": token}), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return token


def lan_ip() -> str:
    """Bu bilgisayarın yerel ağ adresi (paket göndermeden, yönlendirme tablosundan)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def pairing_url(ip: str, port: int, token: str) -> str:
    return f"http://{ip}:{port}/#t={token}"


# --------------------------------------------------------------------------- #
# Sunucu
# --------------------------------------------------------------------------- #
class RemoteServer:
    """provider() → kart listesi (thread güvenli anlık görüntü); action(id, 'start'|'stop') → hata | None.

    pc(eylem) → hata | None: ses / kilit / uyku / kapatma (verilmezse kapalı).
    screen() → JPEG baytları | None: ekran görüntüsü (verilmezse kapalı).
    push_event(): telefona gidecek bildirimler (telefon /api/events ile yoklar).
    """

    def __init__(self, port: int, token: str, static_dir: Path,
                 provider: Callable[[], list[dict]], action: Callable[[str, str], str | None],
                 host: str = "0.0.0.0", pc: Callable[[str], str | None] | None = None,
                 screen: Callable[[], bytes | None] | None = None,
                 groups: Callable[[], list[dict]] | None = None,
                 group_action: Callable[[str, str], str | None] | None = None,
                 stream: Callable[[], str | None] | None = None):
        self.port, self.token, self.static_dir = port, token, static_dir
        self.provider, self.action, self.host = provider, action, host
        self.pc, self.screen = pc, screen
        self.groups, self.group_action, self.stream = groups, group_action, stream
        self._events: collections.deque[dict] = collections.deque(maxlen=MAX_EVENTS)
        self._seq = 0
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # --- yaşam döngüsü ---
    def start(self) -> None:
        server = self

        class Handler(_Handler):
            srv = server

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True, name="remote-http")
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    # --- bildirimler ---
    def push_event(self, title: str, text: str, kind: str = "info") -> int:
        with self._lock:
            self._seq += 1
            self._events.append({"seq": self._seq, "title": str(title)[:120], "text": str(text)[:500],
                                 "kind": kind, "t": int(time.time())})
            return self._seq

    def events_since(self, since: int) -> tuple[list[dict], int]:
        with self._lock:
            return [e for e in self._events if e["seq"] > since], self._seq

    # --- güvenlik ---
    def locked(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            fails = [t for t in self._fails.get(ip, []) if now - t < LOCK_SECONDS]
            self._fails[ip] = fails
            return len(fails) >= MAX_FAILS

    def check_token(self, ip: str, given: str | None) -> bool:
        ok = bool(given) and hmac.compare_digest(given.encode(), self.token.encode())
        if not ok:
            with self._lock:
                self._fails.setdefault(ip, []).append(time.monotonic())
        return ok


class _Handler(BaseHTTPRequestHandler):
    srv: RemoteServer
    server_version = "CustomLauncherRemote"
    sys_version = ""

    def log_message(self, *args) -> None:  # günlüğe adres/anahtar yazılmasın
        pass

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        ip = self.client_address[0]
        if self.srv.locked(ip):
            self._json(429, {"error": "too_many_attempts"})
            return False
        if not self.srv.check_token(ip, self.headers.get("X-Token")):
            self._json(401, {"error": "bad_token"})
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802 — http.server adlandırması
        path = self.path.split("?", 1)[0]
        if path in _STATIC:
            name, ctype = _STATIC[path]
            try:
                body = (self.srv.static_dir / name).read_bytes()
            except OSError:
                self._json(404, {"error": "missing"})
                return
            self._send(200, body, ctype, "no-cache")
        elif path == "/icon.png":
            try:
                body = (self.srv.static_dir.parent / "icons" / "app.png").read_bytes()
            except OSError:
                self._json(404, {"error": "missing"})
                return
            self._send(200, body, "image/png", "max-age=86400")
        elif path == "/api/items":
            if self._authorized():
                _ev, seq = self.srv.events_since(0)
                self._json(200, {"items": self.srv.provider(), "pc": self.srv.pc is not None,
                                 "screen": self.srv.screen is not None, "seq": seq,
                                 "groups": self.srv.groups() if self.srv.groups else [],
                                 "stream": self.srv.stream is not None})
        elif path == "/api/events":
            if self._authorized():
                try:
                    since = int(self.path.partition("since=")[2].split("&")[0] or 0)
                except ValueError:
                    since = 0
                events, seq = self.srv.events_since(since)
                self._json(200, {"events": events, "seq": seq})
        elif path == "/api/screen":
            if not self._authorized():
                return
            if self.srv.screen is None:
                self._json(403, {"error": "disabled"})
                return
            img = self.srv.screen()
            if not img:
                self._json(503, {"error": "unavailable"})
                return
            self._send(200, img, "image/jpeg")
        else:
            self._json(404, {"error": "not_found"})

    do_HEAD = do_GET

    def _body(self) -> dict:
        length = min(int(self.headers.get("Content-Length") or 0), 4096)
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("object expected")
        return data

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/api/action", "/api/pc", "/api/group", "/api/stream"):
            self._json(404, {"error": "not_found"})
            return
        if not self._authorized():
            return
        if path == "/api/stream":
            if self.srv.stream is None:
                self._json(403, {"error": "disabled"})
                return
            err = self.srv.stream()
            self._json(200 if err is None else 409, {"ok": err is None, "error": err})
            return
        if path == "/api/group":
            try:
                data = self._body()
                gid, verb = str(data["id"]), str(data["action"])
            except (ValueError, KeyError, TypeError):
                self._json(400, {"error": "bad_request"})
                return
            if verb not in ACTIONS:
                self._json(400, {"error": "bad_action"})
                return
            known = self.srv.groups() if self.srv.groups else []
            if self.srv.group_action is None or not any(g.get("id") == gid for g in known):
                self._json(404, {"error": "unknown_group"})
                return
            err = self.srv.group_action(gid, verb)
            self._json(200 if err is None else 409, {"ok": err is None, "error": err})
            return
        if path == "/api/pc":
            from .pcctl import ACTIONS as PC_ACTIONS

            try:
                verb = str(self._body()["action"])
            except (ValueError, KeyError, TypeError):
                self._json(400, {"error": "bad_request"})
                return
            if self.srv.pc is None:
                self._json(403, {"error": "disabled"})
                return
            if verb not in PC_ACTIONS:
                self._json(400, {"error": "bad_action"})
                return
            err = self.srv.pc(verb)
            self._json(200 if err is None else 409, {"ok": err is None, "error": err})
            return
        try:
            data = self._body()
            item_id, verb = str(data["id"]), str(data["action"])
        except (ValueError, KeyError, TypeError):
            self._json(400, {"error": "bad_request"})
            return
        if verb not in ACTIONS:
            self._json(400, {"error": "bad_action"})
            return
        if not any(it.get("id") == item_id for it in self.srv.provider()):
            self._json(404, {"error": "unknown_item"})
            return
        err = self.srv.action(item_id, verb)
        self._json(200 if err is None else 409, {"ok": err is None, "error": err})
