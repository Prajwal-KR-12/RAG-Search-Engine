# Enterprise Hybrid RAG

Security: [Implementation and verification report](docs/SECURITY.md).

API documentation: [Endpoint reference and examples](docs/API.md). Interactive API: `/docs`; OpenAPI schema: `/openapi.json`.

A zero-budget local hybrid RAG application with document ingestion, permission-aware search, passage inspection and cited answers. Full live evaluation and browser verification remain pending.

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

Open http://127.0.0.1:8000 for the application. Sign in using the accounts generated locally by `python -m scripts.seed` in `data/demo-accounts.json`. Document search and cited answers require login; `/generate` remains a public model-only diagnostic endpoint. Keep this development server bound to localhost.

## Verify and benchmark

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.benchmark
```

The benchmark writes data/generation-benchmark.json. Its wall time includes model loading. It uses a 2048-token context, caps output at 1024 tokens, enables thinking for this installed model, and unloads the model afterward to release memory. Results measure one short prompt, not overall RAG performance.

Optional environment variables: OLLAMA_URL (default http://127.0.0.1:11434), OLLAMA_MODEL (default qwen3:4b).

## RAG architecture

```mermaid
flowchart TB
    UI["Browser interface: HTML, CSS, JavaScript"]
    API["FastAPI backend: authentication, permissions and endpoints"]
    Ingest["Ingestion: PDF/Markdown parsing and chunking"]
    Search["Retrieval: authorized passages, BM25, vectors and rank fusion"]
    Rerank["TinyBERT reranker: Python CPU"]
    Answer["Answer orchestration and citation validation"]
    DB[("SQLite: users, sessions, documents, chunks and vectors")]
    Files[("Local original files: data/sources")]
    subgraph Ollama["Ollama local service: port 11434"]
        Embedding["EmbeddingGemma: text to 768-dimensional vectors"]
        Qwen["Qwen3:4b: evidence-based generation"]
    end
    UI <-->|"HTTP and session cookie"| API
    API --> Ingest
    API --> Search
    API --> Answer
    API <-->|"Users and access rules"| DB
    Ingest --> Files
    Ingest <-->|"Passage embeddings"| Embedding
    Ingest --> DB
    DB -->|"Candidate passages and vectors"| Search
    Search <-->|"Question embedding"| Embedding
    Search --> Rerank
    Rerank -->|"Ranked evidence"| Answer
    Answer <-->|"Question, evidence and structured claims"| Qwen
    Answer -->|"Cited answer or no-evidence response"| API
    API <-->|"Permission-checked source access"| Files
```

EmbeddingGemma and Qwen run through Ollama. TinyBERT runs separately inside Python. Original documents are outside the public static directory; source requests require authorization. SQLite stores vectors directly, and semantic search uses exact cosine comparisons rather than a dedicated vector database.

## Pipeline workflows

### Document upload and indexing

```mermaid
flowchart TD
    Upload["Administrator uploads PDF or Markdown"] --> Auth["Validate session and administrator role"]
    Auth --> Validate["Validate access groups, file type and content size"]
    Validate --> Parse["Extract PDF page text or Markdown headings"]
    Parse --> Chunk["Create 300-word windows with 50-word overlap"]
    Chunk --> Save["Save original file, chunks and source locations"]
    Save --> Queue["Return HTTP 202: queued"]
    Queue --> Index["Background task: status indexing"]
    Index --> Embed["EmbeddingGemma embeds passage batches"]
    Embed --> Ready["Store vectors and model name: status ready"]
    Index -.->|"Embedding failure"| Failed["Status failed: administrator can retry indexing"]
```

Chunk windows approximate token budgets. PDF page and Markdown heading boundaries are preserved. Only ready documents enter retrieval. BM25 is built from authorized chunk text during each search; there is no persistent keyword index. Background indexing runs in the application process, not a durable external queue.

### Question retrieval and cited answering

```mermaid
flowchart TD
    Question["Employee submits a question"] --> Session["Resolve session to user and team memberships"]
    Session --> Access["Select authorized, ready documents and their chunks"]
    Access --> BM25["BM25 keyword ranking: up to 20 passages"]
    Access --> Vector["Embed question and compare authorized vectors: up to 20 passages"]
    BM25 --> Fusion["Hybrid mode: reciprocal rank fusion"]
    Vector --> Fusion
    Fusion --> Candidates["Keep up to 30 candidates"]
    Candidates --> Rank["Optional TinyBERT reranking"]
    Rank --> Evidence["Select up to 5 passages"]
    Evidence --> Inspect["Search endpoint: display ranked evidence"]
    Evidence --> Gate{"Evidence available and above threshold?"}
    Gate -->|"No"| Abstain["Return no_evidence"]
    Gate -->|"Yes"| Prompt["Question plus evidence and answer instructions"]
    Prompt --> Generate["Qwen generates structured claims, quotes and source IDs"]
    Generate --> Check["Validate source IDs and quote membership"]
    Check --> Recheck["Recheck document access after generation"]
    Recheck --> Display["Display cited answer or no-evidence explanation"]
    Display --> Source["Open citation: recheck access and show source passage/original"]
```

Keyword-only and vector-only modes use their respective ranking without two-list fusion. Reranking is optional. The no-answer score threshold applies only when reranking is enabled and remains an initial heuristic. Valid cited output can have `answered`, `partial` or `conflict` status; invalid output yields `no_evidence`.

A citation check confirms that a source ID was supplied and a quote occurs in that passage. It does **not** prove that the claim correctly interprets the quote. Policy freshness is not automatically enforced. Access revoked after evidence has already reached Ollama cannot retract that evidence.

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

The selected models are Qwen3:4b for generation, EmbeddingGemma for embeddings and TinyBERT for reranking. No paid services are required. First-time package and model downloads require internet access.

References: https://docs.ollama.com/api and https://www.sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html

## First measured baseline

Qwen3:4b completed the two-sentence benchmark in 32.649 seconds including 7.844 seconds loading, at 17.99 output tokens/second. The reported 442 tokens include thinking; they are not all visible answer tokens. This is one run, not an average. The output was not truncated.

The installed template opens a thinking section unconditionally. Both think=false and /no_think produced planning text instead of a complete answer within 128 tokens. The working baseline uses think=true with a 1024-token output budget. Revisit the model/template before optimizing latency. The model's claim that RAG ensures accuracy is incorrect: retrieval can return irrelevant passages and generation can still misstate evidence.

The original Phase 1 checks verified model connectivity and generation. Subsequent verification passed 12 Python tests and a browser-global startup regression check, and exercised real embedding/reranker inference. These checks do not establish complete live RAG quality or production security; see the security report for scope and remaining work.
