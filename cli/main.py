import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

# Support the historical `python cli/main.py` entry point as well as `python -m cli.main`.
if __package__ in (None, '') and not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import keyring


def address(value: str) -> str:
    url = urlsplit(value)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ('', '/') or url.scheme not in ('http', 'https')):
        raise argparse.ArgumentTypeError('Укажите адрес сервера без пути и учётных данных')
    if url.scheme == 'http' and url.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise argparse.ArgumentTypeError('Для удалённого сервера требуется HTTPS')
    return value.rstrip('/')


def visible(text: str) -> str:
    return ''.join(c for c in text if c.isprintable() or c in '\n\t')


def stream(client: httpx.Client, prompt: str, chat: str | None, document=None) -> str:
    body = {'stream': True, 'messages': [{'role': 'user', 'content': prompt}], 'chat_id': chat}
    endpoint = '/v1/chat/completions'
    if document is not None:
        body['document'] = document.model_dump()
        endpoint = '/api/chat/document'
    with client.stream('POST', endpoint, json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line == 'data: [DONE]':
                print()
                return response.headers['x-chat-id']
            if line.startswith('data: '):
                chunk = json.loads(line[6:])
                if 'error' in chunk:
                    raise ValueError('Сервер прервал генерацию. Проверьте /ready.')
                delta = chunk['choices'][0]['delta']
                print(visible(delta.get('content', '')), end='', flush=True)
    raise ValueError('Соединение закрыто до окончания ответа')


def main():
    if not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding='utf-8')
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(prog='privateai', description='PrivateAI · терминальный клиент')
    from shared.release import VERSION
    parser.add_argument('--version', action='version', version='PrivateAI '+VERSION)
    parser.add_argument('--server', type=address, default=os.getenv('PRIVATEAI_SERVER', 'http://127.0.0.1:8000'))
    commands = parser.add_subparsers(dest='command', required=True)
    login = commands.add_parser('login')
    login.add_argument('name')
    login.add_argument('--device', default='PrivateAI CLI')
    commands.add_parser('register').add_argument('name')
    for name in ('invite', 'status', 'logout', 'chat', 'sessions', 'keys', 'users', 'update'):
        commands.add_parser(name)
    commands.add_parser('history').add_argument('--search', default='')
    for name in ('revoke-session', 'revoke-key'):
        commands.add_parser(name).add_argument('id', type=public_id)
    for name in ('block', 'unblock'):
        commands.add_parser(name).add_argument('user_id', type=int)
    create = commands.add_parser('create-key')
    create.add_argument('label')
    create.add_argument('--days', type=int, default=30)
    export = commands.add_parser('export')
    export.add_argument('chat_id', type=public_id)
    export.add_argument('file', type=Path)
    ask = commands.add_parser('ask')
    vision = commands.add_parser('vision',help='Анализ выбранного скриншота с локальным предпросмотром')
    vision.add_argument('file',type=Path)
    vision.add_argument('question')
    commands.add_parser('ocr', help='Распознать текст локально без отправки изображения').add_argument('file', type=Path)
    agent = commands.add_parser('agent', help='Анализ выбранных TXT/Markdown в режиме чтения')
    agent.add_argument('goal')
    agent.add_argument('files', type=Path, nargs='+')
    code = commands.add_parser('code', help='Редактировать выбранные файлы проекта с проверкой diff')
    code.add_argument('goal')
    code.add_argument('files', nargs='+')
    code.add_argument('--workspace', required=True, type=Path)
    code.add_argument('--read-only', action='store_true')
    code.add_argument('--save-task', action='store_true')
    resume = commands.add_parser('resume', help='Возобновить локальную проектную задачу')
    resume.add_argument('task_id', type=public_id)
    resume.add_argument('--read-only', action='store_true')
    resume.add_argument('--tui', action='store_true')
    for cmd in (code, resume):
        cmd.add_argument('--trust', choices=['run_tests','inspect_workspace'], action='append', default=[])
    code.add_argument('--tui', action='store_true', help='Полноэкранный просмотр шагов, diff и подтверждений')
    commands.add_parser('tui').add_argument('--motion', choices=['full', 'reduced', 'disabled'], default='full')
    ask.add_argument('prompt')
    ask.add_argument('--chat-id')
    ask.add_argument('--document', type=Path, help='Добавить текстовый файл до 8192 байт после предпросмотра')
    commands.add_parser('show').add_argument('chat_id', type=public_id)
    computer = commands.add_parser('computer', help='Локальная панель Windows UI Automation')
    computer.add_argument('--model', action='store_true')
    computer.add_argument('--motion', choices=['full','reduced','disabled'], default='full')
    commands.add_parser('browser', help='Семантическое управление отдельным окном Edge').add_argument('url')
    args = parser.parse_args()
    service = 'PrivateAI:' + args.server
    try:
        if args.command == 'ocr':
            from cli.vision import recognize
            print(visible(recognize(args.file)) or 'Текст не найден')
            return
        if args.command == 'computer':
            from cli.computer import panel
            if args.model:
                token = os.getenv('PRIVATEAI_TOKEN') or keyring.get_password(service, 'session')
                if not token: raise ValueError('Сначала выполните login')
                panel(args.server, token, motion=args.motion)
            else:
                panel(motion=args.motion)
            return
        if args.command == 'browser':
            from cli.browser import browse
            browse(args.url, lambda q: input(visible(q) + ' [да/нет] ').strip().casefold() == 'да',
                   input, lambda s: print(visible(s)))
            return
        with httpx.Client(base_url=args.server, timeout=150, trust_env=False) as client:
            if args.command in ('login', 'register'):
                body = {'name': args.name, 'password': getpass.getpass('Пароль: ')}
                if args.command == 'register':
                    body['invite'] = getpass.getpass('Приглашение: ')
                else:
                    body['device'] = args.device
                result = client.post('/api/auth/' + args.command, json=body).raise_for_status().json()
                if args.command == 'login':
                    keyring.set_password(service, 'session', result['access_token'])
                    print('Вход выполнен.')
                else:
                    print('Аккаунт создан. Выполните login.')
                return
            token = os.getenv('PRIVATEAI_TOKEN') or keyring.get_password(service, 'session')
            if not token:
                raise ValueError('Сначала выполните login')
            client.headers['Authorization'] = 'Bearer ' + token
            if args.command == 'update':
                from cli.update import update
                update(client,confirm=lambda q:input(q+' [да/нет] ').strip().casefold()=='да',show=lambda s:print(visible(s)))
            elif args.command in ('code', 'resume'):
                from contextlib import nullcontext
                from cli.checkpoint import checkpoint
                from cli.project import project
                from rich.console import Console
                store = (checkpoint(args.task_id) if args.command == 'resume' else
                         checkpoint() if args.save_task else nullcontext((None,None,None)))
                with store as (task_id, saved, save):
                    if task_id: print('ID задачи:', task_id)
                    if saved:
                        args.workspace, args.files, args.goal = Path(saved['workspace']), saved['names'], saved['goal']
                    options = dict(read_only=args.read_only, trusted=args.trust, saved=saved, save=save)
                    if args.tui:
                        from cli.project_tui import ProjectWorkspace
                        ProjectWorkspace(client, args.workspace, args.files, args.goal, **options).run()
                    else:
                        project(client, args.workspace, args.files, args.goal, console=Console(), **options,
                                approve=lambda question: input(question + ' [да/нет] ').strip().casefold() == 'да')
            elif args.command == 'vision':
                from cli.vision import analyze
                print(visible(analyze(client, args.file, args.question)))
            elif args.command == 'agent':
                from cli.agent import analyze, snapshot
                documents = snapshot(args.files)
                print('Сервер:', args.server)
                for name, text in documents:
                    print(visible(f'Документ: {name}\n{text}\n'))
                if input('Передать эти документы серверу для этой задачи? [да/нет] ').strip().casefold() != 'да':
                    return
                print(visible(analyze(client, args.goal, documents, lambda s: print(visible(s)))))
            elif args.command == 'tui':
                from cli.tui import run_workspace
                asyncio.run(run_workspace(args.server, token, args.motion))
            elif args.command == 'ask':
                document = None
                if args.document:
                    from shared.document import Document
                    if not args.document.is_file():
                        raise ValueError('Выберите обычный файл')
                    with args.document.open('rb') as source:
                        content = source.read(8193)
                    if len(content) > 8192:
                        raise ValueError('Документ больше 8192 байт')
                    document = Document(name=args.document.name, text=content.decode('utf-8-sig'))
                    print(f'{visible(document.name)} → {args.server}\n{visible(document.text)}')
                    if input('Сохранить этот документ в истории чата на сервере? [да/нет] ').strip().casefold() != 'да':
                        return
                stream(client, args.prompt, args.chat_id, document)
            elif args.command == 'chat':
                from rich.console import Console
                from rich.panel import Panel
                Console().print(Panel('Чат · /new — новый диалог · /exit — выход', title='PrivateAI', border_style='cyan'))
                chat = None
                while True:
                    prompt = input('› ').strip()
                    if prompt == '/exit':
                        break
                    if prompt == '/new':
                        chat = None
                    elif prompt:
                        chat = stream(client, prompt, chat)
            elif args.command == 'logout':
                client.post('/api/auth/logout').raise_for_status()
                if not os.getenv('PRIVATEAI_TOKEN'):
                    keyring.delete_password(service, 'session')
                print('Сессия отозвана.')
            elif args.command == 'invite':
                print(client.post('/api/admin/invites').raise_for_status().json()['invite'])
            elif args.command == 'create-key':
                result = client.post('/api/keys', json={'label': args.label, 'days': args.days}).raise_for_status()
                print(result.json()['key'])
            elif args.command in ('revoke-key', 'revoke-session'):
                path = '/api/keys/' if args.command == 'revoke-key' else '/api/auth/sessions/'
                client.delete(path + args.id).raise_for_status()
                print('Доступ отозван.')
            elif args.command in ('block', 'unblock'):
                client.patch(f'/api/admin/users/{args.user_id}', json={'blocked': args.command == 'block'}).raise_for_status()
                print('Статус аккаунта обновлён.')
            elif args.command == 'export':
                messages = client.get('/api/chats/' + args.chat_id).raise_for_status().json()
                with args.file.open('x', encoding='utf8') as output:
                    json.dump(messages, output, ensure_ascii=False, indent=2)
                print('Диалог экспортирован.')
            else:
                route = {'status': '/api/status', 'history': '/api/chats',
                         'sessions': '/api/auth/sessions', 'keys': '/api/keys', 'users': '/api/admin/users',
                         'show': '/api/chats/' + getattr(args, 'chat_id', '')}[args.command]
                result = client.get(route).raise_for_status().json()
                if args.command == 'history' and args.search:
                    result = [r for r in result if args.search.casefold() in r['title'].casefold()]
                print(visible(json.dumps(result, ensure_ascii=False, indent=2)))
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except (OSError, httpx.HTTPError, ValueError, keyring.errors.KeyringError) as exc:
        sys.exit(visible(str(exc)))


def public_id(value: str) -> str:
    if len(value) != 32 or any(c not in '0123456789abcdef' for c in value):
        raise argparse.ArgumentTypeError('Нужен полный ID из списка')
    return value


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    main()
