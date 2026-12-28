"""Daily Board 計算：盤口共識、開盤 vs 即時、異動方向、基本面標籤（傷停 / 快車期 / 近況）。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from utils.team_names import team_zh

PROB_MOVE = 0.02     # 隱含機率變動 ≥ 2pp 視為明顯
PRICE_MOVE = 0.04    # 同一條線水位變動 ≥ 0.04 視為明顯

#: Odds API selection -> (玩法, 選項)
SELECTION_MAP = {
    ("h2h", "home"): ("主客和", "主"), ("h2h", "draw"): ("主客和", "和"), ("h2h", "away"): ("主客和", "客"),
    ("spreads", "home"): ("讓球", "主"), ("spreads", "away"): ("讓球", "客"),
    ("totals", "over"): ("大小球", "大"), ("totals", "under"): ("大小球", "細"),
    ("btts", "yes"): ("BTTS", "是"), ("btts", "no"): ("BTTS", "否"),
    ("team_totals", "home_over"): ("單邊大", "主隊大"), ("team_totals", "home_under"): ("單邊大", "主隊細"),
    ("team_totals", "away_over"): ("單邊大", "客隊大"), ("team_totals", "away_under"): ("單邊大", "客隊細"),
}


def _mode_line(s: pd.Series):
    s = s.dropna()
    if s.empty:
        return np.nan
    return s.mode().iloc[0]


def consensus(snapshots: pd.DataFrame) -> pd.DataFrame:
    """多間莊家 → 每個快照時間每個選項：主流盤口線（眾數）+ 該線中位數賠率。"""
    if snapshots.empty:
        return snapshots
    keys = ["fetched_at", "match_id", "market", "selection"]
    main_line = snapshots.groupby(keys, dropna=False)["line"].agg(_mode_line).rename("main_line").reset_index()
    df = snapshots.merge(main_line, on=keys, how="left")
    df = df[(df["line"].isna() & df["main_line"].isna()) | (df["line"] == df["main_line"])]
    out = df.groupby(keys, dropna=False).agg(
        line=("main_line", "first"), price=("price", "median"), n_books=("bookmaker", "nunique"),
        commence_time=("commence_time", "last"), home_team=("home_team", "last"), away_team=("away_team", "last"),
    ).reset_index()
    return out


def open_vs_current(snapshots: pd.DataFrame) -> pd.DataFrame:
    cons = consensus(snapshots)
    if cons.empty:
        return cons
    cons = cons.sort_values("fetched_at")
    g = cons.groupby(["match_id", "market", "selection"])
    first, last = g.first(), g.last()
    out = pd.DataFrame({
        "open_line": first["line"], "open_price": first["price"],
        "cur_line": last["line"], "cur_price": last["price"],
        "opened_at": first["fetched_at"], "updated_at": last["fetched_at"],
        "commence_time": last["commence_time"], "home_team": last["home_team"],
        "away_team": last["away_team"], "n_books": last["n_books"],
    }).reset_index()
    return out


def _get(oc: pd.DataFrame, market: str, sel: str) -> pd.Series | None:
    row = oc[(oc["market"] == market) & (oc["selection"] == sel)]
    return None if row.empty else row.iloc[0]


def _fmt_line(x, signed: bool = False) -> str:
    if x is None or pd.isna(x):
        return "-"
    return f"{x:+g}" if signed and x != 0 else f"{x:g}"


def movement_tags(oc: pd.DataFrame) -> list[str]:
    tags: list[str] = []
    h, d, a = (_get(oc, "h2h", s) for s in ("home", "draw", "away"))
    if h is not None and a is not None and d is not None:
        def nv(col):
            inv = [1 / r[col] for r in (h, d, a)]
            return [x / sum(inv) for x in inv]
        po, pc = nv("open_price"), nv("cur_price")
        if pc[0] - po[0] >= PROB_MOVE:
            tags.append(f"主勝受捧 ▲{(pc[0] - po[0]) * 100:.1f}pp")
        if pc[2] - po[2] >= PROB_MOVE:
            tags.append(f"客勝受捧 ▲{(pc[2] - po[2]) * 100:.1f}pp")

    s = _get(oc, "spreads", "home")
    if s is not None and pd.notna(s["open_line"]):
        if s["cur_line"] < s["open_line"]:
            tags.append(f"主隊升盤 {_fmt_line(s['open_line'], True)}→{_fmt_line(s['cur_line'], True)}")
        elif s["cur_line"] > s["open_line"]:
            tags.append(f"主隊降盤 {_fmt_line(s['open_line'], True)}→{_fmt_line(s['cur_line'], True)}")
        elif s["cur_price"] <= s["open_price"] - PRICE_MOVE:
            tags.append("主隊水位跌（資金入主）")
        elif s["cur_price"] >= s["open_price"] + PRICE_MOVE:
            tags.append("主隊水位升（資金入客）")

    t = _get(oc, "totals", "over")
    if t is not None and pd.notna(t["open_line"]):
        if t["cur_line"] > t["open_line"]:
            tags.append(f"大小升盤 {_fmt_line(t['open_line'])}→{_fmt_line(t['cur_line'])}")
        elif t["cur_line"] < t["open_line"]:
            tags.append(f"大小降盤 {_fmt_line(t['open_line'])}→{_fmt_line(t['cur_line'])}")
        elif t["cur_price"] <= t["open_price"] - PRICE_MOVE:
            tags.append("大波受捧")
        elif t["cur_price"] >= t["open_price"] + PRICE_MOVE:
            tags.append("細波受捧")
    return tags


# ---------------------------------------------------------------------------
# 基本面
# ---------------------------------------------------------------------------

@dataclass
class TeamContext:
    team: str
    form: str            # 近 5 場（舊→新），例如 "WDWWL"
    form_points: int
    gf5: int
    ga5: int
    rest_days: float | None
    next_days: float | None
    next_comp: str
    matches_14d: int
    congested: bool
    key_out: list[str]
    key_doubt: list[str]
    other_out: int

    @property
    def congestion_label(self) -> str:
        parts = []
        if self.rest_days is not None:
            parts.append(f"休{self.rest_days:.0f}日")
        if self.next_days is not None:
            parts.append(f"{self.next_days:.0f}日後再戰")
        return ("⚠️ " if self.congested else "") + " / ".join(parts)

    @property
    def injury_label(self) -> str:
        bits = [f"❌{p}" for p in self.key_out] + [f"❓{p}" for p in self.key_doubt]
        if self.other_out:
            bits.append(f"+{self.other_out} 非主力")
        return "  ".join(bits) if bits else "—"

    @property
    def has_key_absence(self) -> bool:
        return bool(self.key_out or self.key_doubt)


def team_context(team: str, kickoff: pd.Timestamp, recent: pd.DataFrame, schedule: pd.DataFrame,
                 injuries: pd.DataFrame) -> TeamContext:
    r = recent[(recent["team"] == team)].copy() if not recent.empty else recent
    if not r.empty:
        r["date"] = pd.to_datetime(r["date"], utc=True)
        r = r[r["date"] < kickoff].sort_values("date")
    last5 = r.tail(5) if not r.empty else r
    form = "".join(last5["result"].astype(str)) if not last5.empty else ""
    pts = sum({"W": 3, "D": 1}.get(c, 0) for c in form)
    rest = (kickoff - r["date"].iloc[-1]).total_seconds() / 86400 if not r.empty else None
    m14 = int((r["date"] >= kickoff - pd.Timedelta(days=14)).sum()) if not r.empty else 0

    s = schedule[schedule["team"] == team].copy() if not schedule.empty else schedule
    nxt, comp = None, ""
    if not s.empty:
        s["date"] = pd.to_datetime(s["date"], utc=True)
        s = s[s["date"] > kickoff + pd.Timedelta(hours=3)].sort_values("date")
        if not s.empty:
            nxt = (s["date"].iloc[0] - kickoff).total_seconds() / 86400
            comp = str(s["competition"].iloc[0])

    congested = bool((rest is not None and rest <= 3.5) or (nxt is not None and nxt <= 3.5) or m14 >= 4)

    inj = injuries[injuries["team"] == team] if not injuries.empty else injuries
    key = inj[inj["is_key"].astype(bool)] if not inj.empty else inj
    fmt = lambda row: f"{row.player}({row.position})" if row.position else str(row.player)  # noqa: E731
    key_out = [fmt(x) for x in key.itertuples() if x.status == "Out"] if not key.empty else []
    key_doubt = [fmt(x) for x in key.itertuples() if x.status != "Out"] if not key.empty else []
    other = int((~inj["is_key"].astype(bool) & (inj["status"] == "Out")).sum()) if not inj.empty else 0

    return TeamContext(team, form, pts,
                       int(last5["gf"].sum()) if not last5.empty else 0,
                       int(last5["ga"].sum()) if not last5.empty else 0,
                       rest, nxt, comp, m14, congested, key_out, key_doubt, other)


def form_badges(form: str) -> str:
    return "".join({"W": "🟢", "D": "⚪", "L": "🔴"}.get(c, "·") for c in form)


# ---------------------------------------------------------------------------
# 組裝 Board
# ---------------------------------------------------------------------------

def build_board(snapshots: pd.DataFrame, recent: pd.DataFrame, schedule: pd.DataFrame,
                injuries: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, dict]]:
    """回傳 (board 表, 每場詳情 dict)。"""
    oc = open_vs_current(snapshots)
    if oc.empty:
        return pd.DataFrame(), {}
    rows, details = [], {}
    for match_id, g in oc.groupby("match_id"):
        first = g.iloc[0]
        home, away, ko = first["home_team"], first["away_team"], first["commence_time"]
        hc = team_context(home, ko, recent, schedule, injuries)
        ac = team_context(away, ko, recent, schedule, injuries)
        tags = movement_tags(g)

        h, d, a = (_get(g, "h2h", s) for s in ("home", "draw", "away"))
        sp, tot = _get(g, "spreads", "home"), _get(g, "totals", "over")
        sp_a, tot_u = _get(g, "spreads", "away"), _get(g, "totals", "under")

        def h2h_str(col):
            return "/".join(f"{r[col]:.2f}" for r in (h, d, a)) if h is not None and d is not None and a is not None else "-"

        def ah_str(lcol, pcol):
            if sp is None or sp_a is None:
                return "-"
            return f"{_fmt_line(sp[lcol], True)}  {sp[pcol]:.2f}/{sp_a[pcol]:.2f}"

        def ou_str(lcol, pcol):
            if tot is None or tot_u is None:
                return "-"
            return f"{_fmt_line(tot[lcol])}  {tot[pcol]:.2f}/{tot_u[pcol]:.2f}"

        rows.append({
            "match_id": match_id, "kickoff": ko,
            "對賽": f"{team_zh(home)} vs {team_zh(away)}",
            "主客和（開）": h2h_str("open_price"), "主客和（即）": h2h_str("cur_price"),
            "讓球（開）": ah_str("open_line", "open_price"), "讓球（即）": ah_str("cur_line", "cur_price"),
            "大小（開）": ou_str("open_line", "open_price"), "大小（即）": ou_str("cur_line", "cur_price"),
            "盤口異動": " ｜ ".join(tags) if tags else "—",
            "主隊傷停": hc.injury_label, "客隊傷停": ac.injury_label,
            "快車期": " ｜ ".join(f"{team_zh(c.team)}{c.congestion_label}" for c in (hc, ac) if c.congested) or "—",
            "近5場（主）": form_badges(hc.form), "近5場（客）": form_badges(ac.form),
            "has_move": bool(tags), "has_key_injury": hc.has_key_absence or ac.has_key_absence,
            "has_congestion": hc.congested or ac.congested,
        })
        details[match_id] = {"home": home, "away": away, "kickoff": ko, "odds": g, "home_ctx": hc,
                             "away_ctx": ac, "tags": tags}
    board = pd.DataFrame(rows).sort_values("kickoff").reset_index(drop=True)
    return board, details


def book_odds_for_match(oc_match: pd.DataFrame) -> dict[tuple[str, str, float | None], float]:
    """將某場即時盤轉成 (玩法, 選項, 線) -> 賠率，俾 EV 試算器用。"""
    out: dict[tuple[str, str, float | None], float] = {}
    for r in oc_match.itertuples():
        key = SELECTION_MAP.get((r.market, r.selection))
        if not key or pd.isna(r.cur_price):
            continue
        line = None if pd.isna(r.cur_line) else float(r.cur_line)
        out[(key[0], key[1], line)] = float(r.cur_price)
    return out
