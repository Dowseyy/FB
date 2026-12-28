"""球隊名稱標準化。

唔同數據源對同一隊嘅叫法唔同（例如 "Manchester United" / "Man United" /
"Manchester United FC"），所有 adapter 輸出前都要經 `canonical_team()` 統一。
"""
from __future__ import annotations

import re

#: 標準名 -> 中文簡稱
TEAM_ZH = {
    "Arsenal": "阿仙奴",
    "Aston Villa": "阿士東維拉",
    "Bournemouth": "般尼茅夫",
    "Brentford": "賓福特",
    "Brighton": "白禮頓",
    "Burnley": "般尼",
    "Chelsea": "車路士",
    "Crystal Palace": "水晶宮",
    "Everton": "愛華頓",
    "Fulham": "富咸",
    "Leeds United": "列斯聯",
    "Liverpool": "利物浦",
    "Man City": "曼城",
    "Man United": "曼聯",
    "Newcastle": "紐卡素",
    "Nottingham Forest": "諾定咸森林",
    "Sunderland": "新特蘭",
    "Tottenham": "熱刺",
    "West Ham": "韋斯咸",
    "Wolves": "狼隊",
    "Leicester City": "李斯特城",
    "Southampton": "修咸頓",
    "Ipswich Town": "葉士域治",
    "Coventry City": "高雲地利",
    "Hull City": "侯城",
}

_ALIASES = {
    "afc bournemouth": "Bournemouth",
    "brighton and hove albion": "Brighton",
    "brighton & hove albion": "Brighton",
    "brighton hove albion": "Brighton",
    "leeds": "Leeds United",
    "manchester city": "Man City",
    "man city": "Man City",
    "manchester united": "Man United",
    "manchester utd": "Man United",
    "man utd": "Man United",
    "newcastle united": "Newcastle",
    "nottm forest": "Nottingham Forest",
    "nott'm forest": "Nottingham Forest",
    "nottingham": "Nottingham Forest",
    "spurs": "Tottenham",
    "tottenham hotspur": "Tottenham",
    "west ham united": "West Ham",
    "wolverhampton wanderers": "Wolves",
    "wolverhampton": "Wolves",
    "leicester": "Leicester City",
    "ipswich": "Ipswich Town",
}


def canonical_team(name: str | None) -> str:
    if not name:
        return ""
    raw = str(name).strip()
    key = re.sub(r"\s+(fc|afc)$", "", raw.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    if key in _ALIASES:
        return _ALIASES[key]
    for canon in TEAM_ZH:
        if canon.lower() == key:
            return canon
    return raw.removesuffix(" FC").strip()


def team_zh(name: str) -> str:
    return TEAM_ZH.get(canonical_team(name), name)


def team_label(name: str, show_zh: bool = True) -> str:
    zh = TEAM_ZH.get(canonical_team(name))
    return f"{zh}" if (show_zh and zh) else name
