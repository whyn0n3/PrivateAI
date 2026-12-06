import asyncio
import json
import math
import os
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

import httpx


class InferenceError(Exception):
    """Backend response cannot be used; never expose prompts in errors."""


class ContextTooLong(Exception):
    """The prompt and reserved output cannot fit in one slot."""


class Inference:
    def __init__(self):
        self.mode = os.getenv('PRIVATEAI_INFERENCE')
        self.backend_model = os.getenv('PRIVATEAI_MODEL', '')
        self.efforts = ('off', 'low', 'high', 'xhigh') if self.mode == 'llama.cpp' and os.getenv('PRIVATEAI_QWEN4_REASONING') == '1' else ()
        self.client: httpx.AsyncClient | None = None
        if self.mode == 'mock' and os.getenv('PRIVATEAI_ENV') == 'development':
            self.model = 'privateai-mock'
        elif self.mode == 'llama.cpp' and self.backend_model:
            self.model = os.getenv('PRIVATEAI_MODEL_ID') or 'privateai-chat'
            self.context_size = int(os.getenv('PRIVATEAI_CONTEXT', '4096'))
            if self.context_size < 1:
                raise RuntimeError('PRIVATEAI_CONTEXT должен совпадать с размером контекста слота')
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

    async def residency(self) -> str:
        if self.client is None:
            return 'mock'
        try:
            response = await self.client.get('/props', timeout=3)
            response.raise_for_status()
            sleeping = response.json()['is_sleeping']
            if type(sleeping) is bool:
                return 'sleeping' if sleeping else 'loaded'
        except (httpx.HTTPError, TypeError, KeyError, ValueError):
            pass
        return 'unknown'

    async def fit_chat(self, messages: list[dict], max_tokens: int, continuation: bool, **options) -> list[dict]:
        if self.client is None:
            return messages
        # Only historical turns may be discarded. Preserve initial system instructions.
        prefix = 0
        while prefix < len(messages) and messages[prefix]['role'] == 'system':
            prefix += 1
        starts = [prefix]
        if continuation:
            starts.extend(i for i in range(prefix + 1, len(messages)) if messages[i]['role'] == 'user')
            if messages[prefix]['role'] == 'assistant':
                starts.pop(0)
        # At most 32 input messages; usually the first candidate already fits.
        try:
            # Token counting can be the first task to wake an idle GGUF.
            async with asyncio.timeout(120):
                for start in starts:
                    candidate = messages[:prefix] + messages[start:]
                    response = await self.client.post('/v1/chat/completions/input_tokens',
                        json={'model': self.backend_model, 'messages': candidate, **options})
                    response.raise_for_status()
                    count = response.json()['input_tokens']
                    if type(count) is not int or count < 1:
                        raise InferenceError()
                    if count + max_tokens <= self.context_size:
                        return candidate
        except (httpx.HTTPError, KeyError, ValueError, TypeError, TimeoutError) as exc:
            raise InferenceError() from exc
        raise ContextTooLong()

    async def fragments(self, messages: list[dict], temperature: float, max_tokens: int, *, timings=None, include_reasoning=False, **options) -> AsyncIterator[str | dict[str, str]]:
        if self.client is None:
            for text in ('[Mock Inference] ', 'Получено: ', messages[-1]['content']):
                yield text
            return
        payload = {'model': self.backend_model, 'messages': messages, 'stream': True,
                   'temperature': temperature, 'max_tokens': max_tokens, **options}
        try:
            async with asyncio.timeout(180), self.client.stream('POST', '/v1/chat/completions', json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line == 'data: [DONE]':
                        return
                    if line.startswith('data: '):
                        chunk = json.loads(line[6:])
                        if timings is not None and isinstance(chunk.get('timings'), dict):
                            speed = chunk['timings'].get('predicted_per_second')
                            if type(speed) in (int, float) and math.isfinite(speed) and speed > 0:
                                timings['tokens_per_second'] = round(speed, 3)
                        delta = chunk['choices'][0]['delta']
                        reasoning = delta.get('reasoning_content')
                        if include_reasoning and reasoning:
                            if not isinstance(reasoning, str):
                                raise InferenceError()
                            yield {'reasoning_content': reasoning}
                        text = delta.get('content')
                        if text is not None:
                            if not isinstance(text, str):
                                raise InferenceError()
                            yield text
        except (httpx.HTTPError, TimeoutError, ValueError, IndexError, KeyError, TypeError) as exc:
            raise InferenceError() from exc
        raise InferenceError()
