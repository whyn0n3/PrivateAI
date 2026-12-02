"""Small reproducible RU/EN/code checks; never execute model output."""
import argparse
import ast
import json
import os
import re
import time

import httpx

from cli.main import address


def python_answer(text):
    match = re.fullmatch(r'```(?:python)?\s*\n(.*?)\n```', text.strip(), re.S)
    source = match.group(1) if match else text.strip()
    try:
        statements = ast.parse(source).body
    except (SyntaxError, ValueError, RecursionError):
        return False
    if len(statements) != 1 or not isinstance(statements[0], ast.FunctionDef):
        return False
    fn = statements[0]
    if (fn.name != 'add' or [arg.arg for arg in fn.args.args] != ['a','b'] or len(fn.body) != 1
            or fn.decorator_list or fn.args.defaults or fn.args.posonlyargs or fn.args.kwonlyargs
            or fn.args.kwarg or fn.args.vararg or fn.returns or any(arg.annotation for arg in fn.args.args)):
        return False
    statement = fn.body[0]
    expr = getattr(statement, 'value', None)
    return (isinstance(statement, ast.Return) and isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add)
            and isinstance(expr.left, ast.Name) and isinstance(expr.right, ast.Name)
            and sorted([expr.left.id, expr.right.id]) == sorted(arg.arg for arg in fn.args.args))


def cases():
    def exact_json(text):
        obj = json.loads(text)
        return obj == {'n':42} and type(obj['n']) is int
    return [('ru', 'Верни только число: сколько минут в двух часах?', lambda s: s.strip() == '120'),
            ('en', 'Return only the opposite of east in English.', lambda s: s.strip().lower() == 'west'),
            ('json', 'Return only JSON with one key n whose integer value is 42.',
             exact_json),
            ('code', 'Write only a Python function add(a,b) returning their sum as one return statement.', python_answer)]


def run(client, label, rounds):
    mode = client.get('/ready').raise_for_status().json()['inference']
    for number in range(1, rounds+1):
        for name, question, validate in cases():
            start = time.monotonic()
            result = {'label': label, 'inference': mode, 'round': number, 'case': name, 'passed': False}
            try:
                reply = client.post('/v1/chat/completions', json={'messages':[{'role':'user','content':question}],
                    'temperature':0, 'max_tokens':128}).raise_for_status().json()
                try:
                    result['passed'] = validate(reply['choices'][0]['message']['content'])
                    result['tokens_per_second'] = reply.get('tokens_per_second')
                finally:
                    client.delete('/api/chats/'+reply['chat_id']).raise_for_status()
            except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError) as exc:
                result.update(passed=False, error=type(exc).__name__)
            yield {**result,'elapsed_s':round(time.monotonic()-start,3)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Одинаковый контрольный набор для сравнения GGUF')
    parser.add_argument('--server', type=address, default='http://127.0.0.1:8000')
    parser.add_argument('--label', required=True)
    parser.add_argument('--rounds', type=int, default=1)
    args = parser.parse_args()
    tokens = os.getenv('PRIVATEAI_BENCH_TOKENS','').split()
    if not tokens or args.rounds < 1: parser.error('Нужен токен тестового пользователя и положительное число раундов')
    with httpx.Client(base_url=args.server, headers={'Authorization':'Bearer '+tokens[0]}, timeout=210, trust_env=False) as client:
        passed = True
        for result in run(client,args.label,args.rounds):
            print(json.dumps(result),flush=True)
            passed = passed and result['passed']
        raise SystemExit(0 if passed else 1)
