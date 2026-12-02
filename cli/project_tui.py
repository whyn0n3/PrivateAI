import threading
from pathlib import Path

import httpx
from rich.syntax import Syntax
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Footer, RichLog, Static

from .project import printable, project
from .language import text as tr


class ProjectWorkspace(App):
    TITLE = tr('PrivateAI · Проект', 'PrivateAI · Project')
    CSS = '''
    Screen { background: #080b12; }
    #heading { height: 3; padding: 1 2 0 2; color: #22d3ee; text-style: bold; }
    RichLog { background: #111827; padding: 1 2; margin: 0 1; }
    #question { height: auto; min-height: 2; padding: 0 2; color: #f8fafc; }
    Horizontal { height: 3; margin: 0 1; }
    Button { margin-right: 1; }
    '''
    BINDINGS = [('escape', 'stop', tr('Остановить','Stop')), ('ctrl+q', 'quit', tr('Закрыть','Close'))]

    def __init__(self, client: httpx.Client, root: Path, names: list[str], goal: str, read_only=False, **options):
        super().__init__()
        self.client, self.root_path, self.names, self.goal = client, root, names, goal
        self.read_only = read_only
        self.options = options
        self.stopped = threading.Event()
        self.decision = threading.Event()
        self.allowed = False

    def compose(self) -> ComposeResult:
        yield Static(tr('◈   PRIVATE AI   /   РАБОТА С ПРОЕКТОМ','◈   PRIVATE AI   /   PROJECT'), id='heading')
        yield RichLog(wrap=True, markup=False, highlight=False, max_lines=10000)
        yield Static(tr('Подготовка проекта…','Preparing project…'), id='question', markup=False)
        with Horizontal():
            yield Button(tr('Разрешить','Allow'), id='allow', variant='primary', disabled=True)
            yield Button(tr('Остановить','Stop'), id='stop')
        yield Footer()

    def write(self, content):
        self.query_one(RichLog).write(content)

    def print(self, content, **_):
        if not self.stopped.is_set():
            self.call_from_thread(self.write, content if isinstance(content, Syntax) else printable(str(content)))

    def rule(self, title):
        self.print('━━  ' + title)

    def prompt(self, question):
        self.query_one('#question', Static).update(question)
        self.query_one('#allow', Button).disabled = False
        self.query_one('#stop', Button).focus()

    def approve(self, question):
        self.allowed = False
        self.decision.clear()
        if self.stopped.is_set():
            return False
        self.call_from_thread(self.prompt, question)
        self.decision.wait()
        return self.allowed and not self.stopped.is_set()

    @on(Button.Pressed, '#allow')
    def accept(self):
        self.query_one('#allow', Button).disabled = True
        self.query_one('#question', Static).update(tr('Выполняется подтверждённый шаг…','Running approved step…'))
        self.allowed = True
        self.decision.set()

    @on(Button.Pressed, '#stop')
    def action_stop(self):
        self.stopped.set(); self.decision.set()
        self.query_one('#allow', Button).disabled = True
        self.query_one('#question', Static).update(tr('Новые действия запрещены','Further actions blocked'))

    def on_unmount(self):
        self.stopped.set(); self.decision.set()

    @work(thread=True)
    def on_mount(self):
        try:
            project(self.client, self.root_path, self.names, self.goal, approve=self.approve,
                    console=self, read_only=self.read_only, cancelled=self.stopped.is_set, **self.options)
            result = tr('Остановлено','Stopped') if self.stopped.is_set() else tr('Задача завершена','Task finished')
        except (ValueError, OSError, httpx.HTTPError) as exc:
            result = tr('Ошибка: ','Error: ') + printable(str(exc))
        if not self.stopped.is_set():
            self.call_from_thread(self.query_one('#question', Static).update, result)
