"""
Verify ENT Bilingual Glossary grounding accuracy gain and live RAG pipeline
execution inside the Linux Docker container (iear-lm-server-api).
"""

import sys
import time

sys.path.insert(0, "/app")
sys.path.insert(0, "/ragas_eval")

import rag_pipeline
from ent_glossary import format_glossary_hint
from eval_terminology_corpus import MEDICAL_TERMS


def main():
    print(f"[Verify] LLM_MODEL={rag_pipeline.LLM_MODEL}, LLM_THINK={rag_pipeline.LLM_THINK}, GLOSSARY={rag_pipeline.is_glossary_enabled()}")
    _ = rag_pipeline._ollama_generate("OK")

    zh2en_ok, en2zh_ok = 0, 0
    zh2en_ms, en2zh_ms = [], []
    for item in MEDICAL_TERMS:
        zh = item["zh"]
        en_src = item["en_valid"][0]

        hint1 = format_glossary_hint(zh, direction="zh2en")
        p1 = (
            "Translate the following Traditional Chinese medical term into its standard English clinical term. "
            "Output ONLY the English term, nothing else.\n\n"
            f"{hint1}{zh}"
        )
        t0 = time.time()
        out1 = rag_pipeline._ollama_generate(p1)
        zh2en_ms.append((time.time() - t0) * 1000)
        ok1 = any(v in out1.lower() for v in item["en_valid"])
        zh2en_ok += int(ok1)

        hint2 = format_glossary_hint(en_src, direction="rag")
        p2 = (
            "請將以下英文醫學專有名詞翻譯為台灣臨床常用的「繁體中文」醫學術語。"
            "只輸出繁體中文術語本身，不要任何解釋或英文。\n\n"
            f"{hint2}{en_src}"
        )
        t0 = time.time()
        out2 = rag_pipeline._ollama_generate(p2)
        en2zh_ms.append((time.time() - t0) * 1000)
        ok2 = any(v in out2 for v in item["zh_valid"])
        en2zh_ok += int(ok2)

        if not ok1 or not ok2:
            print(f"MISS: {zh}/{en_src} -> zh2en=({ok1}) {out1!r} | en2zh=({ok2}) {out2!r}")

    print("\n=== medgemma2:e4b + ENT Glossary (N=25) ===")
    print(f"ZH->EN Accuracy: {zh2en_ok}/25 ({zh2en_ok / 25 * 100:.1f}%) | avg {sum(zh2en_ms) / 25:.1f} ms")
    print(f"EN->ZH Accuracy: {en2zh_ok}/25 ({en2zh_ok / 25 * 100:.1f}%) | avg {sum(en2zh_ms) / 25:.1f} ms")

    print("\n=== Live RAG Translate Test (Tricky Otology Query) ===")
    q_tricky = "慢性中耳炎合併弛緩部膽脂瘤、耳漏、氣骨導差與聽小骨鏈侵蝕時應如何評估？"
    print("Translated:", rag_pipeline._translate_query_to_english(q_tricky))

    print("\n=== Live End-to-End rag_answer() Smoke Test ===")
    t0 = time.time()
    ans, ctxs = rag_pipeline.rag_answer("慢性耳膜穿孔若長期未治療可能產生膽脂瘤或聽小骨鏈受損嗎？", top_k=5)
    print(f"E2E time: {time.time() - t0:.2f}s | contexts: {len(ctxs)} | answer_chars: {len(ans)}")
    print("Answer:\n" + ans)


if __name__ == "__main__":
    main()
