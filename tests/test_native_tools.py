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
            assert json.loads(body['messages'][1]['content'])['files'][0]['index'] == 1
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


def test_remaining_grant_schema():
    from server.computer import decide
    from shared.computer import DecideTurn
    async def scenario():
        def handler(request):
            body=json.loads(request.content)
            select=next(t['function'] for t in body['tools'] if t['function']['name']=='select')
            assert select['parameters']['properties']['grant']['enum']==[1]
            assert json.loads(body['messages'][1]['content'])['remaining']==[1]
            call={'type':'function','function':{'name':'select','arguments':'{"grant":2}'}}
            return httpx.Response(200,json={'choices':[{'message':{'tool_calls':[call]}}]})
        async with httpx.AsyncClient(base_url='http://engine',transport=httpx.MockTransport(handler)) as client:
            state=SimpleNamespace(engine=SimpleNamespace(mode='llama.cpp',backend_model='chat',client=client),queue=GenerationQueue())
            turn=DecideTurn(goal='fill then apply',grants=[{'kind':'Button','name':'Apply','instruction':'commit'},{'kind':'Edit','name':'Input','instruction':'fill'}],verified_order=[2])
            with pytest.raises(HTTPException) as error: await decide(turn,SimpleNamespace(app=SimpleNamespace(state=state)),{'id':1})
            assert error.value.status_code==502
    asyncio.run(scenario())


@pytest.mark.parametrize('verified,tool,valid', [(False,'fill',True),(False,'invoke',False),(True,'fill',False),(True,'finish',True)])
def test_selected_control_contract(verified, tool, valid):
    from shared.computer import ComputerTurn
    from server.computer import computer
    async def scenario():
        def handler(request):
            body = json.loads(request.content)
            assert [t['function']['name'] for t in body['tools']] == (['finish'] if verified else ['fill','finish'])
            arguments = {'fill':{'text':'Demo'}, 'invoke':{}, 'finish':{'report':'OK'}}[tool]
            call = {'type':'function','function':{'name':tool,'arguments':json.dumps(arguments)}}
            return httpx.Response(200,json={'choices':[{'message':{'tool_calls':[call]}}]})
        async with httpx.AsyncClient(base_url='http://engine',transport=httpx.MockTransport(handler)) as client:
            state = SimpleNamespace(engine=SimpleNamespace(mode='llama.cpp',backend_model='test',client=client),queue=GenerationQueue())
            turn = ComputerTurn.model_validate({'goal':'Test','target':{'kind':'Edit','name':'Input'},'verified':verified})
            request = SimpleNamespace(app=SimpleNamespace(state=state))
            if valid: assert (await computer(turn, request, {'id':1})).tool == tool
            else:
                with pytest.raises(HTTPException) as error: await computer(turn, request, {'id':1})
                assert error.value.status_code == 502
    asyncio.run(scenario())
