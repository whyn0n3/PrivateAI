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
            if status is not None and status >= 400:
                # scope['route'].path is the registered template, never the requested path.
                route = getattr(scope.get('route'), 'path', None) or '(unmatched)'
                entry = {'time': int(time.time()), 'route': route, 'status': status,
                         'elapsed_ms': round(1000 * (time.monotonic() - started))}
                scope['app'].state.failures.appendleft(entry)
                logger.info('http_failure route=%s status=%d elapsed_ms=%d', route, status, entry['elapsed_ms'])


@router.get('/api/admin/errors')
async def errors(request: Request, token: Token):
    with database() as db:
        administrator(db, token)
    return {'errors': list(request.app.state.failures)}
