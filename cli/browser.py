from urllib.parse import urlsplit
from cli.language import text as tr
from cli.documents import read_document
from pathlib import Path


def origin(url):
    p = urlsplit(url)
    if not p.hostname or p.username or p.password or p.scheme not in ('https', 'http'):
        raise ValueError(tr('Нужен адрес HTTP(S) без учётных данных', 'Enter an HTTP(S) address without credentials'))
    if p.scheme == 'http' and p.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError(tr('Для удалённого сайта нужен HTTPS', 'Remote sites require HTTPS'))
    return p.scheme, p.hostname, p.port or (443 if p.scheme == 'https' else 80)


def operate(page, role, name, text, approve):
    if role not in ('button', 'textbox', 'link') or not name:
        raise ValueError(tr('Укажите роль button/textbox/link и точное доступное имя', 'Specify button/textbox/link and the exact accessible name'))
    target = page.get_by_role(role, name=name, exact=True)
    if target.count() != 1 or not target.is_visible() or not target.is_enabled():
        raise ValueError(tr('Однозначный доступный элемент не найден', 'No unique accessible control found'))
    target.highlight()
    if not approve(f'{role} · {name} · ' + (tr('ввести показанный текст: ', 'enter displayed text: ') + str(text) if role == 'textbox' else tr('нажать','click'))):
        return tr('Отменено','Cancelled')
    if role == 'textbox':
        if text is None or len(text) > 2048 or target.get_attribute('type') == 'password':
            raise ValueError(tr('Недопустимый ввод', 'Invalid input'))
        target.fill(text, timeout=3000)
        if target.input_value() != text:
            raise ValueError(tr('Текст не подтверждён', 'Text was not verified'))
        return tr('Текст проверен','Text verified')
    target.click(timeout=3000)
    return tr('Нажатие выполнено · ', 'Clicked · ') + page.title()


def browse(url, approve, ask, show):
    from playwright.sync_api import Error, sync_playwright
    scope = origin(url)
    if not approve(tr('Открыть отдельное окно Edge: ', 'Open a separate Edge window: ') + url):
        return
    def route(request):
        try:
            allowed = origin(request.request.url) == scope
        except ValueError:
            allowed = False
        request.continue_() if allowed else request.abort()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=False)
            context = browser.new_context(accept_downloads=False, service_workers='block')
            context.route('**/*', route)
            context.route_web_socket('**/*', lambda socket: socket.close())
            page = context.new_page()
            # Unsolicited popups never become user-approved tabs.
            page.on('popup', lambda popup: popup.close())
            page.goto(url, wait_until='domcontentloaded', timeout=15000)
            while not page.is_closed():
                show(page.locator('body').aria_snapshot()[:4000])
                role = ask(tr('button / textbox / link / scroll / tab / upload, Enter — выход: ', 'button / textbox / link / scroll / tab / upload, Enter to exit: ')).strip()
                if not role:
                    break
                if role == 'tab':
                    tabs = context.pages
                    for i, tab in enumerate(tabs, 1): show(f'{i}. {tab.title()}')
                    choice = ask(tr('Номер или URL новой вкладки: ', 'Tab number or new tab URL: ')).strip()
                    if choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(tabs):
                        page = tabs[int(choice)-1]; page.bring_to_front()
                    else:
                        try:
                            if origin(choice) != scope: raise ValueError(tr('Другой источник не разрешён','Different origin not allowed'))
                            if approve(tr('Открыть вкладку: ', 'Open tab: ') + choice):
                                new = context.new_page(); new.on('popup', lambda popup: popup.close())
                                try: new.goto(choice, wait_until='domcontentloaded', timeout=15000)
                                except Error: new.close(); raise
                                page = new
                        except (Error, ValueError) as exc: show(str(exc))
                    continue
                if role == 'scroll':
                    direction = ask(tr('Направление up/down: ', 'Direction up/down: ')).strip()
                    if direction in ('up','down') and approve(tr('Прокрутить на один экран: ', 'Scroll one screen: ') + direction):
                        y = page.evaluate('(sign) => { window.scrollBy({top:sign * innerHeight,behavior:"instant"}); return scrollY; }', 1 if direction == 'down' else -1)
                        show(f'Y: {y}')
                    continue
                name = ask(tr('Доступное имя: ', 'Accessible name: '))
                if role == 'upload':
                    try:
                        upload_document(page, scope, name, Path(ask(tr('Путь к текстовому документу: ', 'Text document path: '))), approve, show)
                    except (Error, ValueError, OSError) as exc: show(str(exc))
                    continue
                text = ask(tr('Текст: ', 'Text: ')) if role == 'textbox' else None
                try:
                    show(operate(page, role, name, text, approve))
                except (Error, ValueError) as exc:
                    show(str(exc))
            browser.close()
    except Error as exc:
        raise ValueError(tr(f'Браузер: {exc}', f'Browser: {exc}')) from exc


def upload_document(page, scope, label, path, approve, show):
    if origin(page.url) != scope:
        raise ValueError(tr('Другой источник не разрешён', 'Different origin not allowed'))
    field = page.get_by_label(label, exact=True)
    if field.count() != 1 or not field.is_visible() or not field.is_enabled() or field.get_attribute('type') != 'file':
        raise ValueError(tr('Выберите одно видимое поле файла', 'Select one visible file input'))
    document = read_document(path)
    show(document.text)
    if not approve(f'{page.url} · {label} ← {document.name}'):
        return
    if origin(page.url) != scope:
        raise ValueError(tr('Источник изменился', 'Origin changed'))
    field.set_input_files({'name': document.name, 'mimeType':'text/plain', 'buffer':document.text.encode('utf8')}, timeout=3000)
    if field.evaluate('(input) => input.files[0]?.name') != document.name:
        raise ValueError(tr('Выбор файла не подтверждён', 'File selection was not verified'))
