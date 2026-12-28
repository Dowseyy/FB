"""核心邏輯與 Streamlit AppTest 煙霧測試。"""
from __future__ import annotations

from pathlib import Path

import pytest

from data.adapters.mock_adapter import MockFootballDataAdapter, MockInjuryAdapter, MockOddsAdapter
from data.database import Database
from data.service import DataService
from models.ev import build_value_table, clv_pct, default_selections, expected_value, fair_odds
from models.poisson import adjust_for_team_news, estimate_lambdas, score_matrix
from models.settlement import outcome_distribution, pnl, settle
from utils.board import build_board
from utils.config import Settings
from utils.export import to_csv_bytes
from utils.review import group_stats, luck_analysis, summary


def test_settlement_and_quarter_lines():
    # 讓球 -0.25：主隊和波 → 半輸
    assert settle("讓球", "主", -0.25, 1, 1) == "Half Loss"
    assert settle("讓球", "主", -0.25, 2, 1) == "Win"
    assert settle("讓球", "客", 0.25, 1, 1) == "Half Win"
    # 大小球 2.75：總入 3 球 → 大半贏、細半輸
    assert settle("大小球", "大", 2.75, 2, 1) == "Half Win"
    assert settle("大小球", "細", 2.75, 2, 1) == "Half Loss"
    # 單邊大 1.5 + BTTS
    assert settle("單邊大", "主隊大", 1.5, 2, 0) == "Win"
    assert settle("單邊大", "客隊大", 0.5, 2, 0) == "Loss"
    assert settle("BTTS", "是", None, 1, 1) == "Win"
    assert settle("BTTS", "否", None, 2, 0) == "Win"
    # PnL
    assert pnl(200, 1.90, "Half Win") == pytest.approx(90.0)
    assert pnl(200, 1.90, "Half Loss") == pytest.approx(-100.0)
    assert pnl(200, 1.90, "Push") == 0.0


def test_poisson_and_ev():
    stats = MockFootballDataAdapter().get_team_stats()
    inj = MockInjuryAdapter().get_injuries()
    est = estimate_lambdas(stats, "Arsenal", "Brighton", xg_weight=0.6)
    assert est.home > est.away > 0
    adj = adjust_for_team_news(est, inj, "Arsenal", "Brighton", False, False)
    assert adj.home > 0 and adj.away > 0

    m = score_matrix(adj.home, adj.away)
    assert m.sum() == pytest.approx(1.0)
    dist = outcome_distribution(m, "大小球", "大", 2.5)
    fo = fair_odds(dist)
    assert expected_value(dist, fo) == pytest.approx(0.0, abs=1e-9)
    assert clv_pct(2.05, 1.95) == pytest.approx(2.05 / 1.95 - 1)

    tbl = build_value_table(m, default_selections(-1.0, 2.5), {("大小球", "大", 2.5): fo + 0.3}, "阿仙奴", "白禮頓")
    row = tbl[(tbl["玩法"] == "大小球") & (tbl["選項"] == "大") & (tbl["盤口線"] == 2.5)].iloc[0]
    assert row["EV"] > 0 and bool(row["值博"]) is True


def test_service_board_tracker_and_review(tmp_path: Path):
    settings = Settings(data_source="mock", db_path=tmp_path / "test.db", seed_demo_data=True)
    svc = DataService(settings)
    assert svc.db.count_bets() == 45

    msg = svc.refresh_odds(force=True)
    assert msg and "✅" in msg
    snaps = svc.board_snapshots(days_ahead=3)
    frames = svc.football_frames()
    board, details = build_board(snaps, frames.recent, frames.schedule, frames.injuries)
    assert len(board) == 6 and len(details) == 6

    # 新增一注帶比分 → 自動結算
    new_id = svc.db.insert_bet({
        "bet_date": "2026-12-27", "match_date": "2026-12-27",
        "home_team": "Arsenal", "away_team": "Brighton",
        "market": "讓球", "side": "主", "line": -1.0,
        "stake": 100, "odds": 1.95, "closing_odds": 1.85,
        "home_goals": 2, "away_goals": 0,
    })
    bets = svc.db.list_bets()
    inserted = bets[bets["id"] == new_id].iloc[0]
    assert inserted["result"] == "Win"
    assert inserted["pnl"] == pytest.approx(95.0)
    assert inserted["clv"] > 0

    # 復盤與 CSV 匯出
    s = summary(bets)
    assert s["n"] == 43 and s["pending_n"] == 3
    g = group_stats(bets, "market")
    assert set(g["market"]).issuperset({"讓球", "大小球", "單邊大", "BTTS"})
    luck = luck_analysis(bets)
    assert "判斷" in luck.columns and not luck.empty
    csv_bytes = to_csv_bytes(luck)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8-SIG


def test_streamlit_app_renders_without_exception(tmp_path: Path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("DATA_SOURCE", "mock")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "app_test.db"))
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception, f"Streamlit AppTest raised exceptions: {at.exception}"
    assert not at.error, f"Streamlit AppTest rendered errors: {at.error}"
    tab_labels = {t.label for t in at.tabs}
    for expected in (
        "📡 今日盤口與基本面雷達",
        "🧮 理論盤口與 EV 試算器",
        "📒 投注紀錄表",
        "📊 賽後復盤報告",
    ):
        assert expected in tab_labels


def test_fpl_adapters_and_factory(monkeypatch):
    from data.adapters import factory, fpl_adapter

    sample_bootstrap = {
        "teams": [{"id": 1, "name": "Arsenal"}, {"id": 2, "name": "Man Utd"}],
        "elements": [
            {
                "team": 1, "first_name": "Bukayo", "second_name": "Saka", "web_name": "Saka",
                "element_type": 3, "status": "d", "chance_of_playing_next_round": 50,
                "news": "Hamstring - 50% chance", "minutes": 1400, "selected_by_percent": "32.5",
            },
            {
                "team": 2, "first_name": "Lisandro", "second_name": "Martinez", "web_name": "Martínez",
                "element_type": 2, "status": "i", "chance_of_playing_next_round": 0,
                "news": "Calf injury", "minutes": 1100, "selected_by_percent": "4.2",
            },
            {
                "team": 2, "first_name": "Loan", "second_name": "Player", "web_name": "Loanee",
                "element_type": 4, "status": "u", "chance_of_playing_next_round": 0,
                "news": "On loan", "minutes": 0, "selected_by_percent": "0.1",
            },
        ],
    }
    sample_fixtures = [
        {"kickoff_time": "2026-12-20T15:00:00Z", "finished": True, "team_h": 1, "team_a": 2, "team_h_score": 2, "team_a_score": 0},
        {"kickoff_time": "2027-01-02T15:00:00Z", "finished": False, "team_h": 2, "team_a": 1, "team_h_score": None, "team_a_score": None},
    ]

    def fake_get(path: str, timeout: int = 15):
        return sample_bootstrap if "bootstrap-static" in path else sample_fixtures

    monkeypatch.setattr(fpl_adapter, "_fpl_get", fake_get)

    inj = fpl_adapter.FplInjuryAdapter().get_injuries()
    assert len(inj) == 2  # Loanee with 0 min & status 'u' filtered out
    saka = inj[inj["player"] == "Saka"].iloc[0]
    assert saka["team"] == "Arsenal" and saka["status"] == "Doubtful" and bool(saka["is_key"]) is True
    martinez = inj[inj["player"] == "Martínez"].iloc[0]
    assert martinez["team"] == "Man United" and martinez["position"] == "D" and martinez["status"] == "Out"

    fb = fpl_adapter.FplFootballDataAdapter()
    stats = fb.get_team_stats()
    assert set(stats["team"]) == {"Arsenal", "Man United"}
    assert len(fb.get_recent_matches()) == 2
    assert len(fb.get_upcoming_schedule()) == 2

    # Live mode without keys auto-falls back to keyless ESPN odds + FPL stats/injuries
    live_no_keys = Settings(data_source="live", odds_api_key="", football_data_api_key="", api_football_key="")
    bundle = factory.build_adapters(live_no_keys)
    assert bundle.odds.name == "espn-public"
    assert bundle.football.name == "fpl-official"
    assert bundle.injuries.name == "fpl-official"

    # Mixed mode: mock odds + keyless FPL injuries
    mixed = Settings(data_source="mock", injury_source="fpl")
    bundle2 = factory.build_adapters(mixed)
    assert bundle2.odds.name == "mock"
    assert bundle2.football.name == "mock"
    assert bundle2.injuries.name == "fpl-official"


def test_api_football_odds_adapter(monkeypatch):
    from data.adapters import api_football_odds_adapter, factory

    adapter = api_football_odds_adapter.ApiFootballOddsAdapter(api_key="demo-key", season="2026")

    def fake_get(path: str, params: dict):
        if path == "/fixtures":
            return {
                "response": [{
                    "fixture": {"id": 999, "date": "2026-12-30T20:00:00+00:00"},
                    "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Nott'm Forest"}},
                }]
            }
        return {
            "paging": {"current": 1, "total": 1},
            "response": [{
                "fixture": {"id": 999},
                "bookmakers": [{
                    "id": 8,
                    "name": "Bet365",
                    "bets": [
                        {"id": 1, "name": "Match Winner", "values": [
                            {"value": "Home", "odd": "1.55"},
                            {"value": "Draw", "odd": "4.20"},
                            {"value": "Away", "odd": "6.00"},
                        ]},
                        {"id": 4, "name": "Asian Handicap", "values": [
                            {"value": "Home -0.5", "odd": "1.55"},
                            {"value": "Away +0.5", "odd": "2.45"},
                            {"value": "Home -1", "odd": "1.92"},
                            {"value": "Away +1", "odd": "1.96"},
                        ]},
                        {"id": 5, "name": "Goals Over/Under", "values": [
                            {"value": "Over 1.5", "odd": "1.25"},
                            {"value": "Under 1.5", "odd": "3.80"},
                            {"value": "Over 2.5", "odd": "1.88"},
                            {"value": "Under 2.5", "odd": "1.98"},
                        ]},
                        {"id": 8, "name": "Both Teams Score", "values": [
                            {"value": "Yes", "odd": "1.85"},
                            {"value": "No", "odd": "1.95"},
                        ]},
                        {"id": 16, "name": "Total - Home", "values": [
                            {"value": "Over 1.5", "odd": "1.65"},
                            {"value": "Under 1.5", "odd": "2.15"},
                        ]},
                    ],
                }],
            }],
        }

    monkeypatch.setattr(adapter, "_get", fake_get)
    df = adapter.fetch_odds()
    assert not df.empty
    assert set(df["home_team"]) == {"Arsenal"}
    assert set(df["away_team"]) == {"Nottingham Forest"}
    # Should pick balanced main AH line (-1 / +1) and main O/U line (2.5)
    ah_home = df[(df["market"] == "spreads") & (df["selection"] == "home")].iloc[0]
    assert ah_home["line"] == pytest.approx(-1.0) and ah_home["price"] == pytest.approx(1.92)
    ou_over = df[(df["market"] == "totals") & (df["selection"] == "over")].iloc[0]
    assert ou_over["line"] == pytest.approx(2.5) and ou_over["price"] == pytest.approx(1.88)
    assert len(df[df["market"] == "btts"]) == 2
    assert len(df[df["market"] == "team_totals"]) == 2

    # Factory routing
    s = Settings(data_source="live", odds_source="api_football", api_football_key="demo-key")
    bundle = factory.build_adapters(s)
    assert bundle.odds.name == "api-football"


def test_espn_odds_adapter(monkeypatch):
    from data.adapters import espn_odds_adapter

    assert espn_odds_adapter.american_to_decimal("+150") == pytest.approx(2.5)
    assert espn_odds_adapter.american_to_decimal("-200") == pytest.approx(1.5)
    assert espn_odds_adapter.parse_line("o2.5") == pytest.approx(2.5)
    assert espn_odds_adapter.parse_line("-0.5") == pytest.approx(-0.5)

    sample_events = [{
        "id": "401879186",
        "date": "2026-12-29T19:30Z",
        "competitions": [{
            "competitors": [
                {"homeAway": "home", "team": {"displayName": "Tottenham Hotspur"}},
                {"homeAway": "away", "team": {"displayName": "Brighton & Hove Albion"}},
            ],
            "odds": [{
                "overUnder": 2.5,
                "provider": {"name": "DraftKings"},
                "moneyline": {
                    "home": {"open": {"odds": "+150"}, "close": {"odds": "+180"}},
                    "draw": {"open": {"odds": "+255"}, "close": {"odds": "+240"}},
                    "away": {"open": {"odds": "+160"}, "close": {"odds": "+155"}},
                },
                "pointSpread": {
                    "home": {"open": {"line": "-0.5", "odds": "+130"}, "close": {"line": "+0.5", "odds": "-190"}},
                    "away": {"open": {"line": "+0.5", "odds": "-205"}, "close": {"line": "-0.5", "odds": "+135"}},
                },
                "total": {
                    "over": {"open": {"line": "o2.5", "odds": "-145"}, "close": {"line": "o2.5", "odds": "-120"}},
                    "under": {"open": {"line": "u2.5", "odds": "+105"}, "close": {"line": "u2.5", "odds": "-105"}},
                },
            }],
        }],
    }]

    adapter = espn_odds_adapter.EspnOddsAdapter()
    monkeypatch.setattr(adapter, "_fetch_events", lambda: sample_events)
    df_open = adapter.fetch_opening_odds()
    df_cur = adapter.fetch_odds()
    assert len(df_open) == 7 and len(df_cur) == 7
    assert set(df_open["home_team"]) == {"Tottenham"}
    assert set(df_open["away_team"]) == {"Brighton"}
    open_ah = df_open[(df_open["market"] == "spreads") & (df_open["selection"] == "home")].iloc[0]
    cur_ah = df_cur[(df_cur["market"] == "spreads") & (df_cur["selection"] == "home")].iloc[0]
    assert open_ah["line"] == pytest.approx(-0.5) and cur_ah["line"] == pytest.approx(0.5)



