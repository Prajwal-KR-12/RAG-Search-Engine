"""Phase 1: local model connectivity, before document retrieval exists."""

import os

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Enterprise Hybrid RAG", version="0.1.0")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")


async def ollama_request(method: str, path: str, **kwargs) -> dict:
    try:
        async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
            response = await client.request(method, f"{OLLAMA_URL}{path}", **kwargs)
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Ollama timed out. Try a shorter prompt.") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "Ollama unavailable or request failed. Check Ollama and the installed model.") from exc


@app.get("/health")
async def health():
    result = await ollama_request("GET", "/api/tags")
    models = [item["name"] for item in result.get("models", [])]
    return {"status": "ok", "model": MODEL, "model_available": MODEL in models, "models": models}


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000, pattern=r"\S")


@app.post("/generate")
async def generate(body: GenerateRequest):
    result = await ollama_request("POST", "/api/generate", json={
        "model": MODEL,
        "prompt": body.prompt,
        "stream": False,
        "think": True,
        "keep_alive": "0s",
        "options": {"num_ctx": 2048, "num_predict": 1024, "temperature": 0},
    })
    return {
        "answer": result.get("response", ""),
        "model": MODEL,
        "grounded": False,
        "truncated": result.get("done_reason") == "length",
        "note": "Model-only output. Document retrieval and citations are not implemented yet.",
        "duration_seconds": round(result.get("total_duration", 0) / 1e9, 3),
    }
