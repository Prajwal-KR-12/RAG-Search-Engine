# Security implementation and verification report

Review date: 3 December 2026. Scope: current local FastAPI application, ingestion, retrieval, storage, browser code, and existing automated checks. This report records implementation evidence and test results; it is not a penetration-test certificate or a production security approval. No application behavior was changed for this report.

## Assessment

The application has meaningful authentication, document-level authorization and source protection for a local learning environment. The exercised access-control tests passed. It is **not ready for public deployment or sensitive enterprise documents** without additional hardening and verification. Prompt-injection resistance, browser exploit behavior and real-model restricted-data leakage have not been established.

## Trust boundaries and assets

Protected assets: original documents, passage text and vectors, team permissions, passwords and session tokens. Boundaries: browser to FastAPI; authenticated employee to administrator routes; document access to rankers/model context; FastAPI to Ollama; parser to uploaded content; local filesystem/database to processes with OS access. Administrators, configuration and the host operating system are trusted. Anyone able to read the local data directory can bypass application-level controls.

## Implemented controls

| Area | Implementation evidence | Verification status |
|---|---|---|
| Password storage | `app/store.py`: per-user 16-byte random salt, PBKDF2-HMAC-SHA256 with 200,000 iterations, constant-time digest comparison | Code inspection; login/bad-password tests pass. Work factor not independently benchmarked for security |
| Sessions | Random `token_urlsafe(32)` tokens; eight-hour database expiry; HttpOnly, SameSite=Strict cookie; logout deletes session | Bad-password, expiration and logout checks pass |
| Administrative routes | `admin` dependency protects upload, reindex, access updates, delete and evaluation | Employee upload/evaluation denial tested; other routes inspected |
| Retrieval authorization | `retrieval.allowed` selects authorized ready documents before passage ranking; team membership supports multiple teams; administrator override | Restricted keyword search and hybrid reranker input tests pass with mocked models |
| Source authorization | File and passage endpoints check access; unauthorized and absent sources return 404 | Direct unauthorized file/passage requests tested |
| Revocation/deletion | Subsequent source requests recheck access; deletion cascades to chunks and removes original file; ask rechecks documents after generation | Access-change denial and document/chunk/file deletion tested. In-flight races not comprehensively tested |
| SQL handling | User-supplied query values use SQLite parameters | Code inspection; SQL-injection fuzzing not performed |
| Source storage | Original files outside `/static`; generated storage IDs; upload filename normalized | Code inspection; traversal payload suite not performed |
| Upload restrictions | Administrator-only; extension validation; 10 MiB application content read limit; UTF-8 Markdown; PDF parse checks, encrypted/page restrictions; 2,000-chunk limit | Unsupported extension, malformed PDF and indexing recovery tested; size/page limits inspected only |
| Browser rendering | Passage and answer text rendered with `textContent`; no HTML interpretation of document text in current renderer | Code inspection, not browser XSS testing |
| Response headers | CSP on app routes, nosniff, same-origin referrer policy, no-store; docs routes omit CSP for Swagger/ReDoc | Code inspection; browser enforcement not tested |
| Cross-origin writes | Reject explicit foreign Origin on non-read requests | Foreign-origin login rejection tested; no CSRF token implemented |
| Model boundary | Only retrieved authorized candidate text enters the answer context; prompt treats evidence as untrusted | Retrieval-stage test only; real-model injection resistance not verified |
| Citation validation | Validates source IDs and normalized quote membership; rejects invalid cited output | Fabricated IDs/quotes rejected in tests; semantic correctness is outside this check |
| Resource limits | Prompt/question limits, bounded retrieval candidates and output tokens, model timeouts; reranker lock | Code inspection; no load/DoS testing |
| Repository hygiene | `.gitignore` excludes `.env`, `.venv`, `data/`; no current tracked files under `data` or `.env` | `git ls-files data .env` returned no paths. Not a full repository-history secret scan |
| Model acquisition | Normal reranking uses local cached files; download enabled explicitly by setup script | Code inspection; model/dependency supply chain not independently audited |

All passage rows are read by the trusted backend before Python filters them. Authorization protects ranker/model inputs and employee responses; this is not database row-level security or isolation from the backend process.

## Verification executed

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/browser-startup.cjs
git ls-files data .env
```

Results on the review date:

- Python: **12 tests passed**. The expected malformed-PDF parser diagnostic appeared while its rejection test passed.
- Browser-global startup/source-label regression: **passed** in Node's VM harness; this is not a rendered browser security test.
- No tracked `data/` or `.env` paths reported.

Tests use temporary databases and mocked embedding, reranker and generator responses for deterministic behavior. They do not demonstrate real Qwen resistance to malicious instructions, real embedding quality, or zero leakage across all workflows. Existing tests cover: authentication failures, session expiry/logout, foreign-origin rejection, employee upload/evaluation denial, restricted document listing/search/source/file access, authorized HR retrieval, hybrid candidate filtering, access revocation, deletion, invalid uploads, indexing retry, quote/ID validation and missing-evidence handling. Test counts must not be presented as exhaustive security coverage.

## Open findings and hardening work

Priorities below assume possible network exposure; the current intended operating mode remains localhost with synthetic documents.

| Priority | Finding | Impact and required follow-up |
|---|---|---|
| High before exposure | `/generate` is unauthenticated; no login/model-request throttling or quotas | Unauthorized compute consumption and password guessing are not adequately controlled. Require authentication where appropriate, apply rate/concurrency limits and test them |
| High before sensitive use | Data and sources lack application-level encryption; demo password file and sessions are plaintext local assets | OS access or backup compromise exposes content and credentials/tokens. Remove demo password artifacts from deployment, apply appropriate OS/storage protection and define key/backup management |
| High verification gap | Prompt injection and claim support are not established | A real quote can accompany an unsupported claim. Add adversarial real-model tests, human claim-support review and calibrated abstention. Do not call the prompt an injection-proof boundary |
| Medium | Local HTTP cookie lacks Secure flag; no production TLS configuration | Do not expose current configuration remotely. Add HTTPS deployment configuration and Secure cookies before network deployment |
| Medium | Origin check is partial CSRF protection; requests without Origin are accepted; no trusted-host policy | SameSite helps, but full browser/host/proxy threat behavior is untested. Define trusted hosts, proxy behavior and appropriate CSRF protections; verify in a browser |
| Medium | No login lockout, MFA, password reset, account provisioning UI or complete account revocation workflow | Current seeded accounts suit demos. Define identity lifecycle or integrate an identity provider for enterprise deployment |
| Medium | Session tokens stored directly in SQLite | Database readers can reuse active tokens. Consider token hashing at rest and comprehensive session revocation |
| Medium | Multipart parsing precedes endpoint's file-content read limit; PDF processing is not sandboxed | Application file-size limits do not constitute a full request/parser resource boundary. Enforce server/proxy body limits and parser execution budgets; test hostile PDFs and resource exhaustion |
| Medium | Source PDFs are served inline | Embedded PDF links/actions and viewer behavior are untested. Evaluate attachment delivery or isolated source-viewing policy before accepting hostile PDFs |
| Medium | In-flight authorization races | Ask rechecks access after generation, but revocation cannot retract text already sent to Ollama. Search/file responses can race with access changes. Define consistency requirements and add deterministic concurrent tests |
| Medium | Deletion is not atomic across database and filesystem | A filesystem failure after database deletion can leave an orphan source; secure erasure is not guaranteed. Add cleanup/reconciliation and retention rules |
| Medium | No security audit trail or dependency vulnerability report | Administrative access changes/deletions lack a dedicated audit log. Update the stale dependency lock, perform an advisory scan, and record provenance/results |
| Low / usability | Swagger/ReDoc are public and have a relaxed CSP; no explicit cookie auth scheme in OpenAPI | Consider restricting diagnostic docs in deployment and documenting cookie auth in the schema |

## Remaining security verification

1. Exercise every administrative endpoint as unauthenticated and ordinary users; test forged IDs and team changes.
2. Assert no forbidden passage reaches the generator, including concurrent access revocation and deletion.
3. Run real-model injection, unsupported-answer, conflict and restricted-document cases; review claims and sources manually.
4. Test browser XSS/CSRF behavior and raw PDF delivery, including mobile/browser variants. Prior browser automation was unavailable/not approved.
5. Exercise file-size, page-count, malformed/encrypted PDF, encoding and path-traversal boundaries in isolated fixtures.
6. Test upload/generation concurrency, rate limits once implemented, and interruption/recovery behavior.
7. Scan dependencies and repository history for advisories/secrets without printing credentials.

## Operating recommendation

Use synthetic documents and bind Uvicorn to `127.0.0.1`. Keep Ollama local and protect the data directory with OS permissions. Do not treat a passing test suite or valid citation as proof of confidential-data safety or factual accuracy. Resolve deployment findings and complete the missing checks before making an enterprise-security claim.
