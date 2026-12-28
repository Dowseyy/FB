# 免費 API 資料源與系統架構備忘

本文件記錄適用於「英超盤口分析與賽後復盤系統」的免費／低門檻 API、額度計算、整合策略，以及後續架構擴充建議。

---

## 一、免費 API 總覽

### 1. 即時盤口／賠率（Odds）

| 服務 | 免費額度 | 涵蓋內容 | 注意事項 | 專案狀態 |
|---|---|---|---|---|
| **ESPN 公開 Scoreboard API**（`site.api.espn.com`） | **完全免費、免註冊、免 Key** | 英超未來 7 日賽程，**同時含開盤（`open`）與即時（`close`）賠率**（DraftKings：主客和、讓球、大小球） | **零門檻首選 & 防火牆救星**。網域為一般體育新聞網（不含 `odds`），不易被公司防火牆攔截；首次刷新即同時有開盤與即時線顯示盤口異動。`.env` 設 `ODDS_SOURCE=espn` 即可用。 | **已接入**（[espn_odds_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/espn_odds_adapter.py)） |
| **[The Odds API](https://the-odds-api.com/)** | **500 credits / 月**（免信用卡） | 英超 `soccer_epl` 多間歐亞莊家主客和（`h2h`）、讓球（`spreads`）、大小球（`totals`）；逐場另支援 `btts`、`team_totals` | **Credit 計算 = `markets 數 × regions 數`**。建議 `.env` 設 `ODDS_API_REGIONS=eu`（單區、含 Pinnacle 等銳盤），3 個玩法只扣 3 credits，每月約可刷新 **166 次**。適合在屋企網絡使用（部分公司防火牆會攔截含 `odds` 網域，報 WinError 10054）。 | **已接入**（[odds_api_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/odds_api_adapter.py)） |
| **[API-Football (api-sports.io)](https://www.api-football.com/)** | 免費版限 **2022–2024 歷史賽季**（100 req/日） | 付費版先支援當季（2026）即時賽前主客和、讓球、大小球、BTTS 及單邊大 | ⚠️ 實測 API-Football Free Plan 唔開放當季（回傳 `Free plans do not have access to this season, try from 2022 to 2024`），只適合有付費方案嘅用戶。 | **已接入**（[api_football_odds_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/api_football_odds_adapter.py)） |
| **[OddsPapi](https://oddspapi.io/)** | **250 requests / 月** | 賽前盤口 + **完場歷史賠率**（可用來自動補收盤賠率計 CLV） | 適合日後作為「自動抓收盤線」的次要 adapter。 | 待擴充 |
| **[SharpAPI](https://sharpapi.io/odds/soccer)** | 有免費 tier | 英超及歐聯即時盤口 | 偏重美盤莊家，亞盤覆蓋較弱。 | 備選 |

---

### 2. 英超賽程、賽果、場均入失球（Fixtures & Team Stats）

| 服務 | 免費額度 | 涵蓋內容 | 注意事項 | 專案狀態 |
|---|---|---|---|---|
| **[football-data.org](https://www.football-data.org/)** | **永久免費**（10 次 / 分鐘） | 英超（`PL`）及歐聯（`CL`）等 12 個賽事的賽程與賽果 | 涵蓋歐聯，判斷「快車期／雙賽」更準確；免費版不含 xG、射門、控球，可配合 `data/manual/team_xg.csv` 補充。 | **已接入**（[football_data_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/football_data_adapter.py)） |
| **英超官方 FPL API**（`https://fantasy.premierleague.com/api/fixtures/`） | **完全免費、免註冊、免 Key** | 英超全季賽程、比分、開波時間、球隊主客場入失球與近 5 場走勢 | 僅涵蓋英超（不含歐戰／國內盃賽），但零申請即用，適合作為預設或備援來源。 | **已接入**（[fpl_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/fpl_adapter.py)） |

---

### 3. 傷停名單與出場機率（Injuries / Team News）

| 服務 | 免費額度 | 涵蓋內容 | 注意事項 | 專案狀態 |
|---|---|---|---|---|
| **英超官方 FPL API**（`https://fantasy.premierleague.com/api/bootstrap-static/`） | **完全免費、免註冊、免 Key** | 英超 20 隊官方傷停原因（`news`）、下場上陣機會（0% / 25% / 50% / 75%）、位置（GK/DEF/MID/FWD）、上陣分鐘 | **最推薦的免費傷停源**。系統會依球隊上陣分鐘排名（前 12 位）或 FPL 持有率自動判斷「主力」，並支援用 `data/manual/key_players.csv` 與 `data/manual/injuries.csv` 手動覆蓋。 | **已接入**（[fpl_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/fpl_adapter.py)） |
| **[API-Football (api-sports.io)](https://www.api-football.com/)** | **100 requests / 日**（10 次 / 分鐘） | 傷停、陣容、賽後事件（紅牌／十二碼）、射門與控球統計 | API 本身不標示「主力」，需配合 `data/manual/key_players.csv`。日後亦可用於自動回填賽後過程數據。 | **已接入**（[football_data_adapter.py](file:///home/antigravity/Dowseyy/FB/data/adapters/football_data_adapter.py)） |

---

### 4. xG（預期入球）與賽後過程數據

| 來源 | 費用 | 說明 |
|---|---|---|
| `data/manual/team_xg.csv`（配合 [OddAlerts](https://www.oddalerts.com/xg/premier-league) / [xG Stat](https://www.xgstat.com/understat-alternative)） | 免費 | 每週手動更新一次 20 隊主客場場均 xG / xGA，最穩定且不怕反爬蟲。 |
| **[Big Balls Sports Data](https://bigballsdata.com/premier-league-api)** | 有免費 tier（免信用卡） | 標榜提供英超 xG、傷停、賠率；若日後穩定可再寫新 adapter。 |
| *Understat（過往常用）* | 免費（爬蟲） | 近期經常維護或限流，不建議作為主依賴。 |

---

### 推薦零成本組合（`.env`）

```env
DATA_SOURCE=live
ODDS_API_KEY=你的_the_odds_api_key
ODDS_API_REGIONS=eu                  # 單區慳額度，每次只扣 3 credits
ODDS_API_EXTRA_MARKETS=false
FOOTBALL_DATA_API_KEY=你的_football_data_org_key   # 可留空，會自動改用免 Key 的 FPL 賽程
INJURY_SOURCE=fpl                    # 免 Key 官方英超傷停（亦是 live 模式無 API-Football Key 時的預設）
```

---

## 二、系統架構備忘與擴充要點

### 1. 現有分層設計

```text
External APIs / Manual CSV
        │
        ▼
  data/adapters/          ← 統一轉成標準 DataFrame 合約（base.py）
        │
        ▼
  data/service.py         ← 節流刷新（30 分鐘）、錯誤自動退回、SQLite 快照與 demo seed
        │
        ├── data/database.py   ← SQLite（odds_snapshots + bets + meta）
        ├── models/            ← settlement（含 0.25/0.75 分盤）、poisson、ev
        └── utils/             ← board（開盤 vs 即時、異動、基本面）、review（ROI/CLV/xG 運氣）、export
        │
        ▼
  views/ + app.py         ← Streamlit 4 個 Tab，完全不直接碰 API 或 SQL
```

### 2. 關鍵設計原則（日後維護注意）
- **開盤線策略**：免費盤口 API 不含歷史開盤價，[board.py](file:///home/antigravity/Dowseyy/FB/utils/board.py) 會取 SQLite `odds_snapshots` 內每場最早一次快照作「開盤」、最新一次作「即時」。建議開賽前 2–3 日開始每日刷新 1–2 次，累積盤口異動軌跡。
- **隊名統一**：所有新 adapter 輸出 `team`、`home_team`、`away_team` 前，必須經 [canonical_team()](file:///home/antigravity/Dowseyy/FB/utils/team_names.py) 轉換，否則盤口、傷停與 xG 會對不上（尤其每季升班馬要在 `TEAM_ZH` / `_ALIASES` 補上）。
- **額度保護**：[service.py](file:///home/antigravity/Dowseyy/FB/data/service.py) 預設 `LIVE_MIN_REFRESH_MINUTES = 30`，防止每次重整頁面就燒 The Odds API credit。
- **手動覆蓋優先**：`data/manual/injuries.csv` 與 `data/manual/team_xg.csv` 會覆蓋 API 同名紀錄，臨場看到球會官宣或記者消息可直接手補。

### 3. 手機比分 App（AiScore / Sofascore / FotMob）與其他 API 備忘

- **AiScore**：本身**冇開放免費官方 API**（底層數據供應商係 B2B 商業數據商 **TheSports**，企業授權費貴）。網上面標榜「AiScore API」的多數係第三方付費爬蟲封裝（不穩、易失效）。
- **Sofascore / FotMob / Flashscore**：同樣**冇公開免費官方 API**，且有 Cloudflare 反爬蟲保護，直接抓容易被 403 封鎖；第三方代理（例如 Zyla / Apify）通常要收月費。
- **如果想用正規、穩定、支援 xG / 亞盤的免費或平價 API**：
  - **免費零額度限制**：**ESPN（`ODDS_SOURCE=espn`）+ 英超官方 FPL（`FOOTBALL_DATA_SOURCE=fpl`、`INJURY_SOURCE=fpl`）**（本系統已內建）。
  - **免費多莊家（含歐亞盤）**：**The Odds API**（500 credits/月，已內建）或 **OddsPapi**（250 req/月，包完場歷史收盤線）。
  - **平價付費但包 xG + 陣容 + 射門**：**OpenFootAPI**（免費 5,000 req/月基礎數據；\$14/月開發者版即包 xG 同陣容）。

### 4. 每小時自動抓盤（累積完整變盤歷史）

使用 [scripts/fetch_hourly.py](file:///home/antigravity/Dowseyy/FB/scripts/fetch_hourly.py)（配合 `ODDS_SOURCE=espn` 免額度上限，每小時可放心抓）：
- **方式 A（持續背景跑）**：`.\.venv\Scripts\python.exe scripts\fetch_hourly.py --loop --interval 60`
- **方式 B（Windows 工作排程器每小時觸發一次）**：
  ```powershell
  schtasks /create /tn "EPL_Hourly_Odds" /tr "C:\Users\tkhong\FB\scripts\run_hourly.bat" /sc HOURLY /f
  ```
- 執行記錄會寫入 `data/exports/fetch_hourly.log`。

### 5. 後續可擴充清單（Roadmap）
1. **完場自動回填收盤賠率與過程數據**：串接 ESPN 完場 `summary` endpoint，自動為 Pending 注單補齊比分、收盤賠率（計 CLV）、射門、控球、紅牌與十二碼，並在復盤頁按「順市 vs 逆市」分組統計。
2. **OddsPapi Adapter**：作為 [OddsAdapter](file:///home/antigravity/Dowseyy/FB/data/adapters/base.py) 的補充實作，用來補查已完場賽事的 Pinnacle 收盤線。
3. **模型進階校準**：累積足夠賽季樣本後，在 [poisson.py](file:///home/antigravity/Dowseyy/FB/models/poisson.py) 加入時間衰減權重（近期場次權重較高）及自動擬合 Dixon-Coles `rho` 參數。
4. **多聯賽擴展**：目前 [config.py](file:///home/antigravity/Dowseyy/FB/utils/config.py) 已支援 `ODDS_API_SPORT`，若日後要加歐聯／西甲，只需把 `team_names.py` 隊名表與 `football_data_adapter` 的 `competition` 參數化即可。
