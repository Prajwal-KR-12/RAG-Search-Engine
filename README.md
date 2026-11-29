# Enterprise Hybrid RAG

A zero-budget local project, built in ten phases. Phase 1 separates model generation from retrieval so we can measure each independently.

## Run (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Keep Ollama running. Open http://127.0.0.1:8000/docs to call GET /health and POST /generate. Example request body:

```json
{"prompt": "Explain retrieval augmented generation in two sentences."}
```

This is a local development API without login. Keep it bound to localhost. Answers currently come from model weights, not your documents.

## Verify and benchmark

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.benchmark
```

The benchmark writes data/generation-benchmark.json. Its wall time includes model loading. It uses a 2048-token context, caps output at 1024 tokens, enables thinking for this installed model, and unloads the model afterward to release memory. Results measure one short prompt, not overall RAG performance.

Optional environment variables: OLLAMA_URL (default http://127.0.0.1:11434), OLLAMA_MODEL (default qwen3:4b).

## Understand the pipeline

Ingestion: document -> parsing -> chunks with page/heading metadata -> embeddings and keyword index.

Search: authenticated user -> authorized chunks -> keyword and vector rankings -> reciprocal rank fusion -> reranking -> evidence -> generated answer -> citation validation.

An embedding model converts text into vectors. The generator writes answers. A reranker scores a question together with each candidate passage. They serve different purposes.

Retrieval can fail even when generation sounds convincing. That is why we will inspect passages and evaluate retrieval before adding grounded answers. A citation must both point to a real source and support the associated claim.

## Phases

1. Foundations, backend setup, local model benchmarks.
2. Sample documents, teams and evaluation questions.
3. Upload, parsing, chunking and source locations.
4. Permission-aware BM25 retrieval.
5. Embeddings and exact vector retrieval.
6. Reciprocal rank fusion and cross-encoder reranking.
7. Evidence-based generation, citations and abstention.
8. Browser interface and source viewing.
9. Reliability and security verification.
10. Held-out evaluation and portfolio documentation.

## Phase 1 learning exercise

Ask the model a question about an invented company policy. Without documents, it cannot know that policy. Compare any confident answer with its lack of evidence. Later, repeat the question after ingestion and inspect which passages support the answer.

Embedding and reranking model selection remains pending a local benchmark; only Qwen is currently installed. No paid services are required. First-time package and model downloads require internet access.

References: https://docs.ollama.com/api and https://www.sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html

## First measured baseline

Qwen3:4b completed the two-sentence benchmark in 32.649 seconds including 7.844 seconds loading, at 17.99 output tokens/second. The reported 442 tokens include thinking; they are not all visible answer tokens. This is one run, not an average. The output was not truncated.

The installed template opens a thinking section unconditionally. Both think=false and /no_think produced planning text instead of a complete answer within 128 tokens. The working baseline uses think=true with a 1024-token output budget. Revisit the model/template before optimizing latency. The model's claim that RAG ensures accuracy is incorrect: retrieval can return irrelevant passages and generation can still misstate evidence.

Verified: three automated checks (blank-prompt rejection, explicit ungrounded output, Ollama connection failure), a real local health request, and real model generation through the benchmark. Embedding/reranking benchmarks are pending before those retrieval components are introduced.
