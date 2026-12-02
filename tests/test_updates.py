import hashlib
import secrets
import subprocess
import sys
import json

from fastapi.testclient import TestClient
from cli.update import update
from server.app import app
from server.store import database,digest
from shared.release import NAMES
from shared.version import BETA, version_key


def test_private_distribution(tmp_path,monkeypatch):
    folder=tmp_path/'incoming'; folder.mkdir(); destination=tmp_path/'output'
    (folder/'CHANGELOG.md').write_text('Test notes')
    sums=[]
    for platform,name in NAMES.items():
        data=platform.encode(); (folder/name).write_bytes(data); sums.append(hashlib.sha256(data).hexdigest()+'  '+name)
    (folder/'SHA256SUMS').write_text('\n'.join(sums))
    def publish(version):
        return subprocess.run([sys.executable,'build-scripts/stage-release.py',version,str(folder),str(destination)], capture_output=True)
    assert version_key('0.1.0-beta.1') < version_key(BETA) < version_key('0.1.0') < version_key('0.1.1')
    assert publish(BETA).returncode == 0 and publish('0.1.1').returncode == 0
    pointer = destination/'current.json'
    pointer.unlink()  # interrupted between installing the directory and switching the pointer
    assert publish('0.1.1').returncode == 0
    assert publish('0.1.1').returncode == 0
    assert publish('0.1.0').returncode != 0 and json.loads(pointer.read_bytes())['version'] == '0.1.1'
    (folder/'SHA256SUMS').write_text('\n'.join([*sums, sums[0]]))
    assert publish('0.1.2').returncode != 0 and not (destination/'0.1.2').exists()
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
