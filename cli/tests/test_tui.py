import asyncio
import os
from pathlib import Path

import httpx
from contextlib import nullcontext
from textual.widgets import Input, Markdown

from cli.tui import Workspace


def test_tui_conversation():
    async def scenario():
        def handler(request):
            if request.url.path == '/api/chats':
                return httpx.Response(200, json=[])
            if request.url.path == '/api/status':
                return httpx.Response(200, json={'inference': 'mock', 'queued': 0})
            return httpx.Response(200, headers={'X-Chat-ID': 'demo'}, text=(
                'data: {"choices":[{"delta":{"content":"[Mock Inference] Тест связи."}}]}\n\n'
                'data: [DONE]\n\n'))

        async with httpx.AsyncClient(base_url='http://test', transport=httpx.MockTransport(handler)) as client:
            app = Workspace(client, 'disabled')
            async with app.run_test(size=(100, 30)) as pilot:
                app.query_one(Input).value = 'Проверка рабочего пространства'
                await pilot.press('enter')
                await app.workers.wait_for_complete()
                assert app.chat == 'demo' and len(app.query(Markdown)) == 1
                if 'PRIVATEAI_TUI_PREVIEW' in os.environ:
                    Path(os.environ['PRIVATEAI_TUI_PREVIEW']).write_text(app.export_screenshot(), encoding='utf8')
                await pilot.press('f3', 'ctrl+n')
                assert app.chat is None and app.theme == 'privateai-light'
    asyncio.run(scenario())


def test_english_agent_handoff(monkeypatch):
    import subprocess
    monkeypatch.setenv('PRIVATEAI_LANGUAGE', 'en')
    calls = []
    def launch(argv, *, env):
        calls.append(argv)
        assert env['PRIVATEAI_TOKEN'] == 'test-session' and 'test-session' not in argv
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(subprocess, 'run', launch)
    answers = iter(['Compare figures', ''])
    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    def handler(req):
        return httpx.Response(200, json=[] if req.url.path == '/api/chats' else {'inference':'mock','queued':0})
    async def scenario():
        async with httpx.AsyncClient(base_url='http://local', headers={'Authorization':'Bearer test-session'}, transport=httpx.MockTransport(handler)) as client:
            app = Workspace(client, 'disabled')
            async with app.run_test() as pilot:
                monkeypatch.setattr(app, 'suspend', nullcontext)
                assert app.query_one(Input).placeholder.startswith('Message')
                draft = app.query_one(Input)
                draft.value = '/permissions'
                await pilot.press('enter')
                draft.value = 'unfinished'
                await pilot.press('up')
                assert draft.value == '/permissions'
                await pilot.press('down')
                assert draft.value == 'unfinished'
                await app.command('/agent')
                assert not calls
                await app.command('/agent file with spaces.md')
                assert calls[0][-4:] == ['agent', '--', 'Compare figures', 'file with spaces.md']
    asyncio.run(scenario())


def test_retry_requires_confirmation_and_preserves_export(tmp_path):
    writes = []
    def handler(request):
        if request.url.path == '/api/status':
            return httpx.Response(200, json={'inference':'mock','queued':0})
        if request.method == 'GET':
            return httpx.Response(200, json=[])
        writes.append(request.content)
        if len(writes) == 1:
            return httpx.Response(502)
        return httpx.Response(200, headers={'X-Chat-ID':'test'}, text='data: [DONE]\n\n')
    async def scenario():
        async with httpx.AsyncClient(base_url='http://test', transport=httpx.MockTransport(handler)) as client:
            app = Workspace(client, 'disabled')
            async with app.run_test() as pilot:
                app.query_one(Input).value = 'repeat me'
                document = tmp_path/'note.txt'
                document.write_text('attachment', 'utf8')
                await app.command('/attach ' + str(document)); await pilot.press('escape')
                assert app.document is None and not writes
                await app.command('/attach ' + str(document)); await pilot.press('ctrl+enter')
                assert app.document.text == 'attachment' and not writes
                await pilot.press('enter'); await app.workers.wait_for_complete()
                await app.command('/retry'); await pilot.press('escape')
                assert len(writes) == 1
                await app.command('/retry'); await pilot.press('ctrl+enter'); await app.workers.wait_for_complete()
                assert len(writes) == 2 and app.chat == 'test' and app.failed_prompt is None
                assert writes[0] == writes[1] and b'attachment' in writes[1] and app.document is None
                path = tmp_path/'chat.json'
                await app.command('/export ' + str(path))
                assert path.read_text('utf8') == '[]'
                path.write_text('original', 'utf8')
                await app.command('/export ' + str(path))
                assert path.read_text('utf8') == 'original'
    asyncio.run(scenario())


def test_model_choice_and_code_profile():
    import json
    sent = []
    def handler(request):
        if request.url.path == '/api/chats': return httpx.Response(200,json=[])
        if request.url.path == '/api/status': return httpx.Response(200,json={'inference':'mock','queued':0,'active':0})
        if request.url.path == '/v1/models': return httpx.Response(200,json={'data':[{'id':'privateai-mock'}]})
        sent.append(json.loads(request.content))
        return httpx.Response(200,headers={'x-chat-id':'demo'},text='data: [DONE]\n\n')
    async def scenario():
        async with httpx.AsyncClient(base_url='http://test',transport=httpx.MockTransport(handler)) as client:
            app = Workspace(client,'disabled')
            async with app.run_test(size=(90,28)) as pilot:
                for value in ('/model privateai-mock','/code','Привет'):
                    app.query_one(Input).value = value; await pilot.press('enter')
                await app.workers.wait_for_complete()
                assert sent[0]['model'] == 'privateai-mock' and sent[0]['temperature'] == 0.2
                await pilot.press('ctrl+p'); assert app.screen is not app.screen_stack[0]
    asyncio.run(scenario())


def test_multiline_editor_preserves_line_breaks():
    from textual.widgets import TextArea
    import json
    sent = []
    def handler(request):
        if request.url.path == '/api/chats': return httpx.Response(200,json=[])
        if request.url.path == '/api/status': return httpx.Response(200,json={'inference':'mock','queued':0})
        sent.append(json.loads(request.content)['messages'][0]['content'])
        return httpx.Response(200,headers={'x-chat-id':'test'},text='data: [DONE]\n\n')
    async def check():
        async with httpx.AsyncClient(base_url='http://test',transport=httpx.MockTransport(handler)) as client:
            app = Workspace(client,'disabled')
            async with app.run_test() as pilot:
                app.query_one(Input).value = 'Черновик'
                await pilot.press('f4','escape'); assert app.query_one(Input).value == 'Черновик' and not sent
                await pilot.press('f4'); app.screen.query_one(TextArea).text = 'Раз\nДва'
                await pilot.press('ctrl+enter'); await app.workers.wait_for_complete()
                assert sent == ['Раз\nДва']
    asyncio.run(check())
