"""Record HTTP failures without payloads, credentials, raw URLs or client identifiers."""
import logging
import time

from fastapi import APIRouter, Request

from .access import Token, administrator
from .store import database

router = APIRouter()
logger = logging.getLogger('uvicorn.error')


class FailureLog:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        started = time.monotonic()
        status = None

        async def observe(event):
            nonlocal status
            if event['type'] == 'http.response.start':
                status = event['status']
            await send(event)

        try:
            await self.app(scope, receive, observe)
        except Exception:
            status = 500
            raise
        finally:
            stream_error = scope.get('state', {}).get('stream_interrupted', False)
            if status is not None:
                counts = scope['app'].state.request_counts
                counts['total'] += 1
                counts['failed'] += int(status >= 400 or stream_error)
                counts['stream_errors'] += int(stream_error)
            if status is not None and (status >= 400 or stream_error):
                # scope['route'].path is the registered template, never the requested path.
                route = getattr(scope.get('route'), 'path', None) or '(unmatched)'
                entry = {'time': int(time.time()), 'route': route, 'status': status,
                         'kind': 'sse' if stream_error else 'http',
                         'elapsed_ms': round(1000 * (time.monotonic() - started))}
                scope['app'].state.failures.appendleft(entry)
                logger.info('request_failure kind=%s route=%s status=%d elapsed_ms=%d', entry['kind'], route, status, entry['elapsed_ms'])


@router.get('/api/admin/errors')
async def errors(request: Request, token: Token):
    with database() as db:
        administrator(db, token)
    return {'errors': list(request.app.state.failures)}


@router.get('/api/admin/requests')
async def request_counts(request: Request, token: Token):
    with database() as db:
        administrator(db, token)
    return {**request.app.state.request_counts, 'generation_speeds': list(request.app.state.generation_speeds)}
