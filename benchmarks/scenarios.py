"""Preflight probes for a dedicated test account; print only measurements."""
import argparse
import json
import os
import time

import httpx

from cli.main import address


def probe(client, scenario):
    prompt = 'Прочитай числа и назови последнее: ' + '12 34 56 78 ' * 500
    messages = [{'role': 'user', 'content': prompt}]
    payload: dict[str,object] = {'messages':messages, 'max_tokens':16}
    if scenario == 'invalid-role':
        messages[0]['role'] = 'assistant'
        response = client.post('/v1/chat/completions', json=payload)
        return {'ok': response.status_code == 422, 'status': response.status_code}
    if scenario == 'long-context':
        result = client.post('/v1/chat/completions', json=payload).raise_for_status().json()
        try:
            answer = result['choices'][0]['message']['content']
            return {'ok': bool(answer), 'input_chars': len(prompt), 'queue_ms': result['queue_wait_ms']}
        finally:
            client.delete('/api/chats/' + result['chat_id']).raise_for_status()

    payload.update(stream=True, max_tokens=512)
    messages[0]['content'] = 'Подробно перечисли числа от 1 до 200 словами.'
    with client.stream('POST', '/v1/chat/completions', json=payload) as response:
        response.raise_for_status()
        chat = response.headers['x-chat-id']
        for line in response.iter_lines():
            if line.startswith('data: ') and line != 'data: [DONE]':
                if json.loads(line[6:])['choices'][0]['delta'].get('content'):
                    break
        else:
            raise ValueError('No content before disconnect')
    # A follow-up completion takes the same FIFO slot on the one-slot server.
    payload.update(stream=False, max_tokens=8)
    messages[0]['content'] = 'Скажи да.'
    followup = client.post('/v1/chat/completions', json=payload).raise_for_status().json()
    client.delete('/api/chats/' + followup['chat_id']).raise_for_status()
    history = client.get('/api/chats/' + chat)
    if history.status_code == 200:
        client.delete('/api/chats/' + chat).raise_for_status()
        return {'ok': False, 'outcome': 'completed-before-disconnect'}
    if history.status_code != 404:
        history.raise_for_status()
    return {'ok': history.status_code == 404, 'outcome': 'disconnected', 'followup_queue_ms': followup['queue_wait_ms']}


def run(client, label):
    mode = client.get('/ready').raise_for_status().json()['inference']
    for scenario in ('long-context', 'invalid-role', 'disconnect'):
        start = time.perf_counter()
        try:
            result = probe(client, scenario)
        except httpx.HTTPStatusError as exc:
            result = {'ok': False, 'status': exc.response.status_code}
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError) as exc:
            result = {'ok': False, 'error': type(exc).__name__}
        yield {'inference': mode, 'label': label, 'scenario': scenario,
               'elapsed_s': time.perf_counter() - start, **result}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Проверка контекста, отказа и обрыва SSE')
    parser.add_argument('--server', type=address, default='http://127.0.0.1:8000')
    parser.add_argument('--label', default='')
    args = parser.parse_args()
    tokens = os.getenv('PRIVATEAI_BENCH_TOKENS', '').split()
    if not tokens:
        parser.error('Требуется PRIVATEAI_BENCH_TOKENS тестового аккаунта')
    with httpx.Client(base_url=args.server, timeout=210, trust_env=False,
                      headers={'Authorization': 'Bearer ' + tokens[0]}) as client:
        success = True
        for row in run(client, args.label):
            print(json.dumps(row), flush=True)
            success = success and row['ok']
        raise SystemExit(0 if success else 1)
