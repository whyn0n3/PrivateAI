"""End-to-end SQLite migration, real PostgreSQL API, restart and concurrent credentials."""
import os
import secrets
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import app
from server.import_sqlite import transfer
from server.postgres import connect
from server.store import database, digest, initialize, passwords


def run(url):
    password = secrets.token_urlsafe(18)
    token = secrets.token_urlsafe()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'sample.sqlite3'
        os.environ.update(PRIVATEAI_DB=str(path),PRIVATEAI_ENV='development',PRIVATEAI_INFERENCE='mock')
        if os.getenv('PRIVATEAI_DATABASE_URL') or os.getenv('PRIVATEAI_DATABASE_URL_FILE'):
            raise RuntimeError('Проверка требует отдельного процесса без настройки рабочей БД')
        initialize()
        with database() as db:
            db.execute('INSERT INTO users(id,name,password,admin) VALUES(7,?,?,1)',('admin',passwords.hash(password)))
            db.execute('INSERT INTO sessions VALUES(?,7,unixepoch()+3600,?,?)',(digest(token),'legacy','Legacy device'))
            db.execute("INSERT INTO chats VALUES('sample',7,'Old')")
            db.execute("INSERT INTO messages VALUES(10,'sample','user','Привет')")
            db.execute('INSERT INTO system_samples VALUES(1,10,20,30,40,50,60)')
        with connect(url) as db:
            if db.execute("SELECT to_regclass('public.users')").fetchone()[0] is not None:
                raise RuntimeError('Тест требует пустую временную БД')
        assert transfer(path,url)['messages']==1
        try: transfer(path,url)
        except ValueError as exc: assert 'не пуста' in str(exc)
        else: raise AssertionError('Повторный перенос в заполненную БД разрешён')
        os.environ['PRIVATEAI_DATABASE_URL']=url
        try:
            with TestClient(app) as client:
                client.headers['Authorization']='Bearer '+token
                assert client.get('/api/chats/sample').json()[0]['content']=='Привет'
                invite=client.post('/api/admin/invites').raise_for_status().json()['invite']
                creds={'name':'reader','password':password}
                client.post('/api/auth/register',json={**creds,'invite':invite}).raise_for_status()
                pair=client.post('/api/auth/login',json={**creds,'renewable':True}).raise_for_status().json()
                renewed=client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).raise_for_status().json()
                assert client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).status_code==401
                assert client.get('/api/status',headers={'Authorization':'Bearer '+pair['access_token']}).status_code==401
                user=renewed['access_token']
                auth={'Authorization':'Bearer '+user}
                assert client.get('/api/admin/system', headers=auth).status_code == 403
                uid=client.get('/api/users/me',headers=auth).json()['id']; assert uid>7
                assert client.get('/api/chats/sample',headers=auth).status_code==404
                key=client.post('/api/keys',headers=auth,json={'label':'job'}).raise_for_status().json()['key']
                stream=client.post('/v1/chat/completions',headers={'Authorization':'Bearer '+key},json={'stream':True,'messages':[{'role':'user','content':'PG'}]}).raise_for_status()
                assert '[DONE]' in stream.text
                assert client.get('/api/chats',headers=auth).json()[0]['id']==stream.headers['x-chat-id']
                client.patch(f'/api/admin/users/{uid}',json={'blocked':True}).raise_for_status()
                assert client.get('/api/status',headers=auth).status_code==401
                assert client.post('/api/auth/refresh',json={'refresh_token':renewed['refresh_token']}).status_code==401
            with TestClient(app) as client:
                samples = client.get('/api/admin/system', headers={'Authorization':'Bearer '+token}).raise_for_status().json()['samples']
                assert samples[0]['time'] == 1 and len(samples) == 2
                assert client.get('/api/chats/sample',headers={'Authorization':'Bearer '+token}).status_code==200
            print('PostgreSQL: Alembic, import, repeat refusal, legacy session, invites, keys, SSE, isolation, block and restart passed')
        finally: os.environ.pop('PRIVATEAI_DATABASE_URL',None)


if __name__ == '__main__': run(os.environ['PRIVATEAI_TEST_PG_URL'])
