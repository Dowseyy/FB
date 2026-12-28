"""Tab 2：理論盤口與 EV 試算器（Model & Value）—— 緊湊一屏版。"""
from __future__ import annotations

from datetime import date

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
    stats = frames.team_stats
    all_teams = sorted(stats["team"].dropna().unique().tolist())

    # 頂部單行：揀賽事放最左，右邊係自訂切換 + EV 門檻（唔再放去右上角！）
    c_pick, c_custom, c_edge = st.columns([2.8, 1.0, 1.0], vertical_alignment="bottom")
    use_custom = c_custom.checkbox("自訂主客隊", value=(not bool(details)), key="mv_custom_mode")
    min_edge_pct = c_edge.number_input("EV 門檻 (%)", min_value=0.0, max_value=15.0, value=2.0, step=0.5, key="mv_edge")

    selected_detail = None
    if not use_custom and details:
        labels = {f"{team_zh(v['home'])} vs {team_zh(v['away'])}（{v['home']} vs {v['away']}）": k for k, v in details.items()}
        picked = c_pick.selectbox("選擇賽事", list(labels.keys()), key="mv_match_pick")
        selected_detail = details[labels[picked]]
        home, away = selected_detail["home"], selected_detail["away"]
        home_cong = selected_detail["home_ctx"].congested
        away_cong = selected_detail["away_ctx"].congested
        book_odds = book_odds_for_match(selected_detail["odds"])
    else:
        tc1, tc2 = c_pick.columns(2)
        home = tc1.selectbox("主隊", all_teams, index=0, format_func=lambda t: f"{team_zh(t)}", key="mv_home")
        away_choices = [t for t in all_teams if t != home]
        away = tc2.selectbox("客隊", away_choices, index=0, format_func=lambda t: f"{team_zh(t)}", key="mv_away")
        home_cong, away_cong = False, False
        book_odds = {}

    default_ah, default_ou = _pick_default_lines(book_odds)

    # 進階參數預設收起，唔霸佔首屏空間
    with st.expander("⚙️ 微調參數（xG 權重 / 傷停修正 / 手動覆蓋 λ 與盤口線）", expanded=False):
        p1, p2, p3 = st.columns([1.2, 1.0, 1.2])
        xg_weight = p1.slider("xG 權重", 0.0, 1.0, 0.6, 0.1, key="mv_xg_w")
        use_news = p2.checkbox("套用傷停／快車期修正", value=True, key="mv_use_news")
        rho = p3.slider("低比分修正 ρ", -0.15, 0.05, 0.0, 0.01, key="mv_rho")

        est = estimate_lambdas(stats, home, away, xg_weight=xg_weight)
        if use_news:
            est = adjust_for_team_news(est, frames.injuries, home, away, home_cong, away_cong)

        l1, l2, l3, l4 = st.columns(4)
        lam_h = l1.number_input(f"主 λ（{team_zh(home)}）", min_value=0.1, max_value=5.0,
                                value=round(est.home, 2), step=0.05, key=f"mv_lh_{home}_{away}_{use_news}_{xg_weight}")
        lam_a = l2.number_input(f"客 λ（{team_zh(away)}）", min_value=0.1, max_value=5.0,
                                value=round(est.away, 2), step=0.05, key=f"mv_la_{home}_{away}_{use_news}_{xg_weight}")
        ah_line = l3.number_input("讓球線（主）", min_value=-3.5, max_value=3.5, value=float(default_ah), step=0.25,
                                  key=f"mv_ah_{home}_{away}")
        ou_line = l4.number_input("大小球主線", min_value=1.5, max_value=4.5, value=float(default_ou), step=0.25,
                                  key=f"mv_ou_{home}_{away}")
        for note in est.notes:
            st.caption(f"• {note}")

    # 單行核心摘要條
    st.markdown(
        f'<div class="compact-bar">'
        f'<span><b>{team_zh(home)}</b> λ <b>{lam_h:.2f}</b> vs <b>{team_zh(away)}</b> λ <b>{lam_a:.2f}</b></span>'
        f'<span>預期總入球 <b>{lam_h + lam_a:.2f}</b>（主線 {ou_line:g}）</span>'
        f'<span>讓球主線 <b>{ah_line:+g}</b></span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    matrix = score_matrix(lam_h, lam_a, rho=rho)
    selections = default_selections(ah_line, ou_line)
    base_table = build_value_table(matrix, selections, book_odds, team_zh(home), team_zh(away), min_edge=min_edge_pct / 100)

    # 容許手填莊家賠率（放喺收摺區，唔再佔 15 行重覆表格！）
    custom_odds = dict(book_odds)
    with st.expander("✏️ 手動修改／補填莊家賠率（例如填入馬會 BTTS / 單邊大賠率）", expanded=False):
        edit_df = base_table[["玩法", "選項", "盤口線", "描述", "莊家賠率"]].copy()
        edited_odds_df = st.data_editor(
            edit_df,
            width="stretch",
            hide_index=True,
            disabled=["玩法", "選項", "盤口線", "描述"],
            column_config={
                "盤口線": st.column_config.NumberColumn("線", format="%.2f"),
                "莊家賠率": st.column_config.NumberColumn("莊家賠率", min_value=1.01, max_value=50.0, step=0.01, format="%.2f"),
            },
            key=f"mv_odds_editor_{home}_{away}_{ah_line}_{ou_line}",
        )
        custom_odds = {}
        for r in edited_odds_df.itertuples():
            if pd.notna(r.莊家賠率) and float(r.莊家賠率) > 1.0:
                ln = None if pd.isna(r.盤口線) else float(r.盤口線)
                custom_odds[(r.玩法, r.選項, ln)] = float(r.莊家賠率)

    val_df = build_value_table(matrix, selections, custom_odds, team_zh(home), team_zh(away), min_edge=min_edge_pct / 100)

    # 正 EV 提示 + 極端高 EV 警示
    pos_ev = val_df[val_df["值博"]].sort_values("EV", ascending=False)
    if not pos_ev.empty:
        if (pos_ev["EV"] > 0.15).any():
            st.warning("⚠️ 偵測到極端高 EV（>15%）：多數代表模型未反映臨場輪換或小樣本偏差，請核對基本面切勿盲目照買。")
        badges = [f"**{r.描述}**（{r.莊家賠率:.2f} vs 公平 {r.公平賠率:.2f}，**+{r.EV*100:.1f}%**）"
                  for r in pos_ev.itertuples()]
        st.success(f"值博選項（≥{min_edge_pct:g}%）：" + " ｜ ".join(badges))

    # 單一主表：一打開就見到全套理論盤口 vs 莊家賠率與 EV
    show_df = val_df.copy()
    show_df["模型勝率%"] = (show_df["模型勝率"] * 100).round(1)
    show_df["公平賠率"] = show_df["公平賠率"].round(2)
    show_df["莊家賠率"] = show_df["莊家賠率"].round(2)
    show_df["EV%"] = (show_df["EV"] * 100).round(2)
    show_df["¼ Kelly%"] = (show_df["Kelly"] * 25).round(2)
    show_df["狀態"] = show_df["值博"].map({True: "✅ +EV", False: "—"})

    display_cols = ["玩法", "描述", "模型勝率%", "公平賠率", "莊家賠率", "EV%", "¼ Kelly%", "狀態"]
    st.dataframe(show_df[display_cols], width="stretch", hide_index=True, height=min(35 * (len(show_df) + 1) + 8, 490))

    # 底部工具：一鍵記注 / 比分圖表 / 匯出（全部收齊，唔影響主視野）
    b1, b2 = st.columns([3, 1], vertical_alignment="center")
    with b1.expander("➕ 一鍵加入投注紀錄（Pending）", expanded=False):
        with st.form("mv_quick_add_bet"):
            q1, q2, q3 = st.columns([2.2, 1, 1])
            opt_map = {
                f"{r.玩法}｜{r.描述}（{r.莊家賠率:.2f}）" if pd.notna(r.莊家賠率) else f"{r.玩法}｜{r.描述}": idx
                for idx, r in val_df.iterrows()
            }
            chosen_lbl = q1.selectbox("選項", list(opt_map.keys()))
            stake = q2.number_input("注碼", min_value=10.0, value=100.0, step=50.0)
            row_pick = val_df.loc[opt_map[chosen_lbl]]
            default_odd = float(row_pick["莊家賠率"]) if pd.notna(row_pick["莊家賠率"]) else round(float(row_pick["公平賠率"]), 2)
            bet_odd = q3.number_input("下注賠率", min_value=1.01, max_value=50.0, value=max(default_odd, 1.01), step=0.01)
            note = st.text_input("備註", value=f"模型 λ={lam_h:.2f}:{lam_a:.2f}，公平 {row_pick['公平賠率']:.2f}")
            if st.form_submit_button("加入投注紀錄", type="primary"):
                match_dt = (selected_detail["kickoff"].date() if selected_detail is not None else date.today())
                service.db.insert_bet({
                    "bet_date": date.today(), "match_date": match_dt,
                    "home_team": home, "away_team": away,
                    "market": row_pick["玩法"], "side": row_pick["選項"],
                    "line": None if pd.isna(row_pick["盤口線"]) else float(row_pick["盤口線"]),
                    "stake": stake, "odds": bet_odd, "closing_odds": None,
                    "key_injury": bool(selected_detail["home_ctx"].has_key_absence or selected_detail["away_ctx"].has_key_absence) if selected_detail else False,
                    "congestion": bool(home_cong or away_cong),
                    "notes": note, "result": "Pending",
                })
                st.toast("已加入投注紀錄（Pending）！", icon="✅")

    b2.download_button(
        "⬇️ 匯出 EV 表 CSV",
        data=to_csv_bytes(show_df[display_cols]),
        file_name=f"model_ev_{home}_vs_{away}.csv",
        mime="text/csv",
        width="stretch",
        key="dl_model_ev",
    )

    with st.expander("📊 展開比分機率熱圖與 Top 8 最可能比分", expanded=False):
        g1, g2 = st.columns([1.25, 1])
        with g1:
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
            fig_hm.update_layout(margin=dict(l=8, r=8, t=8, b=8), height=260)
            st.plotly_chart(fig_hm, width="stretch")
        with g2:
            top_df = top_scorelines(matrix, n=8)
            top_df["機率%"] = (top_df["機率"] * 100).round(2)
            fig_bar = px.bar(top_df, x="機率%", y="比分", orientation="h", text="機率%", color_discrete_sequence=["#0F766E"])
            fig_bar.update_layout(yaxis=dict(autorange="reversed"), margin=dict(l=8, r=8, t=8, b=8), height=260)
            st.plotly_chart(fig_bar, width="stretch")
