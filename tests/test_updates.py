import hashlib
import secrets
import subprocess
import sys

from fastapi.testclient import TestClient
from cli.update import update
from server.app import app
from server.store import database,digest
from shared.release import NAMES


def test_private_distribution(tmp_path,monkeypatch):
    folder=tmp_path/'incoming'; folder.mkdir(); destination=tmp_path/'output'
    (folder/'CHANGELOG.md').write_text('Test notes')
    sums=[]
    for platform,name in NAMES.items():
        data=platform.encode(); (folder/name).write_bytes(data); sums.append(hashlib.sha256(data).hexdigest()+'  '+name)
    (folder/'SHA256SUMS').write_text('\n'.join(sums))
    subprocess.run([sys.executable,'build-scripts/stage-release.py','0.1.1',str(folder),str(destination)],check=True)
    monkeypatch.setenv('PRIVATEAI_RELEASE_DIR',str(destination));monkeypatch.setenv('PRIVATEAI_DB',str(tmp_path/'test.sqlite3'))
    monkeypatch.setenv('PRIVATEAI_INFERENCE','mock');monkeypatch.setenv('PRIVATEAI_ENV','development')
    with TestClient(app) as client:
        assert client.get('/api/updates/0.1.1/windows').status_code==401
        token=secrets.token_urlsafe()
        with database() as db:
            db.execute("INSERT INTO users(id,name,password) VALUES(1,'demo','unused')")
            db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+60)',(digest(token),))
        client.headers['Authorization']='Bearer '+token
        assert client.get('/api/updates/0.1.1/android').content==b'android'
        assert client.get('/api/updates/0.1.0/android').status_code==404
        log=[];update(client,confirm=lambda _:False,show=log.append);assert '0.1.1' in log[0]
        (destination/'0.1.1'/NAMES['windows']).write_bytes(b'broken-file')
        assert client.get('/api/updates/0.1.1/windows').status_code==503
