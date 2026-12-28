"""Poisson（泊松分佈）入球模型。

流程：
1. `estimate_lambdas()`：用主客場場均（xG 同實際入失球按權重混合）計攻守強度 → 主客預期入球 λ
2. `adjust_for_team_news()`：主力傷停 / 快車期輪換嘅輕微修正（全部透明、可以喺 UI 改）
3. `score_matrix()`：每個比分嘅機率（可選 Dixon-Coles ρ 低比分修正，預設 0 = 純 Poisson）
4. `models.settlement.outcome_distribution()`：每個玩法嘅結果機率
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ATTACK_POS = {"ST", "CF", "FW", "F", "LW", "RW", "AM", "SS"}
DEFENCE_POS = {"GK", "CB", "RB", "LB", "WB", "RWB", "LWB", "DM", "D"}


@dataclass
class LambdaEstimate:
    home: float
    away: float
    notes: list[str] = field(default_factory=list)


def poisson_pmf(k: int, lam: float) -> float:
    return math.exp(-lam) * lam ** k / math.factorial(k)


def _blend(row: pd.Series, xg_col: str, g_col: str, w: float) -> float:
    g = row.get(g_col)
    xg = row.get(xg_col)
    if pd.isna(xg):
        return float(g)
    if pd.isna(g):
        return float(xg)
    return w * float(xg) + (1 - w) * float(g)


def _shrink(val: float, league_mean: float, n_venue: float, prior_matches: float) -> float:
    """小樣本均值收縮（Empirical Bayes）：樣本越少，越向聯賽均值適度拉回。"""
    if prior_matches <= 0 or n_venue <= 0:
        return val
    return (n_venue * val + prior_matches * league_mean) / (n_venue + prior_matches)


def estimate_lambdas(stats: pd.DataFrame, home: str, away: str, xg_weight: float = 0.6,
                     prior_matches: float = 6.0) -> LambdaEstimate:
    """攻守強度法（Dixon-Robinson 簡化版 + 小樣本均值收縮）。

    λ主 = 主隊主場攻力 × 客隊作客守力 × 聯賽主隊場均入球
    λ客 = 客隊作客攻力 × 主隊主場守力 × 聯賽客隊場均入球
    """
    df = stats.set_index("team")
    if home not in df.index or away not in df.index:
        missing = [t for t in (home, away) if t not in df.index]
        return LambdaEstimate(1.45, 1.15, [f"冇 {', '.join(missing)} 嘅數據，用聯賽平均值"])

    cols = {
        "hf": ("home_xg_for", "home_gf"), "ha": ("home_xg_against", "home_ga"),
        "af": ("away_xg_for", "away_gf"), "aa": ("away_xg_against", "away_ga"),
    }
    has_xg = bool(df["home_xg_for"].notna().any() and df["away_xg_for"].notna().any())
    blended = pd.DataFrame({k: df.apply(_blend, axis=1, args=(xc, gc, xg_weight)) for k, (xc, gc) in cols.items()})
    lg_home = float(blended["hf"].mean())  # 聯賽主隊場均入球
    lg_away = float(blended["af"].mean())  # 聯賽客隊場均入球

    m_home = float(df.at[home, "matches"]) / 2.0 if pd.notna(df.at[home, "matches"]) else 10.0
    m_away = float(df.at[away, "matches"]) / 2.0 if pd.notna(df.at[away, "matches"]) else 10.0

    # 先將主客場小樣本收縮至聯賽均值，避免 8 場極端數據相乘爆出離地 λ
    hf_s = _shrink(float(blended.at[home, "hf"]), lg_home, m_home, prior_matches)
    ha_s = _shrink(float(blended.at[home, "ha"]), lg_away, m_home, prior_matches)
    af_s = _shrink(float(blended.at[away, "af"]), lg_away, m_away, prior_matches)
    aa_s = _shrink(float(blended.at[away, "aa"]), lg_home, m_away, prior_matches)

    att_h = hf_s / lg_home
    def_a = aa_s / lg_home
    att_a = af_s / lg_away
    def_h = ha_s / lg_away

    lam_h = att_h * def_a * lg_home
    lam_a = att_a * def_h * lg_away
    xg_note = f"已融合 xG（權重 {xg_weight:.0%}）" if has_xg else "⚠️ 未有 xG，僅用實際入失球"
    notes = [
        f"聯賽主 / 客場均入球：{lg_home:.2f} / {lg_away:.2f}｜{xg_note}｜小樣本收縮先驗 {prior_matches:g} 場",
        f"{home} 主場攻力 {att_h:.2f}、守力 {def_h:.2f}；{away} 作客攻力 {att_a:.2f}、守力 {def_a:.2f}",
    ]
    return LambdaEstimate(float(lam_h), float(lam_a), notes)


def team_news_factors(injuries: pd.DataFrame, team: str, congested: bool,
                      both_congested: bool = False) -> tuple[float, float, list[str]]:
    """回傳 (本隊攻力系數, 對手入球系數, 說明)。數值刻意保守。"""
    att, opp = 1.0, 1.0
    notes: list[str] = []
    if injuries is not None and not injuries.empty:
        sub = injuries[(injuries["team"] == team) & (injuries["is_key"].astype(bool))]
        for r in sub.itertuples():
            pos = str(r.position or "").upper()
            out = r.status == "Out"
            if pos in ATTACK_POS:
                f = 0.94 if out else 0.97
                att *= f
                notes.append(f"{team} 主力攻擊手 {r.player}（{r.status}）攻力 ×{f}")
            elif pos in DEFENCE_POS:
                f = 1.05 if out else 1.025
                opp *= f
                notes.append(f"{team} 主力後防 {r.player}（{r.status}）對手入球 ×{f}")
            else:
                f = 0.98 if out else 0.99
                att *= f
                notes.append(f"{team} 主力中場 {r.player}（{r.status}）攻力 ×{f}")
    if congested:
        if both_congested:
            # 雙方同屬聖誕／快車期時只作輕微疲勞修正，避免雙重過度壓低總入球
            att *= 0.99
            notes.append(f"{team} 同屬快車期（雙方皆密集賽程）：攻力輕微 ×0.99")
        else:
            att *= 0.96
            opp *= 1.03
            notes.append(f"{team} 單方快車期輪換風險：攻力 ×0.96、對手入球 ×1.03")
    return max(att, 0.80), min(opp, 1.20), notes


def adjust_for_team_news(est: LambdaEstimate, injuries: pd.DataFrame, home: str, away: str,
                         home_congested: bool, away_congested: bool) -> LambdaEstimate:
    both = bool(home_congested and away_congested)
    h_att, h_opp, n1 = team_news_factors(injuries, home, home_congested, both_congested=both)
    a_att, a_opp, n2 = team_news_factors(injuries, away, away_congested, both_congested=both)
    return LambdaEstimate(est.home * h_att * a_opp, est.away * a_att * h_opp, est.notes + n1 + n2)


def score_matrix(lam_home: float, lam_away: float, max_goals: int = 10, rho: float = 0.0) -> np.ndarray:
    """P[i, j] = 主隊入 i 球、客隊入 j 球嘅機率（已正規化）。"""
    h = np.array([poisson_pmf(i, lam_home) for i in range(max_goals + 1)])
    a = np.array([poisson_pmf(j, lam_away) for j in range(max_goals + 1)])
    m = np.outer(h, a)
    if rho:
        m[0, 0] *= 1 - lam_home * lam_away * rho
        m[0, 1] *= 1 + lam_home * rho
        m[1, 0] *= 1 + lam_away * rho
        m[1, 1] *= 1 - rho
        m = np.clip(m, 0, None)
    return m / m.sum()


def top_scorelines(matrix: np.ndarray, n: int = 8) -> pd.DataFrame:
    flat = [(f"{i}-{j}", matrix[i, j]) for i in range(matrix.shape[0]) for j in range(matrix.shape[1])]
    flat.sort(key=lambda x: x[1], reverse=True)
    return pd.DataFrame(flat[:n], columns=["比分", "機率"])
