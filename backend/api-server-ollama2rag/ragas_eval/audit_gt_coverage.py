"""
Ground Truth 要點覆蓋健檢腳本（Coverage Audit）

檢查 sample_medical.json 每題的 key_points 在：
  1. 實際檢索到的 Top-5 片段（collected_linux_medgemma2_e4b.json）
  2. 整個主知識庫 Qdrant `knowledge_base`（全部 4,596 段）
  3. 獨立待審查庫 Qdrant `knowledge_base_unreviewed`（全部 282 段）
的覆蓋狀況，區分：
  - COVERED_IN_TOP5：已命中 Top-5
  - RETRIEVAL_GAP  ：主庫有，但未排進 Top-5（靠清重複 / Reranker / Hybrid Search 解決）
  - CORPUS_GAP     ：主庫完全沒有（需補入對應文獻或審查待審查庫）
"""

import json
import os
import re
from qdrant_client import QdrantClient

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SAMPLE_PATH = os.path.join(os.path.dirname(__file__), "test_data", "sample_medical.json")
COLLECTED_PATH = os.path.join(os.path.dirname(__file__), "results", "collected_linux_medgemma2_e4b.json")
OUT_JSON = os.path.join(os.path.dirname(__file__), "results", "gt_coverage_audit.json")

# 每個 key_point 對應的英文／中文關鍵詞組（主庫是英文 PDF，因此以標準英文臨床詞彙比對）
KEYPOINT_PATTERNS = {
    # Q1
    "耳鳴": [r"\btinnitus\b"],
    "聽力下降": [r"hearing loss", r"decreased hearing", r"conductive hearing"],
    "耳痛": [r"\botalgia\b", r"ear pain", r"earache"],
    "耳漏或耳出液": [r"\botorrh", r"ear discharge", r"drainage"],
    "部分患者無明顯症狀": [r"asymptomatic", r"no symptoms", r"incidental"],
    "急性中耳炎穿孔：鼓膜紅腫、不規則破口、滲出液": [r"acute otitis media", r"erythema|bulging|hyperem|exudate|purulent"],
    "外傷性穿孔：邊緣較規則、發炎反應較少": [r"traumatic.*perforation|ragged|sharp|irregular|clean margin", r"minimal inflammation|without inflammation|no signs of infection|no erythema"],
    "慢性中耳炎：持續性穿孔、反覆耳漏": [r"chronic otitis media|chronic suppurative", r"persistent perforation|recurrent otorrh|chronic discharge"],
    "鼓膜硬化：白色鈣化斑塊": [r"tympanosclerosis|myringosclerosis", r"calcif|white plaque|chalky"],
    # Q2
    "耳膜將聲波傳至中耳聽小骨": [r"sound.*ossic|vibrat.*tympanic|transmit.*sound|acoustic"],
    "穿孔導致聲波傳遞效率下降": [r"perforation.*sound|reduces.*vibrat|loss of.*area|pressure differential"],
    "造成傳導性聽力損失": [r"conductive hearing loss"],
    "氣導閾值下降": [r"air conduction", r"threshold"],
    "骨導閾值正常": [r"bone conduction", r"normal"],
    "出現 air-bone gap": [r"air[- ]bone gap"],
    "低頻 air-bone gap 較明顯": [r"low[- ]frequen"],
    "穿孔越大聽損越明顯": [r"larger.*perforation|size.*perforation|perforation size.*hearing"],
    # Q3
    "診斷：急性鼓膜穿孔": [r"acute.*perforation|traumatic.*perforation"],
    "急性中耳炎造成鼓膜破裂": [r"acute otitis media", r"rupture|perforation"],
    "外傷（挖耳、異物、外力撞擊）": [r"cotton swab|foreign body|slap|blast|trauma|blow"],
    "壓力傷（飛行、潛水）": [r"barotrauma|diving|flying|pressure change"],
    "疼痛控制": [r"analges|pain control|pain management|acetaminophen|ibuprofen"],
    "保持耳道乾燥避免進水": [r"keep.*dry|water precaution|avoid water|dry ear"],
    "避免用力擤鼻": [r"nose blowing|blow.*nose|valsalva"],
    "避免氣壓劇烈變化": [r"barotrauma|flying|diving|pressure"],
    "非耳毒性滴耳藥（quinolone）": [r"quinolone|ofloxacin|ciprofloxacin"],
    "避免 aminoglycoside": [r"aminoglycoside|neomycin|gentamicin|ototoxic"],
    "小型穿孔可自行癒合": [r"spontaneous.*heal|heal spontaneously|self-heal"],
    "必要時轉介耳鼻喉科": [r"otolaryngolog|ent referral|refer.*ent|specialist"],
    # Q4
    "反覆耳漏與中耳感染": [r"recurrent.*otorrh|recurrent.*infection|chronic.*discharge"],
    "持續性傳導性聽力損失": [r"conductive hearing loss"],
    "膽脂瘤形成": [r"cholesteatoma"],
    "膽脂瘤侵犯中耳與乳突氣房": [r"cholesteatoma", r"mastoid"],
    "骨侵蝕": [r"bone erosion|ossicular erosion|bony destruction|erosion"],
    "可能影響面神經": [r"facial nerve"],
    "定期耳鏡檢查": [r"otoscopy|otoscopic|follow[- ]up|monitor"],
    "定期聽力檢查": [r"audiometr|audiogram|hearing test"],
    "保持耳道乾燥": [r"keep.*dry|dry ear|avoid water"],
    "及早治療感染": [r"treat.*infection|antibiotic"],
    "鼓膜修補手術（tympanoplasty）": [r"tympanoplasty|myringoplasty"],
    # Q5
    "外傷性鼓膜穿孔": [r"traumatic.*perforation"],
    "保持耳道乾燥": [r"keep.*dry|dry ear|avoid water"],
    "避免進水": [r"avoid water|water precaution|keep.*water out|swimming"],
    "避免挖耳": [r"cotton swab|q-tip|manipulat|picking|ear canal"],
    "避免用力擤鼻": [r"nose blowing|blow.*nose|valsalva"],
    "避免游泳或潛水": [r"swimming|diving"],
    "無感染跡象可先觀察": [r"watchful waiting|conservative|observ"],
    "小型穿孔可自行癒合": [r"spontaneous.*heal|heal spontaneously"],
    "非耳毒性滴耳藥": [r"quinolone|non-ototoxic|ofloxacin|ciprofloxacin"],
    "耳鼻喉科追蹤": [r"otolaryngolog|ent.*follow|refer.*ent"],
    "聽力檢查": [r"audiometr|audiogram|hearing test"],
}


def scroll_all_texts(client: QdrantClient, collection: str):
    texts = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            limit=500,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for p in points:
            t = (p.payload or {}).get("text", "")
            src = (p.payload or {}).get("source", "")
            if t:
                texts.append((t.lower(), src))
        if offset is None:
            break
    return texts


def matches_any_chunk(chunks_lower, patterns):
    for text, src in chunks_lower:
        if all(re.search(pat, text) for pat in patterns):
            return True, src
    return False, None


def main():
    client = QdrantClient(host=os.getenv("QDRANT_HOST", "localhost"), port=int(os.getenv("QDRANT_PORT", "6333")), timeout=15)
    main_chunks = scroll_all_texts(client, "knowledge_base")
    unrev_chunks = scroll_all_texts(client, "knowledge_base_unreviewed")
    print(f"[Audit] Loaded knowledge_base={len(main_chunks)} chunks, knowledge_base_unreviewed={len(unrev_chunks)} chunks")

    samples = json.load(open(SAMPLE_PATH, encoding="utf-8"))
    collected = json.load(open(COLLECTED_PATH, encoding="utf-8"))

    summary = {"COVERED_IN_TOP5": 0, "RETRIEVAL_GAP": 0, "CORPUS_GAP": 0}
    report = []

    for idx, (s, c) in enumerate(zip(samples, collected), start=1):
        top5 = [(txt.lower(), src) for txt, src in zip(c.get("contexts", []), c.get("sources", []))]
        q_res = {"question_id": f"Q{idx}", "question": s["question"], "key_points": []}
        print(f"\n=== Q{idx}: {s['question'][:60]}... ===")
        for kp in s.get("key_points", []):
            pats = KEYPOINT_PATTERNS.get(kp, [re.escape(kp.lower())])
            in_top5, src_top5 = matches_any_chunk(top5, pats)
            in_main, src_main = (True, src_top5) if in_top5 else matches_any_chunk(main_chunks, pats)
            in_unrev, src_unrev = matches_any_chunk(unrev_chunks, pats)

            if in_top5:
                status = "COVERED_IN_TOP5"
            elif in_main:
                status = "RETRIEVAL_GAP"
            else:
                status = "CORPUS_GAP"
            summary[status] += 1

            q_res["key_points"].append({
                "key_point": kp,
                "status": status,
                "main_source": src_main,
                "in_unreviewed_kb": in_unrev,
                "unreviewed_source": src_unrev,
            })
            if status != "COVERED_IN_TOP5":
                extra = f" | 待審查庫有: {src_unrev}" if in_unrev else ""
                print(f"  [{status:13s}] {kp} (主庫來源: {src_main or '無'}{extra})")
        report.append(q_res)

    total = sum(summary.values())
    print("\n" + "=" * 60)
    print(f"TOTAL KEY POINTS: {total}")
    for k, v in summary.items():
        print(f"  {k:16s}: {v:2d}/{total} ({v/total*100:.1f}%)")
    print("=" * 60)

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "total": total, "questions": report}, f, ensure_ascii=False, indent=2)
    print("Saved audit to", OUT_JSON)


if __name__ == "__main__":
    main()
