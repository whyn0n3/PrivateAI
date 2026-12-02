import asyncio
import secrets

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from server.app import app
from server.queue import GenerationQueue
from server.store import database, passwords


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('PRIVATEAI_DB', str(tmp_path / 'test.sqlite3'))
    monkeypatch.setenv('PRIVATEAI_ENV', 'development')
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'mock')
    with TestClient(app) as c:
        yield c


def test_two_devices_and_isolation(client):
    pw = secrets.token_urlsafe(16)
    with database() as db:
        db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,1)', ('root', passwords.hash(pw)))

    def login(name):
        r = client.post('/api/auth/login', json={'name': name, 'password': pw})
        assert r.status_code == 200
        return {'Authorization': 'Bearer ' + r.json()['access_token']}

    root = login('root')
    invite = client.post('/api/admin/invites', headers=root).json()['invite']
    credentials = {'name': 'reader', 'password': pw, 'invite': invite}
    assert client.post('/api/auth/register', json=credentials).status_code == 201
    assert client.post('/api/auth/register', json=credentials).status_code == 403
    first, second = login('reader'), login('reader')
    assert client.post('/api/admin/invites', headers=first).status_code == 403
    body = {'messages': [{'role': 'user', 'content': 'Привет'}]}
    result = client.post('/v1/chat/completions', json=body, headers=first).json()
    chat = result['chat_id']
    assert '[Mock Inference]' in result['choices'][0]['message']['content']
    body.update(chat_id=chat, stream=True)
    r = client.post('/v1/chat/completions', json=body, headers=second)
    assert r.headers['x-chat-id'] == chat and r.text.endswith('data: [DONE]\n\n')
    path = '/api/chats/' + chat
    assert len(client.get(path, headers=first).json()) == 4
    assert client.get('/api/chats', headers=root).json() == []
    assert client.get(path, headers=root).status_code == 404
    assert client.delete(path, headers=root).status_code == 404
    assert client.post('/v1/chat/completions', json=body, headers=root).status_code == 404
    assert client.post('/api/auth/logout', headers=first).status_code == 200
    assert client.get(path, headers=first).status_code == 401
    assert client.delete(path, headers=second).status_code == 200
    assert client.get(path, headers=second).status_code == 404


def test_mock_rejected_in_production(monkeypatch):
    monkeypatch.setenv('PRIVATEAI_ENV', 'production')
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'mock')
    with pytest.raises(RuntimeError), TestClient(app):
        pass


def test_invalid_input_is_bounded_and_private(client):
    invalid = 'too-short'
    r = client.post('/api/auth/login', json={'name': 'test', 'password': invalid})
    assert r.status_code == 422 and invalid not in r.text
    r = client.post('/api/auth/login', content=(b'a' * 65536 for _ in range(5)))
    assert r.status_code == 413


def test_queue_cleanup_and_limits():
    class Request:
        async def is_disconnected(self):
            return False

    async def scenario():
        q = GenerationQueue(capacity=2, per_user=1)
        request = Request()
        served = []

        async def work(user):
            async with q.slot(user, request):
                served.append(user)

        async with q.slot(1, request):
            with pytest.raises(HTTPException) as rejected:
                await work(1)
            assert rejected.value.status_code == 429
            a, b = asyncio.create_task(work(2)), asyncio.create_task(work(3))
            await asyncio.sleep(0)
            assert q.positions(3) == [2]
            with pytest.raises(HTTPException):
                await work(4)
            a.cancel()
            with pytest.raises(asyncio.CancelledError):
                await a
            assert q.positions(3) == [1]
        await b
        assert served == [3] and not q.users and q.active is None

    asyncio.run(scenario())
