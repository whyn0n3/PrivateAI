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
    assert float(r.headers['x-queue-wait-ms']) >= 0 and result['queue_wait_ms'] >= 0
    path = '/api/chats/' + chat
    assert client.patch(path,headers=root,json={'title':'чужой'}).status_code == 404
    assert client.patch(path,headers=first,json={'title':'   '}).status_code == 422
    assert client.patch(path,headers=first,json={'title':' Новый заголовок '}).status_code == 200
    assert client.get('/api/chats',headers=second).json()[0]['title']=='Новый заголовок'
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


def test_error_log_redacts_paths_and_payloads(client):
    password = secrets.token_urlsafe()
    with database() as db:
        db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,1)', ('root', passwords.hash(password)))
    secret = secrets.token_hex(20)
    assert client.get('/api/admin/errors').status_code == 401
    assert client.get('/' + secret).status_code == 404
    assert client.post('/api/auth/login', json={'password': secret}).status_code == 422
    auth = client.post('/api/auth/login', json={'name': 'root', 'password': password}).json()
    client.headers['Authorization'] = 'Bearer ' + auth['access_token']
    assert client.get('/api/chats/' + secret + '?token=' + secret).status_code == 404
    result = client.get('/api/admin/errors').raise_for_status()
    assert secret not in result.text and auth['access_token'] not in result.text
    assert result.json()['errors'][0]['route'] == '/api/chats/{chat}'


def test_backup_receipt_is_admin_only(client):
    from server.backup_status import record
    password = secrets.token_urlsafe()
    with database() as db:
        db.executemany('INSERT INTO users(name,password,admin) VALUES(?,?,?)',
                       [('owner', passwords.hash(password), 1), ('reader', passwords.hash(password), 0)])
    assert client.get('/api/admin/backup').status_code == 401
    for name, expected in [('reader',403), ('owner',200)]:
        access = client.post('/api/auth/login', json={'name':name,'password':password}).raise_for_status().json()
        client.headers['Authorization'] = 'Bearer '+access['access_token']
        assert client.get('/api/admin/backup').status_code == expected
        created = client.post('/api/admin/users', json={'name':'new-account','password':password})
        assert created.status_code == (201 if name == 'owner' else 403)
    assert client.get('/api/admin/backup').json() == {'latest':None}
    record('sqlite', 4096)
    row = client.get('/api/admin/backup').json()['latest']
    assert set(row) == {'backend','size','completed_at'} and row['size'] == 4096


def test_stream_failure_keeps_http_status_without_logging_content(client, monkeypatch):
    from server.inference import InferenceError
    password = secrets.token_urlsafe()
    with database() as db:
        db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,1)', ('owner', passwords.hash(password)))
    auth = client.post('/api/auth/login', json={'name':'owner','password':password}).json()
    client.headers['Authorization'] = 'Bearer '+auth['access_token']
    async def interrupted(*args, **kwargs):
        yield 'private partial output'
        raise InferenceError()
    monkeypatch.setattr(app.state.engine, 'fragments', interrupted)
    reply = client.post('/v1/chat/completions', json={'messages':[{'role':'user','content':'private input'}],'stream':True})
    assert reply.status_code == 200 and 'Generation interrupted' in reply.text and '[DONE]' not in reply.text
    events = client.get('/api/admin/errors').json()['errors']
    assert events[0]['kind'] == 'sse' and events[0]['status'] == 200 and 'private' not in str(events)
    assert not client.get('/api/chats').json()


def test_model_maintenance_refuses_new_work(client):
    password = secrets.token_urlsafe()
    with database() as db:
        db.executemany('INSERT INTO users(name,password,admin) VALUES(?,?,?)',
                       [(name,passwords.hash(password),role) for name,role in [('reader',0),('owner',1)]])
    endpoint = '/api/admin/model/admission'
    change = {'model':'privateai-mock', 'accepting':False}
    for name, status in [('reader',403),('owner',200)]:
        access = client.post('/api/auth/login',json={'name':name,'password':password}).json()
        client.headers['Authorization'] = 'Bearer '+access['access_token']
        assert client.put(endpoint,json=change).status_code == status
    body = {'messages':[{'role':'user','content':'test'}]}
    for stream in (True,False):
        assert client.post('/v1/chat/completions',json={**body,'stream':stream}).status_code == 503
    assert client.put(endpoint,json={**change,'model':'stale','accepting':True}).status_code == 409
    assert not client.get('/api/chats').json()
    client.put(endpoint,json={**change,'accepting':True}).raise_for_status()
    client.post('/v1/chat/completions',json=body).raise_for_status()


def test_chat_token_budget_before_sse(client, monkeypatch):
    import httpx
    import json
    from server.store import digest

    token = secrets.token_urlsafe()
    with database() as db:
        db.execute("INSERT INTO users(id,name,password) VALUES(1,'demo','unused')")
        db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+60)', (digest(token),))
    client.headers['Authorization'] = 'Bearer ' + token
    engine = app.state.engine
    unsupported = {'messages': [{'role': 'user', 'content': 'test'}], 'reasoning_effort': 'xhigh'}
    assert client.post('/v1/chat/completions', json=unsupported).status_code == 422
    prompts = []
    def backend(request):
        messages = json.loads(request.content)['messages']
        if request.url.path.endswith('/input_tokens'):
            return httpx.Response(200, json={'input_tokens': sum(len(m['content']) + 1 for m in messages)})
        prompts.append(messages)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(engine, 'client', httpx.AsyncClient(base_url='http://engine', transport=httpx.MockTransport(backend)))
    monkeypatch.setattr(engine, 'context_size', 9, raising=False)
    body = {'messages': [{'role': 'user', 'content': 'first'}], 'max_tokens': 3}
    chat = client.post('/v1/chat/completions', json=body).raise_for_status().json()['chat_id']
    body.update(chat_id=chat, stream=True)
    assert '[DONE]' in client.post('/v1/chat/completions', json=body).raise_for_status().text
    assert prompts == [body['messages'], body['messages']]
    body['max_tokens'] += 1
    for stream in (False, True):
        response = client.post('/v1/chat/completions', json={**body, 'stream': stream})
        assert response.status_code == 422 and 'x-chat-id' not in response.headers
    assert len(prompts) == 2 and len(client.get('/api/chats/' + chat).json()) == 4
    asyncio.run(engine.client.aclose())


def test_devices_keys_and_block(client):
    pw = secrets.token_urlsafe(16)
    with database() as db:
        for name, admin in [('owner', 1), ('alice', 0)]:
            db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,?)', (name, passwords.hash(pw), admin))

    def login(name, device):
        return client.post('/api/auth/login', json={'name': name, 'password': pw, 'device': device})

    def bearer(value):
        return {'Authorization': 'Bearer ' + value}

    owner = bearer(login('owner', 'console').json()['access_token'])
    alice = bearer(login('alice', 'desktop').json()['access_token'])
    phone = bearer(login('alice', 'phone').json()['access_token'])
    devices = client.get('/api/auth/sessions', headers=alice).json()
    assert len(devices) == 2 and [r['device'] for r in devices if r['current']] == ['desktop']
    path = '/api/auth/sessions/' + next(r['id'] for r in devices if r['device'] == 'phone')
    assert client.delete(path, headers=owner).status_code == 404
    assert client.delete(path, headers=alice).status_code == 200
    assert client.get('/api/users/me', headers=phone).status_code == 401
    key = client.post('/api/keys', headers=alice, json={'label': 'build'}).json()
    api = bearer(key['key'])
    uid = client.get('/api/users/me', headers=api).json()['id']
    access = f'/api/admin/users/{uid}/access'
    assert client.get(access,headers=alice).status_code == 403
    assert client.get(access,headers=api).status_code == 403
    meta = client.get(access,headers=owner).json()
    assert {r['kind'] for r in meta} == {'session','key'}
    assert all(set(r) == {'id','label','kind','expires'} for r in meta)
    extra = client.post('/api/keys',headers=alice,json={'label':'revoke-me'}).json()
    assert client.delete(access+'/key/'+extra['id'],headers=owner).status_code == 200
    assert client.get('/api/status',headers=bearer(extra['key'])).status_code == 401
    limit = f'/api/admin/users/{uid}/queue-limit'
    assert client.put(limit,headers=alice,json={'value':1}).status_code == 403
    assert client.put(limit,headers=owner,json={'value':17}).status_code == 422
    assert client.put(limit,headers=owner,json={'value':1}).status_code == 200
    assert app.state.queue.account_limit(uid) == 1
    assert key['key'] not in client.get('/api/keys', headers=alice).text
    assert client.get('/api/auth/sessions', headers=api).status_code == 403
    assert client.post('/api/keys', headers=api, json={'label': 'another'}).status_code == 403
    assert client.get('/api/admin/users', headers=alice).status_code == 403
    assert client.delete('/api/keys/' + key['id'], headers=owner).status_code == 404
    assert client.delete('/api/keys/' + key['id'], headers=alice).status_code == 200
    assert client.get('/api/status', headers=api).status_code == 401
    api = bearer(client.post('/api/keys', headers=alice, json={'label': 'second'}).json()['key'])
    route = f'/api/admin/users/{uid}'
    assert client.patch(route, headers=owner, json={'blocked': True}).status_code == 200
    assert login('alice', 'phone').status_code == 401
    assert client.patch(route, headers=owner, json={'blocked': False}).status_code == 200
    for old in (alice, phone, api):
        assert client.get('/api/status', headers=old).status_code == 401
    assert login('alice', 'desktop').status_code == 200
    params = {'confirm_name':'alice'}
    assert client.request('DELETE',route,headers=owner,json=params).status_code == 409
    client.patch(route,headers=owner,json={'blocked':True}).raise_for_status()
    with database() as db:
        db.execute('INSERT INTO chats VALUES(?,?,?)',('oldchat',uid,'title'))
        db.execute("INSERT INTO messages(chat,role,content) VALUES('oldchat','user','text')")
    assert client.request('DELETE',route,headers=owner,json={'confirm_name':'other'}).status_code == 409
    assert client.request('DELETE',route,headers=owner,json=params).status_code == 200
    with database() as db:
        assert not db.execute('SELECT id FROM users WHERE id=?',(uid,)).fetchone()
        assert not db.execute("SELECT id FROM messages WHERE chat='oldchat'").fetchone()


def test_upgrade_live_session(tmp_path, monkeypatch):
    from server.store import digest, initialize
    monkeypatch.setenv('PRIVATEAI_DB', str(tmp_path / 'legacy.sqlite3'))
    token = secrets.token_urlsafe(32)
    with database() as db:
        db.executescript('CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT,password TEXT,admin INTEGER);'
                         'CREATE TABLE sessions(hash TEXT PRIMARY KEY,owner INTEGER,expires INTEGER);')
        db.execute('INSERT INTO users VALUES(1,?,?,0)', ('legacy', 'unused'))
        db.execute('INSERT INTO sessions VALUES(?,1,unixepoch()+600)', (digest(token),))
    initialize()
    initialize()
    with database() as db:
        session = db.execute('SELECT * FROM sessions').fetchone()
        assert session['hash'] == digest(token) and len(session['public_id']) == 32


def test_invalid_input_is_bounded_and_private(client):
    invalid = 'too-short'
    r = client.post('/api/auth/login', json={'name': 'test', 'password': invalid})
    assert r.status_code == 422 and invalid not in r.text
    assert client.post('/api/auth/login', data={'name':'test'}).status_code == 415
    r = client.post('/api/auth/login', headers={'Content-Type':'application/json'}, content=(b'a' * 65536 for _ in range(5)))
    assert r.status_code == 413


def test_refresh_after_access_expiry_and_revoke(client):
    password=secrets.token_urlsafe()
    with database() as db:
        db.execute('INSERT INTO users(name,password) VALUES(?,?)',('alice',passwords.hash(password)))
    credentials={'name':'alice','password':password}
    pair=client.post('/api/auth/login',json={**credentials,'renewable':True}).raise_for_status().json()
    assert pair['expires_in']==900
    with database() as db: db.execute('UPDATE sessions SET expires=0')
    other=client.post('/api/auth/login',json=credentials).raise_for_status().json()
    headers={'Authorization':'Bearer '+other['access_token']}
    devices=client.get('/api/auth/sessions',headers=headers).json()
    assert len(devices)==2
    renewed=client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).raise_for_status().json()
    assert client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).status_code==401
    client.delete('/api/auth/sessions/'+next(d['id'] for d in devices if not d['current']),headers=headers).raise_for_status()
    assert client.post('/api/auth/refresh',json={'refresh_token':renewed['refresh_token']}).status_code==401


def test_role_change_requires_fresh_login(client):
    password=secrets.token_urlsafe(); hashed=passwords.hash(password)
    with database() as db:
        db.executemany('INSERT INTO users(name,password,admin) VALUES(?,?,?)',[('root',hashed,1),('member',hashed,0)])
    def login(name):
        return {'Authorization':'Bearer '+client.post('/api/auth/login',json={'name':name,'password':password}).json()['access_token']}
    root,member=login('root'),login('member')
    uid=client.get('/api/users/me',headers=member).json()['id']
    url=f'/api/admin/users/{uid}/role'; data={'role':'admin','confirm_name':'member'}
    assert client.put(url,headers=member,json=data).status_code==403
    assert client.put(url,headers=root,json={**data,'confirm_name':'wrong'}).status_code==409
    client.put(url,headers=root,json=data).raise_for_status()
    assert client.get('/api/admin/users',headers=member).status_code==401
    member=login('member'); client.get('/api/admin/users',headers=member).raise_for_status()
    assert client.put(url,headers=member,json={**data,'role':'user'}).status_code==409
    client.put(url,headers=root,json={**data,'role':'user'}).raise_for_status()
    assert client.get('/api/admin/users',headers=login('member')).status_code==403


def test_agent_mock_reads_only_selected_documents(client, tmp_path):
    from cli.agent import analyze, snapshot
    from server.store import digest
    token = secrets.token_urlsafe()
    with database() as db:
        db.execute("INSERT INTO users(id,name,password) VALUES(1,'demo','unused')")
        db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+600)', (digest(token),))
    client.headers['Authorization'] = 'Bearer ' + token
    paths = [tmp_path / 'one.md', tmp_path / 'two.txt']
    for path in paths:
        path.write_text('Только данные', encoding='utf8')
    documents = snapshot(paths)
    steps = []
    assert analyze(client, 'Сравни документы', documents, steps.append).endswith(': 2')
    assert len(steps) == 3 and steps[-1].endswith('finish')
    assert client.get('/api/chats').json() == []


@pytest.mark.parametrize('tool,index', [('shell', 1), ('read_document', 2), ('read_document', 1)])
def test_agent_rejects_unknown_out_of_range_and_repeated(tool, index):
    import httpx
    from cli.agent import analyze
    def response(request):
        return httpx.Response(200, json={'tool': tool, 'document': index})
    with httpx.Client(base_url='http://test', transport=httpx.MockTransport(response)) as client:
        with pytest.raises(ValueError):
            analyze(client, 'test', [('test.txt', 'data')], lambda _: None)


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


def test_revocation_while_waiting_releases_slot(client):
    from types import SimpleNamespace
    from fastapi.security import HTTPAuthorizationCredentials
    from server.store import digest
    from starlette.requests import Request
    token = secrets.token_urlsafe()
    with database() as db:
        db.execute("INSERT INTO users(id,name,password) VALUES(1,'demo','unused')")
        db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+60)',(digest(token),))
    q = app.state.queue
    request = Request({'type':'http','state':{'access_token':HTTPAuthorizationCredentials(scheme='Bearer',credentials=token)}})
    async def disconnected(): return False
    queued = SimpleNamespace(state=request.state,is_disconnected=disconnected)
    async def attempt():
        async with q.slot(1,queued): pytest.fail('Отозванный токен получил слот')
    async def check():
        async with q.slot(1,request):
            waiter = asyncio.create_task(attempt()); await asyncio.sleep(0)
            assert q.positions(1)==[1]
            with database() as db: db.execute('DELETE FROM sessions WHERE hash=?',(digest(token),))
        with pytest.raises(HTTPException) as exc: await waiter
        assert exc.value.status_code==401 and not q.pending and not q.users and q.active is None
    asyncio.run(check())
