import asyncio
import json
import sqlite3
import time
from collections import deque
from contextlib import aclosing, asynccontextmanager
from typing import Literal
from uuid import uuid4
from pathlib import Path

from argon2.exceptions import VerifyMismatchError
from psycopg.errors import UniqueViolation
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, SecretStr
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from .queue import GenerationQueue
from .access import Token, User, administrator, authorize_generation, identity, router
from .agent import router as agent_router
from .project import router as project_router
from .computer import router as computer_router
from .vision import router as vision_router
from .releases import router as releases_router
from .monitoring import router as monitoring_router
from .request_log import FailureLog, router as errors_router
from .body_limit import BodyLimit
from shared.document import Document
from .inference import ContextTooLong, Inference, InferenceError
from .store import database, digest, initialize, new_token, passwords


class Credentials(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=12, max_length=128)


class Registration(Credentials):
    invite: str = Field(min_length=1, max_length=128)


class Login(Credentials):
    device: str = Field(default='Не указано', min_length=1, max_length=64)
    renewable: bool = False


class Renewal(BaseModel):
    refresh_token: SecretStr = Field(min_length=32,max_length=128)


class Message(BaseModel):
    role: Literal['user', 'assistant', 'system']
    content: str = Field(min_length=1, max_length=8192)


class Completion(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=32)
    model: str | None = Field(default=None, max_length=128)
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=512, ge=1, le=2048)
    reasoning_effort: Literal['off', 'low', 'high', 'xhigh'] | None = None
    stream: bool = False
    chat_id: str | None = Field(default=None, max_length=64)


class DocumentCompletion(Completion):
    document: Document


class ChatTitle(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = Inference()
    app.state.engine = engine
    initialize()
    def account_limit(owner: int) -> int:
        with database() as db:
            row = db.execute('SELECT queue_limit FROM users WHERE id=? AND blocked=0',(owner,)).fetchone()
            if not row: raise HTTPException(401)
            return row[0]
    app.state.queue = GenerationQueue(account_limit=account_limit, authorize=authorize_generation)
    app.state.attempts = deque()
    app.state.failures = deque(maxlen=100)
    app.state.request_counts = {'total':0, 'failed':0, 'stream_errors':0}
    app.state.generation_speeds = deque(maxlen=120)
    app.state.password_slots = asyncio.Semaphore(2)
    app.state.dummy_hash = passwords.hash(new_token())
    try:
        yield
    finally:
        if engine.client:
            await engine.client.aclose()


app = FastAPI(title='PrivateAI', version='0.1.0', lifespan=lifespan)
app.add_middleware(BodyLimit)
app.add_middleware(FailureLog)
app.include_router(errors_router)
app.include_router(router)
app.include_router(agent_router)
app.include_router(project_router)
app.include_router(computer_router)
app.include_router(vision_router)
app.include_router(releases_router)
app.include_router(monitoring_router)
app.mount('/admin', StaticFiles(directory=Path(__file__).resolve().parents[1] / 'admin', html=True), name='console')


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # FastAPI's default validation body may echo passwords, invitations or prompts.
    return JSONResponse({'detail': [{'loc': e['loc'], 'type': e['type']} for e in error.errors()]}, status_code=422)


def admission(request: Request) -> None:
    attempts = app.state.attempts
    now = time.monotonic()
    while attempts and attempts[0][0] <= now - 60:
        attempts.popleft()
    host = request.client.host if request.client else ''
    if len(attempts) >= 120 or sum(ip == host for _, ip in attempts) >= 12:
        raise HTTPException(429, 'Повторите вход через минуту')
    attempts.append((now, host))


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.get('/ready')
async def ready():
    with database() as db:
        db.execute('SELECT id FROM users LIMIT 1').fetchone()
    if not await app.state.engine.ready():
        raise HTTPException(503, 'Модель недоступна')
    return {'inference': app.state.engine.mode, 'ready': True}


@app.post('/api/admin/invites', status_code=201)
def invite(token: Token):
    value = new_token()
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        administrator(db, token)
        db.execute('DELETE FROM invites WHERE expires<=unixepoch()')
        db.execute('INSERT INTO invites VALUES(?,unixepoch()+86400)', (digest(value),))
    return {'invite': value}


@app.post('/api/auth/register', status_code=201)
async def register(data: Registration, request: Request):
    admission(request)
    code = digest(data.invite)
    with database() as db:
        if not db.execute('SELECT 1 FROM invites WHERE hash=? AND expires>unixepoch()', (code,)).fetchone():
            raise HTTPException(403, 'Недействительное приглашение')
    async with app.state.password_slots:
        hashed = await run_in_threadpool(passwords.hash, data.password.get_secret_value())
    with database() as db:
        if not db.execute('DELETE FROM invites WHERE hash=? AND expires>unixepoch()', (code,)).rowcount:
            raise HTTPException(403)
        try:
            db.execute('INSERT INTO users(name,password) VALUES(?,?)', (data.name, hashed))
        except (sqlite3.IntegrityError, UniqueViolation) as exc:
            raise HTTPException(409, 'Имя занято') from exc
    return {'name': data.name}


@app.post('/api/admin/users', status_code=201)
async def create_account(data: Credentials, token: Token):
    with database() as db:
        administrator(db, token)
    async with app.state.password_slots:
        hashed = await run_in_threadpool(passwords.hash, data.password.get_secret_value())
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        administrator(db, token)
        try:
            db.execute('INSERT INTO users(name,password) VALUES(?,?)', (data.name, hashed))
        except (sqlite3.IntegrityError, UniqueViolation) as exc:
            raise HTTPException(409, 'Имя занято') from exc
    return {'name': data.name}


@app.post('/api/auth/login')
async def login(data: Login, request: Request):
    admission(request)
    with database() as db:
        row = db.execute('SELECT id,password FROM users WHERE name=?', (data.name,)).fetchone()
    async with app.state.password_slots:
        try:
            await run_in_threadpool(passwords.verify, row['password'] if row else app.state.dummy_hash,
                                    data.password.get_secret_value())
        except VerifyMismatchError:
            raise HTTPException(401, 'Неверное имя или пароль') from None
    if not row:
        raise HTTPException(401)
    value = new_token()
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM refresh_tokens WHERE expires<=unixepoch()')
        db.execute('DELETE FROM sessions WHERE expires<=unixepoch() AND NOT EXISTS '
                   '(SELECT 1 FROM refresh_tokens r WHERE r.session_id=sessions.public_id)')
        public_id = uuid4().hex
        lifetime = 900 if data.renewable else 86400
        inserted = db.execute('INSERT INTO sessions(hash,owner,expires,public_id,device) '
                              'SELECT ?,id,unixepoch()+?, ?,? FROM users WHERE id=? AND name=? AND password=? AND blocked=0',
                              (digest(value), lifetime, public_id, data.device, row['id'], data.name, row['password']))
        if not inserted.rowcount:
            raise HTTPException(401, 'Доступ недоступен')
        result = {'access_token': value, 'token_type': 'bearer', 'expires_in': lifetime}
        if data.renewable:
            refresh = new_token()
            db.execute('INSERT INTO refresh_tokens VALUES(?,?,unixepoch()+2592000)',(public_id,digest(refresh)))
            result['refresh_token'] = refresh
    return result


@app.post('/api/auth/refresh')
async def renew(data: Renewal, request: Request):
    admission(request)
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT r.session_id FROM refresh_tokens r JOIN sessions s ON s.public_id=r.session_id '
                         'JOIN users u ON u.id=s.owner WHERE r.hash=? AND r.expires>unixepoch() AND u.blocked=0',
                         (digest(data.refresh_token.get_secret_value()),)).fetchone()
        if not row: raise HTTPException(401,'Продление недоступно')
        value, refresh = new_token(), new_token()
        db.execute('UPDATE sessions SET hash=?, expires=unixepoch()+900 WHERE public_id=?',(digest(value),row['session_id']))
        db.execute('UPDATE refresh_tokens SET hash=? WHERE session_id=?',(digest(refresh),row['session_id']))
    return {'access_token':value,'refresh_token':refresh,'token_type':'bearer','expires_in':900}


@app.post('/api/auth/logout')
def logout(token: Token):
    with database() as db:
        identity(db, token, session=True)
        db.execute('DELETE FROM sessions WHERE hash=?', (digest(token.credentials),))
    return {'revoked': True}


@app.get('/api/users/me')
def me(user: User):
    return user


@app.get('/api/status')
async def status(user: User):
    q = app.state.queue
    return {'inference': app.state.engine.mode, 'active': int(q.active is not None), 'queued': len(q.pending),
            'positions': q.positions(user['id'])}


@app.get('/v1/models')
def models(user: User):
    return {'object': 'list', 'data': [{'id': app.state.engine.model, 'object': 'model', 'owned_by': 'privateai', **({'reasoning_efforts': app.state.engine.efforts} if app.state.engine.efforts else {})}]}


@app.get('/api/chats')
def chats(user: User):
    with database() as db:
        rows = db.execute('SELECT id,title FROM chats WHERE owner=? ORDER BY rowid DESC', (user['id'],))
        return [dict(row) for row in rows]


def owned(db, chat: str, owner: int):
    if not db.execute('SELECT 1 FROM chats WHERE id=? AND owner=?', (chat, owner)).fetchone():
        raise HTTPException(404, 'Диалог не найден')


@app.get('/api/chats/{chat}')
def history(chat: str, user: User):
    with database() as db:
        owned(db, chat, user['id'])
        return [dict(row) for row in db.execute('SELECT role,content FROM messages WHERE chat=? ORDER BY id', (chat,))]


@app.delete('/api/chats/{chat}')
def delete(chat: str, user: User):
    with database() as db:
        if not db.execute('DELETE FROM chats WHERE id=? AND owner=?', (chat, user['id'])).rowcount:
            raise HTTPException(404)
    return {'deleted': True}


@app.patch('/api/chats/{chat}')
def rename_chat(chat: str, data: ChatTitle, user: User):
    title = data.title.strip()
    if not title:
        raise HTTPException(422, 'Название не может быть пустым')
    with database() as db:
        if not db.execute('UPDATE chats SET title=? WHERE id=? AND owner=?', (title,chat,user['id'])).rowcount:
            raise HTTPException(404)
    return {'id':chat, 'title':title}


@app.post('/v1/chat/completions')
async def complete(data: Completion, request: Request, user: User, token: Token):
    engine = app.state.engine
    options = {}
    if data.reasoning_effort is not None:
        if data.reasoning_effort not in engine.efforts:
            raise HTTPException(422, 'Модель не поддерживает запрошенный уровень рассуждений')
        options['chat_template_kwargs'] = {'reasoning_effort': data.reasoning_effort, 'enable_thinking': data.reasoning_effort != 'off'}
    valid_models = {None, engine.model}
    if engine.mode == 'llama.cpp':
        valid_models.add('privateai-chat')  # Compatibility with saved client preferences.
    if data.model not in valid_models:
        raise HTTPException(404, 'Неизвестная модель')
    if data.messages[-1].role != 'user' or sum(len(m.content) for m in data.messages) > 16384:
        raise HTTPException(422, 'Проверьте размер контекста и роль последнего сообщения')
    if data.chat_id and (len(data.messages) != 1 or data.messages[0].role != 'user'):
        raise HTTPException(422, 'Для продолжения передайте одно новое сообщение')
    chat = data.chat_id or uuid4().hex
    if data.chat_id:
        with database() as db:
            owned(db, chat, user['id'])
    prompt = data.messages[-1].content
    meta = {'id': f'chatcmpl-{uuid4().hex}', 'model': engine.model, 'created': int(time.time())}
    timings: dict[str,float] = {}

    async def prepare_context():
        with database() as db:
            identity(db, token)
        context = [m.model_dump() for m in data.messages]
        if data.chat_id:
            remaining = 16384 - len(prompt)
            with database() as db:
                owned(db, chat, user['id'])
                rows = db.execute('SELECT role,content FROM messages WHERE chat=? ORDER BY id DESC LIMIT 31', (chat,))
                for row in rows:
                    remaining -= len(row['content'])
                    if remaining < 0:
                        break
                    context.insert(0, dict(row))
        try:
            return await engine.fit_chat(context, data.max_tokens, data.chat_id is not None, **options)
        except ContextTooLong as exc:
            raise HTTPException(422, 'Запрос и резерв ответа превышают контекст модели') from exc
        except InferenceError as exc:
            raise HTTPException(502, 'Движок не смог подсчитать токены') from exc

    def save(answer: str):
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            identity(db, token)
            if data.chat_id:
                owned(db, chat, user['id'])
            else:
                db.execute('INSERT INTO chats VALUES(?,?,?)', (chat, user['id'], prompt[:80]))
            db.executemany('INSERT INTO messages(chat,role,content) VALUES(?,?,?)',
                           [(chat, m.role, m.content) for m in data.messages] + [(chat, 'assistant', answer)])
        if 'tokens_per_second' in timings:
            app.state.generation_speeds.append({'time': time.time(), 'value': timings['tokens_per_second']})

    slot = app.state.queue.slot(user['id'], request)
    if not data.stream:
        async with slot as waited:
            context = await prepare_context()
            try:
                async with aclosing(engine.fragments(context, data.temperature, data.max_tokens, timings=timings, **options)) as source:
                    answer = ''.join([part async for part in source])
            except InferenceError as exc:
                raise HTTPException(502, 'Сбой генерации') from exc
            save(answer)
            return {**meta, 'object': 'chat.completion', 'chat_id': chat, 'queue_wait_ms': round(waited*1000,3),
                    **timings,
                    'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': answer}, 'finish_reason': 'stop'}]}

    def event(delta: dict, finish: str | None = None) -> str:
        choice = {'index': 0, 'delta': delta, 'finish_reason': finish}
        return 'data: ' + json.dumps({**meta, **(timings if finish else {}), 'object': 'chat.completion.chunk', 'choices': [choice]}) + '\n\n'

    async def stream(context):
        yield event({'role': 'assistant'})
        parts = []
        stream_options = dict(options)
        if engine.efforts:
            stream_options['include_reasoning'] = True
        try:
            async with aclosing(engine.fragments(context, data.temperature, data.max_tokens, timings=timings, **stream_options)) as source:
                async for part in source:
                    if await request.is_disconnected():
                        return
                    if isinstance(part, dict):
                        yield event(part)
                        continue
                    parts.append(part)
                    yield event({'content': part})
            save(''.join(parts))
        except (InferenceError, HTTPException):
            request.state.stream_interrupted = True
            yield 'data: {"error":{"message":"Generation interrupted"}}\n\n'
            return
        yield event({}, 'stop')
        yield 'data: [DONE]\n\n'

    # Hold the FIFO slot for the entire ASGI response, including send failures.
    class QueuedStream(StreamingResponse):
        async def __call__(self, scope, receive, send):
            async with slot as waited:
                self.body_iterator = stream(await prepare_context())
                self.headers['X-Queue-Wait-Ms'] = f'{waited*1000:.3f}'
                await super().__call__(scope, receive, send)

    return QueuedStream(iter(()), media_type='text/event-stream', headers={
        'X-Chat-ID': chat, 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})


@app.post('/api/chat/document')
async def chat_document(data: DocumentCompletion, request: Request, user: User, token: Token):
    last = data.messages[-1]
    combined = data.document.message(last.content)
    if last.role != 'user' or len(combined) > 8192:
        raise HTTPException(422, 'Вопрос с документом должен помещаться в одно сообщение пользователя')
    data.messages[-1] = Message(role='user', content=combined)
    return await complete(data, request, user, token)
