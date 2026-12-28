"""Tab 3：投注紀錄表（Bet Tracker）。"""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from data.database import EVENT_FLAGS
from data.service import DataService
from models.ev import clv_pct
from models.settlement import ALL_SIDES, LINE_MARKETS, MARKETS, RESULTS, SIDES_BY_MARKET
from utils.export import save_csv_export, to_csv_bytes
from utils.team_names import TEAM_ZH, team_zh

REVIEW_TAGS = ["", "實至名歸", "好彩贏", "衰運(Variance)", "眼光問題", "紅牌/十二碼干擾", "盤口判斷錯誤"]

EDITABLE_COLS = [
    "id", "bet_date", "match_date", "home_team", "away_team",
    "market", "side", "line", "selection",
    "stake", "odds", "closing_odds", "clv_pct",
    "key_injury", "congestion", "notes",
    "home_goals", "away_goals", "result", "pnl",
    "home_xg", "away_xg", "home_shots", "away_shots", "home_possession",
    "red_card", "penalty", "review_tag",
]


def _render_add_bet(service: DataService, details: dict[str, dict]) -> None:
    teams = sorted(TEAM_ZH.keys())
    with st.expander("➕ 新增一注紀錄", expanded=False):
        # 容許從今日賽事快速帶入主客隊
        preset_opts = ["（手動選擇主客隊）"] + [
            f"{team_zh(v['home'])} vs {team_zh(v['away'])}（{v['home']} vs {v['away']}）" for v in details.values()
        ]
        preset_keys = [None] + list(details.keys())
        p_idx = st.selectbox("快速帶入今日賽事（可選）", range(len(preset_opts)),
                             format_func=lambda i: preset_opts[i], key="bt_preset")
        picked = details[preset_keys[p_idx]] if preset_keys[p_idx] else None

        # 玩法放喺 form 外，等選項同盤口線即時聯動
        mc1, mc2, mc3 = st.columns([1.2, 1.2, 1])
        market = mc1.selectbox("玩法", MARKETS, key="bt_new_market")
        side = mc2.selectbox("選項", SIDES_BY_MARKET[market], key="bt_new_side")
        line = None
        if market in LINE_MARKETS:
            default_line = -0.5 if market == "讓球" else (2.5 if market == "大小球" else 1.5)
            line = mc3.number_input("盤口線", min_value=-4.0, max_value=6.0, value=default_line, step=0.25, key="bt_new_line")
        else:
            mc3.caption("此玩法唔需要盤口線")

        with st.form("bt_add_form", clear_on_submit=True):
            r1 = st.columns(4)
            bet_dt = r1[0].date_input("下注日期", value=date.today())
            match_dt = r1[1].date_input("賽事日期", value=picked["kickoff"].date() if picked else date.today())
            default_home = teams.index(picked["home"]) if (picked and picked["home"] in teams) else 0
            default_away = teams.index(picked["away"]) if (picked and picked["away"] in teams) else 1
            home = r1[2].selectbox("主隊", teams, index=default_home, format_func=lambda t: f"{team_zh(t)} ({t})")
            away = r1[3].selectbox("客隊", teams, index=default_away, format_func=lambda t: f"{team_zh(t)} ({t})")

            r2 = st.columns(4)
            stake = r2[0].number_input("注碼", min_value=1.0, value=100.0, step=50.0)
            odds = r2[1].number_input("下注賠率", min_value=1.01, max_value=50.0, value=1.95, step=0.01)
            close_raw = r2[2].number_input("收盤賠率（未收盤留 0）", min_value=0.0, max_value=50.0, value=0.0, step=0.01)
            result = r2[3].selectbox("賽果（有比分會自動結算）", RESULTS, index=0)

            r3 = st.columns([1, 1, 2.5])
            key_inj = r3[0].checkbox("涉及主力傷停", value=bool(picked and (picked["home_ctx"].has_key_absence or picked["away_ctx"].has_key_absence)))
            cong = r3[1].checkbox("涉及快車期", value=bool(picked and (picked["home_ctx"].congested or picked["away_ctx"].congested)))
            notes = r3[2].text_input("傷停 / 下注理據備註", placeholder="例如：對手主力中堅缺陣、升盤跟市")

            with st.expander("賽後比分與過程數據（未完場可留空）", expanded=False):
                s1 = st.columns(4)
                hg = s1[0].text_input("主隊入球", value="", placeholder="例：2")
                ag = s1[1].text_input("客隊入球", value="", placeholder="例：1")
                hxg = s1[2].text_input("主隊 xG", value="", placeholder="例：1.85")
                axg = s1[3].text_input("客隊 xG", value="", placeholder="例：0.90")

                s2 = st.columns(5)
                hsh = s2[0].text_input("主隊射門", value="")
                ash = s2[1].text_input("客隊射門", value="")
                hpos = s2[2].text_input("主隊控球%", value="")
                red = s2[3].selectbox("紅牌標記", EVENT_FLAGS)
                pen = s2[4].selectbox("十二碼標記", EVENT_FLAGS)

            closing = close_raw if close_raw > 1.0 else None
            if closing:
                st.caption(f"預計 CLV：{clv_pct(odds, closing) * 100:+.2f}%")

            if st.form_submit_button("儲存注單", type="primary"):
                if home == away:
                    st.error("主隊同客隊唔可以相同。")
                else:
                    service.db.insert_bet({
                        "bet_date": bet_dt, "match_date": match_dt,
                        "home_team": home, "away_team": away,
                        "market": market, "side": side, "line": line,
                        "stake": stake, "odds": odds, "closing_odds": closing,
                        "key_injury": key_inj, "congestion": cong, "notes": notes,
                        "home_goals": hg, "away_goals": ag, "result": result,
                        "home_xg": hxg, "away_xg": axg,
                        "home_shots": hsh, "away_shots": ash, "home_possession": hpos,
                        "red_card": red, "penalty": pen, "review_tag": "",
                    })
                    st.toast("已新增注單！", icon="✅")
                    st.rerun()


def render_bet_tracker(service: DataService, details: dict[str, dict]) -> None:
    st.subheader("投注紀錄表（Bet Tracker）")

    _render_add_bet(service, details)

    full_df = service.db.list_bets()
    if full_df.empty:
        st.info("暫時未有投注紀錄，可以喺上面新增一注，或者喺側邊欄重設示範數據。")
        return

    # 篩選列
    f1, f2, f3, f4 = st.columns([1.2, 1.2, 1.2, 1.8])
    status_filter = f1.multiselect("狀態", RESULTS, default=[], placeholder="全部狀態", key="bt_f_status")
    market_filter = f2.multiselect("玩法", MARKETS, default=[], placeholder="全部玩法", key="bt_f_market")
    flag_filter = f3.selectbox("基本面篩選", ["全部", "有主力傷停", "快車期", "兩者皆有"], key="bt_f_flag")
    search = f4.text_input("搜尋隊名／備註", value="", placeholder="輸入隊名或備註關鍵字", key="bt_f_search")

    df = full_df.copy()
    is_filtered = False
    if status_filter:
        df = df[df["result"].isin(status_filter)]
        is_filtered = True
    if market_filter:
        df = df[df["market"].isin(market_filter)]
        is_filtered = True
    if flag_filter == "有主力傷停":
        df = df[df["key_injury"]]
        is_filtered = True
    elif flag_filter == "快車期":
        df = df[df["congestion"]]
        is_filtered = True
    elif flag_filter == "兩者皆有":
        df = df[df["key_injury"] & df["congestion"]]
        is_filtered = True
    if search.strip():
        q = search.strip().lower()
        mask = (
            df["home_team"].str.lower().str.contains(q, na=False)
            | df["away_team"].str.lower().str.contains(q, na=False)
            | df["selection"].str.lower().str.contains(q, na=False)
            | df["notes"].str.lower().str.contains(q, na=False)
        )
        df = df[mask]
        is_filtered = True

    st.caption(
        f"顯示 **{len(df)}** / {len(full_df)} 注｜"
        "提示：直接喺表格改「收盤賠率」、「主/客入球」或賽後過程數據，撳下方「儲存表格修改」會自動重算 CLV、結算賽果同淨盈虧。"
    )

    edit_source = df.copy()
    edit_source["clv_pct"] = (edit_source["clv"] * 100).round(2)
    for col in EDITABLE_COLS:
        if col not in edit_source.columns:
            edit_source[col] = None
    edit_source = edit_source[EDITABLE_COLS]

    edited = st.data_editor(
        edit_source,
        width="stretch",
        hide_index=True,
        num_rows="fixed" if is_filtered else "dynamic",
        disabled=["id", "selection", "clv_pct", "pnl"],
        column_config={
            "id": st.column_config.NumberColumn("ID", width="small"),
            "bet_date": st.column_config.TextColumn("下注日"),
            "match_date": st.column_config.TextColumn("賽日"),
            "home_team": st.column_config.SelectboxColumn("主隊", options=sorted(TEAM_ZH.keys())),
            "away_team": st.column_config.SelectboxColumn("客隊", options=sorted(TEAM_ZH.keys())),
            "market": st.column_config.SelectboxColumn("玩法", options=MARKETS),
            "side": st.column_config.SelectboxColumn("選項", options=ALL_SIDES),
            "line": st.column_config.NumberColumn("盤口線", step=0.25, format="%.2f"),
            "selection": st.column_config.TextColumn("顯示選項"),
            "stake": st.column_config.NumberColumn("注碼", min_value=0.0, step=50.0, format="%.0f"),
            "odds": st.column_config.NumberColumn("下注賠率", min_value=1.01, step=0.01, format="%.2f"),
            "closing_odds": st.column_config.NumberColumn("收盤賠率", min_value=1.01, step=0.01, format="%.2f"),
            "clv_pct": st.column_config.NumberColumn("CLV%", format="%+.2f%%"),
            "key_injury": st.column_config.CheckboxColumn("主力傷停"),
            "congestion": st.column_config.CheckboxColumn("快車期"),
            "notes": st.column_config.TextColumn("傷停/備註", width="medium"),
            "home_goals": st.column_config.NumberColumn("主球", min_value=0, step=1, format="%d"),
            "away_goals": st.column_config.NumberColumn("客球", min_value=0, step=1, format="%d"),
            "result": st.column_config.SelectboxColumn("賽果", options=RESULTS),
            "pnl": st.column_config.NumberColumn("淨盈虧", format="%+.2f"),
            "home_xg": st.column_config.NumberColumn("主xG", min_value=0.0, step=0.05, format="%.2f"),
            "away_xg": st.column_config.NumberColumn("客xG", min_value=0.0, step=0.05, format="%.2f"),
            "home_shots": st.column_config.NumberColumn("主射門", min_value=0, step=1, format="%d"),
            "away_shots": st.column_config.NumberColumn("客射門", min_value=0, step=1, format="%d"),
            "home_possession": st.column_config.NumberColumn("主控球%", min_value=0.0, max_value=100.0, step=0.5, format="%.1f"),
            "red_card": st.column_config.SelectboxColumn("紅牌", options=EVENT_FLAGS),
            "penalty": st.column_config.SelectboxColumn("十二碼", options=EVENT_FLAGS),
            "review_tag": st.column_config.SelectboxColumn("復盤標籤", options=REVIEW_TAGS),
        },
        key="bt_data_editor",
    )

    if is_filtered:
        st.caption("（已套用篩選：刪除注單請先清空篩選；修改現有紀錄可直接儲存。）")

    b1, b2, b3 = st.columns([1.2, 1.5, 1.5])
    if b1.button("💾 儲存表格修改", type="primary", key="bt_save"):
        if is_filtered:
            # 篩選狀態下只逐筆更新，唔會誤刪被篩走嘅注單
            updated = 0
            for rec in edited.to_dict("records"):
                rid = rec.get("id")
                if pd.notna(rid):
                    service.db.update_bet(int(rid), rec)
                    updated += 1
            st.toast(f"已更新 {updated} 注紀錄！", icon="✅")
        else:
            res = service.db.sync_bets(edited)
            st.toast(
                f"儲存完成：新增 {res['inserted']}、更新 {res['updated']}、刪除 {res['deleted']} 注",
                icon="✅",
            )
        st.rerun()

    export_df = df.copy()
    export_df["clv_pct"] = (export_df["clv"] * 100).round(2)
    b2.download_button(
        "⬇️ 下載投注紀錄 CSV（Google Sheets）",
        data=to_csv_bytes(export_df),
        file_name="bet_tracker.csv",
        mime="text/csv",
        key="dl_bets",
    )
    if b3.button("📁 另存一份到 data/exports/", key="bt_save_local_csv"):
        path = save_csv_export(export_df, prefix="bets")
        st.success(f"已儲存至 `{path.relative_to(path.parents[2])}`")
