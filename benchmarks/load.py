"""Run with dedicated synthetic accounts; never log tokens or chat contents."""
import argparse
import asyncio
import json
import os
import statistics
import time

import httpx

from cli.main import address


async def run(base: str, tokens: list[str], rounds: int, label: str = ''):
    async with httpx.AsyncClient(base_url=base, timeout=210, trust_env=False) as client:
        mode = (await client.get('/ready')).raise_for_status().json()['inference']

        async def sample(token: str):
            headers = {'Authorization': 'Bearer ' + token}
            body = {'messages': [{'role': 'user', 'content': 'Перечисли четыре времени года.'}],
                    'stream': True, 'max_tokens': 64}
            start = time.perf_counter()
            first = None
            speed = None
            try:
                async with client.stream('POST', '/v1/chat/completions', headers=headers, json=body) as r:
                    r.raise_for_status()
                    wait = r.headers.get('X-Queue-Wait-Ms')
                    async for line in r.aiter_lines():
                        if line == 'data: [DONE]' and first is not None:
                            chat = r.headers['x-chat-id']
                            break
                        if line.startswith('data: '):
                            chunk = json.loads(line[6:])
                            if 'tokens_per_second' in chunk:
                                speed = chunk['tokens_per_second']
                            if first is None and chunk['choices'][0]['delta'].get('content'):
                                first = time.perf_counter() - start
                    else:
                        return {'error': 'incomplete'}
                elapsed = time.perf_counter() - start
                (await client.delete('/api/chats/' + chat, headers=headers)).raise_for_status()
                return {'ttft': first, 'elapsed': elapsed, 'queue_ms': float(wait) if wait is not None else None,
                        'tokens_per_second': speed}
            except httpx.HTTPStatusError as exc:
                return {'error': str(exc.response.status_code)}
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                return {'error': type(exc).__name__}

        for count in (1, 2, 5, 10):
            results = []
            for _ in range(rounds):
                results.extend(await asyncio.gather(*(sample(tokens[i % len(tokens)]) for i in range(count))))
            ok = [x for x in results if 'elapsed' in x]
            waits = [x['queue_ms'] for x in ok if x['queue_ms'] is not None]
            speeds = [x['tokens_per_second'] for x in ok if x['tokens_per_second'] is not None]
            print(json.dumps({'inference': mode, 'label':label, 'clients': count, 'accounts': min(len(tokens), count),
                              'attempts': len(results), 'success': len(ok),
                              'mean_ttft_s': statistics.mean(x['ttft'] for x in ok) if ok else None,
                              'mean_total_s': statistics.mean(x['elapsed'] for x in ok) if ok else None,
                               'mean_queue_ms': statistics.mean(waits) if waits else None,
                              'mean_tokens_per_second': statistics.mean(speeds) if speeds else None,
                              'errors': [x['error'] for x in results if 'error' in x]}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Нагрузка на тестовый сервер PrivateAI')
    p.add_argument('--server', type=address, default='http://127.0.0.1:8000')
    p.add_argument('--rounds', type=int, default=3)
    p.add_argument('--label',default='',help='Например Q4-context4096-kvf16')
    args = p.parse_args()
    tokens = os.getenv('PRIVATEAI_BENCH_TOKENS', '').split()
    if not tokens or args.rounds < 1:
        p.error('Укажите PRIVATEAI_BENCH_TOKENS и положительное число раундов')
    asyncio.run(run(args.server, tokens, args.rounds,args.label))
