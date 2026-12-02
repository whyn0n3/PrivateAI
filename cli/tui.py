import json
from pathlib import Path
from cli.documents import read_document

import httpx
from textual import on, work
from textual.app import App, ComposeResult, SystemCommand
from textual.suggester import SuggestFromList
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.theme import Theme
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, ListItem, ListView, LoadingIndicator, Markdown, Static, TextArea


class DraftEditor(ModalScreen[str | None]):
    BINDINGS = [('ctrl+enter', 'send', 'Отправить'), ('escape', 'discard', 'Назад')]

    def __init__(self, draft: str, title='Сообщение · Ctrl+Enter отправить · Esc вернуться', read_only=False):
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
            self.notify('Допустимо от 1 до 8192 символов', severity='warning')
            return
        self.dismiss(text)

    def action_discard(self):
        self.dismiss(None)


class Workspace(App):
    TITLE = 'PrivateAI'
    CSS = '''
    Screen { background: $background; }
    #brand { height: 3; padding: 1 2 0 2; color: $accent; text-style: bold; }
    #sidebar { width: 28; background: $panel; padding: 1; }
    #sidebar Label { color: $text-muted; }
    #chats { background: transparent; }
    #body { padding: 1 2; }
    #timeline { height: 1fr; }
    #status { height: 2; color: $accent; }
    #draft { border: tall $accent; }
    #thinking { height: 1; color: $accent; }
    .turn { padding: 1; margin-bottom: 1; background: $panel; }
    .reply { padding: 0 1; margin-bottom: 1; }
    '''
    BINDINGS = [('ctrl+n', 'new_chat', 'Новый'), ('ctrl+s', 'stop', 'Стоп'),
                ('f2', 'sidebar', 'История'), ('f3', 'toggle_theme', 'Тема'), ('f4','edit_draft','Редактор'), ('ctrl+q', 'quit', 'Выход')]

    def __init__(self, client: httpx.AsyncClient, motion: str = 'full'):
        super().__init__()
        tokens = json.loads((Path(__file__).resolve().parents[1] / 'design/tokens/theme.json').read_text('utf8'))
        for variant in ('dark', 'light'):
            colors = tokens[variant]
            self.register_theme(Theme(name='privateai-' + variant, primary=tokens['accent']['primary'],
                                      accent=tokens['accent']['cyan'] if variant == 'dark' else '#5B21B6',
                                      background=colors['background'], surface=colors['surface'], panel=colors['surface'],
                                      foreground=colors['text'], dark=variant == 'dark'))
        self.client = client
        self.animation_level = {'full': 'full', 'reduced': 'basic', 'disabled': 'none'}[motion]
        self.chat: str | None = None
        self.chats: list[dict] = []
        self.busy = False
        self.worker_task = None
        self.profile = 'chat'
        self.model = None
        self.motion = motion
        self.failed_prompt = None
        self.document = None
        self.commands = {'/new':'Новый диалог', '/history':'История', '/theme':'Тема', '/stop':'Остановка',
                         '/status':'Состояние сервера', '/model':'Модели сервера', '/chat':'Профиль Chat',
                         '/code':'Профиль Code', '/help':'Список команд', '/exit':'Выход', '/update':'Проверка обновления'}
        self.commands.update({'/clear':'Очистить экран', '/settings':'Режим анимаций', '/permissions':'Права чата',
                              '/save':'Сохранение истории', '/export':'Экспорт JSON в новый файл', '/retry':'Проверить и повторить запрос',
                              '/attach':'Прикрепить документ', '/detach':'Убрать документ'})

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        for name, title in self.commands.items():
            yield SystemCommand(title, name, lambda cmd=name: self.command(cmd))

    def compose(self) -> ComposeResult:
        yield Static('◈   P R I V A T E   /   A I', id='brand')
        with Horizontal():
            with Vertical(id='sidebar'):
                yield Label('БИБЛИОТЕКА ДИАЛОГОВ')
                yield ListView(id='chats')
            with Vertical(id='body'):
                yield Static('Подключение…', id='status', markup=False)
                with VerticalScroll(id='timeline'):
                    yield Static('Новый диалог\nВведите вопрос, чтобы начать.', classes='turn')
                yield LoadingIndicator(id='thinking')
                yield Input(placeholder='Сообщение или /команда · Ctrl+P палитра', id='draft',
                            suggester=SuggestFromList(self.commands))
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
            self.status(f"Подключено · {result['inference']} · в очереди: {result['queued']}")
        except httpx.HTTPError as exc:
            self.status(f'Ошибка подключения: {exc}')

    def status(self, value: str):
        self.query_one('#status', Static).update(value)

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

    def action_edit_draft(self, initial=None, title='Сообщение · Ctrl+Enter отправить · Esc вернуться'):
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
            self.status('Новый диалог')
            self.query_one(Input).focus()

    @on(ListView.Selected)
    async def open_chat(self, event: ListView.Selected):
        if self.busy or event.list_view.index is None:
            return
        chat = self.chats[event.list_view.index]['id']
        try:
            messages = (await self.client.get('/api/chats/' + chat)).raise_for_status().json()
        except httpx.HTTPError as exc:
            self.status(f'Не удалось открыть диалог: {exc}')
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
        return Static(text, classes='turn', markup=False)

    @on(Input.Submitted)
    async def submit(self, event: Input.Submitted):
        prompt = event.value.strip()
        if prompt.startswith('/'):
            event.input.value = ''; await self.command(prompt); return
        if prompt and not self.busy:
            self.busy = True
            event.input.value = ''
            self.worker_task = self.generate(prompt)

    async def command(self, value):
        name, _, argument = value.partition(' ')
        if name == '/stop': self.action_stop(); return
        if name == '/exit': self.exit(); return
        if self.busy: self.status('Сначала остановите текущий запрос'); return
        if name == '/new': await self.action_new_chat()
        elif name == '/history': self.action_sidebar()
        elif name == '/theme': self.action_toggle_theme()
        elif name == '/help': self.status(' · '.join(self.commands))
        elif name == '/clear':
            await self.query_one('#timeline').remove_children()
            self.status('Экран очищен · история на сервере сохранена')
        elif name == '/permissions':
            self.status('Чат передаёт сообщения на выбранный сервер. Доступ к рабочему столу и изменение файлов не разрешены.')
        elif name == '/detach':
            self.document = None
            self.status('Документ убран')
        elif name == '/attach':
            try:
                selected = read_document(Path(argument.strip()))
            except (OSError, ValueError) as exc:
                self.status(f'Документ не выбран: {exc}'); return
            def attach(text):
                if text is not None:
                    self.document = selected
                    self.status(f'{selected.name} будет отправлен со следующим вопросом · /detach для отмены')
            self.push_screen(DraftEditor(selected.text, f'{selected.name} → {self.client.base_url} · Ctrl+Enter прикрепить · Esc отменить', read_only=True), attach)
        elif name == '/settings':
            levels = {'full': 'full', 'reduced': 'basic', 'disabled': 'none'}
            if argument in levels:
                self.motion = argument
                self.animation_level = levels[argument]
            self.status(f'Анимации: {self.motion} · /settings full|reduced|disabled')
        elif name == '/save':
            self.status(f'Диалог сохранён на сервере: {self.chat}' if self.chat else 'Нет завершённого диалога')
        elif name == '/export':
            if not self.chat or not argument.strip():
                self.status('Откройте диалог и укажите /export путь.json'); return
            try:
                rows = (await self.client.get('/api/chats/' + self.chat)).raise_for_status().json()
                with Path(argument.strip()).open('x', encoding='utf8') as output:
                    json.dump(rows, output, ensure_ascii=False, indent=2)
                self.status('JSON экспортирован')
            except (OSError, ValueError, httpx.HTTPError) as exc:
                self.status(f'Экспорт не выполнен: {exc}')
        elif name == '/retry':
            if self.failed_prompt:
                self.action_edit_draft(self.failed_prompt, 'Проверьте историю перед повтором · Ctrl+Enter отправить ещё раз · Esc отменить')
            else:
                self.status('Нет неудавшегося запроса для повтора')
        elif name == '/update':
            from shared.release import Release, VERSION
            try:
                result = await self.client.get('/api/updates/latest')
                if result.status_code == 404:
                    self.status('Нет опубликованного выпуска'); return
                release = Release.model_validate_json(result.raise_for_status().content)
                self.status(f'Установлено {VERSION} · выпуск {release.version} · подробности: privateai update')
            except (httpx.HTTPError,ValueError) as exc: self.status('Не удалось проверить обновление: '+str(exc))
        elif name in ('/chat','/code'):
            self.profile = name[1:]; self.status('Профиль генерации: ' + self.profile)
        elif name in ('/status','/model'):
            try:
                if name == '/status':
                    s = (await self.client.get('/api/status')).raise_for_status().json()
                    self.status(f"{s['inference']} · активно: {s['active']} · очередь: {s['queued']}")
                else:
                    rows = (await self.client.get('/v1/models')).raise_for_status().json()['data']
                    models = [r['id'] for r in rows]
                    if argument in models: self.model = argument
                    self.status('Модели: ' + ', '.join(models) + ' · выбор: /model ID')
            except httpx.HTTPError as exc: self.status(str(exc))
        else: self.status('Неизвестная команда · /help')

    def action_stop(self):
        if self.worker_task and self.busy:
            self.worker_task.cancel()
            self.status('Остановлено')
            self.busy = False

    @work(exclusive=True)
    async def generate(self, prompt: str):
        self.failed_prompt = prompt
        timeline = self.query_one('#timeline')
        parts: list[str] = []
        speed = None
        answer = Static('', classes='reply', markup=False)
        try:
            self.status('Ожидание ответа…')
            self.query_one('#thinking').display = self.motion == 'full'
            if not self.chat and not list(timeline.query('.reply')):
                await timeline.remove_children()
            document = self.document
            await timeline.mount(self.bubble('user', document.message(prompt) if document else prompt), answer)
            body = {'stream': True, 'chat_id': self.chat, 'messages': [{'role': 'user', 'content': prompt}]}
            if self.model: body['model'] = self.model
            if self.profile == 'code': body['temperature'] = 0.2
            endpoint = '/v1/chat/completions'
            if document:
                endpoint = '/api/chat/document'
                body['document'] = document.model_dump()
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
                            raise ValueError('Сбой генерации')
                        parts.append(chunk['choices'][0]['delta'].get('content', ''))
                        answer.update(''.join(parts))
                        timeline.scroll_end(animate=False)
                else:
                    raise ValueError('Поток оборвался')
            await answer.remove()
            await timeline.mount(self.bubble('assistant', ''.join(parts)))
            timeline.scroll_end(animate=False)
            await self.refresh_chats()
            self.status('Ответ сохранён' if speed is None else f'Ответ сохранён · {speed:g} токенов/с')
        except (httpx.HTTPError, ValueError) as exc:
            self.status(f'Ошибка: {exc}')
        finally:
            self.query_one('#thinking').display = False
            self.busy = False


async def run_workspace(server: str, token: str, motion: str):
    async with httpx.AsyncClient(base_url=server, timeout=150, trust_env=False,
                                 headers={'Authorization': 'Bearer ' + token}) as client:
        await Workspace(client, motion).run_async()
