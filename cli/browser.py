from urllib.parse import urlsplit
from cli.language import text as tr


def origin(url):
    p = urlsplit(url)
    if not p.hostname or p.username or p.password or p.scheme not in ('https', 'http'):
        raise ValueError('Нужен адрес HTTP(S) без учётных данных')
    if p.scheme == 'http' and p.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Для удалённого сайта нужен HTTPS')
    return p.scheme, p.hostname, p.port or (443 if p.scheme == 'https' else 80)


def operate(page, role, name, text, approve):
    if role not in ('button', 'textbox', 'link') or not name:
        raise ValueError('Укажите роль button/textbox/link и точное доступное имя')
    target = page.get_by_role(role, name=name, exact=True)
    if target.count() != 1 or not target.is_visible() or not target.is_enabled():
        raise ValueError('Однозначный доступный элемент не найден')
    target.highlight()
    if not approve(f'{role} · {name} · ' + (tr('ввести показанный текст: ', 'enter displayed text: ') + str(text) if role == 'textbox' else tr('нажать','click'))):
        return tr('Отменено','Cancelled')
    if role == 'textbox':
        if text is None or len(text) > 2048 or target.get_attribute('type') == 'password':
            raise ValueError('Недопустимый ввод')
        target.fill(text, timeout=3000)
        if target.input_value() != text:
            raise ValueError('Текст не подтверждён')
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
            context.on('page', lambda popup: popup.close())
            page.goto(url, wait_until='domcontentloaded', timeout=15000)
            while not page.is_closed():
                show(page.locator('body').aria_snapshot()[:4000])
                role = ask(tr('Роль: button / textbox / link, Enter — выход: ', 'Role: button / textbox / link, Enter to exit: ')).strip()
                if not role:
                    break
                name = ask(tr('Доступное имя: ', 'Accessible name: '))
                text = ask(tr('Текст: ', 'Text: ')) if role == 'textbox' else None
                try:
                    show(operate(page, role, name, text, approve))
                except (Error, ValueError) as exc:
                    show(str(exc))
            browser.close()
    except Error as exc:
        raise ValueError(f'Браузер: {exc}') from exc
