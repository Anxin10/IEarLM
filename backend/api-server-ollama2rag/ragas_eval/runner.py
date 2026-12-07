"""
Main RAGAS evaluation runner.
"""

import json
import os
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from ragas import evaluate
from ragas.run_config import RunConfig

from .config import (
    EVAL_EMBED_MODEL,
    EVAL_LLM_MODEL,
    EVAL_MAX_RETRIES,
    EVAL_TIMEOUT,
    get_evaluator_embeddings,
    get_evaluator_llm,
    print_config,
)
from .dataset import (
    collect_from_rag_pipeline,
    ensure_context_metadata,
    has_ground_truth,
    load_test_data,
    save_test_data,
    to_ragas_dataset,
)
from .metrics import (
    METRIC_DESCRIPTIONS,
    get_advanced_metrics,
    get_all_metrics,
    get_core_metrics,
    get_generation_metrics,
    get_retrieval_metrics,
)


RESULTS_DIR = os.path.join(os.path.dirname(__file__), "results")
os.makedirs(RESULTS_DIR, exist_ok=True)


def _load_runtime_diagnostics() -> Dict[str, Any]:
    server_dir = os.path.join(os.path.dirname(__file__), "..", "server")
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)

    try:
        from rag_pipeline import (
            LLM_MODEL as RAG_LLM_MODEL,
            get_collection_duplicate_diagnostics,
            get_reranker_model_name,
            is_reranker_enabled,
        )

        return {
            "generator_llm_model": RAG_LLM_MODEL,
            "reranker_enabled": is_reranker_enabled(),
            "reranker_model": get_reranker_model_name(),
            "qdrant_duplicate_diagnostics": get_collection_duplicate_diagnostics(),
        }
    except Exception as exc:
        return {
            "generator_llm_model": os.getenv("LLM_MODEL", EVAL_LLM_MODEL),
            "reranker_enabled": False,
            "reranker_model": None,
            "qdrant_duplicate_diagnostics": {
                "error": str(exc),
                "rebuild_recommended": True,
            },
        }


def _comparison_hygiene(diagnostics: Dict[str, Any]) -> Dict[str, Any]:
    duplicate_groups = diagnostics.get("duplicate_source_chunk_groups", 0)
    duplicate_instances = diagnostics.get("duplicate_source_chunk_instances", 0)
    return {
        "rebuild_before_eval_recommended": True,
        "recommended_command": "python backend/api-server-ollama2rag/batch_ingest.py --rebuild",
        "reason": "Use a clean Qdrant collection before version-to-version eval comparisons to avoid incremental-ingest contamination.",
        "duplicate_source_chunk_groups_detected": duplicate_groups,
        "duplicate_source_chunk_instances_detected": duplicate_instances,
        "rebuild_strongly_recommended": duplicate_groups > 0 or duplicate_instances > 0,
    }


def _merge_collected_fields(target: Dict[str, Any], collected: Dict[str, Any]):
    fields = [
        "answer",
        "contexts",
        "context_records",
        "sources",
        "chunk_ids",
        "reranker_enabled",
        "reranker_model",
        "retrieval_time_ms",
        "generation_time_ms",
        "collected_at",
        "error",
    ]
    for field in fields:
        if field in collected:
            target[field] = collected[field]


def _enrich_per_question(records: List[Dict[str, Any]], data: List[Dict[str, Any]], default_reranker_enabled: bool, default_reranker_model: Optional[str]) -> List[Dict[str, Any]]:
    enriched = []
    for row, item in zip(records, data):
        item = ensure_context_metadata(item)
        row = dict(row)
        row["context_records"] = item.get("context_records", [])
        row["sources"] = item.get("sources", [])
        row["chunk_ids"] = item.get("chunk_ids", [])
        row["reranker_enabled"] = item.get("reranker_enabled", default_reranker_enabled)
        row["reranker_model"] = item.get("reranker_model", default_reranker_model)
        if "retrieval_time_ms" in item:
            row["retrieval_time_ms"] = item.get("retrieval_time_ms")
        if "generation_time_ms" in item:
            row["generation_time_ms"] = item.get("generation_time_ms")
        if "collected_at" in item:
            row["collected_at"] = item.get("collected_at")
        enriched.append(row)
    return enriched


def run_evaluation(
    test_data_path: Optional[str] = None,
    test_data: Optional[List[Dict[str, Any]]] = None,
    mode: str = "core",
    auto_collect: bool = True,
    top_k: int = 5,
    dry_run: bool = False,
) -> Dict[str, Any]:
    print("\n" + "=" * 60)
    print("   Running RAGAS evaluation")
    print("=" * 60)
    print_config()

    runtime_info = _load_runtime_diagnostics()
    reranker_enabled = runtime_info["reranker_enabled"]
    reranker_model = runtime_info["reranker_model"]
    qdrant_duplicate_diagnostics = runtime_info["qdrant_duplicate_diagnostics"]

    if dry_run:
        print("\n[DRY RUN] Checking evaluator wrappers")
        try:
            get_evaluator_llm()
            get_evaluator_embeddings()
            return {
                "status": "dry_run_ok",
                "llm": EVAL_LLM_MODEL,
                "embedding": EVAL_EMBED_MODEL,
                "reranker_enabled": reranker_enabled,
                "reranker_model": reranker_model,
                "qdrant_duplicate_diagnostics": qdrant_duplicate_diagnostics,
            }
        except Exception as exc:
            return {"status": "dry_run_failed", "error": str(exc)}

    if test_data is None:
        if test_data_path is None:
            test_data_path = os.path.join(
                os.path.dirname(__file__), "test_data", "sample_medical.json"
            )
        data = load_test_data(test_data_path)
    else:
        data = test_data

    needs_collect = any(
        not item.get("contexts") or not item.get("answer")
        for item in data
    )

    if needs_collect and auto_collect:
        print("\n[Collect] Missing contexts/answers, collecting from live RAG pipeline")
        questions = [item["question"] for item in data]
        collected = collect_from_rag_pipeline(questions, top_k)
        for original, collected_item in zip(data, collected):
            _merge_collected_fields(original, collected_item)

        collected_path = os.path.join(RESULTS_DIR, "last_collected.json")
        save_test_data(data, collected_path)
    elif needs_collect and not auto_collect:
        print("\n[Warning] Some samples are missing contexts/answers and auto_collect is disabled.")

    for item in data:
        ensure_context_metadata(item)

    gt_available = has_ground_truth(data)
    dataset = to_ragas_dataset(data)

    if mode == "core":
        metrics = get_core_metrics(has_ground_truth=gt_available)
    elif mode == "advanced":
        metrics = get_advanced_metrics()
    elif mode == "retrieval":
        metrics = get_retrieval_metrics(has_ground_truth=gt_available)
    elif mode == "generation":
        metrics = get_generation_metrics(has_ground_truth=gt_available)
    elif mode == "all":
        metrics = get_all_metrics(has_ground_truth=gt_available)
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    print(f"[Eval] mode={mode} samples={len(data)} metrics={len(metrics)}")
    for metric in metrics:
        metric_name = type(metric).__name__
        name_zh = METRIC_DESCRIPTIONS.get(metric_name.lower(), {}).get("name_zh", metric_name)
        print(f"[Eval] metric={name_zh} ({metric_name})")

    evaluator_llm = get_evaluator_llm()
    evaluator_emb = get_evaluator_embeddings()
    run_config = RunConfig(
        timeout=EVAL_TIMEOUT,
        max_retries=EVAL_MAX_RETRIES,
        max_workers=1,
    )

    started = time.time()
    try:
        results = evaluate(
            dataset=dataset,
            metrics=metrics,
            llm=evaluator_llm,
            embeddings=evaluator_emb,
            run_config=run_config,
        )
    except Exception as exc:
        import traceback

        traceback.print_exc()
        return {"status": "error", "error": str(exc)}

    elapsed = round(time.time() - started, 1)
    generator_llm_model = runtime_info.get(
        "generator_llm_model", os.getenv("LLM_MODEL", EVAL_LLM_MODEL)
    )
    result_dict: Dict[str, Any] = {
        "status": "success",
        "timestamp": datetime.now().isoformat(),
        "elapsed_seconds": elapsed,
        "mode": mode,
        "num_samples": len(data),
        "num_metrics": len(metrics),
        "eval_top_k": top_k,
        "llm_model": generator_llm_model,
        "generator_llm_model": generator_llm_model,
        "eval_llm_model": EVAL_LLM_MODEL,
        "embed_model": EVAL_EMBED_MODEL,
        "has_ground_truth": gt_available,
        "reranker_enabled": reranker_enabled,
        "reranker_model": reranker_model,
        "qdrant_duplicate_diagnostics": qdrant_duplicate_diagnostics,
        "comparison_hygiene": _comparison_hygiene(qdrant_duplicate_diagnostics),
        "scores": {},
    }

    print("\n" + "=" * 60)
    print("   Evaluation Summary")
    print("=" * 60)

    try:
        df = results.to_pandas()
        metric_columns = [
            column
            for column in df.columns
            if column not in ("user_input", "retrieved_contexts", "response", "reference")
        ]
        for column in metric_columns:
            values = df[column].dropna()
            if len(values) == 0:
                continue
            mean_value = float(values.mean())
            result_dict["scores"][column] = round(mean_value, 4)
            desc = METRIC_DESCRIPTIONS.get(column, {})
            name_zh = desc.get("name_zh", column)
            range_info = desc.get("range", "")
            print(f"   {name_zh:20s} ({column}): {mean_value:.4f} [{range_info}]")

        per_question = df.to_dict(orient="records")
        result_dict["per_question"] = _enrich_per_question(
            per_question,
            data,
            reranker_enabled,
            reranker_model,
        )
    except Exception as exc:
        print(f"[Warning] Failed to convert results via pandas: {exc}")
        try:
            for key, value in results.items():
                if isinstance(value, (int, float)):
                    result_dict["scores"][key] = round(value, 4)
            result_dict["per_question"] = _enrich_per_question(
                [{"question": item["question"]} for item in data],
                data,
                reranker_enabled,
                reranker_model,
            )
        except Exception:
            result_dict["per_question"] = _enrich_per_question(
                [{"question": item["question"]} for item in data],
                data,
                reranker_enabled,
                reranker_model,
            )

    print(f"\n[Eval] elapsed_seconds={elapsed}")
    print("=" * 60)

    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_path = os.path.join(RESULTS_DIR, f"eval_{timestamp_str}.json")
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump(result_dict, handle, ensure_ascii=False, indent=2, default=str)
    print(f"[Eval] wrote {result_path}")

    latest_path = os.path.join(RESULTS_DIR, "latest.json")
    with open(latest_path, "w", encoding="utf-8") as handle:
        json.dump(result_dict, handle, ensure_ascii=False, indent=2, default=str)

    return result_dict


def run_single_question(
    question: str,
    ground_truth: Optional[str] = None,
    top_k: int = 5,
    mode: str = "core",
) -> Dict[str, Any]:
    test_data = [{"question": question}]
    if ground_truth:
        test_data[0]["ground_truth"] = ground_truth

    return run_evaluation(
        test_data=test_data,
        mode=mode,
        auto_collect=True,
        top_k=top_k,
    )
