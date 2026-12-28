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
    page_title="英超盤口分析與賽後復盤系統",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 深色介面微調排版與指標卡片層次
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2.5rem; }
    div[data-testid="stMetric"] {
        background-color: #141D2F;
        border: 1px solid #263449;
        border-radius: 10px;
        padding: 0.75rem 1rem;
    }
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

    # 首次載入時確保盤口快照有數據（Mock 唔會重複塞；Live 最少隔 30 分鐘）
    init_msg = service.refresh_odds(force=False)
    if init_msg and "⚠️" in init_msg:
        st.toast(init_msg, icon="⚠️")

    # 側邊欄：狀態與工具
    with st.sidebar:
        st.title("⚽ 英超盤口復盤")
        st.caption(service.adapters.source_label)

        last_ts = service.db.last_snapshot_time(service.odds_source)
        if last_ts:
            local_ts = last_ts.astimezone(service.settings.display_tz)
            st.caption(f"最近盤口快照：{local_ts.strftime('%Y-%m-%d %H:%M')}")

        if st.button("🔄 立即更新盤口", width="stretch", type="primary"):
            msg = service.refresh_odds(force=True)
            if msg:
                st.toast(msg)
            st.rerun()

        if st.button("♻️ 重新載入設定與球隊數據／傷停", width="stretch"):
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

    st.title("英超盤口分析與賽後復盤系統")

    tab1, tab2, tab3, tab4 = st.tabs([
        "📡 今日盤口與基本面雷達",
        "🧮 理論盤口與 EV 試算器",
        "📒 投注紀錄表",
        "📊 賽後復盤報告",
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
