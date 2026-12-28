"""Tab 1：今日盤口與基本面雷達（Daily Board）。"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from data.service import DataService, FootballFrames
from utils.board import build_board
from utils.export import to_csv_bytes
from utils.team_names import team_zh


def _fmt_kickoff(ts: pd.Timestamp, tz) -> str:
    if pd.isna(ts):
        return "-"
    local = ts.tz_convert(tz) if ts.tzinfo else ts.tz_localize("UTC").tz_convert(tz)
    return local.strftime("%m/%d %H:%M")


def _fmt_num(val, signed: bool = False) -> str:
    if val is None or pd.isna(val):
        return "-"
    return f"{val:+g}" if signed and val != 0 else f"{val:g}"


def render_daily_board(service: DataService, frames: FootballFrames) -> tuple[pd.DataFrame, dict[str, dict]]:
    st.subheader("今日盤口與基本面雷達")

    c1, c2, c3, c4 = st.columns([1.4, 1.2, 1.2, 1.2])
    days_ahead = c1.slider("顯示未來日數", min_value=1, max_value=7, value=3, key="board_days")
    only_move = c2.checkbox("只睇有盤口異動", value=False, key="board_only_move")
    only_inj = c3.checkbox("只睇有主力傷停", value=False, key="board_only_inj")
    only_cong = c4.checkbox("只睇快車期", value=False, key="board_only_cong")

    snaps = service.board_snapshots(days_ahead=days_ahead)
    board, details = build_board(snaps, frames.recent, frames.schedule, frames.injuries)

    if board.empty:
        st.info("暫時冇符合條件嘅未來賽事盤口，可以喺側邊欄撳「立即更新盤口」或拉闊顯示日數。")
        return board, details

    # KPI 摘要
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("英超賽事", f"{len(board)} 場")
    k2.metric("有盤口異動", f"{int(board['has_move'].sum())} 場")
    k3.metric("涉及主力傷停", f"{int(board['has_key_injury'].sum())} 場")
    k4.metric("快車期輪換提示", f"{int(board['has_congestion'].sum())} 場")

    view = board.copy()
    if only_move:
        view = view[view["has_move"]]
    if only_inj:
        view = view[view["has_key_injury"]]
    if only_cong:
        view = view[view["has_congestion"]]

    if view.empty:
        st.warning("篩選後冇符合條件嘅場次，請放寬篩選。")
        return board, details

    tz = service.settings.display_tz
    view["開波時間"] = view["kickoff"].apply(lambda x: _fmt_kickoff(x, tz))

    display_cols = [
        "開波時間", "對賽",
        "主客和（開）", "主客和（即）",
        "讓球（開）", "讓球（即）",
        "大小（開）", "大小（即）",
        "盤口異動", "主隊傷停", "客隊傷停", "快車期", "近5場（主）", "近5場（客）",
    ]
    st.dataframe(view[display_cols], width="stretch", hide_index=True)

    st.download_button(
        "匯出今日盤口 CSV（Google Sheets 適用）",
        data=to_csv_bytes(view[display_cols]),
        file_name="daily_board.csv",
        mime="text/csv",
        key="dl_daily_board",
    )

    st.divider()
    st.markdown("#### 單場基本面與全盤口明細")
    match_options = {f"{_fmt_kickoff(details[mid]['kickoff'], tz)}｜{team_zh(details[mid]['home'])} vs {team_zh(details[mid]['away'])}": mid
                     for mid in view["match_id"].tolist()}
    picked_label = st.selectbox("選擇場次檢視詳情", list(match_options.keys()), key="board_detail_pick")
    mid = match_options[picked_label]
    d = details[mid]
    hc, ac = d["home_ctx"], d["away_ctx"]

    if d["tags"]:
        st.info("盤口異動摘要：" + " ｜ ".join(d["tags"]))

    left, right = st.columns(2)
    for col, ctx, role in ((left, hc, "主隊"), (right, ac, "客隊")):
        with col:
            st.markdown(f"**{role}：{team_zh(ctx.team)}（{ctx.team}）**")
            st.caption(
                f"近 5 場：{ctx.form or '—'}（{ctx.form_points} 分，入 {ctx.gf5} 失 {ctx.ga5}）｜"
                f"賽程：{ctx.congestion_label or '正常'}（14日內 {ctx.matches_14d} 場）"
            )
            inj_sub = frames.injuries[frames.injuries["team"] == ctx.team] if not frames.injuries.empty else pd.DataFrame()
            if not inj_sub.empty:
                show_inj = inj_sub[["player", "position", "status", "reason", "is_key", "expected_return"]].rename(
                    columns={"player": "球員", "position": "位置", "status": "狀態",
                             "reason": "原因", "is_key": "主力", "expected_return": "預計復出"}
                )
                st.dataframe(show_inj, width="stretch", hide_index=True)
            else:
                st.caption("暫無傷停紀錄。")

    # 全玩法開盤 vs 即時明細
    oc = d["odds"].copy()
    oc_view = pd.DataFrame({
        "玩法": oc["market"],
        "選項": oc["selection"],
        "開盤線": oc["open_line"].apply(_fmt_num),
        "開盤賠率": oc["open_price"].round(2),
        "即時線": oc["cur_line"].apply(_fmt_num),
        "即時賠率": oc["cur_price"].round(2),
        "賠率變化": (oc["cur_price"] - oc["open_price"]).round(2),
        "莊家數": oc["n_books"],
    })
    with st.expander("展開全盤口對照（含 BTTS / 單邊大）", expanded=False):
        st.dataframe(oc_view, width="stretch", hide_index=True)

    return board, details
