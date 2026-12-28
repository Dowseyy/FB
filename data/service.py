"""Service 層：將 adapter（抓數）同 SQLite（儲存）串埋，畀 UI 用。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from data.adapters import (
    INJURY_COLUMNS, RECENT_MATCH_COLUMNS, SCHEDULE_COLUMNS, TEAM_STATS_COLUMNS, AdapterError, build_adapters,
)
from data.adapters.base import ensure_columns
from data.adapters.mock_adapter import MockFootballDataAdapter
from data.database import Database
from data.seed import seed_demo_bets
from utils.config import Settings

LIVE_MIN_REFRESH_MINUTES = 30  # live 模式自動刷新最短間隔（慳 The Odds API 額度）


@dataclass
class FootballFrames:
    team_stats: pd.DataFrame
    recent: pd.DataFrame
    schedule: pd.DataFrame
    injuries: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


class DataService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.db_path)
        self.adapters = build_adapters(settings)
        self.last_error: str | None = None
        if settings.seed_demo_data and not self.db.get_meta("demo_seeded") and self.db.count_bets() == 0:
            seed_demo_bets(self.db)
            self.db.set_meta("demo_seeded", datetime.now(timezone.utc).isoformat())

    @property
    def odds_source(self) -> str:
        return self.adapters.odds.name

    # ------------------------------------------------------------------
    def refresh_odds(self, force: bool = False) -> str | None:
        """抓盤口並存快照。回傳狀態訊息（None = 冇做嘢）。"""
        source = self.odds_source
        last = self.db.last_snapshot_time(source)
        if not force and last is not None:
            if source == "mock" or datetime.now(timezone.utc) - last < timedelta(minutes=LIVE_MIN_REFRESH_MINUTES):
                return None
        try:
            known = self.db.known_match_ids(source)
            opening = self.adapters.odds.fetch_opening_odds()
            current = self.adapters.odds.fetch_odds()
        except AdapterError as exc:
            self.last_error = str(exc)
            return f"⚠️ 盤口更新失敗：{exc}"
        now = datetime.now(timezone.utc)
        n_open = 0
        if opening is not None and not opening.empty:
            new_open = opening[~opening["match_id"].astype(str).isin(known)]
            n_open = self.db.insert_snapshot(new_open, source, fetched_at=now - timedelta(days=1))
        n_cur = self.db.insert_snapshot(current, source, fetched_at=now)
        quota = getattr(self.adapters.odds, "quota", None)
        q = f"（API 剩餘額度：{quota.get('remaining')}）" if quota else ""
        return f"✅ 已更新 {current['match_id'].nunique() if not current.empty else 0} 場盤口" \
               f"（{n_cur} 個賠率{f'，{n_open} 個開盤' if n_open else ''}）{q}"

    def board_snapshots(self, days_ahead: int = 3) -> pd.DataFrame:
        snaps = self.db.load_snapshots(self.odds_source)
        if snaps.empty:
            return snaps
        latest_ct = snaps.sort_values("fetched_at").groupby("match_id")["commence_time"].last()
        now = pd.Timestamp.now(tz="UTC")
        keep = latest_ct[(latest_ct >= now - pd.Timedelta(hours=3)) &
                         (latest_ct <= now + pd.Timedelta(days=days_ahead))].index
        snaps = snaps[snaps["match_id"].isin(keep)].copy()
        # 用最新開波時間（live API 可能會改期）
        snaps["commence_time"] = snaps["match_id"].map(latest_ct)
        return snaps

    # ------------------------------------------------------------------
    def football_frames(self) -> FootballFrames:
        warnings: list[str] = []
        fb = self.adapters.football
        try:
            stats = fb.get_team_stats()
            recent = fb.get_recent_matches()
            schedule = fb.get_upcoming_schedule()
        except AdapterError as exc:
            warnings.append(f"球隊數據抓取失敗，改用 Mock：{exc}")
            mock = MockFootballDataAdapter()
            stats, recent, schedule = mock.get_team_stats(), mock.get_recent_matches(), mock.get_upcoming_schedule()
        if stats.empty:
            warnings.append("球隊場均數據為空，模型改用 Mock 基準值")
            stats = MockFootballDataAdapter().get_team_stats()
        try:
            injuries = self.adapters.injuries.get_injuries()
        except AdapterError as exc:
            warnings.append(f"傷停抓取失敗：{exc}")
            injuries = None
        injuries = ensure_columns(injuries, INJURY_COLUMNS)
        injuries["is_key"] = injuries["is_key"].fillna(False).astype(bool)
        injuries["position"] = injuries["position"].fillna("")
        return FootballFrames(
            ensure_columns(stats, TEAM_STATS_COLUMNS), ensure_columns(recent, RECENT_MATCH_COLUMNS),
            ensure_columns(schedule, SCHEDULE_COLUMNS), injuries, warnings,
        )

    # ------------------------------------------------------------------
    def reset_demo(self) -> int:
        """清空注單並重新塞入示範數據。"""
        self.db.clear_bets()
        self.db.clear_snapshots("mock")
        n = seed_demo_bets(self.db)
        self.db.set_meta("demo_seeded", datetime.now(timezone.utc).isoformat())
        return n
