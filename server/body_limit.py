from starlette.responses import JSONResponse


class BodyLimit:
    """Bound JSON bodies before FastAPI decodes them, including chunked requests."""

    def __init__(self, app, limit: int = 256 * 1024):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] not in ('POST', 'PUT', 'PATCH'):
            return await self.app(scope, receive, send)
        # Sensitive routes accept JSON only. Reject browser form encodings before buffering them.
        if scope['path'] in ('/api/auth/login', '/api/auth/register', '/api/auth/refresh'):
            headers = dict(scope.get('headers', ()))
            if headers.get(b'content-type', b'').split(b';')[0].strip().lower() != b'application/json':
                await JSONResponse({'detail': 'Требуется application/json'}, status_code=415)(scope, receive, send)
                return
        body = bytearray()
        while True:
            event = await receive()
            if event['type'] == 'http.disconnect':
                return
            chunk = event.get('body', b'')
            if len(body) + len(chunk) > self.limit:
                await JSONResponse({'detail': 'Запрос слишком большой'}, status_code=413)(scope, receive, send)
                return
            body.extend(chunk)
            if not event.get('more_body'):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {'type': 'http.request', 'body': bytes(body), 'more_body': False}
            return await receive()

        await self.app(scope, replay, send)
