"""Visible retrieval stages: authorization -> BM25/vector -> RRF -> cross-encoder."""
import json
import math
import os
import re
import threading
import time
from functools import lru_cache

import httpx
import numpy as np
from rank_bm25 import BM25Okapi
from fastapi import HTTPException

from app import store

EMBED_MODEL = os.getenv("EMBED_MODEL", "embeddinggemma")
RERANK_MODEL = os.getenv("RERANK_MODEL", "cross-encoder/ms-marco-TinyBERT-L2-v2")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
model_lock = threading.Lock()


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def allowed(document, user):
    teams = json.loads(document["teams"])
    return bool(user["admin"] or "everyone" in teams or set(user["team"].split(",")) & set(teams))


def embed(texts):
    vectors = []
    try:
        with httpx.Client(timeout=180, trust_env=False) as client:
            for start in range(0, len(texts), 8):
                response = client.post(f"{OLLAMA_URL}/api/embed", json={
                    "model": EMBED_MODEL, "input": texts[start:start+8],
                    "truncate": False, "keep_alive": "0s",
                })
                response.raise_for_status()
                batch = response.json()["embeddings"]
                if len(batch) != len(texts[start:start+8]):
                    raise ValueError("Missing embedding vectors")
                vectors.extend(batch)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise HTTPException(503, f"Embedding failed. Start Ollama and run: ollama pull {EMBED_MODEL}") from exc
    return vectors


@lru_cache(maxsize=1)
def reranker():
    from sentence_transformers import CrossEncoder
    # Downloads are an explicit setup step; normal searches must work offline.
    return CrossEncoder(RERANK_MODEL, device="cpu", cache_folder=str(store.DATA / "models"), max_length=512,
                        local_files_only=os.getenv("RAG_ALLOW_MODEL_DOWNLOAD", "0") != "1")


def search(question, user, mode="hybrid", rerank=True, limit=5):
    started = time.perf_counter()
    with store.db() as c:
        documents = {d["id"]: dict(d) for d in c.execute("SELECT * FROM documents WHERE status='ready'")
                     if allowed(d, user)}
        # Authorization happens before either ranker sees candidate text.
        rows = [dict(r) for r in c.execute("SELECT * FROM chunks") if r["document_id"] in documents]
    if not rows:
        return {"passages": [], "seconds": round(time.perf_counter()-started, 3), "mode": mode}
    query_tokens = tokens(question)
    bm = BM25Okapi([tokens(r["text"]) or [""] for r in rows], epsilon=0.5)
    keyword = bm.get_scores(query_tokens)
    # BM25's IDF can be nonpositive in tiny corpora; keep matching zero-score candidates inspectable.
    keyword_order = sorted((i for i,r in enumerate(rows) if set(query_tokens) & set(tokens(r["text"]))),
                           key=lambda i: float(keyword[i]), reverse=True)[:20]
    vector_scores = {}
    vector_order = []
    if mode in ("vector", "hybrid"):
        query = np.asarray(embed([question])[0], dtype=np.float32)
        for i,r in enumerate(rows):
            if not r["embedding"] or r["embedding_model"] != EMBED_MODEL:
                raise HTTPException(409, "Embedding model changed or vectors missing. Reindex documents first.")
            vector = np.asarray(json.loads(r["embedding"]), dtype=np.float32)
            if vector.shape != query.shape:
                raise HTTPException(409, "Embedding dimensions changed. Reindex documents first.")
            vector_scores[i] = float(np.dot(query, vector) / max(np.linalg.norm(query)*np.linalg.norm(vector), 1e-12))
        vector_order = sorted(vector_scores, key=vector_scores.get, reverse=True)[:20]
    orders = [keyword_order] if mode == "keyword" else [vector_order] if mode == "vector" else [keyword_order, vector_order]
    fusion = {}
    for order in orders:
        for rank,i in enumerate(order, 1):
            fusion[i] = fusion.get(i, 0) + 1 / (60 + rank)
    candidates = sorted(fusion, key=fusion.get, reverse=True)[:30]
    rerank_scores = {}
    if rerank and candidates:
        try:
            with model_lock:
                scores = reranker().predict([(question, rows[i]["text"]) for i in candidates], batch_size=8, show_progress_bar=False)
            rerank_scores = {i: float(score) for i,score in zip(candidates, scores)}
            candidates.sort(key=rerank_scores.get, reverse=True)
        except Exception as exc:
            raise HTTPException(503, "Reranker unavailable. Run scripts.prepare_models, or disable reranking to inspect baseline search.") from exc
    passages = []
    for i in candidates[:limit]:
        r = rows[i]
        d = documents[r["document_id"]]
        passages.append({"id": r["id"], "document_id": d["id"], "title": d["title"],
                         "text": r["text"], "page": r["page"], "heading": r["heading"],
                         "keyword_score": round(float(keyword[i]), 4),
                         "vector_score": round(vector_scores[i], 4) if i in vector_scores else None,
                         "fusion_score": round(fusion[i], 6),
                         "rerank_score": round(rerank_scores[i], 4) if i in rerank_scores else None,
                         "source_url": f"/api/sources/{r['id']}"})
    return {"passages": passages, "seconds": round(time.perf_counter()-started, 3), "mode": mode}
