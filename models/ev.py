"""公平賠率、EV、Kelly、CLV、去水（remove vig）。"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .settlement import format_selection, outcome_distribution


def implied_prob(odds: float) -> float:
    return 1.0 / odds if odds and odds > 1 else float("nan")


def remove_vig(odds: list[float]) -> list[float]:
    """比例法去水，回傳無水機率。"""
    inv = [1 / o for o in odds]
    total = sum(inv)
    return [x / total for x in inv]


def overround(odds: list[float]) -> float:
    return sum(1 / o for o in odds) - 1


def _effective(dist: dict[str, float]) -> tuple[float, float]:
    """將半贏 / 半輸折算成等效勝 / 負機率（走盤忽略）。"""
    pw = dist["Win"] + 0.5 * dist["Half Win"]
    pl = dist["Loss"] + 0.5 * dist["Half Loss"]
    return pw, pl


def fair_odds(dist: dict[str, float]) -> float:
    """令 EV = 0 嘅賠率：o = 1 + 等效負 / 等效勝。"""
    pw, pl = _effective(dist)
    return 1 + pl / pw if pw > 0 else float("inf")


def expected_value(dist: dict[str, float], odds: float) -> float:
    """每 1 單位注碼嘅期望回報（0.05 = +5% EV）。"""
    pw, pl = _effective(dist)
    return pw * (odds - 1) - pl


def kelly_fraction(dist: dict[str, float], odds: float) -> float:
    pw, pl = _effective(dist)
    b = odds - 1
    if b <= 0:
        return 0.0
    return max((b * pw - pl) / b, 0.0)


def clv_pct(bet_odds: float, closing_odds: float) -> float:
    """Closing Line Value：下注賠率 / 收盤賠率 - 1（正數 = 跑贏收盤線）。"""
    if not bet_odds or not closing_odds or pd.isna(bet_odds) or pd.isna(closing_odds) or closing_odds <= 1:
        return float("nan")
    return bet_odds / closing_odds - 1


# ---------------------------------------------------------------------------
# Model & Value 表
# ---------------------------------------------------------------------------

def default_selections(ah_line: float, ou_line: float) -> list[tuple[str, str, float | None]]:
    sels: list[tuple[str, str, float | None]] = [
        ("主客和", "主", None), ("主客和", "和", None), ("主客和", "客", None),
        ("讓球", "主", ah_line), ("讓球", "客", -ah_line),
        ("大小球", "大", 2.5), ("大小球", "細", 2.5),
    ]
    if not math.isclose(ou_line, 2.5):
        sels += [("大小球", "大", ou_line), ("大小球", "細", ou_line)]
    sels += [
        ("單邊大", "主隊大", 0.5), ("單邊大", "主隊大", 1.5),
        ("單邊大", "客隊大", 0.5), ("單邊大", "客隊大", 1.5),
        ("BTTS", "是", None), ("BTTS", "否", None),
    ]
    return sels


def build_value_table(matrix: np.ndarray, selections: list[tuple[str, str, float | None]],
                      book_odds: dict[tuple[str, str, float | None], float],
                      home: str, away: str, min_edge: float = 0.0) -> pd.DataFrame:
    rows = []
    for market, side, line in selections:
        dist = outcome_distribution(matrix, market, side, line)
        fo = fair_odds(dist)
        bo = book_odds.get((market, side, line))
        ev = expected_value(dist, bo) if bo else float("nan")
        rows.append({
            "玩法": market, "選項": side, "盤口線": line,
            "描述": format_selection(market, side, line, home, away),
            "模型勝率": dist["Win"] + dist["Half Win"],
            "走盤率": dist["Push"],
            "公平賠率": fo,
            "莊家賠率": bo if bo else float("nan"),
            "莊家隱含機率": implied_prob(bo) if bo else float("nan"),
            "EV": ev,
            "Kelly": kelly_fraction(dist, bo) if bo else float("nan"),
            "值博": bool(bo) and ev > min_edge,
        })
    return pd.DataFrame(rows)
