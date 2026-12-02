"""Parse text PDFs/Markdown, preserving page and heading provenance."""
import io
import json
import re
import uuid

from fastapi import HTTPException
from pypdf import PdfReader

from app import store
from app.retrieval import EMBED_MODEL, embed


def parse(content, kind):
    if kind == "pdf":
        try:
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted:
                raise ValueError("Encrypted PDFs are unsupported")
            if len(reader.pages) > 300:
                raise ValueError("Maximum 300 PDF pages")
            sections = [(i, "", page.extract_text() or "") for i,page in enumerate(reader.pages, 1)]
        except Exception as exc:
            raise HTTPException(422, "Cannot parse PDF. Use an unencrypted, text-based PDF under 300 pages.") from exc
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeError as exc:
            raise HTTPException(422, "Markdown must be UTF-8 text.") from exc
        sections, heading, lines = [], "Document", []
        for line in text.splitlines():
            if re.match(r"^#{1,6}\s+", line):
                if lines:
                    sections.append((None, heading, "\n".join(lines)))
                heading, lines = re.sub(r"^#{1,6}\s+", "", line), [line]
            else:
                lines.append(line)
        if lines:
            sections.append((None, heading, "\n".join(lines)))
    # shortcut: word windows approximate token budgets; use the embedding tokenizer for multilingual corpora.
    chunks = []
    for page,heading,text in sections:
        words = list(re.finditer(r"\S+", text))
        for start in range(0, len(words), 250):
            end = min(start + 300, len(words))
            passage = text[words[start].start():words[end-1].end()]
            if passage.strip():
                chunks.append({"page": page, "heading": heading, "text": passage})
            if end == len(words):
                break
    if not chunks:
        raise HTTPException(422, "No text found. Scanned PDFs need OCR, which this application does not include.")
    if len(chunks) > 2000:
        raise HTTPException(413, "Document exceeds the 2,000 chunk limit.")
    return chunks


def index(document_id):
    with store.db() as c:
        rows = c.execute("SELECT id,text FROM chunks WHERE document_id=? ORDER BY rowid", (document_id,)).fetchall()
        c.execute("UPDATE documents SET status='indexing',error=NULL WHERE id=?", (document_id,))
    try:
        vectors = embed([r["text"] for r in rows])
        with store.db() as c:
            for r,vector in zip(rows,vectors):
                c.execute("UPDATE chunks SET embedding=?,embedding_model=? WHERE id=?",
                          (json.dumps(vector), EMBED_MODEL, r["id"]))
            c.execute("UPDATE documents SET status='ready',error=NULL WHERE id=?", (document_id,))
    except Exception:
        with store.db() as c:
            c.execute("UPDATE documents SET status='failed',error=? WHERE id=?",
                      ("Embedding failed. Check Ollama and retry indexing.", document_id))


def save(content, filename, title, teams):
    kind = filename.rsplit(".", 1)[-1].lower()
    if kind not in ("pdf", "md"):
        raise HTTPException(415, "Upload a .pdf or .md file.")
    chunks = parse(content, kind)
    identifier = uuid.uuid4().hex
    directory = store.DATA / "sources"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{identifier}.{kind}"
    path.write_bytes(content)
    try:
        with store.db() as c:
            c.execute("INSERT INTO documents(id,title,filename,kind,teams,status) VALUES(?,?,?,?,?,?)",
                      (identifier,title,filename,kind,json.dumps(teams),"queued"))
            for chunk in chunks:
                c.execute("INSERT INTO chunks(id,document_id,page,heading,text) VALUES(?,?,?,?,?)",
                          (uuid.uuid4().hex, identifier, chunk["page"], chunk["heading"], chunk["text"]))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return identifier
