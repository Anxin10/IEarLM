"""
耳科標準中英醫學術語對照模組（ENT Bilingual Glossary）

用途：
  1. 在 _translate_query_to_english() 中動態匹配查詢內的中文耳科術語，
     提供標準英文臨床對照，避免輕量模型（如 medgemma2:e4b）或通用模型
     出現跨科別誤譯（例如將「膽脂瘤」誤譯為 gallbladder polyps）。
  2. 在 build_prompt() 中動態匹配問題與檢索文獻中的英文／中文耳科術語，
     錨定台灣臨床慣用繁體中文譯名，避免「otorrhea → 尿液溢出」等術語漂移。
  3. 支援環境變數 ENABLE_ENT_GLOSSARY=1/0，方便進行消融實驗（Ablation Study）。
"""

import os
import re
from typing import Dict, List, Tuple


# 格式：(標準繁中術語, 標準英文術語, 額外可觸發匹配的別名/縮寫)
ENT_GLOSSARY_ENTRIES: List[Tuple[str, str, Tuple[str, ...]]] = [
    # --- 鼓膜與外中耳解剖 ---
    ("鼓膜", "tympanic membrane", ("耳膜", "eardrum")),
    ("鼓膜穿孔", "tympanic membrane perforation", ("耳膜破洞", "耳膜穿孔", "eardrum perforation")),
    ("外傷性鼓膜穿孔", "traumatic tympanic membrane perforation", ("外傷性耳膜穿孔", "TPTM")),
    ("弛緩部", "pars flaccida", ("鬆弛部", "Shrapnell's membrane")),
    ("緊張部", "pars tensa", ()),
    ("聽小骨鏈", "ossicular chain", ("聽小骨", "聽骨鏈", "auditory ossicles", "ossicles")),
    ("錘骨", "malleus", ("鎚骨",)),
    ("砧骨", "incus", ()),
    ("砧骨長突", "long process of incus", ("砧骨長腳",)),
    ("鐙骨", "stapes", ()),
    ("鐙骨足板", "stapes footplate", ("鐙骨底板", "footplate of stapes")),
    ("鼓膜臍", "umbo", ()),
    ("耳咽管", "eustachian tube", ("歐氏管", "咽鼓管")),
    ("耳咽管功能障礙", "eustachian tube dysfunction", ("歐氏管功能障礙", "ETD")),
    ("乳突氣房", "mastoid air cells", ("乳突", "mastoid")),
    ("外耳道", "external auditory canal", ("EAC",)),
    ("顏面神經", "facial nerve", ("面神經",)),
    ("顏面神經麻痺", "facial nerve palsy", ("面神經麻痺", "facial paralysis")),

    # --- 常見耳科疾病與病理 ---
    ("急性中耳炎", "acute otitis media", ("AOM", "急性化膿性中耳炎")),
    ("慢性中耳炎", "chronic otitis media", ("COM", "慢性化膿性中耳炎", "CSOM")),
    ("積液性中耳炎", "otitis media with effusion", ("中耳積液", "滲出性中耳炎", "漿液性中耳炎", "OME")),
    ("鼓膜硬化", "tympanosclerosis", ("鼓室硬化",)),
    ("耳膜硬化", "myringosclerosis", ()),
    ("耳硬化症", "otosclerosis", ()),
    ("膽脂瘤", "cholesteatoma", ("珍珠瘤",)),
    ("乳突炎", "mastoiditis", ()),
    ("氣壓傷", "barotrauma", ("壓力傷", "耳氣壓傷")),
    ("肉芽組織", "granulation tissue", ()),
    ("角化鱗狀上皮", "keratinized squamous epithelium", ("角化扁平上皮", "keratinizing squamous epithelium")),

    # --- 臨床症狀 ---
    ("耳漏", "otorrhea", ("耳出液", "耳溢液", "otorrhoea")),
    ("耳痛", "otalgia", ()),
    ("耳鳴", "tinnitus", ()),
    ("暈眩", "vertigo", ("眩暈",)),

    # --- 聽力學與影像檢查 ---
    ("純音聽力圖", "pure tone audiogram", ("純音聽力檢查", "pure-tone audiogram", "pure tone audiometry")),
    ("傳導性聽力損失", "conductive hearing loss", ("傳導性聽損", "傳音性聽力損失", "CHL")),
    ("感音神經性聽力損失", "sensorineural hearing loss", ("SNHL",)),
    ("混合型聽力損失", "mixed hearing loss", ()),
    ("氣骨導差", "air-bone gap", ("氣骨差", "air bone gap", "ABG")),
    ("氣導", "air conduction", ()),
    ("骨導", "bone conduction", ()),
    ("耳鏡檢查", "otoscopy", ("耳內視鏡", "otoendoscopy")),
    ("非回波平面擴散加權影像", "non-EPI DWI", ("non-EPI-DWI",)),

    # --- 治療、用藥與手術 ---
    ("鼓膜成形術", "myringoplasty", ("耳膜修補術", "鼓膜修補術")),
    ("鼓室成形術", "tympanoplasty", ()),
    ("內視鏡鼓膜成形術", "endoscopic myringoplasty", ("內視鏡鼓室成形術", "endoscopic tympanoplasty")),
    ("內襯法", "underlay technique", ("underlay",)),
    ("外貼法", "overlay technique", ("overlay",)),
    ("耳毒性", "ototoxicity", ("ototoxic",)),
    ("喹諾酮類滴耳劑", "quinolone ear drops", ("quinolone", "非耳毒性滴耳藥")),
    ("胺基醣苷類", "aminoglycoside", ("aminoglycosides",)),
]


def is_glossary_enabled() -> bool:
    return os.getenv("ENABLE_ENT_GLOSSARY", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


# 生成階段僅注入「實測容易誤譯的高危繁中耳科術語」，避免在 4B 小模型 Prompt 中
# 塞入過多一般病名（如外傷性鼓膜穿孔）而造成回答範圍被帶偏。
HIGH_RISK_GENERATION_ZH = {
    "膽脂瘤",
    "氣骨導差",
    "聽小骨鏈",
    "耳漏",
    "弛緩部",
    "緊張部",
    "錘骨",
    "鐙骨足板",
    "砧骨長突",
    "鼓膜硬化",
    "耳膜硬化",
    "鼓膜成形術",
    "內視鏡鼓膜成形術",
    "乳突炎",
    "耳咽管功能障礙",
}


def match_glossary_entries(
    text: str,
    max_entries: int = 16,
    high_risk_only: bool = False,
) -> List[Tuple[str, str]]:
    """
    從輸入文本（中文或英文）動態匹配相關的耳科標準術語對。
    只回傳實際出現在文本中的術語，避免把整份詞典塞進 Prompt 造成干擾。
    high_risk_only=True 時僅匹配高危易錯術語（供生成階段使用）。
    """
    if not text:
        return []

    lowered = text.lower()
    matched: List[Tuple[str, str]] = []
    seen = set()

    for zh, en, aliases in ENT_GLOSSARY_ENTRIES:
        if high_risk_only and zh not in HIGH_RISK_GENERATION_ZH:
            continue
        if (zh, en) in seen:
            continue

        candidates = (zh, en) + aliases
        hit = False
        for term in candidates:
            if not term:
                continue
            # 中文直接子字串比對；英文採詞邊界比對（避免縮寫誤擊，如 COM/EAC）
            if any("\u4e00" <= ch <= "\u9fff" for ch in term):
                if term in text:
                    hit = True
                    break
            else:
                if len(term) <= 4:
                    pattern = r"\b" + re.escape(term.lower()) + r"\b"
                    if re.search(pattern, lowered):
                        hit = True
                        break
                elif term.lower() in lowered:
                    hit = True
                    break

        if hit:
            matched.append((zh, en))
            seen.add((zh, en))
            if len(matched) >= max_entries:
                break

    return matched


def format_glossary_hint(text: str, direction: str = "zh2en", max_entries: int = 16) -> str:
    """
    將匹配到的術語格式化為精簡的 Prompt 提示區塊。
    direction:
      - 'zh2en': 供查詢中譯英使用（完整詞典匹配）
      - 'rag':   供 RAG 回答生成使用（僅注入高危易錯術語，避免干擾 4B 小模型）
    """
    if not is_glossary_enabled():
        return ""

    high_risk_only = direction == "rag"
    entries = match_glossary_entries(
        text,
        max_entries=min(max_entries, 6) if high_risk_only else max_entries,
        high_risk_only=high_risk_only,
    )
    if not entries:
        return ""

    if direction == "zh2en":
        lines = [f"- {zh} = {en}" for zh, en in entries]
        return "Use these standard clinical English terms when applicable:\n" + "\n".join(lines) + "\n\n"

    lines = [f"- {zh}（{en}）" for zh, en in entries]
    return "【耳科標準術語對照（請優先採用以下繁體中文與英文專有名詞）】\n" + "\n".join(lines) + "\n\n"
