"""API-Football（v3.football.api-sports.io）賽前盤口 Adapter。

適用情境：
- 公司／防火牆擋咗 `the-odds-api.com`（因域名含 `odds` 被歸類為賭博網），
  而 `v3.football.api-sports.io` 可正常連線時，可作為免費替代盤口源（每日 100 次請求）。
- 一次刷新大約消耗 3–5 次請求（1 次 `/fixtures` + 未來 7 日內每個比賽日各 1 次 `/odds`）。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from utils.team_names import canonical_team

from .base import ODDS_COLUMNS, AdapterError, OddsAdapter, ensure_columns

AF_BASE = "https://v3.football.api-sports.io"

_AH_RE = re.compile(r"^(Home|Away)\s*([+-]?\d+(?:\.\d+)?)$", re.IGNORECASE)
_OU_RE = re.compile(r"^(Over|Under)\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)


def _pick_main_pair(pairs: dict[float, dict[str, float]], left: str, right: str) -> tuple[float, dict[str, float]] | None:
    """從多條盤口線揀最接近平水（兩邊賠率差最細）的主盤線。"""
    complete = [(ln, d) for ln, d in pairs.items() if left in d and right in d]
    if not complete:
        return None
    return min(complete, key=lambda item: abs(item[1][left] - item[1][right]))


class ApiFootballOddsAdapter(OddsAdapter):
    name = "api-football"

    def __init__(self, api_key: str, season: str = "2026", league: int = 39,
                 days_ahead: int = 7, timeout: int = 15):
        if not api_key:
            raise AdapterError("未設定 API_FOOTBALL_KEY")
        self.api_key = api_key
        self.season = str(season)
        self.league = int(league)
        self.days_ahead = int(days_ahead)
        self.timeout = timeout
        self.quota: dict[str, str] = {}

    def _get(self, path: str, params: dict) -> dict:
        try:
            resp = requests.get(
                f"{AF_BASE}{path}",
                params=params,
                headers={"x-apisports-key": self.api_key},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AdapterError(f"API-Football 連線失敗：{exc}") from exc
        rem = resp.headers.get("x-ratelimit-requests-remaining")
        if rem is not None:
            self.quota = {"remaining": rem}
        if resp.status_code in (401, 403):
            raise AdapterError(f"API-Football Key 無效或無權限（{resp.status_code}）")
        if resp.status_code == 429:
            raise AdapterError("API-Football 請求太頻密或每日額度已用完（429）")
        if not resp.ok:
            raise AdapterError(f"API-Football 錯誤 {resp.status_code}: {resp.text[:180]}")
        payload = resp.json()
        if payload.get("errors"):
            raise AdapterError(f"API-Football 錯誤：{payload['errors']}")
        return payload

    @staticmethod
    def _parse_odds_item(item: dict, fixture_meta: dict[int, dict]) -> list[dict]:
        fx = item.get("fixture") or {}
        fid = fx.get("id")
        meta = fixture_meta.get(int(fid)) if fid is not None else None
        if not meta:
            return []
        base = {
            "match_id": f"af-{fid}",
            "commence_time": meta["commence_time"],
            "home_team": meta["home_team"],
            "away_team": meta["away_team"],
        }
        rows: list[dict] = []
        for bm in item.get("bookmakers", []):
            bm_name = str(bm.get("name") or bm.get("id") or "unknown").lower().replace(" ", "_")
            for bet in bm.get("bets", []):
                bid = bet.get("id")
                bname = str(bet.get("name") or "").strip().lower()
                values = bet.get("values") or []

                # 1X2 主客和
                if bid == 1 or bname == "match winner":
                    for v in values:
                        sel = {"home": "home", "draw": "draw", "away": "away"}.get(str(v.get("value", "")).lower())
                        odd = _to_float(v.get("odd"))
                        if sel and odd:
                            rows.append({**base, "bookmaker": bm_name, "market": "h2h",
                                         "selection": sel, "line": None, "price": odd})

                # 讓球 Asian Handicap（揀最接近平水的主盤線）
                elif bid == 4 or bname == "asian handicap":
                    # 以主隊角度配對：Home -0.5 配 Away +0.5
                    by_home_line: dict[float, dict[str, float]] = {}
                    for v in values:
                        m = _AH_RE.match(str(v.get("value", "")).strip())
                        odd = _to_float(v.get("odd"))
                        if not m or not odd:
                            continue
                        side = m.group(1).lower()
                        ln = float(m.group(2))
                        home_ln = ln if side == "home" else -ln
                        by_home_line.setdefault(home_ln, {})[side] = odd
                    picked = _pick_main_pair(by_home_line, "home", "away")
                    if picked:
                        home_ln, pair = picked
                        rows.append({**base, "bookmaker": bm_name, "market": "spreads",
                                     "selection": "home", "line": home_ln, "price": pair["home"]})
                        rows.append({**base, "bookmaker": bm_name, "market": "spreads",
                                     "selection": "away", "line": -home_ln, "price": pair["away"]})

                # 大小球 Goals Over/Under（揀最接近平水的主盤線）
                elif bid == 5 or bname == "goals over/under":
                    by_line: dict[float, dict[str, float]] = {}
                    for v in values:
                        m = _OU_RE.match(str(v.get("value", "")).strip())
                        odd = _to_float(v.get("odd"))
                        if m and odd:
                            by_line.setdefault(float(m.group(2)), {})[m.group(1).lower()] = odd
                    picked = _pick_main_pair(by_line, "over", "under")
                    if picked:
                        ln, pair = picked
                        rows.append({**base, "bookmaker": bm_name, "market": "totals",
                                     "selection": "over", "line": ln, "price": pair["over"]})
                        rows.append({**base, "bookmaker": bm_name, "market": "totals",
                                     "selection": "under", "line": ln, "price": pair["under"]})

                # 兩隊皆入球 BTTS
                elif bid == 8 or bname == "both teams score":
                    for v in values:
                        sel = {"yes": "yes", "no": "no"}.get(str(v.get("value", "")).lower())
                        odd = _to_float(v.get("odd"))
                        if sel and odd:
                            rows.append({**base, "bookmaker": bm_name, "market": "btts",
                                         "selection": sel, "line": None, "price": odd})

                # 單邊大（主／客隊入球大小）
                elif bid in (16, 17) or bname in ("total - home", "total - away"):
                    team_side = "home" if (bid == 16 or "home" in bname) else "away"
                    by_line = {}
                    for v in values:
                        m = _OU_RE.match(str(v.get("value", "")).strip())
                        odd = _to_float(v.get("odd"))
                        if m and odd:
                            by_line.setdefault(float(m.group(2)), {})[m.group(1).lower()] = odd
                    picked = _pick_main_pair(by_line, "over", "under")
                    if picked:
                        ln, pair = picked
                        rows.append({**base, "bookmaker": bm_name, "market": "team_totals",
                                     "selection": f"{team_side}_over", "line": ln, "price": pair["over"]})
                        rows.append({**base, "bookmaker": bm_name, "market": "team_totals",
                                     "selection": f"{team_side}_under", "line": ln, "price": pair["under"]})
        return rows

    def fetch_odds(self) -> pd.DataFrame:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=self.days_ahead)
        fx_payload = self._get("/fixtures", {
            "league": self.league,
            "season": self.season,
            "from": now.date().isoformat(),
            "to": end.date().isoformat(),
        })
        fixture_meta: dict[int, dict] = {}
        dates: set[str] = set()
        for item in fx_payload.get("response", []):
            fx = item.get("fixture") or {}
            teams = item.get("teams") or {}
            fid = fx.get("id")
            ko = pd.to_datetime(fx.get("date"), utc=True, errors="coerce")
            if fid is None or pd.isna(ko):
                continue
            fixture_meta[int(fid)] = {
                "commence_time": ko,
                "home_team": canonical_team((teams.get("home") or {}).get("name")),
                "away_team": canonical_team((teams.get("away") or {}).get("name")),
            }
            dates.add(ko.date().isoformat())

        if not fixture_meta:
            return ensure_columns(None, ODDS_COLUMNS)

        rows: list[dict] = []
        for d_str in sorted(dates)[:4]:  # 最多抓 4 個比賽日，控制請求量
            page = 1
            while page <= 2:
                payload = self._get("/odds", {
                    "league": self.league,
                    "season": self.season,
                    "date": d_str,
                    "page": page,
                })
                for item in payload.get("response", []):
                    rows += self._parse_odds_item(item, fixture_meta)
                total_pages = int((payload.get("paging") or {}).get("total") or 1)
                if page >= total_pages:
                    break
                page += 1

        return ensure_columns(pd.DataFrame(rows) if rows else None, ODDS_COLUMNS)


def _to_float(val) -> float | None:
    try:
        f = float(val)
        return f if f > 1.0 else None
    except (TypeError, ValueError):
        return None
