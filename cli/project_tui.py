import threading
import time
from pathlib import Path

import httpx
from rich.syntax import Syntax
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Footer, LoadingIndicator, RichLog, Static

from .project import printable, project
from .language import text as tr


class ProjectWorkspace(App):
    TITLE = tr('PrivateAI · Проект', 'PrivateAI · Project')
    CSS = '''
    Screen { background: #0a0b0e; color: #f1f1f4; }
    #heading { height: 3; padding: 1 2 0 2; color: #a99af8; text-style: bold; }
    #context { height: auto; max-height: 4; padding: 0 2; color: #92949f; }
    RichLog { background: #14161c; padding: 1 2; margin: 1; }
    #question { height: auto; min-height: 2; padding: 0 2; color: #f1f1f4; }
    Horizontal { height: 3; margin: 0 1; }
    #activity { height: 1; }
    #elapsed { height: 1; margin: 0 2; }
    Button { margin-right: 1; }
    '''
    BINDINGS = [('escape', 'stop', tr('Остановить','Stop')), ('ctrl+q', 'quit', tr('Закрыть','Close'))]

    def __init__(self, client: httpx.Client, root: Path, names: list[str], goal: str, read_only=False, motion='full', **options):
        super().__init__()
        self.client, self.root_path, self.names, self.goal = client, root, names, goal
        self.read_only = read_only
        self.options = options
        self.stopped = threading.Event()
        self.decision = threading.Event()
        self.allowed = False
        self.motion = motion
        self.started = time.monotonic()
        self.steps = 0
        self.state_label = 'Pending'

    def compose(self) -> ComposeResult:
        yield Static('◈  PrivateAI   /   Agent', id='heading')
        yield Static(f'{self.root_path.name}   /   {self.goal}', id='context', markup=False)
        yield RichLog(wrap=True, markup=False, highlight=False, max_lines=10000)
        yield Static('', id='elapsed', markup=False)
        yield LoadingIndicator(id='activity')
        yield Static(tr('Подготовка проекта…','Preparing project…'), id='question', markup=False)
        with Horizontal():
            yield Button(tr('Разрешить','Allow'), id='allow', variant='primary', disabled=True)
            yield Button(tr('Остановить','Stop'), id='stop')
            yield Button(tr('Журнал','Log'), id='log-toggle')
        yield Footer()

    def write(self, content):
        self.query_one(RichLog).write(content)

    def print(self, content, **_):
        if not self.stopped.is_set():
            self.call_from_thread(self.write, content if isinstance(content, Syntax) else printable(str(content)))

    def rule(self, title):
        self.steps += 1
        self.print('━━  ' + title)

    def update_activity(self):
        self.query_one('#elapsed', Static).update(f'{self.state_label} · {self.steps}/12 · {int(time.monotonic()-self.started)} s')
        self.query_one('#activity').display = self.motion == 'full' and self.state_label == 'Running'

    @on(Button.Pressed, '#log-toggle')
    def toggle_log(self):
        log = self.query_one(RichLog); log.display = not log.display

    def prompt(self, question):
        self.state_label = 'Pending'; self.update_activity()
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
        self.state_label = 'Running'; self.update_activity()
        self.query_one('#allow', Button).disabled = True
        self.query_one('#question', Static).update(tr('Выполняется подтверждённый шаг…','Running approved step…'))
        self.allowed = True
        self.decision.set()

    @on(Button.Pressed, '#stop')
    def action_stop(self):
        self.state_label = 'Stopped'; self.update_activity()
        self.stopped.set(); self.decision.set()
        self.query_one('#allow', Button).disabled = True
        self.query_one('#question', Static).update(tr('Новые действия запрещены','Further actions blocked'))

    def on_unmount(self):
        self.stopped.set(); self.decision.set()

    def on_mount(self):
        self.update_activity()
        self.clock = self.set_interval(1, self.update_activity)
        self.run_task()

    @work(thread=True)
    def run_task(self):
        try:
            project(self.client, self.root_path, self.names, self.goal, approve=self.approve,
                    console=self, read_only=self.read_only, cancelled=self.stopped.is_set, **self.options)
            result = tr('Остановлено','Stopped') if self.stopped.is_set() else tr('Задача завершена','Task finished')
            self.state_label = 'Stopped' if self.stopped.is_set() else 'Completed'
        except (ValueError, OSError, httpx.HTTPError) as exc:
            result = tr('Ошибка: ','Error: ') + printable(str(exc))
            self.state_label = 'Failed'
        if not self.stopped.is_set():
            self.call_from_thread(self.query_one('#question', Static).update, result)
            self.call_from_thread(self.update_activity)
            self.call_from_thread(self.clock.pause)
