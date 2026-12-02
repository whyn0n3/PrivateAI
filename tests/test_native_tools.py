import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from server.project import project
from server.queue import GenerationQueue
from shared.project import ProjectTurn, WriteFile


@pytest.mark.parametrize('bad', [False, True])
def test_native_call_contract(bad):
    async def scenario():
        def handler(request):
            body = json.loads(request.content)
            assert body['tool_choice'] == 'required' and len(body['tools']) == 4
            call = {'type':'function', 'function':{'name':'write_file', 'arguments':json.dumps({
                'file': '1' if bad else 1, 'content':'print(42)\n'})}}
            return httpx.Response(200, json={'choices':[{'message':{'tool_calls':[call]}}]})
        async with httpx.AsyncClient(base_url='http://engine', transport=httpx.MockTransport(handler)) as client:
            state = SimpleNamespace(engine=SimpleNamespace(mode='llama.cpp', backend_model='test', client=client),
                                    queue=GenerationQueue())
            request = SimpleNamespace(app=SimpleNamespace(state=state))
            turn = ProjectTurn.model_validate({'goal':'hello', 'files':[{'name':'main.py', 'content':''}], 'results':[]})
            if bad:
                with pytest.raises(HTTPException) as exc:
                    await project(turn, request, {'id':1})
                assert exc.value.status_code == 502
            else:
                assert isinstance(await project(turn, request, {'id':1}), WriteFile)
    asyncio.run(scenario())
