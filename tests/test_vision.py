import base64
import io

import pytest
from fastapi import HTTPException
from PIL import Image

from cli.vision import prepare
from server.vision import sanitized_jpeg


def test_authenticated_vision_mock(tmp_path, monkeypatch):
    import secrets
    from fastapi.testclient import TestClient
    from server.app import app
    from server.store import database, digest
    monkeypatch.setenv('PRIVATEAI_DB', str(tmp_path/'vision.sqlite3'))
    monkeypatch.setenv('PRIVATEAI_ENV','development'); monkeypatch.setenv('PRIVATEAI_INFERENCE','mock')
    with TestClient(app) as client:
        buf = io.BytesIO(); Image.new('RGB',(80,40)).save(buf,'JPEG')
        body = {'question':'Размер?', 'jpeg':base64.b64encode(buf.getvalue()).decode()}
        assert client.post('/api/vision/analyze',json=body).status_code in (401,403)
        token = secrets.token_urlsafe()
        with database() as db:
            db.execute("INSERT INTO users(id,name,password) VALUES(1,'test','unused')")
            db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+60)',(digest(token),))
        client.headers['Authorization'] = 'Bearer ' + token
        assert '80×40' in client.post('/api/vision/analyze',json=body).json()['answer']
        assert client.get('/api/chats').json() == []


def test_screenshot_size_and_metadata(tmp_path):
    path = tmp_path / 'wide.png'
    Image.new('RGB',(1920,1080),'blue').save(path)
    data = prepare(path)
    assert len(data) <= 144000
    size, safe = sanitized_jpeg(base64.b64encode(data+b'private trailer').decode())
    assert size == (1280,720) and b'private trailer' not in base64.b64decode(safe)


def test_reject_invalid_or_huge_image():
    buf = io.BytesIO(); Image.new('RGB',(1,2048)).save(buf,'JPEG')
    for value in ('invalid',base64.b64encode(buf.getvalue()).decode()):
        with pytest.raises(HTTPException) as error: sanitized_jpeg(value)
        assert error.value.status_code == 422
