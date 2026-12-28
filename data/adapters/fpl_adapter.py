"""英超官方 Fantasy Premier League (FPL) 免 Key Adapter。

使用官方公開 JSON endpoint（完全免費、唔使註冊、唔使 API Key）：
- https://fantasy.premierleague.com/api/bootstrap-static/  → 球隊、球員位置、傷停原因、上陣機率
- https://fantasy.premierleague.com/api/fixtures/          → 英超全季賽程與比分

1. `FplInjuryAdapter`：自動抓取英超 20 隊傷停／停賽／存疑名單，並依上陣分鐘或持有率自動標記主力；
   同時會合併 `data/manual/injuries.csv`（手動覆蓋優先）及 `data/manual/key_players.csv`。
2. `FplFootballDataAdapter`：提供英超主客場場均入失球、近期賽果與未來賽程
   （如需歐聯／盃賽以更精準判斷快車期，建議配合 football-data.org）。
"""
from __future__ import annotations

import pandas as pd
import requests

from utils.team_names import canonical_team

from .base import (
    INJURY_COLUMNS, RECENT_MATCH_COLUMNS, SCHEDULE_COLUMNS, TEAM_STATS_COLUMNS,
    AdapterError, FootballDataAdapter, InjuryAdapter, empty_frame, ensure_columns,
)
from .football_data_adapter import _key_players, _read_manual_csv, merge_manual_injuries

FPL_BASE = "https://fantasy.premierleague.com/api"
_HEADERS = {"User-Agent": "EPL-Odds-Review-Dashboard/1.0"}

#: FPL element_type -> 對應 models/poisson.py 的位置標籤
_POS_MAP = {1: "GK", 2: "D", 3: "MID", 4: "FW"}


def _fpl_get(path: str, timeout: int = 15) -> dict | list:
    try:
        resp = requests.get(f"{FPL_BASE}{path}", headers=_HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise AdapterError(f"FPL API 連線失敗：{exc}") from exc
    if not resp.ok:
        raise AdapterError(f"FPL API 錯誤 {resp.status_code}: {resp.text[:160]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise AdapterError(f"FPL API 回傳非 JSON 格式：{exc}") from exc


def _team_map(bootstrap: dict) -> dict[int, str]:
    return {int(t["id"]): canonical_team(t.get("name")) for t in bootstrap.get("teams", [])}


class FplInjuryAdapter(InjuryAdapter):
    """英超官方 FPL 傷停名單（免 Key）。"""

    name = "fpl-official"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout

    def get_injuries(self) -> pd.DataFrame:
        data = _fpl_get("/bootstrap-static/", timeout=self.timeout)
        teams = _team_map(data)
        elements = data.get("elements", [])
        if not elements:
            return merge_manual_injuries(empty_frame(INJURY_COLUMNS))

        # 依每隊上陣分鐘取前 12 位作自動主力基準（避免每個後備青訓都標成主力）
        by_team: dict[int, list[int]] = {}
        for el in elements:
            by_team.setdefault(int(el.get("team", 0)), []).append(int(el.get("minutes") or 0))
        min_threshold: dict[int, int] = {}
        for tid, mins in by_team.items():
            top = sorted(mins, reverse=True)
            cutoff = top[min(11, len(top) - 1)] if top else 0
            min_threshold[tid] = max(cutoff, 90)

        manual_keys = _key_players()
        rows: list[dict] = []
        for el in elements:
            raw_status = str(el.get("status") or "a").lower()
            chance = el.get("chance_of_playing_next_round")
            news = str(el.get("news") or "").strip()

            # 只收錄有傷停／停賽／存疑標記的球員
            if raw_status == "a" and (chance is None or int(chance) >= 100):
                continue

            tid = int(el.get("team", 0))
            team = teams.get(tid, "")
            if not team:
                continue

            minutes = int(el.get("minutes") or 0)
            try:
                selected = float(el.get("selected_by_percent") or 0.0)
            except (TypeError, ValueError):
                selected = 0.0

            # 過濾已離隊／外借且本季無上陣紀錄的雜訊球員
            if raw_status == "u" and minutes == 0 and selected < 1.0:
                continue

            full_name = f"{el.get('first_name', '')} {el.get('second_name', '')}".strip()
            web_name = str(el.get("web_name") or full_name).strip()
            is_key = (
                (team, full_name.lower()) in manual_keys
                or (team, web_name.lower()) in manual_keys
                or minutes >= min_threshold.get(tid, 90)
                or selected >= 8.0
            )

            if raw_status == "d" or (chance is not None and 0 < int(chance) <= 75):
                status = "Doubtful"
            else:
                status = "Out"

            chance_note = f"{int(chance)}% 上陣機會" if chance is not None else ""
            reason = news or (
                {"i": "受傷", "s": "停賽", "d": "存疑", "u": "無法上陣", "n": "不可出賽"}.get(raw_status, "")
            )
            rows.append({
                "team": team,
                "player": web_name,
                "position": _POS_MAP.get(int(el.get("element_type") or 0), ""),
                "status": status,
                "reason": reason,
                "is_key": is_key,
                "expected_return": chance_note,
            })

        df = ensure_columns(pd.DataFrame(rows) if rows else None, INJURY_COLUMNS)
        return merge_manual_injuries(df)


class FplFootballDataAdapter(FootballDataAdapter):
    """英超官方 FPL 賽程／比分／場均入失球（免 Key）。"""

    name = "fpl-official"

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self._cache: dict[str, pd.DataFrame] = {}

    def _bootstrap(self) -> dict:
        if "bootstrap" not in self._cache:
            self._cache["bootstrap"] = _fpl_get("/bootstrap-static/", timeout=self.timeout)
        return self._cache["bootstrap"]

    def _fixtures_df(self) -> pd.DataFrame:
        if "fixtures" in self._cache:
            return self._cache["fixtures"]
        bootstrap = self._bootstrap()
        teams = _team_map(bootstrap)
        fixtures = _fpl_get("/fixtures/", timeout=self.timeout)
        rows = []
        for fx in fixtures:
            ko = fx.get("kickoff_time")
            if not ko:
                continue
            home = teams.get(int(fx.get("team_h", 0)), "")
            away = teams.get(int(fx.get("team_a", 0)), "")
            if not home or not away:
                continue
            rows.append({
                "date": pd.to_datetime(ko, utc=True),
                "finished": bool(fx.get("finished")),
                "competition": "Premier League",
                "home": home,
                "away": away,
                "hg": fx.get("team_h_score"),
                "ag": fx.get("team_a_score"),
            })
        df = pd.DataFrame(rows)
        self._cache["fixtures"] = df
        return df

    def _team_rows(self, finished: bool) -> pd.DataFrame:
        df = self._fixtures_df()
        if df.empty:
            return df
        sub = df[df["finished"] == finished]
        if finished:
            sub = sub[sub["hg"].notna() & sub["ag"].notna()]
        home = sub.assign(team=sub["home"], opponent=sub["away"], venue="H", gf=sub["hg"], ga=sub["ag"])
        away = sub.assign(team=sub["away"], opponent=sub["home"], venue="A", gf=sub["ag"], ga=sub["hg"])
        return pd.concat([home, away], ignore_index=True)

    def _fpl_team_xg(self, stats: pd.DataFrame) -> pd.DataFrame:
        """從 FPL bootstrap-static 統計全隊球員 xG 與門將 xGC，按聯賽主客場入球比例拆分主客場場均 xG。"""
        bootstrap = self._bootstrap()
        elements = bootstrap.get("elements") or []
        if not elements or stats.empty:
            return stats
        teams = _team_map(bootstrap)

        agg: dict[str, dict[str, float]] = {}
        for el in elements:
            team = teams.get(int(el.get("team", 0)), "")
            if not team:
                continue
            rec = agg.setdefault(team, {"xg": 0.0, "gk_xgc": 0.0, "gk_min": 0.0})
            try:
                rec["xg"] += float(el.get("expected_goals") or 0.0)
            except (TypeError, ValueError):
                pass
            if int(el.get("element_type") or 0) == 1 and int(el.get("minutes") or 0) > 0:
                try:
                    rec["gk_xgc"] += float(el.get("expected_goals_conceded") or 0.0)
                    rec["gk_min"] += float(el.get("minutes") or 0.0)
                except (TypeError, ValueError):
                    pass

        xg_rows = []
        for r in stats.itertuples():
            rec = agg.get(r.team)
            if not rec or rec["xg"] <= 0:
                continue
            # 用門將累積分鐘估算 xG 涵蓋場數（避免未 finalize 的最新一輪令分母偏細）
            n_xg = max(rec["gk_min"] / 90.0, float(r.matches or 1))
            xg_pg = rec["xg"] / n_xg
            xga_pg = (rec["gk_xgc"] / n_xg) if rec["gk_min"] > 0 else float("nan")
            xg_rows.append({"team": r.team, "_xg_pg": xg_pg, "_xga_pg": xga_pg})

        if not xg_rows:
            return stats

        xg_df = pd.DataFrame(xg_rows)
        # 聯賽真實主客場入球均值與主客場係數
        lg_h = float(stats["home_gf"].mean())
        lg_a = float(stats["away_gf"].mean())
        lg_all = 0.5 * (lg_h + lg_a)
        if lg_all <= 0:
            return stats

        # 將球員加總 xG / xGC 縮放至與聯賽實際場均入球同尺度（消除同波次補射重複計算偏差）
        mean_xg = float(xg_df["_xg_pg"].mean())
        mean_xga = float(xg_df["_xga_pg"].dropna().mean()) if xg_df["_xga_pg"].notna().any() else 0.0
        if mean_xg > 0:
            xg_df["_xg_pg"] = xg_df["_xg_pg"] * (lg_all / mean_xg)
        if mean_xga > 0:
            xg_df["_xga_pg"] = xg_df["_xga_pg"] * (lg_all / mean_xga)

        home_f = lg_h / lg_all
        away_f = lg_a / lg_all
        xg_df["home_xg_for"] = xg_df["_xg_pg"] * home_f
        xg_df["away_xg_for"] = xg_df["_xg_pg"] * away_f
        xg_df["home_xg_against"] = xg_df["_xga_pg"] * away_f
        xg_df["away_xg_against"] = xg_df["_xga_pg"] * home_f

        keep_cols = ["team", "home_xg_for", "home_xg_against", "away_xg_for", "away_xg_against"]
        merged = stats.drop(columns=[c for c in keep_cols if c != "team" and c in stats.columns]).merge(
            xg_df[keep_cols], on="team", how="left"
        )
        return ensure_columns(merged, TEAM_STATS_COLUMNS)

    def get_team_stats(self) -> pd.DataFrame:
        rows = self._team_rows(finished=True)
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
                "home_gf": h["gf"] if h is not None else None,
                "home_ga": h["ga"] if h is not None else None,
                "away_gf": a["gf"] if a is not None else None,
                "away_ga": a["ga"] if a is not None else None,
            })
        stats = ensure_columns(pd.DataFrame(out), TEAM_STATS_COLUMNS)
        stats = self._fpl_team_xg(stats)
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
            lambda r: "W" if r.gf > r.ga else ("D" if r.gf == r.ga else "L"), axis=1
        )
        return ensure_columns(rows.sort_values(["team", "date"]), RECENT_MATCH_COLUMNS)

    def get_upcoming_schedule(self) -> pd.DataFrame:
        rows = self._team_rows(finished=False)
        if rows.empty:
            return empty_frame(SCHEDULE_COLUMNS)
        return ensure_columns(rows.sort_values(["team", "date"]), SCHEDULE_COLUMNS)
