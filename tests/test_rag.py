import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app import ingestion, retrieval, store
from app.main import app, validate_answer


class RagTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = patch.object(store,"DATA",Path(self.temp.name))
        self.directory.start()
        store.init()
        for username,team,admin in [("admin","everyone",True),("engineer","engineering",False),("hr","hr",False)]:
            store.create_user(username,"test-password",team,admin)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test")
        self.embedding = patch("app.ingestion.embed",side_effect=lambda texts:[[1.0,0.0] for _ in texts])
        self.embedding.start()

    async def asyncTearDown(self):
        await self.client.aclose()
        self.embedding.stop()
        self.directory.stop()
        self.temp.cleanup()

    async def login(self,username):
        response = await self.client.post("/api/login",json={"username":username,"password":"test-password"})
        self.assertEqual(response.status_code,200)

    async def upload(self,text,teams="everyone",filename="policy.md"):
        response = await self.client.post("/api/documents",data={"teams":teams},files={"file":(filename,text.encode())})
        self.assertEqual(response.status_code,202,response.text)
        return response.json()["id"]

    async def test_permissions_apply_to_search_sources_files_and_uploads(self):
        self.assertEqual((await self.client.get("/api/documents")).status_code,401)
        await self.login("admin")
        identifier = await self.upload("# Salary\nThe salary review is confidential and happens in April.","hr")
        with store.db() as c:
            chunk = c.execute("SELECT id FROM chunks WHERE document_id=?",(identifier,)).fetchone()[0]
        await self.login("engineer")
        self.assertEqual((await self.client.get("/api/documents")).json(),[])
        for path in (f"/api/sources/{chunk}",f"/api/documents/{identifier}/file"):
            self.assertEqual((await self.client.get(path)).status_code,404)
        response = await self.client.post("/api/search",json={"question":"salary review","mode":"keyword","rerank":False})
        self.assertEqual(response.json()["passages"],[])
        response = await self.client.post("/api/documents",files={"file":("x.md",b"text")})
        self.assertEqual(response.status_code,403)
        self.assertEqual((await self.client.post("/api/evaluate",json={})).status_code,403)
        await self.login("hr")
        response = await self.client.post("/api/search",json={"question":"salary review","mode":"keyword","rerank":False})
        self.assertEqual(response.json()["passages"][0]["id"],chunk)

    async def test_hybrid_only_reranks_authorized_candidates(self):
        await self.login("admin")
        await self.upload("# Leave\nEmployees have 18 annual leave days.")
        await self.upload("# Salary\nTop secret salary figures.","hr","secret.md")
        seen=[]
        class Reranker:
            def predict(self,pairs,**kwargs):
                seen.extend(pairs)
                return [5.0]*len(pairs)
        await self.login("engineer")
        with patch("app.retrieval.embed",return_value=[[1.0,0.0]]),patch("app.retrieval.reranker",return_value=Reranker()):
            result = await self.client.post("/api/search",json={"question":"annual leave","mode":"hybrid","rerank":True})
        self.assertEqual(result.status_code,200,result.text)
        self.assertTrue(seen)
        self.assertFalse(any("secret" in pair[1] for pair in seen))
        self.assertEqual(result.json()["passages"][0]["rerank_score"],5.0)

    async def test_access_changes_and_deletion_remove_evidence(self):
        await self.login("admin")
        identifier = await self.upload("# Leave\nAnnual leave is 18 days.")
        with store.db() as c:
            chunk = c.execute("SELECT id FROM chunks WHERE document_id=?",(identifier,)).fetchone()[0]
        response = await self.client.patch(f"/api/documents/{identifier}/access",json={"teams":["hr"]})
        self.assertEqual(response.status_code,200)
        await self.login("engineer")
        self.assertEqual((await self.client.get(f"/api/sources/{chunk}")).status_code,404)
        await self.login("admin")
        self.assertEqual((await self.client.delete(f"/api/documents/{identifier}")).status_code,200)
        with store.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],0)
        self.assertFalse((store.DATA/"sources"/f"{identifier}.md").exists())

    async def test_cited_generation_and_missing_evidence(self):
        await self.login("admin")
        await self.upload("# Leave\nEmployees receive 18 paid annual leave days.")
        await self.login("engineer")
        search = (await self.client.post("/api/search",json={"question":"annual leave","mode":"keyword","rerank":False})).json()
        passage = search["passages"][0]
        generated = {"status":"answered","claims":[{"text":"Employees receive 18 days.","source_id":passage["id"],"quote":"18 paid annual leave days"}]}
        with patch("app.main.ollama_request",new=AsyncMock(return_value={"response":json.dumps(generated)})):
            response = await self.client.post("/api/ask",json={"question":"annual leave","mode":"keyword","rerank":False})
        self.assertEqual(response.json()["status"],"answered")
        self.assertEqual(response.json()["claims"][0]["source"]["id"],passage["id"])
        with patch("app.main.ollama_request",new=AsyncMock()) as model:
            response = await self.client.post("/api/ask",json={"question":"interplanetary relocation","mode":"keyword","rerank":False})
            model.assert_not_called()
        self.assertEqual(response.json()["status"],"no_evidence")

    async def test_logout_expiry_bad_password_and_cross_origin(self):
        self.assertEqual((await self.client.post("/api/login",json={"username":"admin","password":"wrong"})).status_code,401)
        await self.login("engineer")
        with store.db() as c:
            c.execute("UPDATE sessions SET expires=?",(time.time()-1,))
        self.assertEqual((await self.client.get("/api/me")).status_code,401)
        await self.login("engineer")
        await self.client.post("/api/logout")
        self.assertEqual((await self.client.get("/api/me")).status_code,401)
        response=await self.client.post("/api/login",headers={"origin":"https://evil.example"},json={"username":"admin","password":"test-password"})
        self.assertEqual(response.status_code,403)

    async def test_invalid_upload_and_failed_index_retry(self):
        await self.login("admin")
        response=await self.client.post("/api/documents",files={"file":("x.exe",b"bad")})
        self.assertEqual(response.status_code,415)
        response=await self.client.post("/api/documents",files={"file":("x.pdf",b"not a PDF")})
        self.assertEqual(response.status_code,422)
        with patch("app.ingestion.embed",side_effect=RuntimeError("offline")):
            identifier=await self.upload("# Retry\nRetry indexing after an outage.")
        docs=(await self.client.get("/api/documents")).json()
        self.assertEqual(docs[0]["status"],"failed")
        self.assertEqual((await self.client.post(f"/api/documents/{identifier}/reindex")).status_code,202)
        self.assertEqual((await self.client.get("/api/documents")).json()[0]["status"],"ready")


class PureTests(unittest.TestCase):
    def test_provenance_and_overlap(self):
        text="# Policy\n"+" ".join(f"word{i}" for i in range(700))
        chunks=ingestion.parse(text.encode(),"md")
        self.assertGreater(len(chunks),1)
        self.assertEqual(chunks[0]["heading"],"Policy")
        self.assertIn("word250",chunks[0]["text"])
        self.assertIn("word250",chunks[1]["text"])
        self.assertIsNone(chunks[0]["page"])

    def test_fabricated_citations_and_quotes_are_rejected(self):
        passage={"id":"real","text":"Employees receive 18 days of leave."}
        for identifier,quote in [("fake","Employees receive 18 days"),("real","Employees receive 99 days")]:
            answer=validate_answer({"status":"answered","claims":[{"text":"99 days","source_id":identifier,"quote":quote}]},[passage])
            self.assertEqual(answer["status"],"no_evidence")

    def test_multiple_team_memberships(self):
        self.assertTrue(retrieval.allowed({"teams":'["hr"]'},{"admin":0,"team":"engineering,hr"}))
