import difflib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import httpx
from pathlib import Path
from uuid import uuid4

from typing import Protocol
from rich.syntax import Syntax

from shared.project import Finish, InspectWorkspace, ProjectTurn, RunTests, Source, WriteFile, action_parser
from .checkpoint import fingerprints
from .language import text as tr

IMAGE = 'python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016'


def printable(value: str) -> str:
    return ''.join(c if c.isprintable() or c in '\n\t' else '�' for c in value)


def location(root: Path, name: str) -> Path:
    path = Path(name)
    if (path.is_absolute() or path.drive or not path.parts or path.suffix.lower() not in ('.py', '.md', '.txt')
            or any(not re.fullmatch(r'[\w-]+(?:\.[\w-]+)*', p) or Path(p).is_reserved() for p in path.parts)):
        raise ValueError('Нужен относительный путь к PY/MD/TXT без специальных компонентов')
    result = root / path
    for entry in (result, *result.parents):
        if entry.is_symlink() or entry.is_junction():
            raise ValueError('Ссылки и junction запрещены')
    if not result.parent.is_dir():
        raise ValueError('Родительский каталог должен существовать')
    if result.exists() and (not result.is_file() or result.stat().st_nlink != 1):
        raise ValueError('Нужен обычный файл без жёстких ссылок')
    return result


def read_bytes(path: Path) -> bytes | None:
    try:
        with path.open('rb') as stream:
            data = stream.read(48001)
    except FileNotFoundError:
        return None
    if len(data) > 48000:
        raise ValueError('Файл слишком велик')
    return data


def apply_file(root: Path, name: str, original: bytes | None, content: str) -> Path | None:
    path = location(root, name)
    if read_bytes(path) != original:
        raise ValueError(f'Конфликт: {name} изменён вне агента')
    backup = None
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_bytes(content.encode('utf8'))
        if original is None:
            os.link(temp, path)  # exclusive creation, never replace a new user file
        else:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', suffix='.privateai-bak', delete=False) as f:
                backup = Path(f.name)
                f.write(original)
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            if read_bytes(location(root, name)) != original:
                raise ValueError('Конфликт перед заменой')
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return backup


def test_snapshot(files: list[Source], cancelled=lambda: False) -> str:
    docker = shutil.which('docker')
    if not docker:
        raise ValueError('Для изолированного запуска требуется Docker')
    name = 'privateai-test-' + uuid4().hex
    with tempfile.TemporaryDirectory(prefix='privateai-project-') as tmp:
        Path(tmp).chmod(0o755)
        for source in files:
            path = Path(tmp) / source.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.content.encode('utf8'))
            path.chmod(0o644)
        command = [docker, 'run', '--rm', '--pull=never', '--name', name, '--network=none', '--read-only',
                   '--cap-drop=ALL', '--security-opt=no-new-privileges', '--user=65534:65534', '--memory=128m',
                   '--cpus=1', '--pids-limit=32', '--log-driver=none', '--mount', f'type=bind,src={tmp},dst=/work,readonly',
                   '--workdir=/work', IMAGE, 'python', '-B', '-m', 'unittest', 'discover', '-v']
        # Capture bounded output. Keep consuming the pipe to avoid blocking a noisy child.
        import threading
        output = bytearray()
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)

        def drain():
            assert proc.stdout is not None
            with proc.stdout as pipe:
                while block := pipe.read(4096):
                    output.extend(block[:max(0, 8192 - len(output))])

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic()+30
            while True:
                if cancelled(): raise InterruptedError('Контейнерный тест остановлен пользователем')
                if time.monotonic() >= deadline: raise ValueError('Тесты остановлены: превышен лимит 30 с')
                try:
                    code = proc.wait(timeout=.15)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
                subprocess.run([docker, 'rm', '-f', name], capture_output=True, timeout=15)
            reader.join(timeout=3)
        text = printable(output.decode('utf8', errors='replace')).replace('\r', '')
        if code in (125, 126, 127):
            raise ValueError('Не удалось запустить контейнер: ' + text[-800:])
        if not code and not re.search(r'Ran [1-9]\d* tests? in ', text):
            return 'tests failed: не найдено подтверждение выполнения тестов'
        return ('tests passed: ' if code == 0 else 'tests failed: ') + text[-1300:]


def inspect_workspace(files: list[Source], shell: str) -> str:
    if os.name != 'nt':
        raise ValueError('Команда доступна в Windows')
    system = Path(os.environ['SystemRoot']) / 'System32'
    commands = {
        'cmd': [str(system / 'cmd.exe'), '/d', '/u', '/c', 'dir /b /s /a-d'],
        'powershell': [str(system / 'WindowsPowerShell/v1.0/powershell.exe'), '-NoProfile', '-NonInteractive',
                       '-Command', '[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); '
                       'Get-ChildItem -Recurse -File -Name'],
    }
    with tempfile.TemporaryDirectory(prefix='privateai-list-') as tmp:
        for file in files:
            path = location_for_listing(Path(tmp), file.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        try:
            proc = subprocess.run(commands[shell], cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Истекло время ожидания листинга') from exc
        if proc.returncode:
            raise ValueError(f'{shell}: код завершения {proc.returncode}')
        output = proc.stdout.decode('utf-16le' if shell == 'cmd' else 'utf-8-sig').replace(tmp + '\\', '')
        return f'{shell} exit=0: ' + printable(output)[:1300]


def location_for_listing(root: Path, name: str) -> Path:
    path = root / name
    if not path.resolve().is_relative_to(root) or Path(name).is_absolute():
        raise ValueError('Недопустимое имя документа')
    return path


class ProjectDisplay(Protocol):
    def print(self, content: object, /, *, markup: bool = ..., highlight: bool = ...) -> None: ...
    def rule(self, title: str, /) -> None: ...


def workspace_root(root: Path) -> Path:
    if '..' in root.parts:
        raise ValueError('Укажите рабочую область без родительских переходов')
    root = root.absolute()
    if root.drive.startswith('\\\\'):
        raise ValueError('Нужна локальная рабочая область, не сетевой путь')
    if root == Path(root.anchor) or root == Path.home() or not root.is_dir():
        raise ValueError('Выберите конкретный каталог проекта')
    if os.name == 'nt':
        for key in ('SystemRoot', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData'):
            if os.environ.get(key) and root.is_relative_to(Path(os.environ[key])):
                raise ValueError('Системный каталог запрещён')
    elif any(root.is_relative_to(Path(p)) for p in ('/etc','/usr','/bin','/sbin','/boot','/dev','/proc','/sys','/var/lib','/run')):
        raise ValueError('Системный каталог запрещён')
    if any(p.is_symlink() or p.is_junction() for p in (root,*root.parents)):
        raise ValueError('Ссылки и junction запрещены')
    return root


def project(client, root: Path, names: list[str], goal: str, *, approve, console: ProjectDisplay, read_only=False,
            cancelled=lambda: False, trusted=(), saved=None, save=None):
    if set(trusted) - {'inspect_workspace','run_tests'}:
        raise ValueError('Недопустимый доверенный инструмент')
    root = workspace_root(root)
    paths = [location(root, n) for n in names]
    if len(set(paths)) != len(paths) or not 1 <= len(paths) <= 12:
        raise ValueError('Выберите 1–12 различных файлов')
    originals = [read_bytes(p) for p in paths]
    turn = ProjectTurn(goal=goal, files=[Source(name=p.relative_to(root).as_posix(), content=(raw or b'').decode('utf8'))
                                        for p, raw in zip(paths, originals)], results=[])
    if sum(len(f.content) for f in turn.files) > 24000:
        raise ValueError('Суммарный лимит — 24000 символов')
    state = {'workspace': str(root), 'names': names, 'goal': goal, 'server': str(client.base_url),
             'hashes': fingerprints(originals), 'results': [], 'done': False, 'read_only':read_only}
    if saved is not None:
        if saved['done']: raise ValueError('Задача уже завершена')
        if any(state[k] != saved[k] for k in ('workspace','names','goal','server')):
            raise ValueError('Файлы или параметры изменились. Проверьте diff и начните новую задачу')
        # The process may have exited between the atomic file replacement and its receipt.
        pending = saved.get('pending_write')
        if pending and state['hashes'] != saved['hashes']:
            expected = list(saved['hashes'])
            index = pending['index']
            expected[index] = pending['sha256']
            if state['hashes'] == expected:
                saved = {**saved, 'hashes': expected, 'results': [*saved['results'], 'staged: ' + turn.files[index].name]}
        if state['hashes'] != saved['hashes']:
            raise ValueError('Файлы или параметры изменились. Проверьте diff и начните новую задачу')
        # Old checkpoints did not record the original permission mode. Resume those read-only.
        read_only = read_only or saved.get('read_only', True)
        state = {**saved, 'read_only':read_only}; turn.results = list(state['results'])
        state.pop('pending_write', None)
        console.print(f'Возобновление: завершено шагов {len(turn.results)}', markup=False)
        for result in turn.results: console.print(printable(result), markup=False)
    console.print(f'Проект: {root}\nСервер: {client.base_url}', markup=False)
    for f in turn.files:
        console.print(printable(f'{f.name}:\n{f.content}'), markup=False, highlight=False)
    if not approve(tr('Передать выбранные тексты и задачу серверу?', 'Send the selected texts and task to the server?')):
        return
    if trusted and not approve(tr(f'Доверять только {", ".join(trusted)} на снимках этих файлов до выхода?', f'Trust only {", ".join(trusted)} on snapshots of these files until exit?')):
        return
    if save: save(state)
    seen = set()
    started = time.monotonic()
    for number in range(len(turn.results)+1, 13):
        if cancelled(): return
        for attempt in range(2):
            try:
                response = client.post('/api/agent/project', json=turn.model_dump()).raise_for_status()
                break
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code not in (502, 503, 504):
                    raise
                if attempt or cancelled() or not approve(tr('Планировщик недоступен. Повторить запрос один раз?', 'Planner unavailable. Retry the request once?')):
                    raise
                console.print(tr('Повтор запроса к планировщику', 'Retrying planner request'), markup=False)
        action = action_parser.validate_python(response.json())
        if cancelled(): return
        fingerprint = (action.model_dump_json(), tuple(f.content for f in turn.files))
        if fingerprint in seen:
            raise ValueError('Повтор шага без изменения проекта')
        seen.add(fingerprint)
        console.rule(f'{number}/12 · {action.tool} · {time.monotonic()-started:.1f} s')
        if isinstance(action, Finish):
            console.print(printable(action.report), markup=False)
            if save: save({**state, 'done': True})
            return
        if isinstance(action, RunTests):
            if 'run_tests' not in trusted and not approve(tr('Запустить unittest в изолированном Docker на копии выбранных файлов?', 'Run unittest in isolated Docker on copies of the selected files?')):
                return
            observation = test_snapshot(turn.files,cancelled)
            console.print(observation, markup=False)
            if not approve(tr('Передать показанный результат тестов серверу?', 'Send the displayed test result to the server?')):
                return
        elif isinstance(action, InspectWorkspace):
            if 'inspect_workspace' not in trusted and not approve(tr(f'Выполнить фиксированный листинг {action.shell} имён выбранных файлов?', f'Run the fixed {action.shell} listing of selected filenames?')):
                return
            observation = inspect_workspace(turn.files, action.shell)
            console.print(observation, markup=False)
        elif isinstance(action, WriteFile):
            if read_only or action.file > len(paths):
                raise ValueError('Запись не разрешена')
            i = action.file - 1
            source = turn.files[i]
            if action.content == source.content and originals[i] is not None:
                raise ValueError('Пустая правка')
            if sum(len(f.content) for f in turn.files) - len(source.content) + len(action.content) > 24000:
                raise ValueError('Правка превышает бюджет проекта')
            diff = difflib.unified_diff(source.content.splitlines(), action.content.splitlines(), fromfile=source.name,
                                        tofile=source.name, lineterm='')
            console.print(Syntax(printable('\n'.join(diff)), 'diff', word_wrap=True))
            if not approve(tr(f'Записать {source.name} ({len(action.content)} символов)?', f'Write {source.name} ({len(action.content)} characters)?')):
                return
            if save:
                checksum = fingerprints([action.content.encode('utf8')])[0]
                save({**state, 'pending_write': {'index': i, 'sha256': checksum}})
            backup = apply_file(root, source.name, originals[i], action.content)
            if backup:
                console.print(f'Копия: {backup}', markup=False)
            source.content = action.content
            originals[i] = action.content.encode('utf8')
            observation = 'staged: ' + source.name
        turn.results.append(observation)
        state.update(hashes=fingerprints(originals), results=list(turn.results))
        if save: save(state)
    raise ValueError('Исчерпан лимит 12 шагов')
