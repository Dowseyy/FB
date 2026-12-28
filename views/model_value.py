"""Tab 2：理論盤口與 EV 試算器（Model & Value）。"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from data.service import DataService, FootballFrames
from models.ev import build_value_table, default_selections
from models.poisson import adjust_for_team_news, estimate_lambdas, score_matrix, top_scorelines
from utils.board import book_odds_for_match
from utils.export import to_csv_bytes
from utils.team_names import team_zh


def _pick_default_lines(book_odds: dict[tuple[str, str, float | None], float]) -> tuple[float, float]:
    ah_line = -0.5
    ou_line = 2.5
    for (mkt, side, line) in book_odds:
        if mkt == "讓球" and side == "主" and line is not None:
            ah_line = float(line)
        elif mkt == "大小球" and side == "大" and line is not None:
            ou_line = float(line)
    return ah_line, ou_line


def render_model_value(service: DataService, frames: FootballFrames, details: dict[str, dict]) -> None:
    st.subheader("理論盤口與 EV 試算器（Poisson 模型）")

    stats = frames.team_stats
    all_teams = sorted(stats["team"].dropna().unique().tolist())

    mode_col, sel_col = st.columns([1, 2.5])
    mode = mode_col.radio("賽事來源", ["從今日盤口選場", "自訂主客隊"], horizontal=True, key="mv_mode")

    selected_detail = None
    if mode == "從今日盤口選場" and details:
        labels = {f"{team_zh(v['home'])} vs {team_zh(v['away'])}（{v['home']} vs {v['away']}）": k for k, v in details.items()}
        picked = sel_col.selectbox("選擇賽事", list(labels.keys()), key="mv_match_pick")
        selected_detail = details[labels[picked]]
        home, away = selected_detail["home"], selected_detail["away"]
        home_cong = selected_detail["home_ctx"].congested
        away_cong = selected_detail["away_ctx"].congested
        book_odds = book_odds_for_match(selected_detail["odds"])
    else:
        if mode == "從今日盤口選場":
            sel_col.caption("今日盤口為空，已自動切換為自訂主客隊。")
        tc1, tc2 = sel_col.columns(2)
        home = tc1.selectbox("主隊", all_teams, index=0, format_func=lambda t: f"{team_zh(t)} ({t})", key="mv_home")
        away_choices = [t for t in all_teams if t != home]
        away = tc2.selectbox("客隊", away_choices, index=0, format_func=lambda t: f"{team_zh(t)} ({t})", key="mv_away")
        home_cong, away_cong = False, False
        book_odds = {}

    default_ah, default_ou = _pick_default_lines(book_odds)

    # 模型參數列
    p1, p2, p3, p4 = st.columns([1.2, 1.0, 1.0, 1.2])
    xg_weight = p1.slider("xG 權重（其餘為實際入失球）", 0.0, 1.0, 0.6, 0.1, key="mv_xg_w")
    use_news = p2.checkbox("套用傷停／快車期修正", value=True, key="mv_use_news")
    rho = p3.slider("低比分修正 ρ（Dixon-Coles）", -0.15, 0.05, 0.0, 0.01, key="mv_rho",
                    help="預設 0 為標準泊松；負值（例如 -0.05）會微調 0-0 / 1-1 機率。")
    min_edge_pct = p4.slider("值博 EV 門檻 (%)", 0.0, 10.0, 2.0, 0.5, key="mv_edge")

    est = estimate_lambdas(stats, home, away, xg_weight=xg_weight)
    if use_news:
        est = adjust_for_team_news(est, frames.injuries, home, away, home_cong, away_cong)

    # 容許手動覆蓋 λ 與盤口線
    l1, l2, l3, l4 = st.columns(4)
    lam_h = l1.number_input(f"主隊預期入球 λ（{team_zh(home)}）", min_value=0.1, max_value=5.0,
                            value=round(est.home, 2), step=0.05, key=f"mv_lh_{home}_{away}_{use_news}_{xg_weight}")
    lam_a = l2.number_input(f"客隊預期入球 λ（{team_zh(away)}）", min_value=0.1, max_value=5.0,
                            value=round(est.away, 2), step=0.05, key=f"mv_la_{home}_{away}_{use_news}_{xg_weight}")
    ah_line = l3.number_input("讓球線（主隊角度）", min_value=-3.5, max_value=3.5, value=float(default_ah), step=0.25,
                              key=f"mv_ah_{home}_{away}")
    ou_line = l4.number_input("大小球主線（另必計 2.5）", min_value=1.5, max_value=4.5, value=float(default_ou), step=0.25,
                              key=f"mv_ou_{home}_{away}")

    st.caption(
        f"模型預期總入球：**{lam_h + lam_a:.2f} 球**（{team_zh(home)} {lam_h:.2f} + {team_zh(away)} {lam_a:.2f}）｜"
        f"目前大小球主線：**{ou_line:g} 球**"
    )

    with st.expander("模型推算依據與基本面調整明細", expanded=False):
        for note in est.notes:
            st.write(f"- {note}")

    matrix = score_matrix(lam_h, lam_a, rho=rho)
    selections = default_selections(ah_line, ou_line)

    # 預先整理一份可編輯莊家賠率表，等用戶可以手改自己莊家嘅賠率即刻重算 EV
    st.markdown("#### 理論盤口 vs 莊家賠率（可直接修改「莊家賠率」即時重算 EV）")
    init_table = build_value_table(matrix, selections, book_odds, team_zh(home), team_zh(away), min_edge=min_edge_pct / 100)

    edit_df = init_table[["玩法", "選項", "盤口線", "描述", "莊家賠率"]].copy()
    edited_odds_df = st.data_editor(
        edit_df,
        width="stretch",
        hide_index=True,
        disabled=["玩法", "選項", "盤口線", "描述"],
        column_config={
            "盤口線": st.column_config.NumberColumn("盤口線", format="%.2f"),
            "莊家賠率": st.column_config.NumberColumn("莊家賠率（可手改）", min_value=1.01, max_value=50.0, step=0.01, format="%.2f"),
        },
        key=f"mv_odds_editor_{home}_{away}_{ah_line}_{ou_line}",
    )

    custom_odds: dict[tuple[str, str, float | None], float] = {}
    for r in edited_odds_df.itertuples():
        if pd.notna(r.莊家賠率) and float(r.莊家賠率) > 1.0:
            line = None if pd.isna(r.盤口線) else float(r.盤口線)
            custom_odds[(r.玩法, r.選項, line)] = float(r.莊家賠率)

    val_df = build_value_table(matrix, selections, custom_odds, team_zh(home), team_zh(away), min_edge=min_edge_pct / 100)

    # 摘要正 EV 選項 + 極端 EV 異常警示
    pos_ev = val_df[val_df["值博"]].sort_values("EV", ascending=False)
    if not pos_ev.empty:
        if (pos_ev["EV"] > 0.15).any():
            st.warning(
                "⚠️ 偵測到極端高 EV（>15%）：英超主盤極少出現咁大嘅真實偏差，多數代表模型尚未反映臨場資訊"
                "（例如輪換、新帥換陣、近期狀態急變）或小樣本偏差，請先核對基本面再決定，切勿盲目照買。"
            )
        badges = [f"**{r.描述}**（賠率 {r.莊家賠率:.2f} vs 公平 {r.公平賠率:.2f}，EV **+{r.EV*100:.1f}%**）"
                  for r in pos_ev.itertuples()]
        st.success(f"發現 {len(pos_ev)} 個正 EV 選項（門檻 ≥ {min_edge_pct:.1f}%）：" + " ｜ ".join(badges))
    else:
        st.info(f"目前未有 EV ≥ {min_edge_pct:.1f}% 嘅選項。可嘗試填寫或更新莊家賠率，或調整預期入球 λ。")

    show_df = val_df.copy()
    show_df["模型勝率%"] = (show_df["模型勝率"] * 100).round(1)
    show_df["走盤率%"] = (show_df["走盤率"] * 100).round(1)
    show_df["公平賠率"] = show_df["公平賠率"].round(2)
    show_df["莊家隱含%"] = (show_df["莊家隱含機率"] * 100).round(1)
    show_df["EV%"] = (show_df["EV"] * 100).round(2)
    show_df["¼ Kelly%"] = (show_df["Kelly"] * 25).round(2)
    show_df["狀態"] = show_df["值博"].map({True: "✅ +EV 值博", False: "—"})

    display_cols = ["玩法", "描述", "模型勝率%", "走盤率%", "公平賠率", "莊家賠率", "莊家隱含%", "EV%", "¼ Kelly%", "狀態"]
    st.dataframe(show_df[display_cols], width="stretch", hide_index=True)

    # 一鍵將模型選項加入 Bet Tracker
    with st.expander("一鍵記錄某選項到投注紀錄表（Pending）", expanded=False):
        with st.form("mv_quick_add_bet"):
            q1, q2, q3 = st.columns([2, 1, 1])
            opt_map = {f"{r.玩法}｜{r.描述}（賠率 {r.莊家賠率:.2f}）" if pd.notna(r.莊家賠率) else f"{r.玩法}｜{r.描述}": idx
                       for idx, r in val_df.iterrows()}
            chosen_lbl = q1.selectbox("選項", list(opt_map.keys()))
            stake = q2.number_input("注碼", min_value=10.0, value=100.0, step=50.0)
            row_pick = val_df.loc[opt_map[chosen_lbl]]
            default_odd = float(row_pick["莊家賠率"]) if pd.notna(row_pick["莊家賠率"]) else round(float(row_pick["公平賠率"]), 2)
            bet_odd = q3.number_input("下注賠率", min_value=1.01, max_value=50.0, value=max(default_odd, 1.01), step=0.01)
            note = st.text_input("備註", value=f"模型 λ={lam_h:.2f}:{lam_a:.2f}，公平賠率 {row_pick['公平賠率']:.2f}")
            if st.form_submit_button("加入投注紀錄", type="primary"):
                match_dt = (selected_detail["kickoff"].date() if selected_detail is not None else date.today())
                service.db.insert_bet({
                    "bet_date": date.today(),
                    "match_date": match_dt,
                    "home_team": home,
                    "away_team": away,
                    "market": row_pick["玩法"],
                    "side": row_pick["選項"],
                    "line": None if pd.isna(row_pick["盤口線"]) else float(row_pick["盤口線"]),
                    "stake": stake,
                    "odds": bet_odd,
                    "closing_odds": None,
                    "key_injury": bool(selected_detail["home_ctx"].has_key_absence or selected_detail["away_ctx"].has_key_absence) if selected_detail else False,
                    "congestion": bool(home_cong or away_cong),
                    "notes": note,
                    "result": "Pending",
                })
                st.toast("已加入投注紀錄（Pending）！", icon="✅")

    st.download_button(
        "匯出理論盤口與 EV 表 CSV",
        data=to_csv_bytes(show_df[display_cols]),
        file_name=f"model_ev_{home}_vs_{away}.csv",
        mime="text/csv",
        key="dl_model_ev",
    )

    # 圖表：比分機率熱圖 + 最可能比分
    st.divider()
    g1, g2 = st.columns([1.3, 1])
    with g1:
        st.markdown("#### 比分機率熱圖（0–5 球）")
        sub = matrix[:6, :6] * 100
        fig_hm = px.imshow(
            sub,
            x=[f"客 {j}" for j in range(6)],
            y=[f"主 {i}" for i in range(6)],
            text_auto=".1f",
            color_continuous_scale="Teal",
            aspect="auto",
            labels={"color": "機率 (%)"},
        )
        fig_hm.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=320)
        st.plotly_chart(fig_hm, width="stretch")

    with g2:
        st.markdown("#### 最可能比分 Top 8")
        top_df = top_scorelines(matrix, n=8)
        top_df["機率%"] = (top_df["機率"] * 100).round(2)
        fig_bar = px.bar(top_df, x="機率%", y="比分", orientation="h", text="機率%", color_discrete_sequence=["#0F766E"])
        fig_bar.update_layout(yaxis=dict(autorange="reversed"), margin=dict(l=10, r=10, t=10, b=10), height=320)
        st.plotly_chart(fig_bar, width="stretch")
