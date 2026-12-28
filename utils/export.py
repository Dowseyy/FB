"""匯出 CSV（UTF-8 with BOM），方便直接打開 Excel 或貼去 Google Sheets 唔亂碼。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from utils.config import EXPORT_DIR


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    """回傳 UTF-8-SIG bytes，俾 Streamlit `st.download_button` 用。"""
    return df.to_csv(index=False).encode("utf-8-sig")


def save_csv_export(df: pd.DataFrame, prefix: str = "export") -> Path:
    """同時將 CSV 存一份落 `data/exports/`。"""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = EXPORT_DIR / f"{prefix}_{ts}.csv"
    path.write_bytes(to_csv_bytes(df))
    return path
