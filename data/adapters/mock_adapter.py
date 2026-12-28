"""Mock / Sample Data adapter —— 唔使 API Key 即刻睇到效果。

* 盤口：6 場英超（開波時間相對「而家」生成，所以任何時候打開都係近期賽事），
  包含開盤線同即時盤，有升盤、降盤、水位異動。
* 基本面：20 隊主客場 xG / 入失球、近期賽果、賽程（含快車期）、傷停（含主力缺陣 / 存疑）。

所有球員傷停資料均為【模擬數據】，唔代表真實情況。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from .base import (
    INJURY_COLUMNS, ODDS_COLUMNS, RECENT_MATCH_COLUMNS, SCHEDULE_COLUMNS, TEAM_STATS_COLUMNS,
    FootballDataAdapter, InjuryAdapter, OddsAdapter,
)

# ---------------------------------------------------------------------------
# 今日賽事 + 開盤 / 即時盤
# ---------------------------------------------------------------------------
# 每個 market tuple: (open, current)
#   h2h:    (home, draw, away)
#   ah:     (home_line, home_price, away_price)    # 主隊角度讓球
#   ou:     (line, over_price, under_price)
#   btts:   (yes, no)
#   tt:     {"home": (line, over, under), "away": (line, over, under)}
MOCK_FIXTURES = [
    {
        "home": "Arsenal", "away": "Brighton", "offset_h": 3.0,
        "h2h": ((1.50, 4.40, 6.50), (1.44, 4.75, 7.25)),
        "ah": ((-1.0, 1.95, 1.93), (-1.25, 1.98, 1.90)),
        "ou": ((2.75, 1.92, 1.96), (3.0, 1.97, 1.91)),
        "btts": ((1.85, 1.95), (1.90, 1.90)),
        "tt": ({"home": (1.5, 1.62, 2.25), "away": (0.5, 1.55, 2.40)},
               {"home": (1.5, 1.55, 2.40), "away": (0.5, 1.62, 2.28)}),
    },
    {
        "home": "Liverpool", "away": "Aston Villa", "offset_h": 3.0,
        "h2h": ((1.72, 4.00, 4.60), (1.65, 4.10, 5.00)),
        "ah": ((-0.75, 1.90, 1.98), (-1.0, 2.02, 1.86)),
        "ou": ((3.0, 1.95, 1.93), (3.0, 1.85, 2.03)),
        "btts": ((1.62, 2.25), (1.57, 2.35)),
        "tt": ({"home": (1.5, 1.70, 2.10), "away": (0.5, 1.36, 3.10)},
               {"home": (1.5, 1.65, 2.20), "away": (0.5, 1.33, 3.25)}),
    },
    {
        "home": "Chelsea", "away": "Newcastle", "offset_h": 5.5,
        "h2h": ((2.05, 3.60, 3.50), (2.15, 3.55, 3.30)),
        "ah": ((-0.25, 1.88, 2.00), (-0.25, 1.98, 1.90)),
        "ou": ((2.75, 1.90, 1.98), (2.5, 1.80, 2.08)),
        "btts": ((1.66, 2.15), (1.72, 2.05)),
        "tt": ({"home": (1.5, 2.05, 1.75), "away": (0.5, 1.33, 3.25)},
               {"home": (1.5, 2.15, 1.68), "away": (0.5, 1.30, 3.40)}),
    },
    {
        "home": "Man City", "away": "Everton", "offset_h": 5.5,
        "h2h": ((1.30, 5.75, 10.0), (1.33, 5.50, 9.25)),
        "ah": ((-1.5, 1.88, 2.00), (-1.5, 1.98, 1.90)),
        "ou": ((3.0, 1.90, 1.98), (2.75, 1.86, 2.02)),
        "btts": ((2.10, 1.70), (2.05, 1.73)),
        "tt": ({"home": (2.5, 2.10, 1.70), "away": (0.5, 1.72, 2.05)},
               {"home": (2.5, 2.20, 1.65), "away": (0.5, 1.68, 2.12)}),
    },
    {
        "home": "Tottenham", "away": "Nottingham Forest", "offset_h": 8.0,
        "h2h": ((2.00, 3.70, 3.60), (2.10, 3.60, 3.40)),
        "ah": ((-0.5, 2.00, 1.88), (-0.25, 1.90, 1.98)),
        "ou": ((2.75, 1.85, 2.03), (3.0, 1.92, 1.96)),
        "btts": ((1.60, 2.30), (1.55, 2.40)),
        "tt": ({"home": (1.5, 1.95, 1.83), "away": (0.5, 1.30, 3.40)},
               {"home": (1.5, 2.00, 1.80), "away": (0.5, 1.28, 3.55)}),
    },
    {
        "home": "Fulham", "away": "Man United", "offset_h": 26.0,
        "h2h": ((2.70, 3.50, 2.55), (2.62, 3.45, 2.70)),
        "ah": ((0.0, 1.93, 1.95), (0.0, 1.90, 1.98)),
        "ou": ((2.5, 1.80, 2.05), (2.5, 1.85, 2.00)),
        "btts": ((1.65, 2.18), (1.68, 2.12)),
        "tt": ({"home": (0.5, 1.33, 3.25), "away": (0.5, 1.33, 3.25)},
               {"home": (0.5, 1.35, 3.15), "away": (0.5, 1.31, 3.35)}),
    },
]

# 主客場場均：home_xgf, home_xga, away_xgf, away_xga, home_gf, home_ga, away_gf, away_ga
MOCK_TEAM_STATS = {
    "Arsenal":           (2.15, 0.75, 1.70, 1.00, 2.2, 0.6, 1.8, 0.9),
    "Liverpool":         (2.20, 1.05, 1.75, 1.25, 2.3, 1.0, 1.6, 1.3),
    "Man City":          (2.30, 0.95, 1.80, 1.15, 2.4, 0.9, 1.9, 1.2),
    "Chelsea":           (1.95, 1.10, 1.55, 1.30, 2.0, 1.1, 1.5, 1.4),
    "Newcastle":         (1.85, 1.05, 1.35, 1.40, 1.9, 1.0, 1.3, 1.5),
    "Aston Villa":       (1.70, 1.20, 1.30, 1.45, 1.8, 1.2, 1.2, 1.4),
    "Tottenham":         (1.75, 1.35, 1.40, 1.60, 1.7, 1.4, 1.5, 1.7),
    "Man United":        (1.60, 1.25, 1.25, 1.55, 1.5, 1.3, 1.1, 1.6),
    "Brighton":          (1.65, 1.30, 1.30, 1.50, 1.7, 1.3, 1.2, 1.5),
    "Crystal Palace":    (1.45, 1.20, 1.15, 1.45, 1.3, 1.1, 1.1, 1.4),
    "Fulham":            (1.40, 1.30, 1.10, 1.55, 1.4, 1.2, 1.0, 1.6),
    "Brentford":         (1.55, 1.40, 1.10, 1.75, 1.6, 1.3, 1.1, 1.8),
    "Bournemouth":       (1.50, 1.35, 1.20, 1.65, 1.5, 1.4, 1.2, 1.6),
    "Nottingham Forest": (1.30, 1.30, 1.00, 1.60, 1.3, 1.2, 0.9, 1.5),
    "Everton":           (1.25, 1.25, 0.95, 1.55, 1.2, 1.2, 0.9, 1.6),
    "West Ham":          (1.35, 1.55, 1.05, 1.85, 1.3, 1.6, 1.0, 1.9),
    "Wolves":            (1.20, 1.60, 0.95, 1.90, 1.1, 1.7, 0.9, 2.0),
    "Leeds United":      (1.25, 1.50, 0.90, 1.85, 1.2, 1.5, 0.8, 1.9),
    "Sunderland":        (1.10, 1.45, 0.85, 1.80, 1.1, 1.4, 0.8, 1.8),
    "Burnley":           (1.05, 1.65, 0.80, 2.05, 1.0, 1.7, 0.7, 2.1),
}

# 近況：近 6 場（舊 -> 新）、上場距今日數、下場距今日數、下場賽事、近期有冇打盃賽
MOCK_FORM = {
    "Arsenal":           ("DWWDWW", 4, 3, "Premier League", True),
    "Brighton":          ("WLDWLD", 7, 4, "Premier League", False),
    "Liverpool":         ("LWDWWL", 7, 5, "Premier League", False),
    "Aston Villa":       ("DWLWDL", 3, 3, "Premier League", True),
    "Chelsea":           ("WDWWLW", 4, 3, "Premier League", True),
    "Newcastle":         ("LWWLDW", 7, 4, "Premier League", False),
    "Man City":          ("WWWWDW", 4, 3, "Premier League", True),
    "Everton":           ("DLLDWL", 7, 5, "Premier League", False),
    "Tottenham":         ("WLWLDW", 3, 3, "Premier League", True),
    "Nottingham Forest": ("WDLLWD", 7, 5, "Premier League", False),
    "Fulham":            ("LWDLDW", 7, 4, "Premier League", False),
    "Man United":        ("WLDWWL", 8, 4, "Premier League", False),
}

MOCK_INJURIES = [
    # team, player, position, status, reason, is_key, expected_return
    ("Arsenal", "Ben White", "RB", "Doubtful", "膝傷 [模擬]", False, "賽前體測"),
    ("Arsenal", "Gabriel Jesus", "ST", "Out", "十字韌帶 [模擬]", False, "2月"),
    ("Brighton", "Kaoru Mitoma", "LW", "Out", "腳踝 [模擬]", True, "1月中"),
    ("Brighton", "Lewis Dunk", "CB", "Doubtful", "小腿 [模擬]", True, "賽前體測"),
    ("Liverpool", "Virgil van Dijk", "CB", "Doubtful", "大腿後肌 [模擬]", True, "賽前體測"),
    ("Liverpool", "Conor Bradley", "RB", "Out", "大腿 [模擬]", False, "1月"),
    ("Aston Villa", "Ollie Watkins", "ST", "Out", "大腿後肌 [模擬]", True, "1月初"),
    ("Chelsea", "Cole Palmer", "AM", "Doubtful", "腹股溝 [模擬]", True, "賽前體測"),
    ("Chelsea", "Reece James", "RB", "Out", "大腿 [模擬]", True, "3星期"),
    ("Newcastle", "Sven Botman", "CB", "Out", "膝傷 [模擬]", True, "2月"),
    ("Man City", "Rodri", "DM", "Out", "大腿 [模擬]", True, "1月中"),
    ("Everton", "Jarrad Branthwaite", "CB", "Out", "大腿後肌 [模擬]", True, "1月"),
    ("Tottenham", "Cristian Romero", "CB", "Out", "停賽（累積黃牌）[模擬]", True, "下一場"),
    ("Tottenham", "Dejan Kulusevski", "RW", "Out", "膝傷 [模擬]", False, "2月"),
    ("Nottingham Forest", "Chris Wood", "ST", "Doubtful", "膝傷 [模擬]", True, "賽前體測"),
    ("Man United", "Lisandro Martínez", "CB", "Doubtful", "小腿 [模擬]", True, "賽前體測"),
    ("Man United", "Mason Mount", "AM", "Out", "大腿 [模擬]", False, "1月"),
]

_SCORE_BANK = {"W": [(2, 0), (2, 1), (3, 1), (1, 0)], "D": [(1, 1), (0, 0), (2, 2)], "L": [(0, 1), (1, 2), (0, 2)]}
_OPPONENTS = ["Wolves", "West Ham", "Brentford", "Crystal Palace", "Bournemouth", "Leeds United",
              "Sunderland", "Burnley", "Fulham", "Everton"]


def _anchor_now() -> datetime:
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _match_id(home: str, away: str) -> str:
    return f"mock-{home}-{away}".lower().replace(" ", "_")


class MockOddsAdapter(OddsAdapter):
    name = "mock"

    def __init__(self, bookmaker: str = "MockBook"):
        self.bookmaker = bookmaker

    def _build(self, idx: int) -> pd.DataFrame:
        now = _anchor_now()
        rows: list[dict] = []
        for fx in MOCK_FIXTURES:
            home, away = fx["home"], fx["away"]
            base = {
                "match_id": _match_id(home, away),
                "commence_time": now + timedelta(hours=fx["offset_h"]),
                "home_team": home, "away_team": away, "bookmaker": self.bookmaker,
            }
            h, d, a = fx["h2h"][idx]
            rows += [
                {**base, "market": "h2h", "selection": "home", "line": None, "price": h},
                {**base, "market": "h2h", "selection": "draw", "line": None, "price": d},
                {**base, "market": "h2h", "selection": "away", "line": None, "price": a},
            ]
            line, hp, ap = fx["ah"][idx]
            rows += [
                {**base, "market": "spreads", "selection": "home", "line": line, "price": hp},
                {**base, "market": "spreads", "selection": "away", "line": -line, "price": ap},
            ]
            line, op, up = fx["ou"][idx]
            rows += [
                {**base, "market": "totals", "selection": "over", "line": line, "price": op},
                {**base, "market": "totals", "selection": "under", "line": line, "price": up},
            ]
            y, n = fx["btts"][idx]
            rows += [
                {**base, "market": "btts", "selection": "yes", "line": None, "price": y},
                {**base, "market": "btts", "selection": "no", "line": None, "price": n},
            ]
            for side, (line, op, up) in fx["tt"][idx].items():
                rows += [
                    {**base, "market": "team_totals", "selection": f"{side}_over", "line": line, "price": op},
                    {**base, "market": "team_totals", "selection": f"{side}_under", "line": line, "price": up},
                ]
        return pd.DataFrame(rows, columns=ODDS_COLUMNS)

    def fetch_opening_odds(self) -> pd.DataFrame:
        return self._build(0)

    def fetch_odds(self) -> pd.DataFrame:
        return self._build(1)


class MockFootballDataAdapter(FootballDataAdapter):
    name = "mock"

    def get_team_stats(self) -> pd.DataFrame:
        rows = []
        for team, v in MOCK_TEAM_STATS.items():
            rows.append(dict(zip(TEAM_STATS_COLUMNS, (team, 18, *v))))
        return pd.DataFrame(rows, columns=TEAM_STATS_COLUMNS)

    def get_recent_matches(self) -> pd.DataFrame:
        today = _anchor_now()
        rows = []
        for t_idx, (team, (form, rest, _next, _comp, cup)) in enumerate(MOCK_FORM.items()):
            date = today - timedelta(days=rest)
            # 由新到舊倒推
            for i, res in enumerate(reversed(form)):
                gf, ga = _SCORE_BANK[res][(t_idx + i) % len(_SCORE_BANK[res])]
                comp = "EFL Cup" if (cup and i == 0) else "Premier League"
                rows.append({
                    "team": team, "date": date, "opponent": _OPPONENTS[(t_idx + i) % len(_OPPONENTS)],
                    "venue": "H" if (t_idx + i) % 2 == 0 else "A", "competition": comp,
                    "gf": gf, "ga": ga, "result": res,
                })
                date -= timedelta(days=3 if (cup and i < 2) else 7)
        return pd.DataFrame(rows, columns=RECENT_MATCH_COLUMNS).sort_values(["team", "date"])

    def get_upcoming_schedule(self) -> pd.DataFrame:
        now = _anchor_now()
        rows = []
        for fx in MOCK_FIXTURES:
            ko = now + timedelta(hours=fx["offset_h"])
            for team, opp, venue in ((fx["home"], fx["away"], "H"), (fx["away"], fx["home"], "A")):
                rows.append({"team": team, "date": ko, "opponent": opp, "venue": venue,
                             "competition": "Premier League"})
                _form, _rest, nxt, comp, _cup = MOCK_FORM[team]
                rows.append({"team": team, "date": ko + timedelta(days=nxt), "opponent": "TBC",
                             "venue": "A" if venue == "H" else "H", "competition": comp})
        return pd.DataFrame(rows, columns=SCHEDULE_COLUMNS)


class MockInjuryAdapter(InjuryAdapter):
    name = "mock"

    def get_injuries(self) -> pd.DataFrame:
        return pd.DataFrame(MOCK_INJURIES, columns=INJURY_COLUMNS)
