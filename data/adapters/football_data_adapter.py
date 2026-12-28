"""免費公開足球數據 adapter。

1. `FootballDataOrgAdapter` —— football-data.org v4（免費 tier 包英超 + 歐聯）
   * 賽季已完場賽事 -> 主客場場均入失球、近況
   * 前後 10 日所有可用賽事 -> 休息日數 / 快車期
   * 免費 tier 冇 xG：如果 `data/manual/team_xg.csv` 存在，會自動合併入去
2. `ApiFootballInjuryAdapter` —— API-Football（api-sports.io）/injuries
3. `ManualCsvInjuryAdapter` —— 讀 `data/manual/injuries.csv`（自己手動維護最穩陣）
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from utils.config import MANUAL_DIR
from utils.team_names import canonical_team

from .base import (
    INJURY_COLUMNS, RECENT_MATCH_COLUMNS, SCHEDULE_COLUMNS, TEAM_STATS_COLUMNS,
    AdapterError, FootballDataAdapter, InjuryAdapter, empty_frame, ensure_columns,
)

FD_BASE = "https://api.football-data.org/v4"
AF_BASE = "https://v3.football.api-sports.io"


def _read_manual_csv(name: str) -> pd.DataFrame | None:
    path: Path = MANUAL_DIR / name
    if not path.exists():
        return None
    df = pd.read_csv(path)
    if "team" in df.columns:
        df["team"] = df["team"].map(canonical_team)
    return df


# ---------------------------------------------------------------------------
# football-data.org
# ---------------------------------------------------------------------------

class FootballDataOrgAdapter(FootballDataAdapter):
    name = "football-data.org"

    def __init__(self, api_key: str, competition: str = "PL", timeout: int = 15):
        if not api_key:
            raise AdapterError("未設定 FOOTBALL_DATA_API_KEY")
        self.api_key = api_key
        self.competition = competition
        self.timeout = timeout
        self._cache: dict[str, pd.DataFrame] = {}

    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            resp = requests.get(f"{FD_BASE}{path}", params=params or {},
                                headers={"X-Auth-Token": self.api_key}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise AdapterError(f"football-data.org 連線失敗：{exc}") from exc
        if resp.status_code in (401, 403):
            raise AdapterError(f"football-data.org Key 無效或無權限（{resp.status_code}）")
        if resp.status_code == 429:
            raise AdapterError("football-data.org 請求太頻密（免費 tier 每分鐘 10 次）")
        if not resp.ok:
            raise AdapterError(f"football-data.org 錯誤 {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    @staticmethod
    def _flatten(matches: list[dict]) -> pd.DataFrame:
        rows = []
        for m in matches:
            ft = (m.get("score") or {}).get("fullTime") or {}
            rows.append({
                "id": m.get("id"),
                "date": pd.to_datetime(m.get("utcDate"), utc=True),
                "status": m.get("status"),
                "competition": (m.get("competition") or {}).get("name", ""),
                "home": canonical_team((m.get("homeTeam") or {}).get("name")),
                "away": canonical_team((m.get("awayTeam") or {}).get("name")),
                "hg": ft.get("home"), "ag": ft.get("away"),
            })
        return pd.DataFrame(rows)

    def _all_matches(self) -> pd.DataFrame:
        if "all" in self._cache:
            return self._cache["all"]
        season = self._flatten(self._get(f"/competitions/{self.competition}/matches").get("matches", []))
        today = datetime.now(timezone.utc).date()
        window = self._flatten(self._get("/matches", {
            "dateFrom": (today - timedelta(days=10)).isoformat(),
            "dateTo": (today + timedelta(days=10)).isoformat(),
        }).get("matches", []))
        df = pd.concat([season, window], ignore_index=True).drop_duplicates("id")
        self._cache["all"] = df
        return df

    def _team_rows(self, finished: bool) -> pd.DataFrame:
        df = self._all_matches()
        mask = df["status"].eq("FINISHED") if finished else df["status"].isin(["SCHEDULED", "TIMED"])
        df = df[mask]
        home = df.assign(team=df["home"], opponent=df["away"], venue="H", gf=df["hg"], ga=df["ag"])
        away = df.assign(team=df["away"], opponent=df["home"], venue="A", gf=df["ag"], ga=df["hg"])
        return pd.concat([home, away], ignore_index=True)

    def get_team_stats(self) -> pd.DataFrame:
        rows = self._team_rows(finished=True)
        rows = rows[rows["competition"].str.contains("Premier", na=False)]
        if rows.empty:
            return empty_frame(TEAM_STATS_COLUMNS)
        g = rows.groupby(["team", "venue"]).agg(gf=("gf", "mean"), ga=("ga", "mean"), n=("gf", "size"))
        out = []
        for team in rows["team"].unique():
            h = g.loc[(team, "H")] if (team, "H") in g.index else None
            a = g.loc[(team, "A")] if (team, "A") in g.index else None
            out.append({
                "team": team,
                "matches": int((h["n"] if h is not None else 0) + (a["n"] if a is not None else 0)),
                "home_gf": h["gf"] if h is not None else None, "home_ga": h["ga"] if h is not None else None,
                "away_gf": a["gf"] if a is not None else None, "away_ga": a["ga"] if a is not None else None,
            })
        stats = ensure_columns(pd.DataFrame(out), TEAM_STATS_COLUMNS)
        xg = _read_manual_csv("team_xg.csv")
        if xg is not None:
            stats = stats.drop(columns=[c for c in xg.columns if c != "team" and c in stats.columns])
            stats = stats.merge(xg, on="team", how="left")
        return ensure_columns(stats, TEAM_STATS_COLUMNS)

    def get_recent_matches(self) -> pd.DataFrame:
        rows = self._team_rows(finished=True)
        if rows.empty:
            return empty_frame(RECENT_MATCH_COLUMNS)
        rows["result"] = rows.apply(
            lambda r: "W" if r.gf > r.ga else ("D" if r.gf == r.ga else "L"), axis=1)
        return ensure_columns(rows.sort_values(["team", "date"]), RECENT_MATCH_COLUMNS)

    def get_upcoming_schedule(self) -> pd.DataFrame:
        rows = self._team_rows(finished=False)
        return ensure_columns(rows.sort_values(["team", "date"]) if not rows.empty else rows,
                              SCHEDULE_COLUMNS)


# ---------------------------------------------------------------------------
# 傷停
# ---------------------------------------------------------------------------

def _key_players() -> set[tuple[str, str]]:
    df = _read_manual_csv("key_players.csv")
    if df is None or df.empty:
        return set()
    return {(r.team, str(r.player).lower()) for r in df.itertuples()}


class ApiFootballInjuryAdapter(InjuryAdapter):
    """API-Football /injuries（英超 league=39）。

    注意：API 冇提供「係咪主力」，會用 `data/manual/key_players.csv` 對照。
    """

    name = "api-football"

    def __init__(self, api_key: str, season: str, league: int = 39, timeout: int = 15):
        if not api_key:
            raise AdapterError("未設定 API_FOOTBALL_KEY")
        self.api_key, self.season, self.league, self.timeout = api_key, season, league, timeout

    def get_injuries(self) -> pd.DataFrame:
        try:
            resp = requests.get(f"{AF_BASE}/injuries",
                                params={"league": self.league, "season": self.season},
                                headers={"x-apisports-key": self.api_key}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise AdapterError(f"API-Football 連線失敗：{exc}") from exc
        if not resp.ok:
            raise AdapterError(f"API-Football 錯誤 {resp.status_code}")
        payload = resp.json()
        if payload.get("errors"):
            raise AdapterError(f"API-Football 錯誤：{payload['errors']}")
        cutoff = datetime.now(timezone.utc) - timedelta(days=1)
        keys = _key_players()
        rows = []
        for item in payload.get("response", []):
            fx_date = pd.to_datetime((item.get("fixture") or {}).get("date"), utc=True, errors="coerce")
            if pd.notna(fx_date) and fx_date < cutoff:
                continue
            p, t = item.get("player") or {}, item.get("team") or {}
            team = canonical_team(t.get("name"))
            player = p.get("name", "")
            rows.append({
                "team": team, "player": player, "position": "",
                "status": "Out" if p.get("type") == "Missing Fixture" else "Doubtful",
                "reason": p.get("reason", ""),
                "is_key": (team, player.lower()) in keys,
                "expected_return": "",
            })
        df = pd.DataFrame(rows).drop_duplicates(["team", "player"]) if rows else None
        return merge_manual_injuries(ensure_columns(df, INJURY_COLUMNS))


class ManualCsvInjuryAdapter(InjuryAdapter):
    """讀 `data/manual/injuries.csv`（欄位同 INJURY_COLUMNS）。"""

    name = "manual-csv"

    def get_injuries(self) -> pd.DataFrame:
        return merge_manual_injuries(empty_frame(INJURY_COLUMNS))


def merge_manual_injuries(df: pd.DataFrame) -> pd.DataFrame:
    """手動 CSV 優先：同一隊同一球員以 CSV 為準。"""
    manual = _read_manual_csv("injuries.csv")
    if manual is None or manual.empty:
        return df
    manual = ensure_columns(manual, INJURY_COLUMNS)
    manual["is_key"] = manual["is_key"].astype(str).str.lower().isin(["true", "1", "yes", "y"])
    if df.empty:
        return manual
    keys = set(zip(manual["team"], manual["player"].str.lower()))
    keep = df[[(t, str(p).lower()) not in keys for t, p in zip(df["team"], df["player"])]]
    return pd.concat([keep, manual], ignore_index=True)
