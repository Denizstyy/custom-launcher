"""🗂 Akıllı koleksiyonlar: kurala göre kendiliğinden güncellenen kart listeleri (Qt'den bağımsız).

Kural alanları (hepsi isteğe bağlı, hepsi birlikte sağlanmalı):
    category          "Oyun"
    tags_all          ["vr", "co-op"]       hepsi olmalı
    tags_any          ["rpg", "strateji"]   en az biri
    favorite          true
    vr                true
    played_within     7                     son N günde oynanan
    not_played_for    30                    N gündür oynanmayan (hiç oynanmamış olanlar dahil)
    never_played      true
    min_hours         10                    toplam süresi en az N saat
    top               10                    (en çok oynanan N kart — diğer kurallardan sonra)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

BUILTIN = (
    {"id": "recent", "name": ("Son 7 günde oynananlar", "Played in the last 7 days"), "icon": "🕒",
     "rule": {"played_within": 7}},
    {"id": "forgotten", "name": ("Unutulanlar (30+ gün)", "Forgotten (30+ days)"), "icon": "🕸",
     "rule": {"category": "Oyun", "not_played_for": 30}},
    {"id": "never", "name": ("Hiç oynanmamış oyunlar", "Never played games"), "icon": "🆕",
     "rule": {"category": "Oyun", "never_played": True}},
    {"id": "top10", "name": ("En çok oynanan 10", "Top 10 most played"), "icon": "🏆",
     "rule": {"min_hours": 0.01, "top": 10}},
)


@dataclass
class Collection:
    id: str
    name: str
    icon: str = "🗂"
    rule: dict[str, Any] = field(default_factory=dict)
    builtin: bool = False


def builtin(lang: str) -> list[Collection]:
    i = 0 if lang == "tr" else 1
    return [Collection(b["id"], b["name"][i], b["icon"], dict(b["rule"]), True) for b in BUILTIN]


def from_settings(raw: list) -> list[Collection]:
    out = []
    for n, c in enumerate(raw or []):
        if isinstance(c, dict) and c.get("name") and isinstance(c.get("rule", {}), dict):
            out.append(Collection(str(c.get("id") or f"c{n}"), str(c["name"]), str(c.get("icon") or "🗂"), dict(c.get("rule") or {})))
    return out


def matches(item, rule: dict, last_run: datetime | None, hours: float, now: datetime) -> bool:
    tags = {t.casefold() for t in item.tags}
    if rule.get("category") and item.category != rule["category"]:
        return False
    if any(t.casefold() not in tags for t in rule.get("tags_all") or []):
        return False
    if rule.get("tags_any") and not any(t.casefold() in tags for t in rule["tags_any"]):
        return False
    if rule.get("favorite") and not item.favorite:
        return False
    if rule.get("vr") and not item.is_vr:
        return False
    if rule.get("never_played") and (last_run is not None or hours > 0):
        return False
    if rule.get("played_within") is not None:
        if last_run is None or now - last_run > timedelta(days=float(rule["played_within"])):
            return False
    if rule.get("not_played_for") is not None:
        if last_run is not None and now - last_run < timedelta(days=float(rule["not_played_for"])):
            return False
    if rule.get("min_hours") is not None and hours < float(rule["min_hours"]):
        return False
    return True


def evaluate(items, rule: dict, info: dict[str, tuple[datetime | None, float]], now: datetime | None = None) -> list[str]:
    """Kurala uyan öğe kimlikleri. info: öğe → (son çalışma, toplam saat)."""
    now = now or datetime.now()
    hits = [it for it in items if matches(it, rule, *info.get(it.id, (None, 0.0)), now)]
    if rule.get("top"):
        hits.sort(key=lambda it: -info.get(it.id, (None, 0.0))[1])
        hits = hits[: int(rule["top"])]
    return [it.id for it in hits]
