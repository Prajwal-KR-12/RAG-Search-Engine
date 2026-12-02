"""Download/cache the CPU reranker and verify local embedding inference."""
import json
import time
import os
from app import store
from app.retrieval import embed, reranker, EMBED_MODEL, RERANK_MODEL

store.init()
os.environ["RAG_ALLOW_MODEL_DOWNLOAD"] = "1"
started = time.perf_counter()
vectors = embed(["Employees receive 18 annual leave days.","Paid vacation allowance."])
embedding_seconds = time.perf_counter()-started
started = time.perf_counter()
model = reranker()
scores = model.predict([("How much annual leave?","Employees receive 18 annual leave days."),
                        ("How much annual leave?","The kitchen closes at 6 PM.")],show_progress_bar=False)
assert scores[0] > scores[1], "Reranker sanity check failed"
report = {"embedding_model":EMBED_MODEL,"dimensions":len(vectors[0]),"embedding_seconds":round(embedding_seconds,3),
          "reranker":RERANK_MODEL,"reranker_load_and_inference_seconds":round(time.perf_counter()-started,3),
          "sanity_check":"relevant passage outranks unrelated passage"}
(store.DATA/"retrieval-model-benchmark.json").write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
