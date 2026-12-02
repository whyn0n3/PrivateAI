import asyncio
import secrets
import socket
import threading

import httpx
import uvicorn

from benchmarks.scenarios import run
from server.app import app
from server.inference import Inference
from server.store import database, digest, initialize


def test_probes_over_tcp(tmp_path, monkeypatch):
    monkeypatch.setenv('PRIVATEAI_DB', str(tmp_path / 'benchmark.sqlite3'))
    monkeypatch.setenv('PRIVATEAI_ENV', 'development')
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'mock')
    initialize()
    token = secrets.token_urlsafe()
    with database() as db:
        db.execute("INSERT INTO users(id,name,password) VALUES(1,'benchmark','unused')")
        db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+60)', (digest(token),))

    async def paced(self, messages, temperature, max_tokens, *, timings=None):
        yield 'first'
        if max_tokens == 512:
            await asyncio.sleep(2)
        yield 'last'

    monkeypatch.setattr(Inference, 'fragments', paced)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            transport = httpx.HTTPTransport(retries=4)
            with httpx.Client(base_url=f'http://127.0.0.1:{port}', transport=transport,
                              headers={'Authorization': 'Bearer ' + token}) as client:
                rows = list(run(client, 'fixture'))
                assert len(rows) == 3 and all(row['ok'] and row['inference'] == 'mock' for row in rows)
                assert client.get('/api/chats').json() == []
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()
