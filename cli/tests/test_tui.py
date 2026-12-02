import asyncio
import os
from pathlib import Path

import httpx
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
