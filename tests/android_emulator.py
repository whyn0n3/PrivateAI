"""Run on a dedicated Android test emulator with the debug APK installed."""
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from server.store import database, initialize, passwords


def run(serial):
    if not re.fullmatch('emulator-[0-9]+', serial):
        raise ValueError('Выберите выделенный тестовый эмулятор')
    def adb(*args):
        return subprocess.check_output(['adb', '-s', serial, *args], timeout=20)

    subprocess.run(['adb','-s',serial,'wait-for-device'],check=True,timeout=90)
    deadline = time.monotonic()+90
    while adb('shell','getprop','sys.boot_completed').strip() != b'1':
        if time.monotonic() >= deadline: raise TimeoutError('Android не завершил загрузку')
        time.sleep(.5)

    def find(text=None, edit=None):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            adb('shell','rm','-f','/data/local/tmp/privateai-ui.xml')
            if b'dumped to:' not in adb('shell','uiautomator','dump','/data/local/tmp/privateai-ui.xml'):
                continue
            nodes = ET.fromstring(adb('shell','cat','/data/local/tmp/privateai-ui.xml')).iter('node')
            matches = [n for n in nodes if n.get('package') == 'ai.privateai.mobile' and (n.get('class') == 'android.widget.EditText' if edit is not None
                                            else text in n.get('text', ''))]
            if text:
                matches.sort(key=lambda n: n.get('text') != text)
            index = edit or 0
            if len(matches) > index:
                return matches[index]
        raise AssertionError(f'Не найден элемент: {text or edit}')

    def tap(node):
        x,y,r,b = map(int,re.findall(r'\d+',node.get('bounds')))
        adb('shell','input','tap',str((x+r)//2),str((y+b)//2))

    def fill(index, value):
        tap(find(edit=index))
        end = time.monotonic() + 8
        while find(edit=index).get('focused') != 'true':
            if time.monotonic() > end: raise AssertionError('Поле не получило фокус')
        adb('shell','input','text',value)
        if b'mInputShown=true' in adb('shell','dumpsys','input_method'):
            adb('shell','input','keyevent','KEYCODE_BACK')

    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(PRIVATEAI_DB=str(Path(tmp)/'test.sqlite3'),PRIVATEAI_ENV='development',PRIVATEAI_INFERENCE='mock')
        initialize(); secret = secrets.token_hex(12)
        with database() as db:
            db.execute('INSERT INTO users(name,password) VALUES(?,?)', ('demo',passwords.hash(secret)))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port = sock.getsockname()[1]
        proc = subprocess.Popen([sys.executable,'-m','uvicorn','server.app:app','--port',str(port),'--log-level','error'])
        base = f'http://127.0.0.1:{port}'
        try:
            adb('reverse',f'tcp:{port}',f'tcp:{port}')
            adb('shell','input','keyevent','KEYCODE_WAKEUP'); adb('shell','wm','dismiss-keyguard')
            adb('shell','am','start','-W','-n','ai.privateai.mobile/.ChatActivity')
            fill(0,base); fill(1,'demo'); fill(2,secret); tap(find('Войти'))
            find('Подключено'); tap(find('Модель')); find('privateai-mock'); find('Температура'); tap(find('Готово'))
            fill(0,'AndroidSmoke'); tap(find('Отправить')); find('Ответ сохранён')
            find('[Mock Inference]')
            with httpx.Client(base_url=base,trust_env=False) as client:
                token = client.post('/api/auth/login', json={'name':'demo','password':secret}).json()['access_token']
                client.headers['Authorization'] = 'Bearer ' + token
                chat = client.get('/api/chats').json()[0]
                assert client.get('/api/chats/'+chat['id']).json()[-1]['content'].endswith('AndroidSmoke')
            Path('docs/screenshots/android-chat.png').write_bytes(adb('exec-out','screencap','-p'))
            adb('shell','am','force-stop','ai.privateai.mobile')
            adb('shell','am','start','-n','ai.privateai.mobile/.ChatActivity'); find('История обновлена')
            tap(find('История')); fill(0,'Smoke'); tap(find('AndroidSmoke')); find('[Mock Inference]'); tap(find('Выйти')); find('Вы вышли')
            print('Android: login, SSE, second device, Keystore restore, history and logout passed')
        finally:
            try: subprocess.run(['adb','-s',serial,'reverse','--remove',f'tcp:{port}'],timeout=10)
            finally: proc.terminate(); proc.wait(10)


if __name__ == '__main__':
    run(sys.argv[1])
