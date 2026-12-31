import httpx
import asyncio
from app.config import settings


class ModelRouter:
    async def generate(
        self,
        prompt: str,
        provider: str = "auto",
        system: str = "",
        json_mode: bool = False
    ):
        choice = provider or settings.default_provider
        if choice == "auto":
            # Hybrid mode: prefer Cloud when configured, fall back to Local on provider failure.
            # For confidential workloads, explicitly choose provider="local".
            if settings.openai_api_key:
                try:
                    return await self._openai(prompt, system, json_mode), "cloud"
                except Exception:
                    return await self._ollama(prompt, system, json_mode), "local_fallback"
            return await self._ollama(prompt, system, json_mode), "local"
        if choice == "cloud":
            if not settings.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is missing; choose local or configure the key.")
            return await self._openai(prompt, system, json_mode), "cloud"
        if choice == "local":
            return await self._ollama(prompt, system, json_mode), "local"
        raise ValueError("provider must be auto, local, or cloud")

    async def _ollama(self, prompt, system, json_mode=False):
        timeout = httpx.Timeout(
            settings.ollama_timeout_seconds,
            connect=10.0
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            last_error = None
            for attempt in range(3):
                payload = {
                    "model": settings.ollama_model,
                    "stream": False,
                    "keep_alive": settings.ollama_keep_alive,
                    "options": {
                        "num_predict": max(
                            600,
                            int(settings.ollama_num_predict)
                            - (attempt * 400),
                        ),
                        "num_ctx": settings.ollama_num_ctx
                    },
                    "messages": (
                        [{"role": "system", "content": system}] if system else []
                    ) + [{"role": "user", "content": prompt}]
                }
                if json_mode:
                    payload["format"] = "json"
                try:
                    response = await client.post(
                        f"{settings.ollama_base_url}/api/chat",
                        json=payload
                    )
                    response.raise_for_status()
                    return response.json()["message"]["content"]
                except httpx.HTTPStatusError as exc:
                    last_error = exc
                    status = exc.response.status_code
                    if status != 429 and status < 500:
                        raise
                except (httpx.ConnectError, httpx.TimeoutException) as exc:
                    last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.5 * (attempt + 1))
            raise last_error

    async def _openai(self, prompt, system, json_mode=False):
        payload = {
            "model": settings.openai_model,
            "messages": (
                [{"role": "system", "content": system}] if system else []
            ) + [{"role": "user", "content": prompt}]
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json=payload
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
