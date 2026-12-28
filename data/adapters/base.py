"""Adapter 介面定義（資料抓取層）。

所有 adapter 都要輸出「標準化 DataFrame」，欄位如下列常數所定義。
UI / 模型層只認呢啲欄位，所以換數據源（Mock → The Odds API / football-data.org /
API-Football / 你自己嘅 CSV）完全唔使改上層代碼。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

# ---------------------------------------------------------------------------
# 欄位合約（Column contracts）
# ---------------------------------------------------------------------------

#: 盤口（長格式，一行 = 一個莊家某一玩法某一選項嘅賠率）
#: market:    h2h | spreads | totals | btts | team_totals
#: selection: h2h -> home/draw/away；spreads -> home/away（line 係該隊角度嘅讓球）；
#:            totals -> over/under；btts -> yes/no；
#:            team_totals -> home_over/home_under/away_over/away_under
#: price:     歐洲盤小數賠率（decimal odds，含本金）
ODDS_COLUMNS = [
    "match_id", "commence_time", "home_team", "away_team",
    "bookmaker", "market", "selection", "line", "price",
]

#: 球隊場均數據（主 / 客場分開）。xG 欄可以係 NaN，模型會自動用入失球代替。
TEAM_STATS_COLUMNS = [
    "team", "matches",
    "home_xg_for", "home_xg_against", "away_xg_for", "away_xg_against",
    "home_gf", "home_ga", "away_gf", "away_ga",
]

#: 近期賽果（所有賽事，用嚟計近 5 場走勢同休息日數）
RECENT_MATCH_COLUMNS = ["team", "date", "opponent", "venue", "competition", "gf", "ga", "result"]

#: 未來賽程（所有賽事，用嚟判斷快車期 / 輪換風險）
SCHEDULE_COLUMNS = ["team", "date", "opponent", "venue", "competition"]

#: 傷停名單。status: Out / Doubtful；is_key: 係咪主力
INJURY_COLUMNS = ["team", "player", "position", "status", "reason", "is_key", "expected_return"]


def empty_frame(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in columns})


def ensure_columns(df: pd.DataFrame | None, columns: list[str]) -> pd.DataFrame:
    """確保 DataFrame 有齊合約欄位（缺嘅補 NaN），並按合約排序。"""
    if df is None or df.empty:
        return empty_frame(columns)
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = pd.NA
    return out[columns]


# ---------------------------------------------------------------------------
# Adapter 抽象類
# ---------------------------------------------------------------------------

class OddsAdapter(ABC):
    """即時盤口 / 賠率來源。"""

    name: str = "base"

    @abstractmethod
    def fetch_odds(self) -> pd.DataFrame:
        """回傳「而家」嘅盤口快照（ODDS_COLUMNS）。"""

    def fetch_opening_odds(self) -> pd.DataFrame | None:
        """可選：回傳開盤盤口。

        大部分免費 API（包括 The Odds API 免費 tier）唔提供開盤線，
        系統會自動將 SQLite 入面「第一次見到」嘅快照當開盤線，所以預設回傳 None。
        """
        return None


class FootballDataAdapter(ABC):
    """球隊基本面：場均數據、近期賽果、賽程。"""

    name: str = "base"

    @abstractmethod
    def get_team_stats(self) -> pd.DataFrame:
        """TEAM_STATS_COLUMNS"""

    @abstractmethod
    def get_recent_matches(self) -> pd.DataFrame:
        """RECENT_MATCH_COLUMNS"""

    @abstractmethod
    def get_upcoming_schedule(self) -> pd.DataFrame:
        """SCHEDULE_COLUMNS"""


class InjuryAdapter(ABC):
    """傷停 / 停賽來源。"""

    name: str = "base"

    @abstractmethod
    def get_injuries(self) -> pd.DataFrame:
        """INJURY_COLUMNS"""


class AdapterError(RuntimeError):
    """Adapter 抓取失敗（例如 API Key 錯 / 超出配額 / 網絡問題）。"""
