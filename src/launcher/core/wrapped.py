"""🎁 Yıllık özet: "bu yıl en çok neyi oynadın" — geçmişten hesaplanır (Qt'den bağımsız)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Wrapped:
    year: str
    total_s: float = 0.0
    sessions: int = 0
    days: int = 0
    top: list[tuple[str, float, int]] = field(default_factory=list)   # (ad, saniye, açılış)
    games_played: int = 0
    longest_streak: int = 0
    busiest_month: str | None = None                                  # "01".."12"

    @property
    def hours(self) -> float:
        return self.total_s / 3600


def _streak(days: list[str], year: str) -> int:
    parsed = sorted({date.fromisoformat(f"{year}-{d}") for d in days if len(d) == 5})
    best = cur = 0
    prev = None
    for d in parsed:
        cur = cur + 1 if prev is not None and (d - prev).days == 1 else 1
        best = max(best, cur)
        prev = d
    return best


def build(year: str, seconds: dict[str, float], runs: dict[str, int], days: list[str],
          names: dict[str, str], only: set[str] | None = None, limit: int = 5) -> Wrapped:
    """names: öğe kimliği → görünen ad (silinmiş öğeler kimlikleriyle gösterilir).
    only: verilirse yalnızca bu öğeler (ör. oyunlar) sayılır."""
    keys = set(seconds) | set(runs)
    if only is not None:
        keys &= only
    w = Wrapped(year)
    w.total_s = sum(seconds.get(k, 0.0) for k in keys)
    w.sessions = sum(runs.get(k, 0) for k in keys)
    w.days = len(set(days))
    w.games_played = sum(1 for k in keys if seconds.get(k, 0) >= 60 or runs.get(k, 0))
    ranked = sorted(keys, key=lambda k: (-seconds.get(k, 0.0), -runs.get(k, 0), names.get(k, k).casefold()))
    w.top = [(names.get(k, k), seconds.get(k, 0.0), runs.get(k, 0)) for k in ranked[:limit]
             if seconds.get(k, 0) > 0 or runs.get(k, 0)]
    w.longest_streak = _streak(days, year)
    months: dict[str, int] = {}
    for d in days:
        months[d[:2]] = months.get(d[:2], 0) + 1
    if months:
        w.busiest_month = max(sorted(months), key=lambda m: months[m])
    return w
