"""Run from the repository root: python -m scripts.benchmark."""

import asyncio
import json
import time
from pathlib import Path

import httpx

from app.main import MODEL, OLLAMA_URL


async def main():
    async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
        started = time.perf_counter()
        response = await client.post(f"{OLLAMA_URL}/api/generate", json={
            "model": MODEL,
            "prompt": "In two sentences, explain what retrieval augmented generation does.",
            "stream": False, "think": True, "keep_alive": "0s",
            "options": {"num_ctx": 2048, "num_predict": 1024, "temperature": 0},
        })
        response.raise_for_status()
        result = response.json()
    seconds = result.get("eval_duration", 0) / 1e9
    report = {
        "model": MODEL,
        "wall_seconds": round(time.perf_counter() - started, 3),
        "load_seconds": round(result.get("load_duration", 0) / 1e9, 3),
        "output_tokens": result.get("eval_count", 0),
        "tokens_per_second": round(result.get("eval_count", 0) / seconds, 2) if seconds else None,
        "answer": result.get("response", ""),
        "truncated": result.get("done_reason") == "length",
        "settings": {"num_ctx": 2048, "num_predict": 1024, "think": True},
    }
    Path("data").mkdir(exist_ok=True)
    Path("data/generation-benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
