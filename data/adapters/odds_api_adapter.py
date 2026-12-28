"""The Odds API adapter（https://the-odds-api.com，v4）。

* 主要 endpoint：GET /v4/sports/{sport}/odds
  markets=h2h,spreads,totals；oddsFormat=decimal
* 額外玩法（BTTS / 單隊大小）要逐場 call：GET /v4/sports/{sport}/events/{id}/odds
  比較食 credit，所以預設關閉（.env: ODDS_API_EXTRA_MARKETS=true 先開）。
* 免費 tier 冇開盤線 → 系統會將 SQLite 第一次記錄嘅快照當「開盤」。

額度：每次 call 用 credit = markets 數 × regions 數；剩餘額度會喺 `self.quota` 度更新。
"""
from __future__ import annotations

import pandas as pd
import requests

from utils.team_names import canonical_team

from .base import ODDS_COLUMNS, AdapterError, OddsAdapter, ensure_columns

BASE_URL = "https://api.the-odds-api.com/v4"


class TheOddsAPIAdapter(OddsAdapter):
    name = "the-odds-api"

    def __init__(self, api_key: str, sport: str = "soccer_epl", regions: str = "uk,eu",
                 bookmakers: str = "", extra_markets: bool = False, timeout: int = 15):
        if not api_key:
            raise AdapterError("未設定 ODDS_API_KEY")
        self.api_key = api_key
        self.sport = sport
        self.regions = regions
        self.bookmakers = bookmakers
        self.extra_markets = extra_markets
        self.timeout = timeout
        self.quota: dict[str, str] = {}

    # ------------------------------------------------------------------
    def _get(self, path: str, params: dict) -> list | dict:
        params = {"apiKey": self.api_key, "oddsFormat": "decimal", "dateFormat": "iso", **params}
        if self.bookmakers:
            params["bookmakers"] = self.bookmakers  # 有指定莊家時 regions 會被忽略
        else:
            params["regions"] = self.regions
        try:
            resp = requests.get(f"{BASE_URL}{path}", params=params, timeout=self.timeout)
        except requests.RequestException as exc:  # 網絡錯誤
            raise AdapterError(f"The Odds API 連線失敗：{exc}") from exc
        self.quota = {
            "remaining": resp.headers.get("x-requests-remaining", "?"),
            "used": resp.headers.get("x-requests-used", "?"),
            "last_cost": resp.headers.get("x-requests-last", "?"),
        }
        if resp.status_code == 401:
            raise AdapterError("The Odds API Key 無效（401）")
        if resp.status_code == 429:
            raise AdapterError("The Odds API 請求太頻密 / 額度用完（429）")
        if not resp.ok:
            raise AdapterError(f"The Odds API 錯誤 {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    # ------------------------------------------------------------------
    @staticmethod
    def _parse_event(event: dict) -> list[dict]:
        home_raw, away_raw = event.get("home_team", ""), event.get("away_team", "")
        home, away = canonical_team(home_raw), canonical_team(away_raw)
        base = {
            "match_id": event.get("id"),
            "commence_time": pd.to_datetime(event.get("commence_time"), utc=True),
            "home_team": home,
            "away_team": away,
        }
        rows: list[dict] = []
        for bm in event.get("bookmakers", []):
            for market in bm.get("markets", []):
                key = market.get("key")
                for oc in market.get("outcomes", []):
                    name = oc.get("name", "")
                    price = oc.get("price")
                    point = oc.get("point")
                    sel = None
                    if key in ("h2h", "spreads"):
                        if name == home_raw:
                            sel = "home"
                        elif name == away_raw:
                            sel = "away"
                        elif name.lower() == "draw":
                            sel = "draw"
                    elif key == "totals":
                        sel = name.lower()  # over / under
                    elif key == "btts":
                        sel = name.lower()  # yes / no
                    elif key == "team_totals":
                        desc = oc.get("description", "")
                        side = "home" if desc == home_raw else ("away" if desc == away_raw else None)
                        if side:
                            sel = f"{side}_{name.lower()}"
                    if sel is None or price is None:
                        continue
                    rows.append({**base, "bookmaker": bm.get("key"), "market": key,
                                 "selection": sel, "line": point, "price": float(price)})
        return rows

    def fetch_odds(self) -> pd.DataFrame:
        events = self._get(f"/sports/{self.sport}/odds", {"markets": "h2h,spreads,totals"})
        rows: list[dict] = []
        for ev in events:
            rows += self._parse_event(ev)
            if self.extra_markets and ev.get("id"):
                try:
                    detail = self._get(f"/sports/{self.sport}/events/{ev['id']}/odds",
                                       {"markets": "btts,team_totals"})
                    rows += self._parse_event(detail)
                except AdapterError:
                    pass  # 額外玩法唔係必須
        return ensure_columns(pd.DataFrame(rows), ODDS_COLUMNS)
