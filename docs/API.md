# API reference

Base URL: `http://127.0.0.1:8001` (use the port supplied to Uvicorn).

Start from the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Interactive Swagger UI: `/docs`. ReDoc: `/redoc`. Machine-readable OpenAPI: `/openapi.json`.

## Authentication

Protected endpoints require the `rag_session` cookie issued by login. Sessions last eight hours. Browser requests to the same origin carry the cookie automatically; command-line clients must preserve cookies. There is no bearer-token authentication or registration endpoint. Create initial accounts with `python -m scripts.seed`; generated passwords are in the ignored local `data/demo-accounts.json` file.

The application is intended for local HTTP development. Cookies are HttpOnly and SameSite=Strict; they are not configured as Secure. Non-read requests with an Origin header from a different origin receive 403. Keep the server bound to localhost.

| Method | Route | Access | Success |
|---|---|---|---|
| GET | `/health` | Public | 200 |
| POST | `/generate` | Public, model-only learning endpoint | 200 |
| POST | `/api/login` | Public | 200 |
| POST | `/api/logout` | Public; clears current session if present | 200 |
| GET | `/api/me` | Signed-in user | 200 |
| GET | `/api/documents` | Signed-in user | 200 |
| POST | `/api/documents` | Administrator | 202 |
| POST | `/api/documents/{identifier}/reindex` | Administrator | 202 |
| PATCH | `/api/documents/{identifier}/access` | Administrator | 200 |
| DELETE | `/api/documents/{identifier}` | Administrator | 200 |
| GET | `/api/documents/{identifier}/file` | Authorized user | 200 |
| GET | `/api/sources/{identifier}` | Authorized user | 200 |
| POST | `/api/search` | Signed-in user | 200 |
| POST | `/api/ask` | Signed-in user | 200 |
| POST | `/api/evaluate` | Administrator | 200 |

`GET /` serves the browser application; `/static/` serves its public assets. Source documents are not static assets.

## Login and logout

`POST /api/login`, JSON:

```json
{"username":"engineer","password":"YOUR_LOCAL_PASSWORD"}
```

Returns `{"username":"engineer","team":"engineering","admin":0}` and sets the session cookie. Username length: 1–80; password length: 1–200. Invalid credentials return 401. The `admin` field is an integer flag. Team memberships may be comma-separated internally.

`GET /api/me` returns the same user fields. `POST /api/logout` takes no body, removes the current session, expires its cookie and returns `{"ok":true}`.

PowerShell example (the password is entered interactively):

```powershell
$baseUrl = 'http://127.0.0.1:8001'
$credential = Get-Credential -UserName engineer -Message 'Enter your local demo password'
$loginBody = @{ username = $credential.UserName; password = $credential.GetNetworkCredential().Password } | ConvertTo-Json
Invoke-RestMethod "$baseUrl/api/login" -Method Post -ContentType 'application/json' -Body $loginBody -SessionVariable ragSession
Invoke-RestMethod "$baseUrl/api/me" -WebSession $ragSession
$loginBody = $null
```

## Upload and organize documents

`POST /api/documents` uses **multipart/form-data**, not JSON:

| Field | Type | Rules |
|---|---|---|
| `file` | File, required | `.pdf` or `.md`, up to 10 MiB |
| `title` | String | Optional; defaults to filename; maximum 200 characters |
| `teams` | String | Comma-separated access groups; default `everyone` |

Allowed groups: `everyone`, `engineering`, `hr`, `finance`. Everyone grants access to all signed-in users; multiple named teams grant access to any matching team. Administrators can access every document.

PDFs must be unencrypted, text-based and no more than 300 pages. Markdown must be UTF-8. Parsing is limited to 2,000 chunks per document. OCR is unsupported.

Example response: `{"id":"DOCUMENT_ID","status":"queued"}`. The upload returns after saving/parsing; embeddings run in an in-process background task. Poll `GET /api/documents` for status:

`queued` → `indexing` → `ready` or `failed`.

Only ready documents participate in retrieval. On process restart interrupted queued/indexing documents become failed. There is no durable external job queue.

`GET /api/documents` returns an array of accessible documents with fields `id`, `title`, `filename`, `kind`, `teams`, `status`, `error`, `created`, and `chunk_count`. **`teams` is currently a JSON-encoded string**, for example `"[\"engineering\"]"`, rather than an array. `error` may be null.

`POST /api/documents/{identifier}/reindex` takes no body and returns `{"status":"queued"}`. It recomputes embeddings for existing chunks; it does not reparse a replacement file. Returns 409 if already queued/indexing.

`PATCH /api/documents/{identifier}/access`, JSON:

```json
{"teams":["engineering","hr"]}
```

Requires 1–4 allowed groups. Returns `{"ok":true}`. Access changes affect subsequent retrieval and source requests.

`DELETE /api/documents/{identifier}` removes the database document, its chunks/vectors and its original file. Returns `{"ok":true}`. This is permanent; there is no restore endpoint. Returns 409 while queued/indexing. Replacement documents are new uploads; version history is not implemented.

## Retrieve source text

`GET /api/documents/{identifier}/file` returns the original PDF (`application/pdf`) or Markdown (`text/plain`) with inline content disposition. PDF viewers can use `#page=2` on the URL to navigate to page 2.

`GET /api/sources/{identifier}` uses a **chunk ID**, not a document ID. Returns:

- `document`: document metadata.
- `selected`: selected chunk, including text, page/heading, model metadata and `embedding:null`.
- `sections`: extracted chunks on the same PDF page or Markdown heading.
- `file_url`: protected URL for the original file.

Pages are one-based; Markdown pages are null. A heading may be empty for PDFs. Missing and unauthorized sources both return 404. Both source routes recheck document access.

## Search without generation

`POST /api/search`, JSON:

```json
{"question":"How many annual leave days do employees receive?","mode":"hybrid","rerank":true}
```

- `question`: 2–1,000 characters, containing a non-whitespace character.
- `mode`: `keyword`, `vector`, or `hybrid` (default).
- `rerank`: boolean, default true.

Returns `passages`, retrieval `seconds`, and `mode`. Empty results are a successful 200 response.

Illustrative response (IDs, scores and timing are placeholders):

```json
{
  "mode":"hybrid",
  "seconds":1.25,
  "passages":[{
    "id":"CHUNK_ID",
    "document_id":"DOCUMENT_ID",
    "title":"Annual leave",
    "text":"Employees receive 18 paid annual leave days per calendar year.",
    "page":null,
    "heading":"Annual leave",
    "keyword_score":2.1,
    "vector_score":0.72,
    "fusion_score":0.032787,
    "rerank_score":5.0,
    "source_url":"/api/sources/CHUNK_ID"
  }]
}
```

Scores are method-specific, not calibrated probabilities. Vector/reranker scores are null when that stage is not run. Permission filtering precedes ranking. The implementation uses BM25, exact cosine similarity, reciprocal rank fusion and optional TinyBERT reranking; it returns up to five passages. Disabling reranking permits baseline inspection without loading the reranker. Vector and hybrid modes require the embedding model; keyword mode does not.

PowerShell, following login above:

```powershell
$queryBody = @{ question = 'How many annual leave days do employees receive?'; mode = 'hybrid'; rerank = $true } | ConvertTo-Json
Invoke-RestMethod "$baseUrl/api/search" -Method Post -ContentType 'application/json' -Body $queryBody -WebSession $ragSession
```

## Generate a cited answer

`POST /api/ask` accepts the same JSON as search. It performs retrieval and calls Qwen with selected evidence. The response includes search fields plus:

| Field | Meaning |
|---|---|
| `status` | `answered`, `partial`, `conflict`, or `no_evidence` |
| `answer` | Validated claim text, or a no-evidence explanation |
| `claims` | Array of `{text, quote, source}`; source uses the passage structure above |
| `generation_seconds` | Ollama generation duration; absent if generation was skipped |
| `truncated` | Whether Ollama reached its output limit; absent if generation was skipped |

No-evidence handling uses empty retrieval, an initial reranker threshold (`RERANK_MIN_SCORE`, default 0), model abstention and citation validation. It is not a calibrated confidence estimate. Missing/invalid cited output produces `no_evidence` with empty claims rather than an HTTP error. Quote membership and source IDs are checked, but semantic support and factual correctness are not guaranteed. Permissions are checked again after generation.

```powershell
Invoke-RestMethod "$baseUrl/api/ask" -Method Post -ContentType 'application/json' -Body $queryBody -WebSession $ragSession
```

## Evaluate retrieval

`POST /api/evaluate`, administrator only, JSON:

```json
{"split":"development","rerank":false}
```

`split` is `development` (default) or `heldout`. `rerank` defaults to false. Run the seed script first. This synchronous endpoint may take minutes. Use the held-out split for final measurement, not iterative tuning.

Returns `split`, `rerank`, `label_status`, and `modes` keyed by keyword/vector/hybrid. Each mode contains `recall_at_5`, `mrr_at_5`, `unauthorized_passages`, `seconds`, and per-question `cases`. Cases include expected-result metrics, returned filenames and timing. Questions without expected sources are excluded from recall/MRR averages; they do not automatically establish correct abstention. Scores assess document-level retrieval, not generated answers. Labels are synthetic drafts requiring human review.

Reports are saved under `data/evaluation-{split}-{baseline|rerank}.json`. Missing evaluation questions return 409.

## Model-only diagnostics

`GET /health`: returns `status`, configured `model`, `model_available`, and installed `models`. A reachable Ollama can return 200 with `model_available:false`; health is not an answer-quality or embedding/reranker readiness test.

`POST /generate`, JSON:

```json
{"prompt":"Explain retrieval augmented generation in two sentences."}
```

Prompt length: 1–4,000 characters, containing a non-whitespace character. Returns `answer`, `model`, `grounded:false`, `truncated`, `note`, and `duration_seconds`. This endpoint does not retrieve documents or enforce employee document permissions because it supplies no company evidence. It remains public for local learning. Use `/api/ask` for cited document answers.

## Error reference

Most application errors use `{"detail":"message"}`. Validation failures use FastAPI's structured `detail` array. Cross-origin write rejection is a plain-text 403 response.

| Status | Typical cause |
|---|---|
| 401 | Missing/expired session or incorrect login credentials |
| 403 | Administrator required or cross-origin write blocked |
| 404 | Missing or inaccessible document/passage |
| 409 | Indexing already active, deletion during indexing, vector/model mismatch, or evaluation dataset missing |
| 413 | Upload or parsed chunk limit exceeded |
| 415 | Unsupported file extension |
| 422 | Invalid JSON fields, access groups, PDF or Markdown content |
| 503 | Ollama/embedding failure or reranker unavailable |
| 504 | Answer-generation request to Ollama timed out |

Model setup: `ollama pull qwen3:4b`, `ollama pull embeddinggemma`, then `python -m scripts.prepare_models` using the project environment. Model downloads need internet; normal reranking uses its local cache. Indexing failures are recorded on the document and recovered through reindexing, rather than retroactively changing the upload's 202 response.
