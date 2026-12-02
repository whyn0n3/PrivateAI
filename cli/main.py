import argparse
import asyncio
import getpass
import json
import os
import sys
import io
from pathlib import Path
from urllib.parse import urlsplit

# Support the historical `python cli/main.py` entry point as well as `python -m cli.main`.
if __package__ in (None, '') and not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import keyring
from cli.language import text as tr


def address(value: str) -> str:
    url = urlsplit(value)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ('', '/') or url.scheme not in ('http', 'https')):
        raise argparse.ArgumentTypeError(tr('Укажите адрес сервера без пути и учётных данных', 'Enter a server address without a path or credentials'))
    if url.scheme == 'http' and url.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise argparse.ArgumentTypeError(tr('Для удалённого сервера требуется HTTPS', 'Remote servers require HTTPS'))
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
                    raise ValueError(tr('Сервер прервал генерацию. Проверьте /ready.', 'Generation interrupted. Check /ready.'))
                delta = chunk['choices'][0]['delta']
                print(visible(delta.get('content', '')), end='', flush=True)
    raise ValueError(tr('Соединение закрыто до окончания ответа', 'Connection closed before the reply was complete'))


def main():
    language_parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    language_parser.add_argument('--lang', choices=('ru', 'en'), default=os.getenv('PRIVATEAI_LANGUAGE', 'ru'))
    language_parser.add_argument('--server')
    language_parser.add_argument('rest', nargs=argparse.REMAINDER)
    language, _ = language_parser.parse_known_args()
    os.environ['PRIVATEAI_LANGUAGE'] = language.lang
    if isinstance(sys.stdin, io.TextIOWrapper) and not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding='utf-8')
    if isinstance(sys.stdout, io.TextIOWrapper) and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(prog='privateai', description=tr('PrivateAI · терминальный клиент', 'PrivateAI · terminal client'))
    from shared.release import VERSION
    parser.add_argument('--lang', choices=('ru', 'en'), default=language.lang, help=tr('Язык интерфейса', 'Interface language'))
    parser.add_argument('--version', action='version', version='PrivateAI '+VERSION)
    parser.add_argument('--server', type=address, default=os.getenv('PRIVATEAI_SERVER', 'http://127.0.0.1:8000'))
    commands = parser.add_subparsers(dest='command', required=True)
    files = commands.add_parser('files',help=tr('Локальные операции в рабочей области','Local workspace file operations'))
    files.add_argument('--workspace', required=True, type=Path)
    files.add_argument('action', choices=['copy','move','delete','mkdir'])
    files.add_argument('source'); files.add_argument('destination',nargs='?')
    commands.add_parser('licenses', help=tr('Лицензии зависимостей клиента', 'Client dependency notices'))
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
    vision = commands.add_parser('vision',help=tr('Анализ выбранного скриншота с локальным предпросмотром', 'Analyze a screenshot after local preview'))
    vision.add_argument('file',type=Path)
    vision.add_argument('question')
    ocr = commands.add_parser('ocr', help=tr('Распознать текст локально без отправки изображения', 'Recognize text locally without uploading the image'))
    ocr.add_argument('file', type=Path)
    ocr.add_argument('--words', action='store_true', help=tr('Вывести JSON с координатами слов на исходном изображении', 'Print JSON word coordinates in the original image'))
    agent = commands.add_parser('agent', help=tr('Анализ выбранных TXT/Markdown в режиме чтения', 'Read-only analysis of selected TXT/Markdown files'))
    agent.add_argument('goal')
    agent.add_argument('files', type=Path, nargs='+')
    code = commands.add_parser('code', help=tr('Редактировать выбранные файлы проекта с проверкой diff', 'Edit selected project files after reviewing the diff'))
    code.add_argument('goal')
    code.add_argument('files', nargs='+')
    code.add_argument('--workspace', required=True, type=Path)
    code.add_argument('--read-only', action='store_true')
    code.add_argument('--save-task', action='store_true')
    resume = commands.add_parser('resume', help=tr('Возобновить локальную проектную задачу', 'Resume a local project task'))
    resume.add_argument('task_id', type=public_id)
    resume.add_argument('--read-only', action='store_true')
    resume.add_argument('--tui', action='store_true')
    for cmd in (code, resume):
        cmd.add_argument('--motion', choices=['full','reduced','disabled'], default='full')
        cmd.add_argument('--trust', choices=['run_tests','inspect_workspace'], action='append', default=[])
    code.add_argument('--tui', action='store_true', help=tr('Полноэкранный просмотр шагов, diff и подтверждений', 'Full-screen steps, diffs and approvals'))
    commands.add_parser('tui').add_argument('--motion', choices=['full', 'reduced', 'disabled'], default='full')
    ask.add_argument('prompt')
    ask.add_argument('--chat-id')
    ask.add_argument('--document', type=Path, help=tr('Добавить текстовый файл до 8192 байт после предпросмотра', 'Attach a text file up to 8192 bytes after preview'))
    commands.add_parser('show').add_argument('chat_id', type=public_id)
    computer = commands.add_parser('computer', help=tr('Локальная панель Windows UI Automation', 'Local Windows UI Automation panel'))
    computer.add_argument('--model', action='store_true')
    computer.add_argument('--motion', choices=['full','reduced','disabled'], default='full')
    commands.add_parser('browser', help=tr('Семантическое управление отдельным окном Edge', 'Semantic controls for a separate Edge window')).add_argument('url')
    args = parser.parse_args()
    service = 'PrivateAI:' + args.server
    try:
        if args.command == 'files':
            from cli.workspace_files import operate
            print(visible(operate(args.workspace,args.action,args.source,args.destination,
                lambda q: input(visible(q)+tr(' [да/нет] ',' [yes/no] ')).strip().casefold() == tr('да','yes'))))
            return
        if args.command == 'licenses':
            directory = Path(getattr(sys, '_MEIPASS')) / 'cli' if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1] / 'build'
            notices = directory / 'THIRD-PARTY-NOTICES.txt'
            print(notices.read_text('utf8')); return
        if args.command == 'ocr':
            from cli.vision import recognize
            print(visible(recognize(args.file, args.words)) or tr('Текст не найден', 'No text found'))
            return
        if args.command == 'computer':
            from cli.computer import panel
            if args.model:
                token = os.getenv('PRIVATEAI_TOKEN') or keyring.get_password(service, 'session')
                if not token: raise ValueError(tr('Сначала выполните login', 'Sign in with login first'))
                panel(args.server, token, motion=args.motion)
            else:
                panel(motion=args.motion)
            return
        if args.command == 'browser':
            from cli.browser import browse
            browse(args.url, lambda q: input(visible(q) + tr(' [да/нет] ', ' [yes/no] ')).strip().casefold() == tr('да', 'yes'),
                   input, lambda s: print(visible(s)))
            return
        with httpx.Client(base_url=args.server, timeout=150, trust_env=False) as client:
            if args.command in ('login', 'register'):
                body = {'name': args.name, 'password': getpass.getpass(tr('Пароль: ', 'Password: '))}
                if args.command == 'register':
                    body['invite'] = getpass.getpass(tr('Приглашение: ', 'Invitation: '))
                else:
                    body['device'] = args.device
                result = client.post('/api/auth/' + args.command, json=body).raise_for_status().json()
                if args.command == 'login':
                    keyring.set_password(service, 'session', result['access_token'])
                    print(tr('Вход выполнен.', 'Signed in.'))
                else:
                    print(tr('Аккаунт создан. Выполните login.', 'Account created. Sign in using login.'))
                return
            token = os.getenv('PRIVATEAI_TOKEN') or keyring.get_password(service, 'session')
            if not token:
                raise ValueError(tr('Сначала выполните login', 'Sign in with login first'))
            client.headers['Authorization'] = 'Bearer ' + token
            if args.command == 'update':
                from cli.update import update
                update(client,confirm=lambda q:input(q+tr(' [да/нет] ', ' [yes/no] ')).strip().casefold()==tr('да', 'yes'),show=lambda s:print(visible(s)))
            elif args.command in ('code', 'resume'):
                from contextlib import nullcontext
                from cli.checkpoint import checkpoint
                from cli.project import project
                from rich.console import Console
                store = (checkpoint(args.task_id) if args.command == 'resume' else
                         checkpoint() if args.save_task else nullcontext((None,None,None)))
                with store as (task_id, saved, save):
                    if task_id: print(tr('ID задачи:', 'Task ID:'), task_id)
                    if saved:
                        args.workspace, args.files, args.goal = Path(saved['workspace']), saved['names'], saved['goal']
                    options = dict(read_only=args.read_only, trusted=args.trust, saved=saved, save=save)
                    if args.tui:
                        from cli.project_tui import ProjectWorkspace
                        ProjectWorkspace(client, args.workspace, args.files, args.goal, motion=args.motion, **options).run()
                    else:
                        project(client, args.workspace, args.files, args.goal, console=Console(), **options,
                                approve=lambda question: input(question + tr(' [да/нет] ', ' [yes/no] ')).strip().casefold() == tr('да', 'yes'))
            elif args.command == 'vision':
                from cli.vision import analyze as analyze_image
                print(visible(analyze_image(client, args.file, args.question)))
            elif args.command == 'agent':
                from cli.agent import analyze, snapshot
                documents = snapshot(args.files)
                print(tr('Сервер:', 'Server:'), args.server)
                for name, text in documents:
                    print(visible(tr(f'Документ: {name}\n{text}\n', f'Document: {name}\n{text}\n')))
                if input(tr('Передать эти документы серверу для этой задачи? [да/нет] ', 'Send these documents to the server for this task? [yes/no] ')).strip().casefold() != tr('да', 'yes'):
                    return
                print(visible(analyze(client, args.goal, documents, lambda s: print(visible(s)))))
            elif args.command == 'tui':
                from cli.tui import run_workspace
                asyncio.run(run_workspace(args.server, token, args.motion))
            elif args.command == 'ask':
                document = None
                if args.document:
                    from cli.documents import read_document
                    document = read_document(args.document)
                    print(f'{visible(document.name)} → {args.server}\n{visible(document.text)}')
                    if input(tr('Сохранить этот документ в истории чата на сервере? [да/нет] ', 'Save this document in the conversation on the server? [yes/no] ')).strip().casefold() != tr('да', 'yes'):
                        return
                stream(client, args.prompt, args.chat_id, document)
            elif args.command == 'chat':
                from rich.console import Console
                from rich.panel import Panel
                Console().print(Panel(tr('Чат · /new — новый диалог · /exit — выход', 'Chat · /new for a new conversation · /exit to leave'), title='PrivateAI', border_style='cyan'))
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
                print(tr('Сессия отозвана.', 'Session revoked.'))
            elif args.command == 'invite':
                print(client.post('/api/admin/invites').raise_for_status().json()['invite'])
            elif args.command == 'create-key':
                result = client.post('/api/keys', json={'label': args.label, 'days': args.days}).raise_for_status()
                print(result.json()['key'])
            elif args.command in ('revoke-key', 'revoke-session'):
                path = '/api/keys/' if args.command == 'revoke-key' else '/api/auth/sessions/'
                client.delete(path + args.id).raise_for_status()
                print(tr('Доступ отозван.', 'Access revoked.'))
            elif args.command in ('block', 'unblock'):
                client.patch(f'/api/admin/users/{args.user_id}', json={'blocked': args.command == 'block'}).raise_for_status()
                print(tr('Статус аккаунта обновлён.', 'Account status updated.'))
            elif args.command == 'export':
                messages = client.get('/api/chats/' + args.chat_id).raise_for_status().json()
                with args.file.open('x', encoding='utf8') as output:
                    json.dump(messages, output, ensure_ascii=False, indent=2)
                print(tr('Диалог экспортирован.', 'Conversation exported.'))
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
        raise argparse.ArgumentTypeError(tr('Нужен полный ID из списка', 'Use the full ID from the list'))
    return value


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    main()
