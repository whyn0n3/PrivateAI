import asyncio
import time
from collections import Counter
from contextlib import asynccontextmanager

from fastapi import HTTPException, Request


class GenerationQueue:
    """FIFO admission. All changes run on the single API event loop."""

    def __init__(self, capacity: int = 64, per_user: int = 3, account_limit=None, authorize=None):
        self.capacity = capacity
        self.per_user = per_user
        self.account_limit = account_limit
        self.authorize = authorize
        self.pending: dict[object, int] = {}
        self.active: int | None = None
        self.users: Counter[int] = Counter()
        self.changed = asyncio.Condition()
        self.accepting = True

    def positions(self, owner: int) -> list[int]:
        return [i for i, user in enumerate(self.pending.values(), 1) if user == owner]

    @asynccontextmanager
    async def slot(self, owner: int, request: Request):
        arrival = time.monotonic()
        if not self.accepting:
            raise HTTPException(503, 'Приём новых генераций приостановлен для обслуживания')
        limit = self.account_limit(owner) if self.account_limit else self.per_user
        if len(self.pending) >= self.capacity or self.users[owner] >= limit:
            raise HTTPException(429, 'Очередь заполнена')
        ticket = object()
        self.pending[ticket] = owner
        self.users[owner] += 1
        acquired = False
        try:
            async with asyncio.timeout(120), self.changed:
                while self.active is not None or next(iter(self.pending)) is not ticket:
                    if await request.is_disconnected():
                        raise HTTPException(499, 'Клиент отключился')
                    try:
                        await asyncio.wait_for(self.changed.wait(), 0.5)
                    except TimeoutError:
                        pass
                del self.pending[ticket]
                if self.authorize:
                    self.authorize(request, owner)
                self.active = owner
                acquired = True
            yield time.monotonic() - arrival
        except TimeoutError as exc:
            raise HTTPException(504, 'Истекло время ожидания') from exc
        finally:
            self.pending.pop(ticket, None)
            self.users[owner] -= 1
            if not self.users[owner]:
                del self.users[owner]
            if acquired:
                self.active = None
            async with self.changed:
                self.changed.notify_all()
