from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .store import database, digest, new_token

router = APIRouter()
Token = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]


def identity(db, token, *, session=False):
    api_key = token.credentials.startswith('pai.')
    table = 'api_keys' if api_key else 'sessions'
    row = db.execute(f'SELECT u.id,u.name,u.admin FROM {table} s JOIN users u ON u.id=s.owner '
                     'WHERE s.hash=? AND s.expires>unixepoch() AND u.blocked=0', (digest(token.credentials),)).fetchone()
    if not row:
        raise HTTPException(401, 'Доступ отозван или истёк')
    if session and api_key:
        raise HTTPException(403, 'Требуется вход по паролю')
    return dict(row)


def current_user(request: Request, token: Token):
    with database() as db:
        user = identity(db, token)
    request.state.access_token = token
    return user


def authorize_generation(request: Request, owner: int) -> None:
    # The request may have spent two minutes waiting since FastAPI authenticated it.
    with database() as db:
        if identity(db, request.state.access_token)['id'] != owner:
            raise HTTPException(401)


User = Annotated[dict, Depends(current_user)]


def administrator(db, token):
    user = identity(db, token, session=True)
    if not user['admin']:
        raise HTTPException(403)
    return user


class KeyRequest(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    days: int = Field(default=30, ge=1, le=365)


class BlockRequest(BaseModel):
    blocked: bool


class QueueLimit(BaseModel):
    value: int = Field(ge=1, le=16, strict=True)


class RoleChange(BaseModel):
    role: Literal['admin','user']
    confirm_name: str = Field(min_length=1,max_length=64)


@router.put('/api/admin/users/{user_id}/role')
def set_role(user_id: int, data: RoleChange, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        admin = administrator(db,token)
        row = db.execute('SELECT name,admin,blocked FROM users WHERE id=?',(user_id,)).fetchone()
        if row is None: raise HTTPException(404)
        if row['name'] != data.confirm_name or row['blocked'] or admin['id']==user_id:
            raise HTTPException(409,'Проверьте аккаунт и подтвердите имя другого активного пользователя')
        target = int(data.role=='admin')
        if row['admin'] != target:
            db.execute('UPDATE users SET admin=? WHERE id=?',(target,user_id))
            db.execute('DELETE FROM sessions WHERE owner=?',(user_id,))
            db.execute('DELETE FROM api_keys WHERE owner=?',(user_id,))
    return {'id':user_id,'role':data.role}


class DeleteAccount(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=64)


@router.delete('/api/admin/users/{user_id}')
def delete_account(user_id: int, data: DeleteAccount, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        admin = administrator(db, token)
        row = db.execute('SELECT name,blocked FROM users WHERE id=?', (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404)
        if user_id == admin['id'] or not row['blocked'] or data.confirm_name != row['name']:
            raise HTTPException(409, 'Заблокируйте аккаунт и подтвердите точное имя')
        db.execute('DELETE FROM users WHERE id=?', (user_id,))
    return {'deleted': True}


@router.get('/api/auth/sessions')
def sessions(token: Token):
    with database() as db:
        user = identity(db, token, session=True)
        rows = db.execute('SELECT s.public_id AS id,s.device,COALESCE(r.expires,s.expires) AS expires,s.hash=? AS current '
                          'FROM sessions s LEFT JOIN refresh_tokens r ON r.session_id=s.public_id '
                          'WHERE s.owner=? AND COALESCE(r.expires,s.expires)>unixepoch() ORDER BY expires DESC', (digest(token.credentials), user['id']))
        return [dict(row) for row in rows]


@router.delete('/api/auth/sessions/{session_id}')
def revoke_session(session_id: str, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        user = identity(db, token, session=True)
        if not db.execute('DELETE FROM sessions WHERE public_id=? AND owner=?', (session_id, user['id'])).rowcount:
            raise HTTPException(404)
    return {'revoked': True}


@router.post('/api/keys', status_code=201)
def create_key(data: KeyRequest, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        user = identity(db, token, session=True)
        db.execute('DELETE FROM api_keys WHERE expires<=unixepoch() AND owner=?', (user['id'],))
        if db.execute('SELECT count(*) FROM api_keys WHERE owner=?', (user['id'],)).fetchone()[0] >= 16:
            raise HTTPException(409, 'Сначала отзовите неиспользуемый ключ')
        value, key_id = 'pai.' + new_token(), uuid4().hex
        db.execute('INSERT INTO api_keys VALUES(?,?,?,?,unixepoch()+?)',
                   (key_id, user['id'], digest(value), data.label, data.days * 86400))
    return {'id': key_id, 'key': value}


@router.get('/api/keys')
def keys(token: Token):
    with database() as db:
        user = identity(db, token, session=True)
        return [dict(r) for r in db.execute('SELECT id,label,expires FROM api_keys WHERE owner=? '
                                            'AND expires>unixepoch() ORDER BY rowid DESC', (user['id'],))]


@router.delete('/api/keys/{key_id}')
def revoke_key(key_id: str, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        user = identity(db, token, session=True)
        if not db.execute('DELETE FROM api_keys WHERE id=? AND owner=?', (key_id, user['id'])).rowcount:
            raise HTTPException(404)
    return {'revoked': True}


@router.get('/api/admin/users')
def users(token: Token):
    with database() as db:
        administrator(db, token)
        return [dict(r) for r in db.execute('SELECT id,name,admin,blocked,queue_limit FROM users ORDER BY name')]


@router.put('/api/admin/users/{user_id}/queue-limit')
def set_queue_limit(user_id: int, data: QueueLimit, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE'); administrator(db, token)
        if not db.execute('UPDATE users SET queue_limit=? WHERE id=?',(data.value,user_id)).rowcount: raise HTTPException(404)
    return {'queue_limit': data.value}


@router.get('/api/admin/users/{user_id}/access')
def account_access(user_id: int, token: Token):
    with database() as db:
        administrator(db, token)
        if not db.execute('SELECT 1 FROM users WHERE id=?',(user_id,)).fetchone(): raise HTTPException(404)
        rows = db.execute("SELECT 'session' AS kind,s.public_id AS id,s.device AS label,COALESCE(r.expires,s.expires) AS expires FROM sessions s "
                          "LEFT JOIN refresh_tokens r ON r.session_id=s.public_id WHERE s.owner=? AND COALESCE(r.expires,s.expires)>unixepoch() "
                          "UNION ALL SELECT 'key',id,label,expires FROM api_keys WHERE owner=? AND expires>unixepoch() ORDER BY expires DESC", (user_id,user_id))
        return [dict(row) for row in rows]


@router.delete('/api/admin/users/{user_id}/access/{kind}/{credential_id}')
def revoke_account_access(user_id: int, kind: Literal['session','key'], credential_id: str, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE'); administrator(db,token)
        sql = ('DELETE FROM sessions WHERE owner=? AND public_id=?' if kind=='session' else
               'DELETE FROM api_keys WHERE owner=? AND id=?')
        if not db.execute(sql,(user_id,credential_id)).rowcount: raise HTTPException(404)
    return {'revoked':True}


@router.patch('/api/admin/users/{user_id}')
def block_user(user_id: int, data: BlockRequest, token: Token):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        admin = administrator(db, token)
        if data.blocked and admin['id'] == user_id:
            raise HTTPException(409, 'Нельзя заблокировать собственный аккаунт')
        if not db.execute('UPDATE users SET blocked=? WHERE id=?', (int(data.blocked), user_id)).rowcount:
            raise HTTPException(404)
        if data.blocked:
            db.execute('DELETE FROM api_keys WHERE owner=?', (user_id,))
            db.execute('DELETE FROM sessions WHERE owner=?', (user_id,))
    return {'id': user_id, 'blocked': data.blocked}
