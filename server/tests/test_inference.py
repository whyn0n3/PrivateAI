import asyncio
import json

import httpx
import pytest

from server.inference import Inference, InferenceError


def test_llama_contract_and_truncation(monkeypatch):
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'llama.cpp')
    monkeypatch.setenv('PRIVATEAI_MODEL', 'test-backend')

    async def scenario():
        engine = Inference()
        await engine.client.aclose()
        terminated = False

        def handler(request):
            if request.url.path == '/v1/models':
                return httpx.Response(200, json={'data': [{'id': 'test-backend'}]})
            body = json.loads(request.content)
            assert body['model'] == 'test-backend' and body['temperature'] == 0.4
            chunk = json.dumps({'choices': [{'delta': {'content': 'Тест'}}]})
            return httpx.Response(200, text='data: ' + chunk + '\n\n' + ('data: [DONE]\n\n' if terminated else ''))

        async with httpx.AsyncClient(base_url='http://test', transport=httpx.MockTransport(handler)) as client:
            engine.client = client
            assert await engine.ready()
            async def read():
                return [text async for text in engine.fragments([{'role': 'user', 'content': 'проверка'}], 0.4, 32)]
            with pytest.raises(InferenceError):
                await read()
            terminated = True
            assert await read() == ['Тест']

    asyncio.run(scenario())


@pytest.mark.parametrize('body,state', [({'is_sleeping': True}, 'sleeping'), ({'is_sleeping': False}, 'loaded'), ({}, 'unknown')])
def test_read_residency_without_waking(monkeypatch, body, state):
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'llama.cpp')
    monkeypatch.setenv('PRIVATEAI_MODEL', 'chat')
    def handler(request):
        assert request.method == 'GET' and request.url.path == '/props'
        return httpx.Response(200, json=body)
    async def scenario():
        engine = Inference()
        await engine.client.aclose()
        async with httpx.AsyncClient(base_url='http://engine', transport=httpx.MockTransport(handler)) as client:
            engine.client = client
            assert await engine.residency() == state
    asyncio.run(scenario())
