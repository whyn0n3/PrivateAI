import json
import os
import subprocess
import sys
from typing import Literal
from textual.worker import Worker
from shared.document import Document
from pathlib import Path
from cli.documents import read_document
from textual.events import Key
from cli.language import text as tr

import httpx
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult, SystemCommand
from textual.suggester import SuggestFromList
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.theme import Theme
from textual.screen import ModalScreen
from textual.widgets import Collapsible, Footer, Input, Label, ListItem, ListView, LoadingIndicator, Markdown, Static, TextArea


MOTION_LEVELS: dict[str, Literal['full','basic','none']] = {'full':'full', 'reduced':'basic', 'disabled':'none'}


class DraftEditor(ModalScreen[str | None]):
    BINDINGS = [('ctrl+enter', 'send', tr('Отправить', 'Send')), ('escape', 'discard', tr('Назад', 'Back'))]

    def __init__(self, draft: str, title=tr('Сообщение · Ctrl+Enter отправить · Esc вернуться', 'Message · Ctrl+Enter to send · Esc to go back'), read_only=False):
        super().__init__()
        self.draft = draft
        self.editor_title = title
        self.preview_only = read_only

    def compose(self) -> ComposeResult:
        yield Label(self.editor_title)
        yield TextArea(self.draft, id='long-draft', soft_wrap=True, read_only=self.preview_only)
        yield Footer()

    def on_mount(self):
        self.query_one(TextArea).focus()

    def action_send(self):
        text = self.query_one(TextArea).text
        if not 1 <= len(text.strip()) <= 8192:
            self.notify(tr('Допустимо от 1 до 8192 символов', 'Enter 1–8192 characters'), severity='warning')
            return
        self.dismiss(text)

    def action_discard(self):
        self.dismiss(None)


class Workspace(App):
    TITLE = 'PrivateAI'
    CSS = '''
    Screen { background: $background; }
    #brand { height: 3; padding: 0 2; content-align: left middle; color: $text; border-bottom: solid $panel; }
    #sidebar { width: 25%; min-width: 20; max-width: 32; background: $panel; padding: 1 2; }
    #sidebar Label { color: $text-muted; }
    #chats { background: transparent; }
    #body { padding: 0 2; }
    #timeline { height: 1fr; }
    #status { height: auto; max-height: 3; color: $text-muted; padding: 0 1; }
    #draft { background: $panel; border: none; border-left: tall $accent; padding: 1; height: 3; }
    #welcome { height: auto; padding: 2 1; color: $text-muted; }
    #thinking { height: 1; color: $accent; }
    .turn { padding: 0 1; margin: 1 0 1 0; color: $text; }
    .reply { padding: 0 1; margin-bottom: 1; }
    '''
    BINDINGS = [('ctrl+n', 'new_chat', tr('Новый', 'New')), ('ctrl+s', 'stop', tr('Стоп', 'Stop')),
                ('f2', 'sidebar', tr('История', 'History')), ('f3', 'toggle_theme', tr('Тема', 'Theme')), ('f4','edit_draft',tr('Редактор', 'Editor')), ('ctrl+q', 'quit', tr('Выход', 'Exit'))]

    def __init__(self, client: httpx.AsyncClient, motion: str = 'full'):
        super().__init__()
        tokens = json.loads((Path(__file__).resolve().parents[1] / 'design/tokens/theme.json').read_text('utf8'))
        for variant in ('dark', 'light'):
            colors = tokens[variant]
            self.register_theme(Theme(name='privateai-' + variant, primary=colors['accent'],
                                      accent=colors['accent'],
                                      background=colors['background'], surface=colors['surface'], panel=colors['surface'],
                                      foreground=colors['text'], dark=variant == 'dark'))
        self.client = client
        self.animation_level = MOTION_LEVELS[motion]
        self.chat: str | None = None
        self.chats: list[dict] = []
        self.busy = False
        self.worker_task: Worker | None = None
        self.profile = 'chat'
        self.effort = None
        self.model = None
        self.motion = motion
        self._narrow = False
        self.failed_prompt: str | None = None
        self.document: Document | None = None
        self.input_history: list[str] = []
        self.history_cursor = 0
        self.unsubmitted = ''
        self.commands = {'/new':tr('Новый диалог', 'New conversation'), '/history':tr('История', 'History'), '/theme':tr('Тема', 'Theme'), '/stop':tr('Остановка', 'Stop'),
                         '/status':tr('Состояние сервера', 'Server status'), '/model':tr('Модели сервера', 'Server models'), '/chat':tr('Профиль Chat', 'Chat profile'),
                         '/code':tr('Профиль Code', 'Code profile'), '/help':tr('Список команд', 'Command list'), '/exit':tr('Выход', 'Exit'), '/update':tr('Проверка обновления', 'Check for updates')}
        self.commands.update({'/clear':tr('Очистить экран', 'Clear screen'), '/settings':tr('Режим анимаций', 'Motion settings'), '/permissions':tr('Права чата', 'Chat permissions'),
                              '/save':tr('Сохранение истории', 'Saved conversation'), '/export':tr('Экспорт JSON в новый файл', 'Export JSON to a new file'), '/retry':tr('Проверить и повторить запрос', 'Review and retry a request'),
                              '/attach':tr('Прикрепить документ', 'Attach document'), '/detach':tr('Убрать документ', 'Remove document')})
        self.commands.update({'/agent':tr('Анализ документа', 'Analyze a document'),
                              '/computer':tr('Локальная панель управления', 'Local computer controls')})

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        for name, title in self.commands.items():
            yield SystemCommand(title, name, lambda cmd=name: self.command(cmd))

    def compose(self) -> ComposeResult:
        yield Static('[b]◈  PrivateAI[/b]   /   ' + tr('Диалог','Conversation'), id='brand')
        with Horizontal():
            with Vertical(id='sidebar'):
                yield Label(tr('История диалогов', 'Conversations'))
                yield ListView(id='chats')
            with Vertical(id='body'):
                with VerticalScroll(id='timeline'):
                    yield Static(tr('Начните диалог\n\nЗадайте вопрос или выберите команду · Ctrl+P', 'Start a conversation\n\nAsk a question or choose a command · Ctrl+P'), id='welcome')
                yield LoadingIndicator(id='thinking')
                yield Input(placeholder=tr('Сообщение или /команда · Ctrl+P палитра', 'Message or /command · Ctrl+P for command palette'), id='draft',
                            suggester=SuggestFromList(self.commands))
                yield Static(tr('Подключение…', 'Connecting…'), id='status', markup=False)
        yield Footer()

    async def on_mount(self):
        self.theme = 'privateai-dark'
        self.query_one('#thinking').display = False
        if self.motion != 'disabled':
            brand = self.query_one('#brand'); brand.styles.opacity = 0.3
            brand.styles.animate('opacity', 1, duration=0.16 if self.motion == 'full' else 0.08)
        self.query_one('#draft').focus()
        self.query_one('#sidebar').display = self.size.width >= 80
        try:
            await self.refresh_chats()
            result = (await self.client.get('/api/status')).raise_for_status().json()
            self.status(tr(f"Подключено · {result['inference']} · в очереди: {result['queued']}", f"Connected · {result['inference']} · queued: {result['queued']}"))
        except httpx.HTTPError as exc:
            self.status(tr(f'Ошибка подключения: {exc}', f'Connection failed: {exc}'))

    def status(self, value: str):
        self.query_one('#status', Static).update(value)

    def on_resize(self, event):
        if self.query('#sidebar') and (event.size.width < 80) != self._narrow:
            self._narrow = event.size.width < 80
            self.query_one('#sidebar').display = not self._narrow

    async def refresh_chats(self):
        chats = (await self.client.get('/api/chats')).raise_for_status().json()
        view = self.query_one(ListView)
        await view.clear()
        self.chats = chats
        await view.extend(ListItem(Label(chat['title'], markup=False)) for chat in chats)

    def action_sidebar(self):
        panel = self.query_one('#sidebar')
        panel.display = not panel.display
        self.query_one('#chats' if panel.display else '#draft').focus()

    def action_toggle_theme(self):
        self.theme = 'privateai-light' if self.theme == 'privateai-dark' else 'privateai-dark'

    def action_edit_draft(self, initial=None, title=tr('Сообщение · Ctrl+Enter отправить · Esc вернуться', 'Message · Ctrl+Enter to send · Esc to go back')):
        if self.busy: return
        draft = self.query_one('#draft',Input)
        def send(text):
            if text is not None and not self.busy:
                draft.value = ''
                self.busy = True
                self.worker_task = self.generate(text)
        self.push_screen(DraftEditor(draft.value if initial is None else initial, title), send)

    async def action_new_chat(self):
        if not self.busy:
            self.chat = None
            self.failed_prompt = None
            self.document = None
            await self.query_one('#timeline').remove_children()
            self.status(tr('Новый диалог', 'New conversation'))
            self.query_one(Input).focus()

    @on(ListView.Selected)
    async def open_chat(self, event: ListView.Selected):
        if self.busy or event.list_view.index is None:
            return
        chat = self.chats[event.list_view.index]['id']
        try:
            messages = (await self.client.get('/api/chats/' + chat)).raise_for_status().json()
        except httpx.HTTPError as exc:
            self.status(tr(f'Не удалось открыть диалог: {exc}', f'Could not open conversation: {exc}'))
            return
        timeline = self.query_one('#timeline')
        await timeline.remove_children()
        for message in messages:
            await timeline.mount(self.bubble(message['role'], message['content']))
        self.chat = chat
        self.failed_prompt = None
        self.document = None
        timeline.scroll_end(animate=False)
        self.query_one(Input).focus()

    def bubble(self, role: str, text: str):
        if role == 'assistant':
            return Markdown(text, classes='reply', open_links=False)
        message = Text(tr('Вы','You') + '\n', style='')
        message.stylize('bold', 0, len(message)-1)
        message.append(text)
        return Static(message, classes='turn', markup=False)

    @on(Input.Submitted)
    async def submit(self, event: Input.Submitted):
        prompt = event.value.strip()
        if prompt and (not self.input_history or self.input_history[-1] != prompt):
            self.input_history = [*self.input_history[-49:], prompt]
        self.history_cursor = len(self.input_history)
        if prompt.startswith('/'):
            event.input.value = ''; await self.command(prompt); return
        if prompt and not self.busy:
            self.busy = True
            event.input.value = ''
            self.worker_task = self.generate(prompt)

    def on_key(self, event: Key):
        if event.key not in ('up', 'down') or not self.input_history:
            return
        draft = self.query_one('#draft', Input)
        if self.focused is not draft:
            return
        if self.history_cursor == len(self.input_history):
            self.unsubmitted = draft.value
        step = -1 if event.key == 'up' else 1
        self.history_cursor = min(len(self.input_history), max(0, self.history_cursor + step))
        draft.value = self.unsubmitted if self.history_cursor == len(self.input_history) else self.input_history[self.history_cursor]
        draft.cursor_position = len(draft.value)
        event.stop()
        event.prevent_default()

    async def command(self, value):
        name, _, argument = value.partition(' ')
        if name == '/stop': self.action_stop(); return
        if name == '/exit': self.exit(); return
        if self.busy and name != '/status': self.status(tr('Сначала остановите текущий запрос', 'Stop the current request first')); return
        if name == '/new': await self.action_new_chat()
        elif name in ('/agent', '/computer'):
            if name == '/computer' and (argument.strip() or sys.platform != 'win32'):
                self.status(tr('Доступно на Windows: /computer без аргументов', 'On Windows use /computer without arguments')); return
            if name == '/agent' and not argument.strip():
                self.status(tr('Укажите /agent путь к документу.txt', 'Use /agent path to document.txt')); return
            binary = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, str(Path(__file__).with_name('main.py'))]
            try:
                with self.suspend():
                    env = os.environ.copy()
                    if name == '/agent':
                        goal = input(tr('Задача анализа (Enter — отмена): ', 'Analysis goal (Enter to cancel): ')).strip()
                        if not goal: return
                        token = self.client.headers['Authorization'].removeprefix('Bearer ')
                        env['PRIVATEAI_TOKEN'] = token
                        args = ['--server', str(self.client.base_url), 'agent', '--', goal, argument.strip()]
                    else:
                        env.pop('PRIVATEAI_TOKEN', None)
                        args = ['computer']
                    completed = subprocess.run([*binary, *args], env=env)
                    if name == '/agent': input(tr('Enter — назад к чату', 'Press Enter to return to chat'))
                self.status(tr('Код завершения: ', 'Exit status: ') + str(completed.returncode))
            except (OSError, EOFError, KeyboardInterrupt):
                self.status(tr('Локальная операция прервана', 'Local operation interrupted'))
        elif name == '/history': self.action_sidebar()
        elif name == '/theme': self.action_toggle_theme()
        elif name == '/help': self.status(' · '.join(self.commands))
        elif name == '/clear':
            await self.query_one('#timeline').remove_children()
            self.status(tr('Экран очищен · история на сервере сохранена', 'Screen cleared · server history retained'))
        elif name == '/permissions':
            self.status(tr('Чат передаёт сообщения на выбранный сервер. Доступ к рабочему столу и изменение файлов не разрешены.', 'Chat sends messages to the selected server. Desktop access and file changes are not allowed.'))
        elif name == '/detach':
            self.document = None
            self.status(tr('Документ убран', 'Document removed'))
        elif name == '/attach':
            try:
                selected = read_document(Path(argument.strip()))
            except (OSError, ValueError) as exc:
                self.status(tr(f'Документ не выбран: {exc}', f'Document not selected: {exc}')); return
            def attach(text):
                if text is not None:
                    self.document = selected
                    self.status(tr(f'{selected.name} будет отправлен со следующим вопросом · /detach для отмены', f'{selected.name} will accompany the next question · /detach to cancel'))
            self.push_screen(DraftEditor(selected.text, tr(f'{selected.name} → {self.client.base_url} · Ctrl+Enter прикрепить · Esc отменить', f'{selected.name} → {self.client.base_url} · Ctrl+Enter to attach · Esc to cancel'), read_only=True), attach)
        elif name == '/settings':
            levels = MOTION_LEVELS
            if argument in levels:
                self.motion = argument
                self.animation_level = levels[argument]
            self.status(tr(f'Анимации: {self.motion} · /settings full|reduced|disabled', f'Motion: {self.motion} · /settings full|reduced|disabled'))
        elif name == '/save':
            self.status(tr(f'Диалог сохранён на сервере: {self.chat}', f'Conversation saved on server: {self.chat}') if self.chat else tr('Нет завершённого диалога', 'No completed conversation'))
        elif name == '/export':
            if not self.chat or not argument.strip():
                self.status(tr('Откройте диалог и укажите /export путь.json', 'Open a conversation and enter /export path.json')); return
            try:
                rows = (await self.client.get('/api/chats/' + self.chat)).raise_for_status().json()
                with Path(argument.strip()).open('x', encoding='utf8') as output:
                    json.dump(rows, output, ensure_ascii=False, indent=2)
                self.status(tr('JSON экспортирован', 'JSON exported'))
            except (OSError, ValueError, httpx.HTTPError) as exc:
                self.status(tr(f'Экспорт не выполнен: {exc}', f'Export failed: {exc}'))
        elif name == '/retry':
            if self.failed_prompt:
                self.action_edit_draft(self.failed_prompt, tr('Проверьте историю перед повтором · Ctrl+Enter отправить ещё раз · Esc отменить', 'Check history before retrying · Ctrl+Enter to resend · Esc to cancel'))
            else:
                self.status(tr('Нет неудавшегося запроса для повтора', 'No failed request to retry'))
        elif name == '/update':
            from shared.release import Release, VERSION
            try:
                result = await self.client.get('/api/updates/latest')
                if result.status_code == 404:
                    self.status(tr('Нет опубликованного выпуска', 'No published release')); return
                release = Release.model_validate_json(result.raise_for_status().content)
                self.status(tr(f'Установлено {VERSION} · выпуск {release.version} · подробности: privateai update', f'Installed {VERSION} · release {release.version} · details: privateai update'))
            except (httpx.HTTPError,ValueError) as exc: self.status(tr('Не удалось проверить обновление: ', 'Update check failed: ')+str(exc))
        elif name in ('/chat','/code'):
            self.profile = name[1:]; self.status(tr('Профиль генерации: ', 'Generation profile: ') + self.profile)
        elif name == '/reasoning':
            try:
                rows = (await self.client.get('/v1/models')).raise_for_status().json()['data']
                efforts = next((r.get('reasoning_efforts', []) for r in rows if self.model in (None, r['id'])), [])
                if argument in efforts:
                    self.effort = argument
                self.status(tr('Рассуждения', 'Reasoning') + f" · {self.effort or 'default'} · " + ', '.join(efforts))
            except httpx.HTTPError as exc:
                self.status(str(exc))
        elif name in ('/status','/model'):
            try:
                if name == '/status':
                    s = (await self.client.get('/api/status')).raise_for_status().json()
                    summary = tr(f"{s['inference']} · активно: {s['active']} · очередь: {s['queued']}", f"{s['inference']} · active: {s['active']} · queued: {s['queued']}")
                    positions = ', '.join(str(n) for n in s.get('positions', []))
                    self.status(summary + (tr(' · ваши позиции: ', ' · your positions: ') + positions if positions else ''))
                else:
                    rows = (await self.client.get('/v1/models')).raise_for_status().json()['data']
                    models = [r['id'] for r in rows]
                    if argument in models: self.model = argument
                    self.status(tr('Модели: ', 'Models: ') + ', '.join(models) + tr(' · выбор: /model ID', ' · select with /model ID'))
            except httpx.HTTPError as exc: self.status(str(exc))
        else: self.status(tr('Неизвестная команда · /help', 'Unknown command · /help'))

    def action_stop(self):
        if self.worker_task and self.busy:
            self.worker_task.cancel()
            self.status(tr('Остановлено', 'Stopped'))
            self.busy = False

    @work(exclusive=True)
    async def generate(self, prompt: str):
        self.failed_prompt = prompt
        timeline = self.query_one('#timeline')
        parts: list[str] = []
        speed = None
        answer = Static('', classes='reply', markup=False)
        try:
            self.status(tr('Ожидание ответа…', 'Waiting for reply…'))
            self.query_one('#thinking').display = self.motion == 'full'
            if not self.chat and not list(timeline.query('.reply')):
                await timeline.remove_children()
            document = self.document
            await timeline.mount(self.bubble('user', document.message(prompt) if document else prompt), answer)
            body: dict[str, object] = {'stream': True, 'chat_id': self.chat, 'messages': [{'role': 'user', 'content': prompt}]}
            if self.model: body['model'] = self.model
            if self.effort: body['reasoning_effort'] = self.effort
            if self.profile == 'code': body['temperature'] = 0.2
            endpoint = '/v1/chat/completions'
            if document:
                endpoint = '/api/chat/document'
                body['document'] = document.model_dump()
            reasoning_parts = []
            reasoning_text = Static(markup=False)
            async with self.client.stream('POST', endpoint, json=body) as result:
                result.raise_for_status()
                async for line in result.aiter_lines():
                    if line == 'data: [DONE]':
                        self.chat = result.headers['x-chat-id']
                        self.failed_prompt = None
                        self.document = None
                        break
                    if line.startswith('data: '):
                        chunk = json.loads(line[6:])
                        if 'tokens_per_second' in chunk:
                            speed = chunk['tokens_per_second']
                        if 'error' in chunk:
                            raise ValueError(tr('Сбой генерации', 'Generation failed'))
                        delta = chunk['choices'][0]['delta']
                        if delta.get('reasoning_content'):
                            if not reasoning_parts:
                                await timeline.mount(Collapsible(reasoning_text, title=tr('Рассуждения', 'Reasoning')), before=answer)
                            reasoning_parts.append(delta['reasoning_content'])
                            reasoning_text.update(''.join(reasoning_parts))
                        parts.append(delta.get('content', ''))
                        answer.update(''.join(parts))
                        timeline.scroll_end(animate=False)
                else:
                    raise ValueError(tr('Поток оборвался', 'Stream interrupted'))
            await answer.remove()
            await timeline.mount(self.bubble('assistant', ''.join(parts)))
            timeline.scroll_end(animate=False)
            await self.refresh_chats()
            self.status(tr('Ответ сохранён', 'Reply saved') if speed is None else tr(f'Ответ сохранён · {speed:g} токенов/с', f'Reply saved · {speed:g} tokens/s'))
        except (httpx.HTTPError, ValueError) as exc:
            self.status(tr(f'Ошибка: {exc}', f'Error: {exc}'))
        finally:
            self.query_one('#thinking').display = False
            self.busy = False


async def run_workspace(server: str, token: str, motion: str):
    async with httpx.AsyncClient(base_url=server, timeout=150, trust_env=False,
                                 headers={'Authorization': 'Bearer ' + token}) as client:
        await Workspace(client, motion).run_async()
