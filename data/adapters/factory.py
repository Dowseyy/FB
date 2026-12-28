"""按 `.env` 設定揀 adapter。

支援混合搭配（例如 Mock 盤口 + 免 Key 的 FPL 官方英超傷停；或用 API-Football 代替被防火牆擋住嘅 The Odds API），
任何 live adapter 未設定 Key 都會自動退回可用來源或 Mock，並回傳提示。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from utils.config import Settings

from .api_football_odds_adapter import ApiFootballOddsAdapter
from .base import AdapterError, FootballDataAdapter, InjuryAdapter, OddsAdapter
from .football_data_adapter import ApiFootballInjuryAdapter, FootballDataOrgAdapter, ManualCsvInjuryAdapter
from .fpl_adapter import FplFootballDataAdapter, FplInjuryAdapter
from .mock_adapter import MockFootballDataAdapter, MockInjuryAdapter, MockOddsAdapter
from .odds_api_adapter import TheOddsAPIAdapter


@dataclass
class AdapterBundle:
    odds: OddsAdapter
    football: FootballDataAdapter
    injuries: InjuryAdapter
    notes: list[str] = field(default_factory=list)

    @property
    def source_label(self) -> str:
        return f"盤口：{self.odds.name}｜數據：{self.football.name}｜傷停：{self.injuries.name}"


def _build_odds(settings: Settings, notes: list[str]) -> OddsAdapter:
    choice = settings.odds_source
    if choice == "mock" or (choice == "auto" and not settings.is_live):
        return MockOddsAdapter()
    if choice == "api_football":
        try:
            return ApiFootballOddsAdapter(settings.api_football_key, settings.api_football_season)
        except AdapterError as exc:
            notes.append(f"盤口退回 Mock：{exc}")
            return MockOddsAdapter()
    if choice in ("the_odds_api", "auto"):
        try:
            return TheOddsAPIAdapter(
                settings.odds_api_key, settings.odds_api_sport, settings.odds_api_regions,
                settings.odds_api_bookmakers, settings.odds_api_extra_markets)
        except AdapterError as exc:
            # auto 模式下如冇 The Odds API Key 但有 API-Football Key，自動用 API-Football 盤口
            if choice == "auto" and settings.api_football_key:
                notes.append("未設定 ODDS_API_KEY，盤口改用 API-Football")
                return ApiFootballOddsAdapter(settings.api_football_key, settings.api_football_season)
            notes.append(f"盤口退回 Mock：{exc}")
            return MockOddsAdapter()
    notes.append(f"未知 ODDS_SOURCE={choice}，盤口改用 Mock")
    return MockOddsAdapter()


def _build_football(settings: Settings, notes: list[str]) -> FootballDataAdapter:
    choice = settings.football_data_source
    if choice == "mock" or (choice == "auto" and not settings.is_live):
        return MockFootballDataAdapter()
    if choice == "fpl":
        return FplFootballDataAdapter()
    if choice in ("football_data_org", "auto"):
        try:
            return FootballDataOrgAdapter(settings.football_data_api_key)
        except AdapterError as exc:
            notes.append(f"未設定 football-data.org Key（{exc}），球隊數據改用免 Key 的 FPL 官方英超數據")
            return FplFootballDataAdapter()
    notes.append(f"未知 FOOTBALL_DATA_SOURCE={choice}，改用 Mock")
    return MockFootballDataAdapter()


def _build_injuries(settings: Settings, notes: list[str]) -> InjuryAdapter:
    choice = settings.injury_source
    if choice == "mock" or (choice == "auto" and not settings.is_live):
        return MockInjuryAdapter()
    if choice == "fpl":
        return FplInjuryAdapter()
    if choice == "manual":
        return ManualCsvInjuryAdapter()
    if choice == "api_football":
        try:
            return ApiFootballInjuryAdapter(settings.api_football_key, settings.api_football_season)
        except AdapterError as exc:
            notes.append(f"API-Football 無法使用（{exc}），傷停改用免 Key 的 FPL 官方來源")
            return FplInjuryAdapter()
    if settings.api_football_key:
        return ApiFootballInjuryAdapter(settings.api_football_key, settings.api_football_season)
    notes.append("傷停使用免 Key 的英超官方 FPL API（可用 data/manual/injuries.csv 手動覆蓋）")
    return FplInjuryAdapter()


def build_adapters(settings: Settings) -> AdapterBundle:
    notes: list[str] = []
    if not settings.is_live and settings.odds_source == "auto" and settings.football_data_source == "auto" and settings.injury_source == "auto":
        notes.append("目前使用 Mock 模擬數據（.env 設 DATA_SOURCE=live 切換真實數據；或單獨設 INJURY_SOURCE=fpl 試用免 Key 官方傷停）")

    odds = _build_odds(settings, notes)
    football = _build_football(settings, notes)
    injuries = _build_injuries(settings, notes)
    return AdapterBundle(odds, football, injuries, notes)
