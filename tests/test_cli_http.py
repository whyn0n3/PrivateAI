import os
import json
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from server.store import database, initialize, passwords


def test_cli_over_loopback(tmp_path, monkeypatch):
    """Exercise a separate server and the packaged EXE if explicitly selected."""
    monkeypatch.setenv('PRIVATEAI_DB', str(tmp_path / 'loopback.sqlite3'))
    monkeypatch.setenv('PRIVATEAI_ENV', 'development')
    monkeypatch.setenv('PRIVATEAI_INFERENCE', 'mock')
    initialize()
    password = secrets.token_urlsafe(18)
    with database() as db:
        db.execute('INSERT INTO users(name,password) VALUES(?,?)', ('tester', passwords.hash(password)))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'server.app:app', '--port', str(port)])
    try:
        with httpx.Client(base_url=base, trust_env=False, timeout=3) as client:
            for _ in range(100):
                assert server.poll() is None
                try:
                    if client.get('/ready').is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            result = client.post('/api/auth/login', json={'name': 'tester', 'password': password}).raise_for_status()
            token = result.json()['access_token']
            command = [sys.executable, 'cli/main.py']
            if path := os.getenv('PRIVATEAI_TEST_EXE'):
                command = [str(Path(path).resolve(strict=True))]
            output = subprocess.run([*command, '--server', base, 'ask', 'ping'], capture_output=True,
                                    env={**os.environ, 'PRIVATEAI_TOKEN': token}, check=True, timeout=20)
            assert b'[Mock Inference]' in output.stdout and b'ping' in output.stdout
            chats = client.get('/api/chats', headers={'Authorization': 'Bearer ' + token}).json()
            assert len(chats) == 1 and chats[0]['title'] == 'ping'
            def cli(*args, credential=token, check=True):
                return subprocess.run([*command, '--server', base, *args], capture_output=True,
                                      env={**os.environ, 'PRIVATEAI_TOKEN': credential, 'PYTHONIOENCODING': 'utf8'},
                                      check=check, timeout=20)

            assert json.loads(cli('sessions').stdout)[0]['current']
            assert json.loads(cli('history', '--search', 'PING').stdout)[0]['id'] == chats[0]['id']
            export = tmp_path / 'export.json'
            cli('export', chats[0]['id'], str(export))
            assert json.loads(export.read_text('utf8'))[0]['content'] == 'ping'
            assert cli('export', chats[0]['id'], str(export), check=False).returncode != 0
            key = cli('create-key', 'test').stdout.decode().strip()
            assert json.loads(cli('status', credential=key).stdout)['inference'] == 'mock'
            key_id = json.loads(cli('keys').stdout)[0]['id']
            cli('revoke-key', key_id)
            assert cli('status', credential=key, check=False).returncode != 0
            document = tmp_path / 'sample.md'
            document.write_text('fixture-text', encoding='utf8')
            result = subprocess.run([*command, '--server', base, 'ask', 'read', '--document', str(document)],
                                    input='да\n'.encode(), capture_output=True, check=True, timeout=30,
                                    env={**os.environ, 'PRIVATEAI_TOKEN': token, 'PYTHONIOENCODING': 'utf8'})
            assert b'[Mock Inference]' in result.stdout and result.stdout.count(b'fixture-text') == 2
            invalid = {'document': {'name': '../sample.md', 'text': 'fixture'},
                       'messages': [{'role': 'user', 'content': 'read'}]}
            assert client.post('/api/chat/document', json=invalid, headers={'Authorization': 'Bearer ' + token}).status_code == 422
    finally:
        server.terminate()
        server.wait(timeout=10)
