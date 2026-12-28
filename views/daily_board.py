"""Tab 1：今日盤口與基本面雷達（Daily Board）—— 緊湊一屏版。"""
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


def _compact_line_col(open_str: str, cur_str: str) -> str:
    """將「開盤線 水位」與「即時線 水位」壓成精簡一欄（變盤時顯示 開→即）。"""
    if cur_str == "-":
        return "-"
    if open_str == "-" or open_str == cur_str:
        return cur_str
    o_line = open_str.split()[0]
    c_parts = cur_str.split()
    c_line = c_parts[0]
    c_odds = c_parts[1] if len(c_parts) > 1 else ""
    if o_line != c_line:
        return f"{o_line}→{c_line} {c_odds}".strip()
    return cur_str


def _combine_injuries(home_inj: str, away_inj: str) -> str:
    parts = []
    if home_inj and home_inj != "—":
        parts.append(f"主:{home_inj}")
    if away_inj and away_inj != "—":
        parts.append(f"客:{away_inj}")
    return " ｜ ".join(parts) if parts else "—"


def render_daily_board(service: DataService, frames: FootballFrames) -> tuple[pd.DataFrame, dict[str, dict]]:
    # 單行緊湊篩選列（左起篩選，右邊下載）
    c_days, c_m, c_i, c_c, c_dl = st.columns([0.9, 1.0, 1.0, 0.9, 1.1], vertical_alignment="center")
    days_ahead = c_days.selectbox(
        "賽程範圍", [1, 3, 5, 7], index=1, format_func=lambda d: f"未來 {d} 日",
        label_visibility="collapsed", key="board_days",
    )
    only_move = c_m.checkbox("有盤口異動", value=False, key="board_only_move")
    only_inj = c_i.checkbox("有主力傷停", value=False, key="board_only_inj")
    only_cong = c_c.checkbox("快車期", value=False, key="board_only_cong")

    snaps = service.board_snapshots(days_ahead=days_ahead)
    board, details = build_board(snaps, frames.recent, frames.schedule, frames.injuries)

    if board.empty:
        st.info("暫時冇符合條件嘅未來賽事盤口，請撳上方「🔄 更新盤口」或拉闊賽程範圍。")
        return board, details

    # 單行摘要條（取代 4 個高卡片，慳位又一目了然）
    st.markdown(
        f'<div class="compact-bar">'
        f'<span>賽事 <b>{len(board)}</b> 場</span>'
        f'<span>盤口異動 <b>{int(board["has_move"].sum())}</b></span>'
        f'<span>主力傷停 <b>{int(board["has_key_injury"].sum())}</b></span>'
        f'<span>快車期 <b>{int(board["has_congestion"].sum())}</b></span>'
        f'</div>',
        unsafe_allow_html=True,
    )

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
    compact_df = pd.DataFrame({
        "開波": view["kickoff"].apply(lambda x: _fmt_kickoff(x, tz)),
        "對賽": view["對賽"],
        "主客和（即）": view["主客和（即）"],
        "讓球（開→即）": [_compact_line_col(o, c) for o, c in zip(view["讓球（開）"], view["讓球（即）"])],
        "大小（開→即）": [_compact_line_col(o, c) for o, c in zip(view["大小（開）"], view["大小（即）"])],
        "盤口異動": view["盤口異動"],
        "傷停重點": [_combine_injuries(h, a) for h, a in zip(view["主隊傷停"], view["客隊傷停"])],
        "快車期": view["快車期"],
        "近5場（主 / 客）": [f"{h} / {a}" for h, a in zip(view["近5場（主）"], view["近5場（客）"])],
    })

    c_dl.download_button(
        "⬇️ 匯出 CSV",
        data=to_csv_bytes(compact_df),
        file_name="daily_board.csv",
        mime="text/csv",
        width="stretch",
        key="dl_daily_board",
    )

    table_h = min(38 * (len(compact_df) + 1) + 8, 420)
    st.dataframe(compact_df, width="stretch", hide_index=True, height=table_h)

    # 單場明細（左起選場，唔會太散）
    p_left, p_right = st.columns([2.2, 2.8], vertical_alignment="center")
    match_options = {
        f"{_fmt_kickoff(details[mid]['kickoff'], tz)}｜{team_zh(details[mid]['home'])} vs {team_zh(details[mid]['away'])}": mid
        for mid in view["match_id"].tolist()
    }
    picked_label = p_left.selectbox("檢視單場基本面與開盤明細", list(match_options.keys()), key="board_detail_pick")
    mid = match_options[picked_label]
    d = details[mid]
    hc, ac = d["home_ctx"], d["away_ctx"]

    if d["tags"]:
        p_right.info("異動：" + " ｜ ".join(d["tags"]))
    else:
        p_right.caption("此場暫無明顯盤口異動。")

    left, right = st.columns(2)
    for col, ctx, role in ((left, hc, "主隊"), (right, ac, "客隊")):
        with col:
            st.markdown(f"**{role}：{team_zh(ctx.team)}** · 近5場 `{ctx.form or '—'}`（{ctx.form_points}分，入{ctx.gf5}失{ctx.ga5}）· {ctx.congestion_label or '賽程正常'}")
            inj_sub = frames.injuries[frames.injuries["team"] == ctx.team] if not frames.injuries.empty else pd.DataFrame()
            if not inj_sub.empty:
                show_inj = inj_sub[["player", "position", "status", "reason", "is_key"]].rename(
                    columns={"player": "球員", "position": "位", "status": "狀態", "reason": "原因", "is_key": "主力"}
                )
                st.dataframe(show_inj, width="stretch", hide_index=True, height=min(35 * (len(show_inj) + 1) + 6, 190))
            else:
                st.caption("暫無傷停紀錄。")

    oc = d["odds"].copy()
    oc_view = pd.DataFrame({
        "玩法": oc["market"],
        "選項": oc["selection"],
        "開盤線": oc["open_line"].apply(_fmt_num),
        "開盤賠率": oc["open_price"].round(2),
        "即時線": oc["cur_line"].apply(_fmt_num),
        "即時賠率": oc["cur_price"].round(2),
        "變化": (oc["cur_price"] - oc["open_price"]).round(2),
    })
    with st.expander("展開開盤 vs 即時全盤口對照", expanded=False):
        st.dataframe(oc_view, width="stretch", hide_index=True)

    return board, details
