"""注單結算邏輯（支援亞洲盤 0.25 / 0.75 分盤）。

同一套邏輯同時用喺：
* Bet Tracker：輸入最終比分 → 自動結算 Win / Half Win / Push / Half Loss / Loss
* Poisson 模型：對每個比分格計結果 → 得出各結果機率 → 公平賠率 / EV
* 賽後復盤：用實際 xG 重算「應得勝率」，分辨運氣 vs 眼光
"""
from __future__ import annotations

import math

import numpy as np

MARKETS = ["主客和", "讓球", "大小球", "單邊大", "BTTS"]
SIDES_BY_MARKET: dict[str, list[str]] = {
    "主客和": ["主", "和", "客"],
    "讓球": ["主", "客"],
    "大小球": ["大", "細"],
    "單邊大": ["主隊大", "主隊細", "客隊大", "客隊細"],
    "BTTS": ["是", "否"],
}
ALL_SIDES = sorted({s for v in SIDES_BY_MARKET.values() for s in v}, key=lambda s: (len(s), s))
LINE_MARKETS = {"讓球", "大小球", "單邊大"}

RESULTS = ["Pending", "Win", "Half Win", "Push", "Half Loss", "Loss"]
SETTLED_RESULTS = ["Win", "Half Win", "Push", "Half Loss", "Loss"]

#: 每 1 單位注碼嘅回報系數（Win/Half Win 乘 (odds-1)）
_WIN_SHARE = {"Win": 1.0, "Half Win": 0.5}
_LOSS_SHARE = {"Loss": 1.0, "Half Loss": 0.5}


def is_valid(market: str, side: str, line: float | None) -> bool:
    if market not in SIDES_BY_MARKET or side not in SIDES_BY_MARKET[market]:
        return False
    if market in LINE_MARKETS:
        return line is not None and not (isinstance(line, float) and math.isnan(line))
    return True


def split_line(line: float) -> tuple[float, float]:
    """0.25 / 0.75 分盤拆成兩個半注；整數 / 半球盤返回兩個相同線。"""
    q = round(line * 4)
    if q % 2 != 0:  # quarter line
        return (q - 1) / 4, (q + 1) / 4
    return line, line


def _margin(market: str, side: str, line: float, hg, ag):
    """回傳「贏盤差」：>0 贏、=0 走盤、<0 輸（支援 numpy array）。"""
    if market == "讓球":
        return (hg - ag + line) if side == "主" else (ag - hg + line)
    if market == "大小球":
        total = hg + ag
        return (total - line) if side == "大" else (line - total)
    if market == "單邊大":
        goals = hg if side.startswith("主") else ag
        return (goals - line) if side.endswith("大") else (line - goals)
    raise ValueError(f"未支援玩法：{market}")


def _binary_win(market: str, side: str, hg, ag):
    if market == "主客和":
        return {"主": hg > ag, "和": hg == ag, "客": hg < ag}[side]
    if market == "BTTS":
        both = np.logical_and(np.asarray(hg) > 0, np.asarray(ag) > 0)
        res = both if side == "是" else ~both
        return res if isinstance(hg, np.ndarray) else bool(res)
    raise ValueError(market)


def settle(market: str, side: str, line: float | None, hg: int, ag: int) -> str:
    """以最終比分結算單一注單。"""
    if not is_valid(market, side, line):
        raise ValueError(f"玩法 / 選項 / 盤口線唔合法：{market} {side} {line}")
    if market in ("主客和", "BTTS"):
        return "Win" if _binary_win(market, side, hg, ag) else "Loss"
    l1, l2 = split_line(float(line))
    s = int(np.sign(_margin(market, side, l1, hg, ag)) + np.sign(_margin(market, side, l2, hg, ag)))
    return {2: "Win", 1: "Half Win", 0: "Push", -1: "Half Loss", -2: "Loss"}[s]


def outcome_distribution(matrix: np.ndarray, market: str, side: str, line: float | None) -> dict[str, float]:
    """畀一個比分機率矩陣 P[主入球, 客入球]，計出該選項各結算結果嘅機率。"""
    n_h, n_a = matrix.shape
    hg, ag = np.meshgrid(np.arange(n_h), np.arange(n_a), indexing="ij")
    if market in ("主客和", "BTTS"):
        win = np.asarray(_binary_win(market, side, hg, ag), dtype=bool)
        pw = float(matrix[win].sum())
        return {"Win": pw, "Half Win": 0.0, "Push": 0.0, "Half Loss": 0.0, "Loss": float(matrix.sum()) - pw}
    l1, l2 = split_line(float(line))
    s = np.sign(_margin(market, side, l1, hg, ag)) + np.sign(_margin(market, side, l2, hg, ag))
    return {
        "Win": float(matrix[s == 2].sum()),
        "Half Win": float(matrix[s == 1].sum()),
        "Push": float(matrix[s == 0].sum()),
        "Half Loss": float(matrix[s == -1].sum()),
        "Loss": float(matrix[s == -2].sum()),
    }


def pnl(stake: float, odds: float, result: str) -> float:
    """淨盈虧（Pending 當 0）。"""
    if result in _WIN_SHARE:
        return stake * (odds - 1) * _WIN_SHARE[result]
    if result in _LOSS_SHARE:
        return -stake * _LOSS_SHARE[result]
    return 0.0


def format_selection(market: str, side: str, line: float | None, home: str = "主", away: str = "客") -> str:
    """產生易讀嘅選項名，例如「阿仙奴 -1.25」/「大 2.5」/「主隊大 1.5」。"""
    def fmt(x: float) -> str:
        return f"{x:+g}" if market == "讓球" else f"{x:g}"

    if market == "主客和":
        return {"主": f"{home} 勝", "和": "和局", "客": f"{away} 勝"}[side]
    if market == "BTTS":
        return f"兩隊入球：{side}"
    if market == "讓球":
        team = home if side == "主" else away
        return f"{team} {fmt(line)}"
    if market == "單邊大":
        team = home if side.startswith("主") else away
        return f"{team} {'大' if side.endswith('大') else '細'} {fmt(line)}"
    return f"{side} {fmt(line)}"
