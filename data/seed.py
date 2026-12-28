"""示範數據：模擬過去約 12 星期嘅英超投注紀錄 + 今日幾張未結算注單。

用固定隨機種子生成（每次一樣），比分由 Poisson(xG) 抽樣 → 自然出現
「xG 大勝但輸波」「好彩贏」等 Variance 案例，方便睇復盤效果。
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from data.adapters.mock_adapter import MOCK_FIXTURES, MockFootballDataAdapter
from models.ev import fair_odds
from models.poisson import estimate_lambdas, score_matrix
from models.settlement import outcome_distribution

DEMO_SEED = 11
N_SETTLED = 42

_MARKET_WEIGHTS = {"讓球": 0.34, "大小球": 0.28, "單邊大": 0.16, "BTTS": 0.12, "主客和": 0.10}


def _quarter(x: float) -> float:
    return round(x * 4) / 4


def _edge_mu(market: str, key_injury: bool, congestion: bool) -> float:
    """示範用「真實 edge」：讓球 + 傷停情報有優勢；快車期買大小球最易中伏。"""
    mu = {"讓球": 0.02, "大小球": 0.0, "單邊大": 0.025, "BTTS": -0.03, "主客和": -0.01}[market]
    if key_injury and market in ("讓球", "單邊大"):
        mu += 0.04
    if congestion and market == "大小球":
        mu -= 0.07
    return mu


def generate_demo_bets(seed: int = DEMO_SEED, n: int = N_SETTLED, today: date | None = None) -> list[dict]:
    rng = np.random.default_rng(seed)
    today = today or date.today()
    stats = MockFootballDataAdapter().get_team_stats()
    teams = stats["team"].tolist()
    markets, weights = list(_MARKET_WEIGHTS), list(_MARKET_WEIGHTS.values())

    bets: list[dict] = []
    for i in range(n):
        match_day = today - timedelta(days=int(84 - i * 84 / n) + 1)
        home, away = rng.choice(teams, size=2, replace=False).tolist()
        lam = estimate_lambdas(stats, home, away)
        key_injury = bool(rng.random() < 0.35)
        congestion = bool(rng.random() < 0.30)
        market = str(rng.choice(markets, p=weights))

        if market == "讓球":
            side = str(rng.choice(["主", "客"]))
            home_line = _quarter(-(lam.home - lam.away) * 0.9)
            line = home_line if side == "主" else -home_line
        elif market == "大小球":
            side = str(rng.choice(["大", "細"], p=[0.65, 0.35]))
            line = float(rng.choice([2.5, 2.75, 3.0], p=[0.6, 0.2, 0.2]))
        elif market == "單邊大":
            side = str(rng.choice(["主隊大", "客隊大"], p=[0.6, 0.4]))
            line = float(rng.choice([0.5, 1.5], p=[0.55, 0.45]))
        elif market == "BTTS":
            side, line = str(rng.choice(["是", "否"], p=[0.7, 0.3])), None
        else:
            side, line = str(rng.choice(["主", "和", "客"], p=[0.6, 0.15, 0.25])), None

        matrix = score_matrix(lam.home, lam.away)
        fo = fair_odds(outcome_distribution(matrix, market, side, line))
        edge = rng.normal(_edge_mu(market, key_injury, congestion), 0.03)
        odds = round(max(fo * (1 + edge), 1.25), 2)
        clv = rng.normal(edge * 0.6, 0.025)
        closing = round(max(odds / (1 + clv), 1.15), 2)

        # 賽後過程：真實 xG 圍繞 λ 波動，比分由 Poisson(xG) 抽
        xg_h = round(float(lam.home * rng.lognormal(0, 0.28)), 2)
        xg_a = round(float(lam.away * rng.lognormal(0, 0.28)), 2)
        hg, ag = int(rng.poisson(xg_h)), int(rng.poisson(xg_a))
        red = str(rng.choice(["", "主", "客"], p=[0.9, 0.05, 0.05]))
        pen = str(rng.choice(["", "主", "客"], p=[0.84, 0.08, 0.08]))

        notes = []
        if key_injury:
            notes.append("對手主力缺陣" if rng.random() < 0.6 else "本方主力存疑")
        if congestion:
            notes.append("快車期 / 三日兩賽")
        if red:
            notes.append(f"{'主' if red == '主' else '客'}隊紅牌")

        bets.append({
            "bet_date": match_day - timedelta(days=int(rng.integers(0, 3))),
            "match_date": match_day,
            "home_team": home, "away_team": away,
            "market": market, "side": side, "line": line,
            "stake": float(rng.choice([100, 150, 200, 250, 300])),
            "odds": odds, "closing_odds": closing,
            "key_injury": key_injury, "congestion": congestion,
            "notes": "；".join(notes),
            "home_goals": hg, "away_goals": ag,
            "home_xg": xg_h, "away_xg": xg_a,
            "home_shots": int(max(xg_h * 8 + rng.normal(3, 2), 2)),
            "away_shots": int(max(xg_a * 8 + rng.normal(3, 2), 1)),
            "home_possession": round(float(np.clip(50 + (lam.home - lam.away) * 9 + rng.normal(0, 5), 28, 74)), 1),
            "red_card": red, "penalty": pen, "review_tag": "",
        })

    # 今日未結算注單（對應 Mock 盤口嘅賽事）
    by_home = {fx["home"]: fx for fx in MOCK_FIXTURES}
    pending = [
        ("Arsenal", "讓球", "主", by_home["Arsenal"]["ah"][1][0], 1.98, 200, True, False, "白禮頓三笘薰缺陣，主隊升盤跟市"),
        ("Liverpool", "大小球", "大", by_home["Liverpool"]["ou"][1][0], 1.85, 150, True, True, "Villa 快車期 + 雲迪積存疑"),
        ("Chelsea", "BTTS", "是", None, 1.72, 100, True, True, "車路士 Palmer 存疑，留意收盤"),
    ]
    for home, market, side, line, odds, stake, inj, cong, note in pending:
        fx = by_home[home]
        bets.append({
            "bet_date": today, "match_date": today, "home_team": home, "away_team": fx["away"],
            "market": market, "side": side, "line": line, "stake": float(stake), "odds": odds,
            "closing_odds": None, "key_injury": inj, "congestion": cong, "notes": note,
            "result": "Pending", "red_card": "", "penalty": "", "review_tag": "",
        })
    return bets


def seed_demo_bets(db) -> int:
    bets = generate_demo_bets()
    db.insert_bets(bets)
    return len(bets)
