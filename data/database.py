"""SQLite 儲存層：盤口快照（odds_snapshots）+ 投注紀錄（bets）。"""
from __future__ import annotations

import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from models.ev import clv_pct
from models.settlement import format_selection, is_valid, pnl, settle
from utils.team_names import team_zh

SCHEMA = """
CREATE TABLE IF NOT EXISTS odds_snapshots (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at    TEXT NOT NULL,
    source        TEXT NOT NULL,
    match_id      TEXT NOT NULL,
    commence_time TEXT,
    home_team     TEXT,
    away_team     TEXT,
    bookmaker     TEXT,
    market        TEXT,
    selection     TEXT,
    line          REAL,
    price         REAL
);
CREATE INDEX IF NOT EXISTS ix_snap_match ON odds_snapshots(match_id, market, selection, fetched_at);
CREATE INDEX IF NOT EXISTS ix_snap_source ON odds_snapshots(source, fetched_at);

CREATE TABLE IF NOT EXISTS bets (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    bet_date         TEXT,
    match_date       TEXT,
    home_team        TEXT,
    away_team        TEXT,
    market           TEXT,
    side             TEXT,
    line             REAL,
    selection        TEXT,
    stake            REAL,
    odds             REAL,
    closing_odds     REAL,
    key_injury       INTEGER DEFAULT 0,
    congestion       INTEGER DEFAULT 0,
    notes            TEXT,
    home_goals       INTEGER,
    away_goals       INTEGER,
    result           TEXT DEFAULT 'Pending',
    pnl              REAL DEFAULT 0,
    home_xg          REAL,
    away_xg          REAL,
    home_shots       INTEGER,
    away_shots       INTEGER,
    home_possession  REAL,
    red_card         TEXT,
    penalty          TEXT,
    review_tag       TEXT,
    created_at       TEXT,
    updated_at       TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

BET_FIELDS = [
    "bet_date", "match_date", "home_team", "away_team", "market", "side", "line", "selection",
    "stake", "odds", "closing_odds", "key_injury", "congestion", "notes", "home_goals", "away_goals",
    "result", "pnl", "home_xg", "away_xg", "home_shots", "away_shots", "home_possession",
    "red_card", "penalty", "review_tag",
]

#: 紅牌 / 十二碼標記選項（邊隊收紅牌 / 邊隊獲判十二碼）
EVENT_FLAGS = ["", "主", "客", "雙方"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _isnull(v) -> bool:
    if v is None:
        return True
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def get_meta(self, key: str) -> str | None:
        with self.connect() as con:
            row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # ------------------------------------------------------------------
    # 盤口快照
    # ------------------------------------------------------------------
    def insert_snapshot(self, odds: pd.DataFrame, source: str, fetched_at: datetime | None = None) -> int:
        if odds is None or odds.empty:
            return 0
        ts = (fetched_at or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        rows = []
        for r in odds.itertuples(index=False):
            ct = pd.Timestamp(r.commence_time)
            rows.append((
                ts, source, str(r.match_id), ct.isoformat() if not _isnull(ct) else None,
                r.home_team, r.away_team, r.bookmaker, r.market, r.selection,
                None if _isnull(r.line) else float(r.line), float(r.price),
            ))
        with self.connect() as con:
            con.executemany(
                "INSERT INTO odds_snapshots (fetched_at, source, match_id, commence_time, home_team, away_team,"
                " bookmaker, market, selection, line, price) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def load_snapshots(self, source: str | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM odds_snapshots", ()
        if source:
            sql, params = sql + " WHERE source = ?", (source,)
        with self.connect() as con:
            df = pd.read_sql_query(sql, con, params=params)
        if not df.empty:
            df["fetched_at"] = pd.to_datetime(df["fetched_at"], utc=True, format="ISO8601")
            df["commence_time"] = pd.to_datetime(df["commence_time"], utc=True, format="ISO8601")
        return df

    def last_snapshot_time(self, source: str) -> datetime | None:
        with self.connect() as con:
            row = con.execute("SELECT MAX(fetched_at) FROM odds_snapshots WHERE source = ?", (source,)).fetchone()
        return pd.Timestamp(row[0]).to_pydatetime() if row and row[0] else None

    def known_match_ids(self, source: str) -> set[str]:
        with self.connect() as con:
            rows = con.execute("SELECT DISTINCT match_id FROM odds_snapshots WHERE source = ?", (source,)).fetchall()
        return {r[0] for r in rows}

    def clear_snapshots(self, source: str | None = None) -> None:
        with self.connect() as con:
            if source:
                con.execute("DELETE FROM odds_snapshots WHERE source = ?", (source,))
            else:
                con.execute("DELETE FROM odds_snapshots")

    # ------------------------------------------------------------------
    # 投注紀錄
    # ------------------------------------------------------------------
    def count_bets(self) -> int:
        with self.connect() as con:
            return con.execute("SELECT COUNT(*) FROM bets").fetchone()[0]

    def list_bets(self) -> pd.DataFrame:
        with self.connect() as con:
            df = pd.read_sql_query("SELECT * FROM bets ORDER BY match_date DESC, id DESC", con)
        if df.empty:
            return df
        df["key_injury"] = df["key_injury"].fillna(0).astype(bool)
        df["congestion"] = df["congestion"].fillna(0).astype(bool)
        df["clv"] = [clv_pct(o, c) for o, c in zip(df["odds"], df["closing_odds"])]
        return df

    def insert_bet(self, bet: dict) -> int:
        rec = normalize_bet(bet)
        now = _now()
        cols = BET_FIELDS + ["created_at", "updated_at"]
        vals = [rec.get(c) for c in BET_FIELDS] + [now, now]
        with self.connect() as con:
            cur = con.execute(f"INSERT INTO bets ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            return int(cur.lastrowid)

    def insert_bets(self, bets: list[dict]) -> None:
        for b in bets:
            self.insert_bet(b)

    def update_bet(self, bet_id: int, bet: dict) -> None:
        rec = normalize_bet(bet)
        sets = ", ".join(f"{c} = ?" for c in BET_FIELDS) + ", updated_at = ?"
        with self.connect() as con:
            con.execute(f"UPDATE bets SET {sets} WHERE id = ?", [rec.get(c) for c in BET_FIELDS] + [_now(), bet_id])

    def delete_bets(self, ids: list[int]) -> None:
        if not ids:
            return
        with self.connect() as con:
            con.executemany("DELETE FROM bets WHERE id = ?", [(int(i),) for i in ids])

    def sync_bets(self, edited: pd.DataFrame) -> dict[str, int]:
        """將 data_editor 編輯後嘅表寫返 DB：新增 / 更新 / 刪除。"""
        existing = set(self.list_bets()["id"].astype(int).tolist()) if self.count_bets() else set()
        seen: set[int] = set()
        stats = {"inserted": 0, "updated": 0, "deleted": 0}
        for rec in edited.to_dict("records"):
            if all(_isnull(rec.get(k)) for k in ("home_team", "away_team", "stake", "odds")):
                continue  # 空白新行
            rid = rec.get("id")
            if _isnull(rid):
                self.insert_bet(rec)
                stats["inserted"] += 1
            else:
                rid = int(rid)
                seen.add(rid)
                self.update_bet(rid, rec)
                stats["updated"] += 1
        removed = list(existing - seen)
        self.delete_bets(removed)
        stats["deleted"] = len(removed)
        return stats

    def clear_bets(self) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM bets")
            con.execute("DELETE FROM sqlite_sequence WHERE name = 'bets'")


def _num(v, cast=float):
    if _isnull(v) or v == "":
        return None
    try:
        out = cast(v)
    except (TypeError, ValueError):
        return None
    if isinstance(out, float) and math.isnan(out):
        return None
    return out


def _date_str(v) -> str | None:
    if _isnull(v) or v == "":
        return None
    return pd.Timestamp(v).date().isoformat()


def normalize_bet(bet: dict) -> dict:
    """清洗一注：型別轉換、自動生成選項名、有比分就自動結算、計淨盈虧。"""
    rec = {k: bet.get(k) for k in BET_FIELDS}
    for k in ("line", "stake", "odds", "closing_odds", "home_xg", "away_xg", "home_possession"):
        rec[k] = _num(rec[k])
    for k in ("home_goals", "away_goals", "home_shots", "away_shots"):
        rec[k] = _num(rec[k], lambda x: int(float(x)))
    rec["bet_date"] = _date_str(rec["bet_date"])
    rec["match_date"] = _date_str(rec["match_date"])
    rec["key_injury"] = int(bool(rec["key_injury"])) if not _isnull(rec["key_injury"]) else 0
    rec["congestion"] = int(bool(rec["congestion"])) if not _isnull(rec["congestion"]) else 0
    for k in ("home_team", "away_team", "market", "side", "notes", "red_card", "penalty", "review_tag"):
        rec[k] = "" if _isnull(rec[k]) else str(rec[k])
    rec["result"] = rec["result"] if rec["result"] and not _isnull(rec["result"]) else "Pending"

    market, side, line = rec["market"], rec["side"], rec["line"]
    valid = is_valid(market, side, line)
    if valid:
        rec["selection"] = format_selection(market, side, line, team_zh(rec["home_team"]), team_zh(rec["away_team"]))
    # 有最終比分 → 自動結算（覆蓋手動結果）
    if valid and rec["home_goals"] is not None and rec["away_goals"] is not None:
        rec["result"] = settle(market, side, line, rec["home_goals"], rec["away_goals"])
    if rec["stake"] is not None and rec["odds"] is not None:
        rec["pnl"] = round(pnl(rec["stake"], rec["odds"], rec["result"]), 2)
    else:
        rec["pnl"] = 0.0
    return rec
