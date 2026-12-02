import asyncio

import httpx
from textual.widgets import Button, Static

from cli.project_tui import ProjectWorkspace


def test_approval_then_cancel(tmp_path):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={'tool':'write_file', 'file':1, 'content':'pass\n'})
    async def scenario():
        with httpx.Client(base_url='http://local', transport=httpx.MockTransport(handler)) as client:
            app = ProjectWorkspace(client, tmp_path, ['new.py'], 'Create a file')
            async with app.run_test(size=(100, 30)) as pilot:
                async def waiting():
                    async with asyncio.timeout(4):
                        while app.query_one('#allow', Button).disabled:
                            await pilot.pause(.02)
                await waiting()
                assert not calls
                await pilot.click('#allow')
                await waiting()
                assert 'new.py' in str(app.query_one('#question', Static).content)
                await pilot.press('escape')
                await app.workers.wait_for_complete()
                assert len(calls) == 1 and not (tmp_path / 'new.py').exists()
    asyncio.run(scenario())


def test_explicit_retry_never_replays_a_tool(tmp_path):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200,json={'tool':'finish','report':'done'})
    async def scenario():
        with httpx.Client(base_url='http://local',transport=httpx.MockTransport(handler)) as client:
            app = ProjectWorkspace(client,tmp_path,['new.py'],'test',motion='disabled')
            async with app.run_test(size=(100,30)) as pilot:
                for expected in (0,1):
                    async with asyncio.timeout(4):
                        while app.query_one('#allow',Button).disabled:
                            await pilot.pause(.02)
                    assert len(calls) == expected and not app.query_one('#activity').display
                    app.query_one('#allow',Button).press()
                    await pilot.pause(.05)
                await asyncio.wait_for(app.workers.wait_for_complete(), 4)
                assert app.state_label == 'Completed' and app.steps == 1 and not (tmp_path/'new.py').exists()
    asyncio.run(scenario())
