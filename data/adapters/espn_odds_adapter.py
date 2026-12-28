"""ESPN 公開英超盤口 Adapter（完全免費、免 API Key、網域為 site.api.espn.com）。

特點：
- 使用 ESPN 公開 scoreboard JSON（`https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard`）
- 內含開盤（`open`）與即時／最新（`close`）美式賠率，涵蓋主客和（`moneyline`）、讓球（`pointSpread`）、大小球（`total`），
  本 adapter 會自動換算為歐洲小數賠率（decimal odds）。
- 網域唔含 `odds` 字眼，不易被公司／機構防火牆誤擋，而且免費無額度限制。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from utils.team_names import canonical_team

from .base import ODDS_COLUMNS, AdapterError, OddsAdapter, ensure_columns

ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard"
_HEADERS = {"User-Agent": "EPL-Odds-Review-Dashboard/1.0"}


def american_to_decimal(raw) -> float | None:
    """將美式賠率（如 '+150', '-120', 'EVEN'）轉為小數賠率。"""
    if raw is None:
        return None
    s = str(raw).strip().upper()
    if not s:
        return None
    if s in ("EVEN", "EV", "PK"):
        return 2.0
    try:
        val = float(s)
    except ValueError:
        return None
    if val >= 100:
        return round(1.0 + val / 100.0, 4)
    if val <= -100:
        return round(1.0 + 100.0 / abs(val), 4)
    return None


def parse_line(raw) -> float | None:
    """解析讓球或大小球線（如 '-0.5', '+0.5', 'o2.5', 'u2.5', 'PK'）。"""
    if raw is None:
        return None
    s = str(raw).strip().upper()
    if not s:
        return None
    if s in ("PK", "EVEN", "EV"):
        return 0.0
    s = s.lstrip("OU")
    try:
        return float(s)
    except ValueError:
        return None


class EspnOddsAdapter(OddsAdapter):
    name = "espn-public"

    def __init__(self, league: str = "eng.1", days_ahead: int = 7, timeout: int = 12):
        self.league = league
        self.days_ahead = int(days_ahead)
        self.timeout = timeout
        self._events_cache: list[dict] | None = None

    def _fetch_events(self) -> list[dict]:
        today = datetime.now(timezone.utc).date()
        url = ESPN_SCOREBOARD.format(league=self.league)
        events: list[dict] = []
        seen: set[str] = set()
        errors = 0
        for offset in range(self.days_ahead):
            d = (today + timedelta(days=offset)).strftime("%Y%m%d")
            try:
                resp = requests.get(url, params={"dates": d}, headers=_HEADERS, timeout=self.timeout)
            except requests.RequestException as exc:
                raise AdapterError(f"ESPN API 連線失敗：{exc}") from exc
            if not resp.ok:
                errors += 1
                continue
            for ev in resp.json().get("events", []):
                eid = str(ev.get("id") or "")
                if eid and eid not in seen:
                    seen.add(eid)
                    events.append(ev)
        if not events and errors == self.days_ahead:
            raise AdapterError("ESPN API 無法取得賽事資料")
        return events

    @staticmethod
    def _extract_rows(events: list[dict], stage: str) -> pd.DataFrame:
        """stage: 'open' 或 'close'（若 close 缺漏會退回 open，反之亦然）。"""
        fallback = "open" if stage == "close" else "close"
        rows: list[dict] = []
        for ev in events:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            competitors = {c.get("homeAway"): (c.get("team") or {}).get("displayName", "")
                           for c in comp.get("competitors", [])}
            home = canonical_team(competitors.get("home"))
            away = canonical_team(competitors.get("away"))
            if not home or not away:
                continue
            ko = pd.to_datetime(ev.get("date"), utc=True, errors="coerce")
            if pd.isna(ko):
                continue

            odds_list = [o for o in (comp.get("odds") or []) if isinstance(o, dict)]
            if not odds_list:
                continue

            base = {
                "match_id": f"espn-{ev.get('id')}",
                "commence_time": ko,
                "home_team": home,
                "away_team": away,
            }

            for od in odds_list:
                provider = str((od.get("provider") or {}).get("name") or "espn").lower().replace(" ", "_")

                def pick(block: dict | None) -> dict:
                    if not isinstance(block, dict):
                        return {}
                    return block.get(stage) or block.get(fallback) or {}

                # 1X2 主客和
                ml = od.get("moneyline") or {}
                for side in ("home", "draw", "away"):
                    price = american_to_decimal(pick(ml.get(side)).get("odds"))
                    if price:
                        rows.append({**base, "bookmaker": provider, "market": "h2h",
                                     "selection": side, "line": None, "price": price})

                # 讓球 Point Spread
                ps = od.get("pointSpread") or {}
                for side in ("home", "away"):
                    slot = pick(ps.get(side))
                    price = american_to_decimal(slot.get("odds"))
                    line = parse_line(slot.get("line"))
                    if price and line is not None:
                        rows.append({**base, "bookmaker": provider, "market": "spreads",
                                     "selection": side, "line": line, "price": price})

                # 大小球 Total
                tot = od.get("total") or {}
                for side in ("over", "under"):
                    slot = pick(tot.get(side))
                    price = american_to_decimal(slot.get("odds"))
                    line = parse_line(slot.get("line"))
                    if line is None and od.get("overUnder") is not None:
                        line = parse_line(od.get("overUnder"))
                    if price and line is not None:
                        rows.append({**base, "bookmaker": provider, "market": "totals",
                                     "selection": side, "line": line, "price": price})

        return ensure_columns(pd.DataFrame(rows) if rows else None, ODDS_COLUMNS)

    def fetch_opening_odds(self) -> pd.DataFrame:
        self._events_cache = self._fetch_events()
        return self._extract_rows(self._events_cache, stage="open")

    def fetch_odds(self) -> pd.DataFrame:
        events = self._events_cache if self._events_cache is not None else self._fetch_events()
        self._events_cache = None
        return self._extract_rows(events, stage="close")
