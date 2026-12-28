"""賽後復盤統計：ROI、勝率、CLV、分類統計、xG 運氣分析。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from models.ev import expected_value
from models.poisson import score_matrix
from models.settlement import is_valid, outcome_distribution

WIN_LIKE = {"Win", "Half Win"}
LOSS_LIKE = {"Loss", "Half Loss"}


def settled(bets: pd.DataFrame) -> pd.DataFrame:
    if bets.empty:
        return bets
    return bets[bets["result"].isin(["Win", "Half Win", "Push", "Half Loss", "Loss"])].copy()


def summary(bets: pd.DataFrame) -> dict[str, float]:
    s = settled(bets)
    pending = bets[bets["result"] == "Pending"] if not bets.empty else bets
    if s.empty:
        return {"n": 0, "stake": 0, "pnl": 0, "roi": np.nan, "win_rate": np.nan, "avg_clv": np.nan,
                "beat_close": np.nan, "pending_n": len(pending),
                "pending_stake": float(pending["stake"].sum()) if not pending.empty else 0.0}
    decided = s[s["result"] != "Push"]
    wins = decided["result"].map({"Win": 1.0, "Half Win": 0.5, "Half Loss": 0.0, "Loss": 0.0}).sum()
    clv = s["clv"].dropna()
    return {
        "n": len(s),
        "stake": float(s["stake"].sum()),
        "pnl": float(s["pnl"].sum()),
        "roi": float(s["pnl"].sum() / s["stake"].sum()) if s["stake"].sum() else np.nan,
        "win_rate": float(wins / len(decided)) if len(decided) else np.nan,
        "avg_clv": float(clv.mean()) if not clv.empty else np.nan,
        "beat_close": float((clv > 0).mean()) if not clv.empty else np.nan,
        "pending_n": len(pending),
        "pending_stake": float(pending["stake"].sum()) if not pending.empty else 0.0,
    }


def group_stats(bets: pd.DataFrame, by: str | list[str]) -> pd.DataFrame:
    s = settled(bets)
    if s.empty:
        return pd.DataFrame()
    s["_win"] = s["result"].map({"Win": 1.0, "Half Win": 0.5, "Push": np.nan, "Half Loss": 0.0, "Loss": 0.0})
    g = s.groupby(by, dropna=False)
    out = pd.DataFrame({
        "注數": g.size(),
        "總注碼": g["stake"].sum(),
        "淨盈虧": g["pnl"].sum(),
        "勝率": g["_win"].mean(),
        "平均賠率": g["odds"].mean(),
        "平均CLV": g["clv"].mean(),
        "跑贏收盤%": g["clv"].apply(lambda x: (x.dropna() > 0).mean() if x.notna().any() else np.nan),
    })
    out["ROI"] = out["淨盈虧"] / out["總注碼"]
    return out.reset_index().sort_values("ROI", ascending=False)


def cumulative_pnl(bets: pd.DataFrame) -> pd.DataFrame:
    s = settled(bets)
    if s.empty:
        return s
    s = s.sort_values(["match_date", "id"])
    s["累計盈虧"] = s["pnl"].cumsum()
    s["累計注碼"] = s["stake"].cumsum()
    s["注號"] = range(1, len(s) + 1)
    return s


# ---------------------------------------------------------------------------
# 運氣 vs 眼光
# ---------------------------------------------------------------------------

def _event_flag(row) -> str:
    bits = []
    if row.get("red_card"):
        bits.append(f"{row['red_card']}紅牌")
    if row.get("penalty"):
        bits.append(f"{row['penalty']}十二碼")
    return "、".join(bits)


def luck_analysis(bets: pd.DataFrame) -> pd.DataFrame:
    """用實際雙方 xG 當 λ 重新模擬，計「按過程應得」勝率同期望盈虧。

    * xG 應得勝率 ≥ 50% 但輸 → 🎲 衰運（Variance）
    * xG 應得勝率 < 50% 而輸 → ❌ 眼光問題
    * xG 應得勝率 ≥ 50% 而贏 → ✅ 實至名歸
    * xG 應得勝率 < 50% 但贏 → 🍀 好彩贏
    """
    s = settled(bets)
    if s.empty:
        return s
    rows = []
    for _, r in s.iterrows():
        rec = r.to_dict()
        has_xg = pd.notna(r.get("home_xg")) and pd.notna(r.get("away_xg"))
        line = None if pd.isna(r.get("line")) else float(r["line"])
        if has_xg and is_valid(r["market"], r["side"], line):
            m = score_matrix(max(float(r["home_xg"]), 0.05), max(float(r["away_xg"]), 0.05))
            dist = outcome_distribution(m, r["market"], r["side"], line)
            pw = dist["Win"] + 0.5 * dist["Half Win"]
            pl = dist["Loss"] + 0.5 * dist["Half Loss"]
            xp = pw / (pw + pl) if (pw + pl) > 0 else np.nan
            xpnl = float(r["stake"]) * expected_value(dist, float(r["odds"]))
            res = r["result"]
            if res == "Push":
                verdict = "➖ 走盤"
            elif res in WIN_LIKE:
                verdict = "✅ 實至名歸" if xp >= 0.5 else "🍀 好彩贏"
            else:
                verdict = "🎲 衰運（Variance）" if xp >= 0.5 else "❌ 眼光問題"
            rec.update({"xG應得勝率": xp, "xG期望盈虧": xpnl, "運氣差額": float(r["pnl"]) - xpnl})
        else:
            verdict = "— 未有過程數據"
            rec.update({"xG應得勝率": np.nan, "xG期望盈虧": np.nan, "運氣差額": np.nan})
        if r.get("review_tag"):
            verdict = f"📝 {r['review_tag']}"
        rec["判斷"] = verdict
        rec["事件干擾"] = _event_flag(rec)
        rows.append(rec)
    return pd.DataFrame(rows)
