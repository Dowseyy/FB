"""全域設定：由 `.env` 讀取 API Key 同資料來源設定。

所有設定都有安全預設值，冇 `.env` 都可以用 Mock 數據直接跑。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name, str(default)).lower()
    return raw in {"1", "true", "yes", "y", "on"}


def _resolve_tz(name: str) -> tzinfo:
    if name:
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001 - 錯誤時區名就用本機時區
            pass
    return datetime.now().astimezone().tzinfo  # 本機時區


@dataclass(frozen=True)
class Settings:
    # 資料來源："mock" 或 "live"
    data_source: str = field(default_factory=lambda: _env("DATA_SOURCE", "mock").lower())
    # 個別覆蓋（可選）：auto | espn | the_odds_api | api_football | mock
    odds_source: str = field(default_factory=lambda: _env("ODDS_SOURCE", "auto").lower())
    # 個別覆蓋（可選）：auto | football_data_org | fpl | mock
    football_data_source: str = field(default_factory=lambda: _env("FOOTBALL_DATA_SOURCE", "auto").lower())
    # 個別覆蓋（可選）：auto | fpl | api_football | manual | mock
    injury_source: str = field(default_factory=lambda: _env("INJURY_SOURCE", "auto").lower())

    # The Odds API（https://the-odds-api.com）
    odds_api_key: str = field(default_factory=lambda: _env("ODDS_API_KEY"))
    odds_api_sport: str = field(default_factory=lambda: _env("ODDS_API_SPORT", "soccer_epl"))
    odds_api_regions: str = field(default_factory=lambda: _env("ODDS_API_REGIONS", "eu"))
    odds_api_bookmakers: str = field(default_factory=lambda: _env("ODDS_API_BOOKMAKERS", ""))
    odds_api_extra_markets: bool = field(default_factory=lambda: _env_bool("ODDS_API_EXTRA_MARKETS", False))

    # football-data.org（免費 tier 有英超賽果 / 賽程）
    football_data_api_key: str = field(default_factory=lambda: _env("FOOTBALL_DATA_API_KEY"))

    # API-Football（api-sports.io），用嚟拎傷停（免費 tier 有每日請求上限）
    api_football_key: str = field(default_factory=lambda: _env("API_FOOTBALL_KEY"))
    api_football_season: str = field(default_factory=lambda: _env("API_FOOTBALL_SEASON", "2026"))

    # 其他
    db_path: Path = field(default_factory=lambda: PROJECT_ROOT / _env("DB_PATH", "data/fb_analytics.db"))
    display_tz_name: str = field(default_factory=lambda: _env("DISPLAY_TZ", ""))
    seed_demo_data: bool = field(default_factory=lambda: _env_bool("SEED_DEMO_DATA", True))

    @property
    def display_tz(self) -> tzinfo:
        return _resolve_tz(self.display_tz_name)

    @property
    def is_live(self) -> bool:
        return self.data_source == "live"


MANUAL_DIR = PROJECT_ROOT / "data" / "manual"
EXPORT_DIR = PROJECT_ROOT / "data" / "exports"


def get_settings() -> Settings:
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)
    return Settings()
