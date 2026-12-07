"""
未經醫師審查之 PubMed / PMC 文獻獨立匯入腳本（隔離分類儲存）

功能：
  1. 讀取 docs/10. 待醫師審查文獻 (Unreviewed PubMed)/unreviewed_pubmed_manifest.csv
  2. 透過 NCBI E-utilities 抓取各 PMID 的標題、結構化摘要（及 PMC 開放全文）
  3. 依疾病分類存成 .txt 檔案（不存成 .pdf，避免被 batch_ingest.py 誤匯入主知識庫）
  4. 匯入至獨立的 Qdrant collection：`knowledge_base_unreviewed`
     （與主知識庫 knowledge_base 完全隔離，且每筆 payload 均標註
     review_status="pending_physician_review" 與 disease_zh/pmid 等欄位）

用法（在 Linux Docker 容器內執行）：
  python ingest_unreviewed_pubmed.py --rebuild
"""

import argparse
import csv
import hashlib
import os
import re
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

import requests
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

if "/app" not in sys.path:
    sys.path.insert(0, "/app")
SERVER_DIR = os.path.join(os.path.dirname(__file__), "server")
if os.path.isdir(SERVER_DIR) and SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from pdf_utils import chunk_text
from rag_pipeline import _ollama_embed, QDRANT_HOST, QDRANT_PORT

UNREVIEWED_COLLECTION = os.getenv("QDRANT_UNREVIEWED_COLLECTION", "knowledge_base_unreviewed")
NCBI_HEADERS = {"User-Agent": "iEarLM-RAG-Ingest/1.0 (medical-research)"}


def fetch_pubmed_abstract(pmid: str) -> Dict[str, str]:
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id={pmid}&retmode=xml"
    r = requests.get(url, headers=NCBI_HEADERS, timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.text)

    title_el = root.find(".//ArticleTitle")
    title = "".join(title_el.itertext()).strip() if title_el is not None else ""

    abstract_parts = []
    for ab in root.findall(".//Abstract/AbstractText"):
        label = ab.attrib.get("Label") or ab.attrib.get("NlmCategory")
        txt = "".join(ab.itertext()).strip()
        if not txt:
            continue
        abstract_parts.append(f"{label}: {txt}" if label else txt)
    abstract = "\n".join(abstract_parts)

    journal_el = root.find(".//Journal/Title")
    journal = "".join(journal_el.itertext()).strip() if journal_el is not None else ""

    mesh_terms = ["".join(m.itertext()).strip() for m in root.findall(".//MeshHeading/DescriptorName")]
    return {
        "title": title,
        "journal": journal,
        "abstract": abstract,
        "mesh": ", ".join(mesh_terms[:15]),
    }


def extract_pmc_id(pmc_url: str) -> Optional[str]:
    if not pmc_url:
        return None
    m = re.search(r"(PMC\d+)", pmc_url, re.IGNORECASE)
    return m.group(1).upper() if m else None


def fetch_pmc_fulltext(pmc_id: str) -> str:
    url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={pmc_id}&retmode=xml"
    r = requests.get(url, headers=NCBI_HEADERS, timeout=45)
    r.raise_for_status()
    root = ET.fromstring(r.text)

    body = root.find(".//body")
    if body is None:
        return ""

    sections = []
    for sec in body.findall(".//sec"):
        sec_title_el = sec.find("title")
        sec_title = "".join(sec_title_el.itertext()).strip() if sec_title_el is not None else ""
        # Collect direct paragraph children to avoid nested duplication
        paras = []
        for p in sec.findall("p"):
            txt = re.sub(r"\s+", " ", "".join(p.itertext())).strip()
            if len(txt) >= 30:
                paras.append(txt)
        if paras:
            header = f"## {sec_title}\n" if sec_title else ""
            sections.append(header + "\n".join(paras))

    if not sections:
        # Fallback: direct body paragraphs
        paras = [re.sub(r"\s+", " ", "".join(p.itertext())).strip() for p in body.findall(".//p")]
        sections = [p for p in paras if len(p) >= 30]

    return "\n\n".join(sections)


def ensure_unreviewed_collection(client: QdrantClient, rebuild: bool = False):
    names = [c.name for c in client.get_collections().collections]
    if rebuild and UNREVIEWED_COLLECTION in names:
        client.delete_collection(UNREVIEWED_COLLECTION)
        names.remove(UNREVIEWED_COLLECTION)
        print(f"[UnreviewedKB] Deleted existing collection: {UNREVIEWED_COLLECTION}")

    if UNREVIEWED_COLLECTION not in names:
        client.create_collection(
            collection_name=UNREVIEWED_COLLECTION,
            vectors_config={
                "dense": qmodels.VectorParams(
                    size=768,
                    distance=qmodels.Distance.COSINE,
                )
            },
        )
        print(f"[UnreviewedKB] Created collection: {UNREVIEWED_COLLECTION} (dense 768 Cosine)")


def slugify(text: str, max_len: int = 50) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    return s[:max_len] or "article"


def main():
    parser = argparse.ArgumentParser(description="Fetch & ingest unreviewed PubMed/PMC papers into separate Qdrant collection")
    parser.add_argument(
        "--manifest",
        default=os.path.join(
            os.path.dirname(__file__),
            "docs",
            "10. 待醫師審查文獻 (Unreviewed PubMed)",
            "unreviewed_pubmed_manifest.csv",
        ),
    )
    parser.add_argument("--rebuild", action="store_true", help="Drop & recreate knowledge_base_unreviewed before ingest")
    args = parser.parse_args()

    base_dir = os.path.dirname(args.manifest)
    with open(args.manifest, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    print(f"[UnreviewedKB] Loaded {len(rows)} entries from {args.manifest}")
    client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT, prefer_grpc=False, timeout=15)
    ensure_unreviewed_collection(client, rebuild=args.rebuild)

    total_chunks = 0
    report_rows = []

    for idx, row in enumerate(rows, start=1):
        pmid = row["pmid"].strip()
        disease_zh = row["disease_zh"].strip()
        disease_en = row["disease_en"].strip()
        year = row["year"].strip()
        title_csv = row["title"].strip()
        scope = row["document_type_and_scope"].strip()
        pubmed_url = row["pubmed_url"].strip()
        pmc_url = row.get("pmc_url", "").strip()
        pmc_id = extract_pmc_id(pmc_url)
        review_status = row.get("review_status", "待核實全文授權及醫師審查").strip()

        print(f"\n[{idx}/{len(rows)}] PMID={pmid} ({disease_zh}) | PMC={pmc_id or 'None'}")

        pm_data = {"title": title_csv, "journal": "", "abstract": "", "mesh": ""}
        try:
            pm_data = fetch_pubmed_abstract(pmid)
            time.sleep(0.35)  # Respect NCBI rate limit (3 req/s without API key)
        except Exception as e:
            print(f"  [Warn] PubMed fetch failed for {pmid}: {e}")

        pmc_body = ""
        if pmc_id:
            try:
                pmc_body = fetch_pmc_fulltext(pmc_id)
                time.sleep(0.35)
            except Exception as e:
                print(f"  [Warn] PMC fulltext fetch failed for {pmc_id}: {e}")

        content_scope = "pmc_fulltext" if len(pmc_body) > 400 else ("pubmed_abstract" if pm_data["abstract"] else "metadata_only")
        final_title = pm_data["title"] or title_csv

        header = (
            f"[UNREVIEWED_PENDING_PHYSICIAN_REVIEW]\n"
            f"Disease: {disease_zh} ({disease_en})\n"
            f"PMID: {pmid} | PMC: {pmc_id or 'N/A'} | Year: {year}\n"
            f"Title: {final_title}\n"
            f"Journal: {pm_data['journal']}\n"
            f"Scope: {scope}\n"
            f"MeSH: {pm_data['mesh']}\n"
            f"Review Status: {review_status}\n"
            f"PubMed URL: {pubmed_url}\n"
        )
        full_doc = header + "\n"
        if pm_data["abstract"]:
            full_doc += "=== Abstract ===\n" + pm_data["abstract"] + "\n\n"
        if pmc_body:
            full_doc += "=== Full Text (PMC Open Access) ===\n" + pmc_body + "\n"

        # Save categorized .txt file under docs/10. 待醫師審查文獻 (Unreviewed PubMed)/<disease_zh>/
        disease_dir = os.path.join(base_dir, disease_zh)
        os.makedirs(disease_dir, exist_ok=True)
        fname = f"PMID_{pmid}_{slugify(final_title)}.txt"
        txt_path = os.path.join(disease_dir, fname)
        with open(txt_path, "w", encoding="utf-8") as out_f:
            out_f.write(full_doc)

        # Chunk & embed into knowledge_base_unreviewed
        body_to_chunk = (pm_data["abstract"] + "\n\n" + pmc_body).strip()
        if not body_to_chunk:
            body_to_chunk = f"{final_title}. Disease: {disease_en} ({disease_zh}). Scope: {scope}."

        chunks = chunk_text(body_to_chunk, chunk_size=500, overlap=80)
        if not chunks:
            chunks = [body_to_chunk[:600]]

        points = []
        source_label = f"[待醫師審查] {disease_zh} | PMID:{pmid} | {final_title[:60]}"
        for c_idx, chunk in enumerate(chunks):
            chunk_id = hashlib.sha1(f"{pmid}:{c_idx}:{chunk}".encode("utf-8")).hexdigest()
            vec = _ollama_embed(chunk)
            points.append(
                qmodels.PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"unreviewed:{pmid}:{c_idx}")),
                    vector={"dense": vec},
                    payload={
                        "text": chunk,
                        "source": source_label,
                        "filename": fname,
                        "chunk_id": chunk_id,
                        "category": "unreviewed_pubmed",
                        "review_status": "pending_physician_review",
                        "review_status_zh": review_status,
                        "disease_zh": disease_zh,
                        "disease_en": disease_en,
                        "pmid": pmid,
                        "pmc_id": pmc_id or "",
                        "year": year,
                        "title": final_title,
                        "document_type_and_scope": scope,
                        "content_scope": content_scope,
                        "pubmed_url": pubmed_url,
                        "pmc_url": pmc_url,
                    },
                )
            )

        # Upsert in batches of 64
        for start in range(0, len(points), 64):
            client.upsert(collection_name=UNREVIEWED_COLLECTION, points=points[start : start + 64])

        total_chunks += len(points)
        print(f"  -> scope={content_scope} | chunks={len(points)} | saved={fname}")
        report_rows.append({
            "pmid": pmid,
            "disease_zh": disease_zh,
            "content_scope": content_scope,
            "chunks": len(points),
            "file": fname,
        })

    info = client.get_collection(UNREVIEWED_COLLECTION)
    print("\n" + "=" * 60)
    print(f"[UnreviewedKB] DONE! Collection={UNREVIEWED_COLLECTION} | Total points={info.points_count} (added {total_chunks} chunks across {len(rows)} papers)")
    print("=" * 60)
    summary_path = os.path.join(base_dir, "ingest_summary.json")
    import json
    with open(summary_path, "w", encoding="utf-8") as sf:
        json.dump(
            {
                "collection": UNREVIEWED_COLLECTION,
                "review_status": "pending_physician_review",
                "total_papers": len(rows),
                "total_chunks": total_chunks,
                "qdrant_points": info.points_count,
                "papers": report_rows,
            },
            sf,
            ensure_ascii=False,
            indent=2,
        )
    print(f"[UnreviewedKB] Saved summary to {summary_path}")


if __name__ == "__main__":
    main()
