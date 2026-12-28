"""定時抓取盤口快照（每小時自動存落 SQLite，累積完整賽前變盤軌跡）。

用法：
1. 單次執行（適合配合 Windows 工作排程器 / cron 每小時呼叫）：
   python scripts/fetch_hourly.py

2. 持續背景循環（例如屋企部機開住，每 60 分鐘自動抓一次）：
   python scripts/fetch_hourly.py --loop --interval 60
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.service import DataService  # noqa: E402
from utils.config import get_settings  # noqa: E402


def run_once() -> str:
    settings = get_settings()
    svc = DataService(settings)
    msg = svc.refresh_odds(force=True) or "無更新"
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] ({svc.odds_source}) {msg}"
    print(line, flush=True)
    log_path = ROOT / "data" / "exports" / "fetch_hourly.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line


def main() -> None:
    parser = argparse.ArgumentParser(description="每小時自動抓取盤口快照並存入 SQLite")
    parser.add_argument("--loop", action="store_true", help="持續循環執行，不自動結束")
    parser.add_argument("--interval", type=int, default=60, help="循環間隔（分鐘，預設 60）")
    args = parser.parse_args()

    if not args.loop:
        run_once()
        return

    sec = max(args.interval, 5) * 60
    print(f"已啟動定時抓盤（每 {args.interval} 分鐘一次，按 Ctrl+C 停止）...", flush=True)
    while True:
        try:
            run_once()
        except Exception as exc:  # noqa: BLE001
            print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] ⚠️ 執行異常：{exc}", flush=True)
        time.sleep(sec)


if __name__ == "__main__":
    main()
