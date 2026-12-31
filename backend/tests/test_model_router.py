import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.core.model_router import ModelRouter


class _FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.post = AsyncMock(side_effect=responses)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class ModelRouterTests(unittest.TestCase):
    def test_ollama_retries_transient_server_error(self):
        request = httpx.Request("POST", "http://localhost:11434/api/chat")
        failure = httpx.Response(500, request=request)
        success = httpx.Response(
            200,
            request=request,
            json={"message": {"content": "recovered"}},
        )
        client = _FakeClient([
            httpx.HTTPStatusError(
                "server error",
                request=request,
                response=failure,
            ),
            success,
        ])

        with (
            patch("app.core.model_router.httpx.AsyncClient", return_value=client),
            patch("app.core.model_router.asyncio.sleep", AsyncMock()),
        ):
            result = asyncio.run(
                ModelRouter()._ollama("prompt", "system")
            )

        self.assertEqual(result, "recovered")
        self.assertEqual(client.post.await_count, 2)
        second_payload = client.post.await_args_list[1].kwargs["json"]
        self.assertLess(
            second_payload["options"]["num_predict"],
            client.post.await_args_list[0].kwargs["json"]["options"]["num_predict"],
        )


if __name__ == "__main__":
    unittest.main()
