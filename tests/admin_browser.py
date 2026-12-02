"""Standalone browser acceptance check. Uses only temporary synthetic data."""
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

from server.store import database, initialize, passwords


def run():
    with tempfile.TemporaryDirectory() as directory:
        os.environ.update(PRIVATEAI_DB=str(Path(directory) / 'demo.sqlite3'), PRIVATEAI_ENV='development',
                          PRIVATEAI_INFERENCE='mock')
        initialize()
        password = secrets.token_urlsafe(20)
        with database() as db:
            db.executemany('INSERT INTO users(name,password,admin) VALUES(?,?,?)',
                           [(name, passwords.hash(password), admin) for name, admin in [('demo-admin', 1), ('demo-user', 0)]])
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'server.app:app', '--port', str(port), '--log-level', 'error'])
        try:
            with httpx.Client(base_url=url, trust_env=False) as api:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    try:
                        if api.get('/ready').is_success:
                            break
                    except httpx.ConnectError:
                        time.sleep(.05)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=os.environ.get('PRIVATEAI_BROWSER', 'msedge'))
                page = browser.new_page(reduced_motion='reduce')
                page.goto(url + '/admin/')
                for name in ('demo-user', 'demo-admin'):
                    page.get_by_label('Имя пользователя').fill(name)
                    page.get_by_label('Пароль', exact=True).fill(password)
                    page.get_by_role('button', name='Войти').press('Enter')
                    if name == 'demo-user':
                        expect(page.get_by_role('status').last).to_contain_text('Требуются права')
                        expect(page.get_by_role('button', name='Войти')).to_be_enabled()
                expect(page.get_by_role('heading', name='Обзор сервера')).to_be_visible()
                expect(page.locator('#residency')).to_contain_text('тестовый движок')
                if media := os.getenv('PRIVATEAI_ADMIN_MEDIA'):
                    from io import BytesIO
                    from PIL import Image
                    directory = Path(media); directory.mkdir(parents=True, exist_ok=True)
                    page.set_viewport_size({'width':960,'height':720})
                    page.emulate_media(reduced_motion='no-preference')
                    page.screenshot(path=directory/'admin-after.png',animations='disabled')
                    for button, dialog, filename in [('open-commands','commands','command-palette'), ('new-account','account-dialog','create-account')]:
                        if button == 'new-account': page.get_by_role('link',name='Пользователи').click()
                        # Sample the app's actual CSS animation on its own timeline.
                        page.evaluate('''([button,id]) => { document.getElementById(button).click();
                            const animation=document.getElementById(id).getAnimations()[0];
                            if (!animation) throw Error('Missing dialog animation');
                            animation.pause(); window.captureAnimation=animation; }''',[button,dialog])
                        frames = []
                        for ms in range(0,161,20):
                            page.evaluate('ms => {window.captureAnimation.currentTime=ms}',ms)
                            frames.append(Image.open(BytesIO(page.screenshot())).convert('RGB').resize((720,540)))
                        frames[0].save(directory/(filename+'.gif'),save_all=True,append_images=frames[1:],duration=[100]*8+[1300],loop=0)
                        page.keyboard.press('Escape')
                    page.emulate_media(reduced_motion='reduce')
                page.get_by_role('link',name='Модели').click()
                page.once('dialog',lambda dialog:dialog.accept()); page.get_by_role('button',name='Приостановить новые генерации').click()
                page.once('dialog',lambda dialog:dialog.accept()); page.get_by_role('button',name='Возобновить генерации').click()
                expect(page.get_by_role('button',name='Приостановить новые генерации')).to_be_enabled()
                expect(page.locator('#request-counts')).to_contain_text('аккаунтов: 2')
                page.get_by_role('link',name='Пользователи').click(); page.get_by_role('button',name='Создать пользователя').click()
                page.get_by_label('Имя новой учётной записи').fill('created-user')
                page.get_by_label('Пароль новой учётной записи').fill(secrets.token_urlsafe(18))
                page.get_by_role('button',name='Создать',exact=True).click()
                expect(page.locator('#request-counts')).to_contain_text('аккаунтов: 3')
                page.get_by_role('link',name='Мониторинг',exact=True).click(); page.locator('#monitor summary').first.click()
                expect(page.locator('#performance-value')).to_contain_text('RAM')
                page.get_by_label('Показатель',exact=True).select_option('speed')
                expect(page.locator('#performance-value')).to_have_text('Нет измерений')
                page.keyboard.press('Control+k'); page.get_by_label('Поиск команды').fill('резервная')
                page.get_by_label('Поиск команды').press('Enter')
                expect(page.locator('#backup-status')).to_contain_text('не зарегистрированы')
                page.get_by_role('link',name='Журнал').click(); page.get_by_text('Ошибки HTTP', exact=True).press('Enter')
                expect(page.locator('#errors')).to_contain_text('HTTP 403')
                page.get_by_role('link',name='Мониторинг',exact=True).click(); page.get_by_text('Процессор, память и диск').click()
                expect(page.locator('#system')).to_contain_text('ГиБ')
                expect(page.locator('#point')).to_contain_text('CPU')
                page.get_by_role('link',name='Пользователи').click(); page.get_by_label('Поиск пользователей').fill('missing')
                expect(page.get_by_text('Пользователи не найдены.')).to_be_visible()
                page.get_by_label('Поиск пользователей').fill('demo-user')
                page.get_by_role('button',name='Доступ',exact=True).click()
                page.get_by_label('Лимит запросов').fill('2')
                page.get_by_role('button',name='Сохранить лимит').click()
                expect(page.get_by_text('Лимит сохранён')).to_be_visible()
                page.once('dialog',lambda dialog:dialog.accept('demo-user'))
                page.get_by_role('button',name='Назначить администратором').click()
                expect(page.get_by_text('Роль изменена · нужен новый вход')).to_be_visible()
                page.get_by_role('button',name='Доступ',exact=True).click()
                page.once('dialog',lambda dialog:dialog.accept('demo-user'))
                page.get_by_role('button',name='Снять роль администратора').click()
                page.get_by_label('Действия: demo-user').click(); page.get_by_role('button', name='Заблокировать', exact=True).click()
                page.get_by_role('button', name='Подтвердить').click()
                page.get_by_label('Действия: demo-user').click(); expect(page.get_by_role('button', name='Разблокировать')).to_be_visible()
                page.get_by_label('Поиск пользователей').fill('')
                if screenshot := os.getenv('PRIVATEAI_ADMIN_SCREENSHOT'):
                    page.screenshot(path=screenshot)
                page.set_viewport_size({'width': 390, 'height': 844})
                page.get_by_label('Переключить тему').click()
                page.get_by_label('Анимации', exact=True).select_option('disabled')
                assert page.locator('html').get_attribute('data-motion') == 'disabled'
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                if media:
                    page.get_by_role('link',name='Обзор',exact=True).click()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=Path(media)/'admin-mobile.png',animations='disabled')
                    page.get_by_role('link',name='Пользователи').click()
                page.get_by_role('button', name='Создать приглашение').click()
                expect(page.locator('#code')).to_be_visible()
                page.get_by_label('Поиск пользователей').fill('demo-user')
                page.get_by_role('button', name='Доступ',exact=True).click()
                page.once('dialog', lambda dialog: dialog.accept('demo-user'))
                page.get_by_role('button',name='Удалить аккаунт и диалоги').click()
                expect(page.get_by_text('Аккаунт удалён')).to_be_visible()
                page.get_by_role('button', name='Выйти').click()
                expect(page.get_by_role('button', name='Войти')).to_be_visible()
                assert page.locator('html').get_attribute('data-motion') == 'disabled'
                browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == '__main__':
    run()
