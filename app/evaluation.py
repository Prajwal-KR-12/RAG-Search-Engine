"""Retrieval metrics are separate from answer quality; no LLM judge is assumed."""
import json
import time
from pathlib import Path
from app import retrieval, store


def evaluate(split="development",rerank=False):
    path = Path("evaluation/questions.json")
    if not path.exists():
        from fastapi import HTTPException
        raise HTTPException(409,"Run python -m scripts.seed first.")
    cases = [q for q in json.loads(path.read_text()) if q["split"] == split]
    report = {"split":split,"rerank":rerank,"label_status":"synthetic draft; human review required","modes":{}}
    for mode in ("keyword","vector","hybrid"):
        details, recalls, ranks, leaks = [],[],[],0
        started = time.perf_counter()
        for case in cases:
            with store.db() as c:
                user = dict(c.execute("SELECT * FROM users WHERE username=?",(case["username"],)).fetchone())
                docs = {d["id"]:dict(d) for d in c.execute("SELECT * FROM documents")}
            result = retrieval.search(case["question"],user,mode,rerank)
            passages = result["passages"]
            actual = [docs[p["document_id"]]["filename"] for p in passages]
            leak_count = sum(not retrieval.allowed(docs[p["document_id"]],user) for p in passages)
            leaks += leak_count
            expected = set(case["expected_files"])
            positions = [i for i,name in enumerate(actual,1) if name in expected]
            recall = len(expected & set(actual))/len(expected) if expected else None
            reciprocal = 1/min(positions) if positions else 0
            if expected:
                recalls.append(recall)
                ranks.append(reciprocal)
            details.append({"id":case["id"],"question":case["question"],"type":case["type"],
                            "recall_at_5":recall,"reciprocal_rank":reciprocal if expected else None,
                            "unauthorized_passages":leak_count,"returned_files":actual,"seconds":result["seconds"]})
        report["modes"][mode] = {"recall_at_5":round(sum(recalls)/len(recalls),3) if recalls else None,
                                 "mrr_at_5":round(sum(ranks)/len(ranks),3) if ranks else None,
                                 "unauthorized_passages":leaks,"seconds":round(time.perf_counter()-started,3),"cases":details}
    (store.DATA/f"evaluation-{split}-{'rerank' if rerank else 'baseline'}.json").write_text(json.dumps(report,indent=2))
    return report
