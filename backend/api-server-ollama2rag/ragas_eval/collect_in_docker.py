"""
Linux Docker RAG Pipeline 收集腳本（無需 ragas 套件）。
在 iear-lm-server-api 容器內執行，使用真實的 Qdrant + Jina Reranker v2 + Docker Ollama，
分別針對指定 LLM_MODEL 收集回答、檢索片段與精確延遲數據，供後續 RAGAS 評估使用。
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime


def main():
    parser = argparse.ArgumentParser(description="Collect RAG outputs inside Docker Linux container")
    parser.add_argument("--model", required=True, help="Ollama LLM model name (e.g. gemma3:12b, medgemma2:e4b)")
    parser.add_argument("--think", default="false", help="Enable thinking mode for supported models (true/false)")
    parser.add_argument("--dataset", default="/ragas_eval/test_data/sample_medical.json", help="Input test dataset JSON")
    parser.add_argument("--output", required=True, help="Output collected JSON path")
    parser.add_argument("--top-k", type=int, default=5, help="Top-K contexts to retrieve")
    parser.add_argument(
        "--fixed-contexts",
        default=None,
        help="Optional pre-collected JSON path to reuse identical contexts (Generation-Only controlled eval)",
    )
    parser.add_argument(
        "--include-unreviewed",
        action="store_true",
        help="Include top-2 chunks from knowledge_base_unreviewed (total contexts kept at top_k)",
    )
    parser.add_argument(
        "--use-adaptive-router",
        action="store_true",
        help="Use rag_answer_with_trace() with Confidence Gate + Adaptive Thinking Cascade",
    )
    args = parser.parse_args()

    # Override env BEFORE importing rag_pipeline
    os.environ["LLM_MODEL"] = args.model
    os.environ["LLM_THINK"] = args.think

    if "/app" not in sys.path:
        sys.path.insert(0, "/app")

    import rag_pipeline

    print(f"[DockerCollect] LLM_MODEL={rag_pipeline.LLM_MODEL}, LLM_THINK={rag_pipeline.LLM_THINK}")
    print(f"[DockerCollect] Reranker enabled={rag_pipeline.is_reranker_enabled()} ({rag_pipeline.get_reranker_model_name()})")

    with open(args.dataset, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Warmup model into GPU VRAM so Q1 latency is not skewed by cold load
    print(f"[DockerCollect] Warming up model {args.model}...")
    t_warm = time.time()
    _ = rag_pipeline._ollama_generate("Say OK.")
    warm_ms = round((time.time() - t_warm) * 1000)
    print(f"[DockerCollect] Warmup done in {warm_ms} ms")

    collected = []
    reranker_enabled = rag_pipeline.is_reranker_enabled()
    reranker_model = rag_pipeline.get_reranker_model_name()

    fixed_data = None
    if args.fixed_contexts:
        with open(args.fixed_contexts, "r", encoding="utf-8") as f:
            fixed_data = json.load(f)
        print(f"[DockerCollect] Using FIXED contexts from {args.fixed_contexts} ({len(fixed_data)} items)")

    for idx, item in enumerate(data, start=1):
        question = item["question"]
        print(f"\n[DockerCollect] ({idx}/{len(data)}) {question[:80]}")

        if args.use_adaptive_router:
            t0 = time.time()
            answer, contexts, trace = rag_pipeline.rag_answer_with_trace(
                question=question,
                top_k=args.top_k,
            )
            total_ms = round((time.time() - t0) * 1000)
            retrieval_ms = 0
            generation_ms = total_ms
            context_records = [{"text": ctx, "source": None, "chunk_id": None, "point_id": None, "dense_score": None, "rerank_score": None} for ctx in contexts]
            print(f"[DockerCollect] Q{idx} [Adaptive]: total={total_ms}ms | route={trace['generation_route']['route']} | top_conf={trace['top_confidence']} | unrev={trace['unreviewed_kb_used']} | chars={len(answer)}")
            print(f"[DockerCollect] Preview: {answer[:140]}...")
            merged = dict(item)
            merged.update({
                "generator_llm_model": args.model,
                "llm_think": trace["generation_route"]["target_think"],
                "adaptive_trace": trace,
                "answer": answer,
                "contexts": contexts,
                "context_records": context_records,
                "sources": [rec.get("source") for rec in context_records],
                "chunk_ids": [rec.get("chunk_id") for rec in context_records],
                "reranker_enabled": reranker_enabled,
                "reranker_model": reranker_model,
                "retrieval_time_ms": retrieval_ms,
                "generation_time_ms": generation_ms,
                "warmup_time_ms": warm_ms,
                "collected_at": datetime.now().isoformat(),
            })
            collected.append(merged)
            continue

        if fixed_data is not None:
            src_item = fixed_data[idx - 1]
            context_records = src_item.get("context_records", [])
            contexts = src_item.get("contexts", [])
            retrieval_ms = src_item.get("retrieval_time_ms", 0)
        else:
            t0 = time.time()
            if args.include_unreviewed:
                main_k = max(1, args.top_k - 2)
                unrev_k = args.top_k - main_k
                context_records = rag_pipeline.search_context_records(question, main_k)
                unrev_texts = rag_pipeline.search_unreviewed_contexts(question, top_k=unrev_k)
                for ut in unrev_texts:
                    context_records.append({
                        "text": ut,
                        "source": "knowledge_base_unreviewed",
                        "chunk_id": None,
                        "point_id": None,
                        "dense_score": None,
                        "rerank_score": None,
                    })
            else:
                context_records = rag_pipeline.search_context_records(question, args.top_k)
            retrieval_ms = round((time.time() - t0) * 1000)
            contexts = [rec["text"] for rec in context_records]

        prompt = rag_pipeline.build_prompt(question, contexts)
        t1 = time.time()
        answer = rag_pipeline._ollama_generate(prompt)
        generation_ms = round((time.time() - t1) * 1000)

        print(f"[DockerCollect] Q{idx}: retrieval={retrieval_ms}ms, generation={generation_ms}ms, answer_chars={len(answer)}")
        print(f"[DockerCollect] Preview: {answer[:140]}...")

        merged = dict(item)
        merged.update({
            "generator_llm_model": args.model,
            "llm_think": rag_pipeline.LLM_THINK,
            "answer": answer,
            "contexts": contexts,
            "context_records": context_records,
            "sources": [rec.get("source") for rec in context_records],
            "chunk_ids": [rec.get("chunk_id") for rec in context_records],
            "reranker_enabled": reranker_enabled,
            "reranker_model": reranker_model,
            "retrieval_time_ms": retrieval_ms,
            "generation_time_ms": generation_ms,
            "warmup_time_ms": warm_ms,
            "collected_at": datetime.now().isoformat(),
        })
        collected.append(merged)

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(collected, f, ensure_ascii=False, indent=2)
    print(f"\n[DockerCollect] Saved {len(collected)} records to {args.output}")


if __name__ == "__main__":
    main()
