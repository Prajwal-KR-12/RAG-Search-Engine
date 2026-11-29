import unittest
from unittest.mock import AsyncMock, patch

import httpx

from fastapi import HTTPException

from app.main import app, ollama_request


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_rejects_blank_prompt(self):
        response = await self.client.post("/generate", json={"prompt": "   "})
        self.assertEqual(response.status_code, 422)

    async def test_generation_is_explicitly_ungrounded(self):
        with patch("app.main.ollama_request", new=AsyncMock(return_value={"response": "Hello"})) as request:
            response = await self.client.post("/generate", json={"prompt": "Hello"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["grounded"])
        self.assertTrue(request.call_args.kwargs["json"]["think"])

    async def test_unavailable_ollama(self):
        with patch("app.main.httpx.AsyncClient.request", side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(HTTPException) as error:
                await ollama_request("GET", "/api/tags")
        self.assertEqual(error.exception.status_code, 503)
