# 英超盤口分析與賽後復盤系統

本地運行的 Python + Streamlit 工具，用來監察英超盤口異動與基本面、以泊松分佈（Poisson）試算理論盤口與正 EV、記錄注單及收盤線（CLV），並結合賽後過程數據（xG、射門、控球、紅牌、十二碼）做長期復盤。

## 專案結構

```text
.
├── app.py                            # Streamlit 主入口（4 個 Tab + 側邊欄工具）
├── views/
│   ├── daily_board.py                # Tab 1：今日盤口與基本面雷達
│   ├── model_value.py                # Tab 2：Poisson 理論盤口與 EV 試算器
│   ├── bet_tracker.py                # Tab 3：投注紀錄表（SQLite + CSV 匯出）
│   └── review.py                     # Tab 4：賽後復盤報告（ROI / CLV / xG Variance）
├── models/
│   ├── settlement.py                 # 結算邏輯（支援 0.25 / 0.75 分盤）
│   ├── poisson.py                    # 攻守強度 λ 估算、傷停/快車期修正、比分矩陣
│   └── ev.py                         # 公平賠率、EV、Kelly、CLV、去水
├── data/
│   ├── database.py                   # SQLite 儲存（盤口快照 + 投注紀錄）
│   ├── service.py                    # DataService：串接 adapter 與 SQLite
│   ├── seed.py                       # 預設英超模擬注單（42 筆已結算 + 3 筆未結算）
│   ├── adapters/
│   │   ├── base.py                   # Adapter 介面與欄位合約
│   │   ├── mock_adapter.py           # 即開即用的英超模擬數據
│   │   ├── espn_odds_adapter.py      # ESPN 公開英超盤口 adapter（免 Key，含開盤與即時線）
│   │   ├── odds_api_adapter.py       # The Odds API v4 adapter
│   │   ├── api_football_odds_adapter.py  # API-Football 賽前盤口 adapter（備援）
│   │   ├── football_data_adapter.py  # football-data.org + API-Football + 手動 CSV
│   │   ├── fpl_adapter.py            # 英超官方 FPL 免 Key 傷停與賽程 adapter
│   │   └── factory.py                # 依 `.env` 自動組裝 adapter（缺 Key 自動退回 FPL / Mock）
│   └── manual/                       # 手動補充 CSV 範本（injuries / team_xg / key_players）
├── docs/
│   └── DATA_SOURCES_AND_ARCHITECTURE.md  # 免費 API 比較、額度計算與系統架構備忘
├── utils/
│   ├── config.py                     # `.env` 設定讀取
│   ├── team_names.py                 # 隊名標準化與廣東話譯名
│   ├── board.py                      # 開盤 vs 即時盤、異動標籤、傷停與快車期整理
│   ├── review.py                     # 復盤分組統計與 xG 運氣診斷
│   └── export.py                     # UTF-8-SIG CSV 匯出（Google Sheets / Excel 唔亂碼）
├── tests/
│   └── test_core.py                  # 核心邏輯與 Streamlit 畫面測試
├── .streamlit/config.toml
├── .env.example
└── requirements.txt
```

## 快速啟動（Mock 模式，免 API Key）

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

首次開啟會自動建立 `data/fb_analytics.db`，並預先塞入 6 場英超模擬盤口及 45 筆歷史／未結算投注紀錄，所有圖表與復盤即刻可見。

## 切換至真實 API（`.env` 設定）

1. 複製範本：
   ```bash
   cp .env.example .env
   ```
2. 編輯 `.env`，將 `DATA_SOURCE=live` 並填入你的 API Key：
   ```env
   DATA_SOURCE=live
   ODDS_API_KEY=你的_the_odds_api_key
   ODDS_API_REGIONS=uk,eu
   ODDS_API_EXTRA_MARKETS=false
   FOOTBALL_DATA_API_KEY=你的_football_data_org_key
   API_FOOTBALL_KEY=你的_api_football_key
   API_FOOTBALL_SEASON=2026
   DISPLAY_TZ=Asia/Hong_Kong
   ```
3. 補充手動資料（可選）：
   - 複製 `data/manual/team_xg.example.csv` 為 `data/manual/team_xg.csv` 可為 football-data.org 免費版補上 xG。
   - 複製 `data/manual/injuries.example.csv` 為 `data/manual/injuries.csv` 可手動維護最新主力傷停（優先覆蓋 API）。
   - 複製 `data/manual/key_players.example.csv` 為 `data/manual/key_players.csv` 可配合 API-Football 標記主力球員。

> **額度保護**：Live 模式下，系統每次啟動最短間隔 30 分鐘才自動刷新盤口，亦可在側邊欄手動按「立即更新盤口」。The Odds API 免費 tier 不含開盤線，系統會自動將資料庫首次記錄到的快照當作開盤線。

## 執行測試

```bash
pytest -q
```
