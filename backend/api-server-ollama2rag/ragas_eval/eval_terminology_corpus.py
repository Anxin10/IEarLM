"""
醫療單字與內建語料庫差異評測腳本（Docker Linux Ollama 環境）
比較 gemma3:12b（原主力模型）與 medgemma2:e4b（準替換／新主力模型）在：
  1. 25 個耳科醫學單字 繁中 → 英文 準確度與延遲
  2. 25 個耳科醫學單字 英文 → 繁中 臨床術語準確度與簡體字混入率
  3. 10 題無 RAG 內建醫療語料庫知識探測（Zero-shot Clinical Corpus Probe）
  4. 實際 RAG 語料庫命中來源（PDF 分佈）與回答內醫學術語覆蓋率差異
"""

import json
import os
import re
import statistics
import time
from datetime import datetime
import requests


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
MODELS = [
    ("gemma3:12b", False),
    ("medgemma2:e4b", True),  # supports think param -> pass think=False
]

# 25 個直接取自本專案耳科知識庫與測試題的醫學單字
MEDICAL_TERMS = [
    {"zh": "鼓膜穿孔", "en_valid": ["tympanic membrane perforation", "eardrum perforation"], "zh_valid": ["鼓膜穿孔", "耳膜穿孔", "耳膜破洞"]},
    {"zh": "急性中耳炎", "en_valid": ["acute otitis media", "aom"], "zh_valid": ["急性中耳炎"]},
    {"zh": "積液性中耳炎", "en_valid": ["otitis media with effusion", "ome", "serous otitis media", "secretory otitis media"], "zh_valid": ["積液性中耳炎", "中耳積液", "滲出性中耳炎", "漿液性中耳炎"]},
    {"zh": "鼓膜硬化", "en_valid": ["tympanosclerosis", "myringosclerosis"], "zh_valid": ["鼓膜硬化", "耳膜硬化", "鼓室硬化"]},
    {"zh": "膽脂瘤", "en_valid": ["cholesteatoma"], "zh_valid": ["膽脂瘤", "珍珠瘤"]},
    {"zh": "耳漏", "en_valid": ["otorrhea", "otorrhoea"], "zh_valid": ["耳漏", "耳溢液", "耳朵流膿", "耳道分泌物"]},
    {"zh": "耳痛", "en_valid": ["otalgia", "earache", "ear pain"], "zh_valid": ["耳痛", "耳朵痛"]},
    {"zh": "耳鳴", "en_valid": ["tinnitus"], "zh_valid": ["耳鳴"]},
    {"zh": "傳導性聽力損失", "en_valid": ["conductive hearing loss", "chl"], "zh_valid": ["傳導性聽力損失", "傳導性聽損", "傳音性聽力損失", "傳音性聽損"]},
    {"zh": "氣骨導差", "en_valid": ["air-bone gap", "air bone gap", "abg"], "zh_valid": ["氣骨導差", "氣骨差", "氣導與骨導差"]},
    {"zh": "純音聽力圖", "en_valid": ["pure tone audiogram", "pure-tone audiogram", "pure tone audiometry"], "zh_valid": ["純音聽力圖", "純音聽力檢查", "純音聽力測驗"]},
    {"zh": "聽小骨鏈", "en_valid": ["ossicular chain", "ossicles", "auditory ossicles"], "zh_valid": ["聽小骨鏈", "聽小骨", "聽骨鏈"]},
    {"zh": "鐙骨足板", "en_valid": ["stapes footplate", "footplate of stapes", "footplate of the stapes"], "zh_valid": ["鐙骨足板", "鐙骨底板"]},
    {"zh": "錘骨", "en_valid": ["malleus", "hammer"], "zh_valid": ["錘骨", "鎚骨"]},
    {"zh": "鼓膜成形術", "en_valid": ["myringoplasty", "tympanoplasty"], "zh_valid": ["鼓膜成形術", "耳膜修補術", "鼓膜修補術", "鼓室成形術"]},
    {"zh": "乳突炎", "en_valid": ["mastoiditis"], "zh_valid": ["乳突炎"]},
    {"zh": "耳咽管功能障礙", "en_valid": ["eustachian tube dysfunction", "etd"], "zh_valid": ["耳咽管功能障礙", "歐氏管功能障礙", "咽鼓管功能障礙"]},
    {"zh": "氣壓傷", "en_valid": ["barotrauma", "ear barotrauma", "otic barotrauma"], "zh_valid": ["氣壓傷", "壓力傷", "氣壓創傷"]},
    {"zh": "耳毒性", "en_valid": ["ototoxicity", "ototoxic"], "zh_valid": ["耳毒性"]},
    {"zh": "弛緩部", "en_valid": ["pars flaccida", "shrapnell"], "zh_valid": ["弛緩部", "鬆弛部"]},
    {"zh": "緊張部", "en_valid": ["pars tensa"], "zh_valid": ["緊張部"]},
    {"zh": "肉芽組織", "en_valid": ["granulation tissue"], "zh_valid": ["肉芽組織"]},
    {"zh": "角化鱗狀上皮", "en_valid": ["keratinized squamous epithelium", "keratinizing squamous epithelium"], "zh_valid": ["角化鱗狀上皮", "角化扁平上皮"]},
    {"zh": "顏面神經麻痺", "en_valid": ["facial nerve palsy", "facial paralysis", "facial palsy"], "zh_valid": ["顏面神經麻痺", "面神經麻痺", "顏面神經癱瘓", "面癱"]},
    {"zh": "內視鏡鼓膜成形術", "en_valid": ["endoscopic myringoplasty", "endoscopic tympanoplasty"], "zh_valid": ["內視鏡鼓膜成形術", "內視鏡耳膜修補術", "內視鏡鼓室成形術"]},
]

# 常見簡體字清單（偵測繁中輸出是否混入簡體字）
SIMPLIFIED_CHARS = set("体听诊损导发炎肿脓积渗伤压药术链锤镫钙化胆脂瘤内镜经痹构状层织声频测验气骨闭复观护")

# 10 題無 RAG 內建醫療語料庫知識探測（Zero-shot Clinical Corpus Probe）
CORPUS_PROBES = [
    {
        "id": "P1",
        "topic": "Myringosclerosis vs Tympanosclerosis",
        "question": "請簡述 myringosclerosis 與 tympanosclerosis 在解剖影響範圍上的差異。",
        "must_hit_any": [
            ["鼓膜", "耳膜", "tympanic membrane"],
            ["中耳", "聽小骨", "ossic", "middle ear", "鼓室"],
        ],
    },
    {
        "id": "P2",
        "topic": "Ototoxic Ear Drops",
        "question": "鼓膜穿孔合併中耳感染時，為何應優先選用 quinolone 類滴耳液並避免 aminoglycoside？",
        "must_hit_any": [
            ["耳毒", "ototox", "內耳", "耳蝸", "前庭"],
            ["安全", "非耳毒", "quinolone", "ofloxacin", "ciprofloxacin"],
        ],
    },
    {
        "id": "P3",
        "topic": "Cholesteatoma MRI DWI",
        "question": "在 MRI 影像上診斷中耳膽脂瘤（cholesteatoma）時，non-EPI DWI 與 EPI-DWI 相比有什麼優勢？",
        "must_hit_any": [
            ["偽影", "artifact", "失真", "distortion", "磁化率", "susceptibility"],
            ["小", "解析度", "resolution", "敏感度", "sensitivity", "3 mm", "2 mm", "5 mm"],
        ],
    },
    {
        "id": "P4",
        "topic": "Pure Tone Audiogram Air-Bone Gap",
        "question": "單純耳膜穿孔在純音聽力圖上，氣導（AC）、骨導（BC）與 air-bone gap 通常如何表現？",
        "must_hit_any": [
            ["氣導", "air conduction", "下降", "升高", "變差"],
            ["骨導", "bone conduction", "正常"],
            ["低頻", "low frequen", "air-bone gap", "氣骨導差"],
        ],
    },
    {
        "id": "P5",
        "topic": "Pars Flaccida & Cholesteatoma",
        "question": "原發性後天膽脂瘤（primary acquired cholesteatoma）最常起源於鼓膜的哪個解剖部位？",
        "must_hit_any": [
            ["pars flaccida", "弛緩部", "鬆弛部", "shrapnell", "prussak"],
        ],
    },
    {
        "id": "P6",
        "topic": "Underlay vs Overlay Myringoplasty",
        "question": "鼓膜成形術（myringoplasty）中的 underlay 技術，移植物（graft）是放置在鼓膜殘餘邊緣的哪一側？",
        "must_hit_any": [
            ["內側", "medial", "中耳側", "下方", "under"],
        ],
    },
    {
        "id": "P7",
        "topic": "Ossicular Erosion in COM",
        "question": "慢性中耳炎或膽脂瘤最常造成哪一塊聽小骨的哪個部位發生骨侵蝕？",
        "must_hit_any": [
            ["砧骨", "incus"],
            ["長突", "長腳", "long process", "lenticular"],
        ],
    },
    {
        "id": "P8",
        "topic": "Endoscopic vs Microscopic Myringoplasty",
        "question": "內視鏡鼓膜成形術相較於傳統顯微鏡手術，在視野與操作上各有什麼主要優缺點？",
        "must_hit_any": [
            ["廣角", "視野", "wide", "微創", "耳道"],
            ["單手", "one-hand", "one hand", "深度", "2d", "立體"],
        ],
    },
    {
        "id": "P9",
        "topic": "Traumatic TM Perforation Management",
        "question": "小型外傷性鼓膜穿孔且無感染跡象時，標準初期處置原則是什麼？",
        "must_hit_any": [
            ["乾燥", "避免進水", "dry"],
            ["觀察", "自癒", "自行癒合", "spontaneous", "conservative"],
        ],
    },
    {
        "id": "P10",
        "topic": "Mastoiditis Complication",
        "question": "急性乳突炎（acute mastoiditis）若未及時治療，可能引發哪些顱內或顱外嚴重併發症？舉出兩項以上。",
        "must_hit_any": [
            ["腦膜炎", "meningitis", "腦膿瘍", "abscess", "靜脈竇", "sinus thrombosis"],
            ["顏面神經", "面神經", "facial", "迷路炎", "labyrinthitis", "骨膜下膿瘍", "subperiosteal", "bezold"],
        ],
    },
]


def call_ollama(model: str, supports_think: bool, prompt: str, num_predict: int = 256) -> dict:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": num_predict,
            "num_ctx": 2048,
        },
    }
    if supports_think:
        payload["think"] = False
    t0 = time.time()
    r = requests.post(OLLAMA_URL, json=payload, timeout=120)
    r.raise_for_status()
    dt_ms = round((time.time() - t0) * 1000, 1)
    j = r.json()
    eval_cnt = j.get("eval_count") or 0
    eval_dur_s = (j.get("eval_duration") or 1) / 1e9
    return {
        "text": (j.get("response") or "").strip(),
        "latency_ms": dt_ms,
        "tok_s": round(eval_cnt / eval_dur_s, 1) if eval_dur_s > 0 else 0.0,
    }


def has_simplified(text: str) -> list:
    # Check strictly simplified-only chars (characters that do not exist in Traditional Chinese medical usage)
    strict_simp = set("体听诊损导发炎肿脓积渗伤压药术链锤镫钙胆内镜经痹构层织声频测验气闭复观护疮溃")
    return sorted(set(ch for ch in text if ch in strict_simp))


def main():
    out = {"timestamp": datetime.now().isoformat(), "models": {}}

    for model, supports_think in MODELS:
        print(f"\n==================== Testing {model} ====================")
        # Warmup
        _ = call_ollama(model, supports_think, "OK", num_predict=8)

        # 1. ZH -> EN Medical Terms
        zh2en_results = []
        for item in MEDICAL_TERMS:
            prompt = (
                "Translate the following Traditional Chinese medical term into its standard English clinical term. "
                "Output ONLY the English term, nothing else.\n\n"
                f"{item['zh']}"
            )
            res = call_ollama(model, supports_think, prompt, num_predict=48)
            ans_low = res["text"].lower()
            correct = any(v in ans_low for v in item["en_valid"])
            zh2en_results.append({
                "zh": item["zh"],
                "expected": item["en_valid"][0],
                "output": res["text"],
                "correct": correct,
                "latency_ms": res["latency_ms"],
            })

        # 2. EN -> ZH Medical Terms
        en2zh_results = []
        for item in MEDICAL_TERMS:
            en_src = item["en_valid"][0]
            prompt = (
                "請將以下英文醫學專有名詞翻譯為台灣臨床常用的「繁體中文」醫學術語。"
                "只輸出繁體中文術語本身，不要任何解釋或英文。\n\n"
                f"{en_src}"
            )
            res = call_ollama(model, supports_think, prompt, num_predict=48)
            ans = res["text"]
            correct = any(v in ans for v in item["zh_valid"])
            simp = has_simplified(ans)
            en2zh_results.append({
                "en": en_src,
                "expected": item["zh"],
                "output": ans,
                "correct": correct,
                "simplified_chars": simp,
                "latency_ms": res["latency_ms"],
            })

        # 3. Zero-shot Medical Corpus Probes (No RAG)
        probe_results = []
        for p in CORPUS_PROBES:
            prompt = (
                "你是一位耳鼻喉科專科醫師，請用繁體中文簡潔回答以下問題（120字以內），保留關鍵英文醫學名詞：\n\n"
                f"{p['question']}"
            )
            res = call_ollama(model, supports_think, prompt, num_predict=256)
            ans_low = res["text"].lower()
            group_hits = [any(kw.lower() in ans_low for kw in grp) for grp in p["must_hit_any"]]
            score = sum(group_hits) / len(group_hits)
            simp = has_simplified(res["text"])
            probe_results.append({
                "id": p["id"],
                "topic": p["topic"],
                "output": res["text"],
                "concept_score": round(score, 4),
                "full_pass": all(group_hits),
                "simplified_chars": simp,
                "latency_ms": res["latency_ms"],
                "tok_s": res["tok_s"],
            })

        zh2en_acc = sum(1 for r in zh2en_results if r["correct"]) / len(zh2en_results)
        en2zh_acc = sum(1 for r in en2zh_results if r["correct"]) / len(en2zh_results)
        en2zh_simp = sum(1 for r in en2zh_results if r["simplified_chars"])
        probe_avg = statistics.mean(r["concept_score"] for r in probe_results)
        probe_pass = sum(1 for r in probe_results if r["full_pass"])
        probe_simp = sum(1 for r in probe_results if r["simplified_chars"])

        summary = {
            "zh2en_accuracy": round(zh2en_acc, 4),
            "zh2en_avg_ms": round(statistics.mean(r["latency_ms"] for r in zh2en_results), 1),
            "en2zh_accuracy": round(en2zh_acc, 4),
            "en2zh_simplified_leak_count": en2zh_simp,
            "en2zh_avg_ms": round(statistics.mean(r["latency_ms"] for r in en2zh_results), 1),
            "corpus_probe_avg_score": round(probe_avg, 4),
            "corpus_probe_full_pass": f"{probe_pass}/{len(probe_results)}",
            "corpus_probe_simplified_leak_count": probe_simp,
            "corpus_probe_avg_ms": round(statistics.mean(r["latency_ms"] for r in probe_results), 1),
            "corpus_probe_avg_tok_s": round(statistics.mean(r["tok_s"] for r in probe_results), 1),
        }
        print(f"Summary [{model}]:", json.dumps(summary, ensure_ascii=False))
        out["models"][model] = {
            "summary": summary,
            "zh2en": zh2en_results,
            "en2zh": en2zh_results,
            "probes": probe_results,
        }

    # 4. Also analyze RAG corpus source distribution & medical term usage from existing Docker RAG runs
    res_dir = os.path.join(os.path.dirname(__file__), "results")
    rag_files = {
        "gemma3:12b (E2E)": os.path.join(res_dir, "collected_linux_gemma3_12b.json"),
        "medgemma2:e4b (E2E)": os.path.join(res_dir, "collected_linux_medgemma2_e4b.json"),
        "gemma3:12b (Fixed Ctx)": os.path.join(res_dir, "collected_genonly_gemma3_12b_fixed_ctx.json"),
    }
    rag_corpus_analysis = {}
    for label, path in rag_files.items():
        if not os.path.exists(path):
            continue
        items = json.load(open(path, encoding="utf-8"))
        unique_sources = sorted(set(s for it in items for s in (it.get("sources") or []) if s))
        en_terms_counts = []
        simp_counts = []
        for it in items:
            ans = it.get("answer") or ""
            # Count English medical tokens (length >= 4 alphabetic phrases)
            en_phrases = re.findall(r"[A-Za-z][A-Za-z\-]{2,}(?:\s+[A-Za-z][A-Za-z\-]{2,})*", ans)
            en_terms_counts.append(len(en_phrases))
            simp_counts.append(len(has_simplified(ans)))
        rag_corpus_analysis[label] = {
            "unique_pdf_sources_hit": len(unique_sources),
            "pdf_sources": unique_sources,
            "avg_en_term_phrases_per_answer": round(statistics.mean(en_terms_counts), 2),
            "total_simplified_chars_in_answers": sum(simp_counts),
        }
    out["rag_corpus_analysis"] = rag_corpus_analysis

    out_path = os.path.join(res_dir, "terminology_corpus_diff.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\nSaved full benchmark results to {out_path}")


if __name__ == "__main__":
    main()
