"""Tab 4：賽後復盤報告（Post-Match Review）。"""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from data.service import DataService
from models.settlement import MARKETS
from utils.export import to_csv_bytes
from utils.review import cumulative_pnl, group_stats, luck_analysis, summary
from utils.team_names import team_zh


def _fmt_pct(val, signed: bool = False) -> str:
    if pd.isna(val):
        return "—"
    return f"{val * 100:+.2f}%" if signed else f"{val * 100:.1f}%"


def _format_group_table(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    out["總注碼"] = out["總注碼"].round(0)
    out["淨盈虧"] = out["淨盈虧"].round(2)
    out["ROI%"] = (out["ROI"] * 100).round(2)
    out["勝率%"] = (out["勝率"] * 100).round(1)
    out["平均賠率"] = out["平均賠率"].round(2)
    out["平均CLV%"] = (out["平均CLV"] * 100).round(2)
    out["跑贏收盤%"] = (out["跑贏收盤%"] * 100).round(1)
    keep = [c for c in out.columns if c not in ("ROI", "勝率", "平均CLV")]
    return out[keep]


def render_review(service: DataService) -> None:
    st.subheader("賽後復盤報告（Post-Match Review）")

    bets = service.db.list_bets()
    if bets.empty:
        st.info("暫時冇投注紀錄可以復盤。")
        return

    # 篩選列
    dates = pd.to_datetime(bets["match_date"], errors="coerce").dropna()
    f1, f2 = st.columns([1.5, 1.5])
    if not dates.empty:
        min_d, max_d = dates.min().date(), dates.max().date()
        date_range = f1.date_input("賽事日期範圍", value=(min_d, max_d), min_value=min_d, max_value=max_d, key="rv_dates")
        if isinstance(date_range, tuple) and len(date_range) == 2:
            d0, d1 = date_range
            bets = bets[(pd.to_datetime(bets["match_date"]).dt.date >= d0) & (pd.to_datetime(bets["match_date"]).dt.date <= d1)]
    market_pick = f2.multiselect("篩選玩法", MARKETS, default=[], placeholder="全部玩法", key="rv_markets")
    if market_pick:
        bets = bets[bets["market"].isin(market_pick)]

    stats = summary(bets)
    if stats["n"] == 0:
        st.warning(f"篩選範圍內冇已結算注單（目前未結算：{stats['pending_n']} 注）。")
        return

    # 頂部 KPI
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("總注碼（已結算）", f"${stats['stake']:,.0f}", f"{stats['n']} 注｜未結算 {stats['pending_n']}")
    k2.metric("累計淨盈虧", f"${stats['pnl']:+,.1f}", _fmt_pct(stats["roi"], signed=True))
    k3.metric("ROI%", _fmt_pct(stats["roi"], signed=True))
    k4.metric("勝率（不計走盤）", _fmt_pct(stats["win_rate"]))
    k5.metric("平均 CLV", _fmt_pct(stats["avg_clv"], signed=True),
              f"跑贏收盤 {_fmt_pct(stats['beat_close'])}")

    # 累計盈虧 vs xG 期望盈虧曲線
    cum = cumulative_pnl(bets)
    luck = luck_analysis(bets)
    luck_sorted = luck.sort_values(["match_date", "id"]).reset_index(drop=True)
    luck_sorted["注號"] = range(1, len(luck_sorted) + 1)
    luck_sorted["累計實際盈虧"] = luck_sorted["pnl"].cumsum()
    luck_sorted["累計xG期望盈虧"] = luck_sorted["xG期望盈虧"].fillna(luck_sorted["pnl"]).cumsum()

    st.markdown("#### 累計淨盈虧走勢（實際結果 vs 過程 xG 期望）")
    fig_eq = go.Figure()
    fig_eq.add_trace(go.Scatter(
        x=luck_sorted["注號"], y=luck_sorted["累計實際盈虧"],
        mode="lines+markers", name="實際累計盈虧",
        line=dict(color="#0F766E", width=2.5),
        hovertemplate="第 %{x} 注<br>實際累計：$%{y:+.1f}<extra></extra>",
    ))
    fig_eq.add_trace(go.Scatter(
        x=luck_sorted["注號"], y=luck_sorted["累計xG期望盈虧"],
        mode="lines", name="過程 xG 期望盈虧",
        line=dict(color="#64748B", width=2, dash="dash"),
        hovertemplate="第 %{x} 注<br>xG 期望累計：$%{y:+.1f}<extra></extra>",
    ))
    fig_eq.add_hline(y=0, line_color="#CBD5E1", line_width=1)
    fig_eq.update_layout(
        xaxis_title="已結算注單序號", yaxis_title="累計盈虧",
        margin=dict(l=10, r=10, t=15, b=10), height=320,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig_eq, width="stretch")

    # 分類統計：玩法 / 主力傷停 / 快車期 / 交叉分析
    st.divider()
    st.markdown("#### 分類表現統計（邊類長期贏錢、邊類最易中伏）")
    t1, t2, t3, t4 = st.tabs(["按玩法", "按有冇主力傷停", "按快車期", "交叉組合（玩法 × 基本面）"])

    with t1:
        g_mkt = group_stats(bets, "market").rename(columns={"market": "玩法"})
        c_left, c_right = st.columns([1.35, 1])
        c_left.dataframe(_format_group_table(g_mkt), width="stretch", hide_index=True)
        fig_m = px.bar(
            g_mkt.assign(ROI_pct=(g_mkt["ROI"] * 100).round(1)),
            x="玩法", y="ROI_pct", text="ROI_pct",
            color=g_mkt["ROI"] >= 0,
            color_discrete_map={True: "#0F766E", False: "#DC2626"},
            labels={"ROI_pct": "ROI (%)"},
        )
        fig_m.update_layout(showlegend=False, margin=dict(l=10, r=10, t=10, b=10), height=280)
        c_right.plotly_chart(fig_m, width="stretch")

    with t2:
        tmp = bets.assign(傷停狀態=bets["key_injury"].map({True: "有主力傷停", False: "無主力傷停"}))
        g_inj = group_stats(tmp, "傷停狀態")
        st.dataframe(_format_group_table(g_inj), width="stretch", hide_index=True)

    with t3:
        tmp = bets.assign(賽程狀態=bets["congestion"].map({True: "快車期／密集賽程", False: "正常賽程"}))
        g_cong = group_stats(tmp, "賽程狀態")
        st.dataframe(_format_group_table(g_cong), width="stretch", hide_index=True)

    with t4:
        tmp = bets.assign(
            傷停=bets["key_injury"].map({True: "有主力傷停", False: "無主力傷停"}),
            快車期=bets["congestion"].map({True: "快車期", False: "正常"}),
        )
        g_cross = group_stats(tmp, ["market", "傷停", "快車期"]).rename(columns={"market": "玩法"})
        st.dataframe(_format_group_table(g_cross), width="stretch", hide_index=True)

    # 賽後過程數據與「眼光 vs 運氣」診斷
    st.divider()
    st.markdown("#### 賽後過程數據診斷（眼光問題 vs 純粹運氣 Variance）")
    st.caption("系統以每場「實際雙方 xG」重算泊松分布應得勝率，結合射門差、控球率、紅牌及十二碼標記，幫你分清輸贏屬眼光定運氣。")

    verdict_counts = luck["判斷"].value_counts()
    v1, v2, v3, v4 = st.columns(4)
    v1.metric("✅ 實至名歸", int(verdict_counts.get("✅ 實至名歸", 0)))
    v2.metric("🍀 好彩贏", int(verdict_counts.get("🍀 好彩贏", 0)))
    v3.metric("🎲 衰運（Variance）", int(verdict_counts.get("🎲 衰運（Variance）", 0)))
    v4.metric("❌ 眼光問題", int(verdict_counts.get("❌ 眼光問題", 0)))

    total_luck_gap = luck["運氣差額"].dropna().sum()
    st.info(
        f"整體運氣差額（實際盈虧 − xG 期望盈虧）：**${total_luck_gap:+,.1f}** "
        + ("（近期手風偏順，慎防回歸均值）" if total_luck_gap > 0 else "（近期偏向欠運，睇多啲 CLV 判斷係咪真係有優勢）")
    )

    luck_view = pd.DataFrame({
        "賽日": luck["match_date"],
        "場次": [f"{team_zh(h)} vs {team_zh(a)}" for h, a in zip(luck["home_team"], luck["away_team"])],
        "選項": luck["selection"],
        "賽果": luck["result"],
        "比分": [f"{int(h)}-{int(a)}" if pd.notna(h) and pd.notna(a) else "-" for h, a in zip(luck["home_goals"], luck["away_goals"])],
        "雙方xG": [f"{h:.2f}-{a:.2f}" if pd.notna(h) and pd.notna(a) else "-" for h, a in zip(luck["home_xg"], luck["away_xg"])],
        "射門差(主-客)": [int(h - a) if pd.notna(h) and pd.notna(a) else None for h, a in zip(luck["home_shots"], luck["away_shots"])],
        "主控球%": luck["home_possession"].round(1),
        "事件干擾": luck["事件干擾"],
        "CLV%": (luck["clv"] * 100).round(2),
        "淨盈虧": luck["pnl"].round(2),
        "xG應得勝率%": (luck["xG應得勝率"] * 100).round(1),
        "運氣差額": luck["運氣差額"].round(1),
        "判斷": luck["判斷"],
    })
    st.dataframe(luck_view, width="stretch", hide_index=True)

    st.download_button(
        "⬇️ 匯出賽後復盤報表 CSV（Google Sheets）",
        data=to_csv_bytes(luck_view),
        file_name="post_match_review.csv",
        mime="text/csv",
        key="dl_review",
    )
