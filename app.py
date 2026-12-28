"""英超盤口分析與賽後復盤系統（Streamlit 入口）。"""
from __future__ import annotations

import streamlit as st

from data.service import DataService, FootballFrames
from utils.config import get_settings
from views.bet_tracker import render_bet_tracker
from views.daily_board import render_daily_board
from views.model_value import render_model_value
from views.review import render_review

st.set_page_config(
    page_title="英超盤口分析與復盤",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 緊湊居中排版：限制最大寬度免太疏散，收細標題與元件上下留白
st.markdown(
    """
    <style>
    .block-container {
        max-width: 1160px;
        padding-top: 1.1rem;
        padding-bottom: 1.8rem;
        padding-left: 1.2rem;
        padding-right: 1.2rem;
    }
    h1 { font-size: 1.45rem !important; margin-bottom: 0.25rem !important; }
    h2, h3 { font-size: 1.08rem !important; margin-top: 0.4rem !important; margin-bottom: 0.35rem !important; }
    h4 { font-size: 0.96rem !important; margin-top: 0.35rem !important; margin-bottom: 0.25rem !important; }
    [data-testid="stVerticalBlock"] { gap: 0.55rem; }
    [data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 8px;
        padding: 0.5rem 0.75rem;
    }
    [data-testid="stMetricLabel"] p { font-size: 0.78rem !important; color: #475569; }
    [data-testid="stMetricValue"] { font-size: 1.25rem !important; }
    [data-testid="stMetricDelta"] { font-size: 0.76rem !important; }
    div[data-baseweb="tab-list"] { gap: 0.4rem; margin-bottom: 0.2rem; }
    div[data-baseweb="tab-list"] button { padding: 0.35rem 0.85rem; font-size: 0.92rem; }
    .compact-bar {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 8px;
        padding: 0.55rem 0.9rem;
        font-size: 0.88rem;
        color: #1E293B;
        display: flex;
        flex-wrap: wrap;
        gap: 1rem;
        align-items: center;
    }
    .compact-bar b { color: #0F766E; }
    hr { margin: 0.65rem 0 !important; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def _get_service() -> DataService:
    return DataService(get_settings())


@st.cache_data(ttl=900, show_spinner="載入球隊數據與傷停資訊...")
def _load_football_frames(_service: DataService, source_key: str) -> FootballFrames:
    return _service.football_frames()


def main() -> None:
    service = _get_service()

    init_msg = service.refresh_odds(force=False)
    if init_msg and "⚠️" in init_msg:
        st.toast(init_msg, icon="⚠️")

    # 側邊欄（預設收起，需要重設／設定時才展開）
    with st.sidebar:
        st.markdown("### ⚽ 設定與工具")
        st.caption(service.adapters.source_label)
        last_ts = service.db.last_snapshot_time(service.odds_source)
        if last_ts:
            local_ts = last_ts.astimezone(service.settings.display_tz)
            st.caption(f"最近盤口快照：{local_ts.strftime('%m/%d %H:%M')}")

        if st.button("🔄 立即更新盤口", width="stretch", type="primary", key="sb_refresh_odds"):
            msg = service.refresh_odds(force=True)
            if msg:
                st.toast(msg)
            st.rerun()

        if st.button("♻️ 重新載入設定與球隊數據／傷停", width="stretch", key="sb_reload_all"):
            _get_service.clear()
            _load_football_frames.clear()
            st.toast("已重新讀取 .env 設定並清除快取...")
            st.rerun()

        st.divider()
        for note in service.adapters.notes:
            st.info(note)

        with st.expander("示範數據管理"):
            st.caption("重設會清空目前所有投注紀錄，並重新塞入 45 筆英超模擬注單。")
            if st.button("重設示範投注紀錄", width="stretch"):
                n = service.reset_demo()
                service.refresh_odds(force=True)
                st.toast(f"已重設 {n} 筆示範投注紀錄！", icon="✅")
                st.rerun()

        with st.expander("資料庫位置"):
            st.code(str(service.settings.db_path), language="text")

    frames = _load_football_frames(service, service.adapters.source_label)
    for w in frames.warnings:
        st.warning(w)

    # 頂部單行標題 + 快速操作掣（唔使成日開側邊欄）
    h_left, h_mid, h_btn1, h_btn2 = st.columns([2.6, 2.2, 0.95, 1.05], vertical_alignment="center")
    h_left.markdown("# ⚽ 英超盤口與復盤")
    h_mid.caption(service.adapters.source_label)
    if h_btn1.button("🔄 更新盤口", width="stretch", key="top_refresh_odds"):
        msg = service.refresh_odds(force=True)
        if msg:
            st.toast(msg)
        st.rerun()
    if h_btn2.button("♻️ 重讀設定", width="stretch", key="top_reload_all"):
        _get_service.clear()
        _load_football_frames.clear()
        st.toast("已重讀 .env 設定與基本面數據")
        st.rerun()

    tab1, tab2, tab3, tab4 = st.tabs([
        "📡 今日盤口與基本面",
        "🧮 理論盤口與 EV",
        "📒 投注紀錄",
        "📊 賽後復盤",
    ])

    with tab1:
        _, details = render_daily_board(service, frames)

    with tab2:
        render_model_value(service, frames, details)

    with tab3:
        render_bet_tracker(service, details)

    with tab4:
        render_review(service)


if __name__ == "__main__":
    main()
