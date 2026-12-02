import asyncio
import json
import os
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

import httpx


class InferenceError(Exception):
    """Backend response cannot be used; never expose prompts in errors."""


class Inference:
    def __init__(self):
        self.mode = os.getenv('PRIVATEAI_INFERENCE')
        self.backend_model = os.getenv('PRIVATEAI_MODEL', '')
        self.client: httpx.AsyncClient | None = None
        if self.mode == 'mock' and os.getenv('PRIVATEAI_ENV') == 'development':
            self.model = 'privateai-mock'
        elif self.mode == 'llama.cpp' and self.backend_model:
            self.model = 'privateai-chat'
            url = os.getenv('PRIVATEAI_ENGINE_URL', 'http://127.0.0.1:8080')
            parsed = urlsplit(url)
            if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                raise RuntimeError('Некорректный PRIVATEAI_ENGINE_URL')
            self.client = httpx.AsyncClient(base_url=url, timeout=120, trust_env=False)
        else:
            raise RuntimeError('Укажите development/mock либо llama.cpp с PRIVATEAI_MODEL')

    async def ready(self) -> bool:
        if self.client is None:
            return True
        try:
            result = await self.client.get('/v1/models', timeout=3)
            result.raise_for_status()
            return any(m['id'] == self.backend_model for m in result.json()['data'])
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return False

    async def fragments(self, messages: list[dict], temperature: float, max_tokens: int) -> AsyncIterator[str]:
        if self.client is None:
            for text in ('[Mock Inference] ', 'Получено: ', messages[-1]['content']):
                yield text
            return
        payload = {'model': self.backend_model, 'messages': messages, 'stream': True,
                   'temperature': temperature, 'max_tokens': max_tokens}
        try:
            async with asyncio.timeout(180), self.client.stream('POST', '/v1/chat/completions', json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line == 'data: [DONE]':
                        return
                    if line.startswith('data: '):
                        chunk = json.loads(line[6:])
                        text = chunk['choices'][0]['delta'].get('content')
                        if text is not None:
                            if not isinstance(text, str):
                                raise InferenceError()
                            yield text
        except (httpx.HTTPError, TimeoutError, ValueError, IndexError, KeyError, TypeError) as exc:
            raise InferenceError() from exc
        raise InferenceError()
