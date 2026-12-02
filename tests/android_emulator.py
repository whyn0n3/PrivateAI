"""Run on a dedicated Android test emulator with the debug APK installed."""
import os
import hashlib
import json
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from uuid import uuid4
from pathlib import Path

import httpx

from server.store import database, initialize, passwords


def run(serial, vision=False, update_apk=None, screenshot=None, upgrade_apk=None):
    if not re.fullmatch('emulator-[0-9]+', serial):
        raise ValueError('Выберите выделенный тестовый эмулятор')
    def adb(*args):
        return subprocess.check_output(['adb', '-s', serial, *args], timeout=20)

    subprocess.run(['adb','-s',serial,'wait-for-device'],check=True,timeout=90)
    deadline = time.monotonic()+90
    while adb('shell','getprop','sys.boot_completed').strip() != b'1':
        if time.monotonic() >= deadline: raise TimeoutError('Android не завершил загрузку')
        time.sleep(.5)

    def find(text=None, edit=None, picker=False):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            adb('shell','rm','-f','/data/local/tmp/privateai-ui.xml')
            try:
                result = adb('shell','uiautomator','dump','/data/local/tmp/privateai-ui.xml')
            except subprocess.CalledProcessError as error:
                if error.returncode == 137: continue
                raise
            if b'dumped to:' not in result:
                continue
            nodes = ET.fromstring(adb('shell','cat','/data/local/tmp/privateai-ui.xml')).iter('node')
            packages = ('com.google.android.documentsui','com.android.documentsui') if picker else ('ai.privateai.mobile',)
            matches = [n for n in nodes if n.get('package') in packages and (n.get('class') == 'android.widget.EditText' if edit is not None
                                            else text in n.get('text', '') or text in n.get('content-desc',''))]
            if text:
                matches.sort(key=lambda n: text not in (n.get('text'), n.get('content-desc')))
            index = edit or 0
            if len(matches) > index:
                return matches[index]
        raise AssertionError(f'Не найден элемент: {text or edit}')

    def tap(node):
        x,y,r,b = map(int,re.findall(r'\d+',node.get('bounds')))
        adb('shell','input','tap',str((x+r)//2),str((y+b)//2))

    def fill(index, value, replace=False):
        tap(find(edit=index))
        end = time.monotonic() + 8
        while find(edit=index).get('focused') != 'true':
            if time.monotonic() > end: raise AssertionError('Поле не получило фокус')
        if replace: adb('shell','input','keycombination','113','29')
        adb('shell','input','text',value)
        if b'mInputShown=true' in adb('shell','dumpsys','input_method'):
            adb('shell','input','keyevent','KEYCODE_BACK')

    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(PRIVATEAI_DB=str(Path(tmp)/'test.sqlite3'),PRIVATEAI_ENV='development',PRIVATEAI_INFERENCE='mock')
        if update_apk:
            root = Path(tmp)/'releases'
            version = '0.1.1'
            folder = root/version
            folder.mkdir(parents=True)
            apk = folder/'PrivateAI-Android.apk'
            import shutil
            shutil.copyfile(update_apk, apk)
            with apk.open('rb') as source:
                checksum = hashlib.file_digest(source, 'sha256').hexdigest()
            artifact = {'size': apk.stat().st_size, 'sha256': checksum}
            manifest = {'version': version, 'changelog': 'AVD fixture', 'windows': artifact, 'android': artifact}
            # First serve a wrong digest. The same APK must pass after the manifest is corrected.
            pointer = root/'current.json'
            pointer.write_text(json.dumps({**manifest, 'android': {**artifact, 'sha256': '0'*64}}), 'utf8')
            os.environ['PRIVATEAI_RELEASE_DIR'] = str(root)
        initialize(); secret = secrets.token_hex(12)
        with database() as db:
            db.execute('INSERT INTO users(name,password) VALUES(?,?)', ('demo',passwords.hash(secret)))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port = sock.getsockname()[1]
        proc = subprocess.Popen([sys.executable,'-m','uvicorn','server.app:app','--port',str(port),'--log-level','error'])
        base = f'http://127.0.0.1:{port}'
        filename = f'PrivateAI-{uuid4().hex[:8]}.png'
        image_path = '/sdcard/Download/' + filename
        try:
            adb('shell','input','keyevent','KEYCODE_WAKEUP'); adb('shell','wm','dismiss-keyguard')
            locales = adb('shell','cmd','locale','get-app-locales','ai.privateai.mobile').decode()
            original_locale = re.search(r'\[([^\]]*)\]', locales).group(1)
            adb('shell','cmd','locale','set-app-locales','ai.privateai.mobile','--locales','en')
            adb('shell','am','start','-W','-n','ai.privateai.mobile/.ChatActivity'); find('Sign in'); find('Server address')
            adb('shell','cmd','locale','set-app-locales','ai.privateai.mobile','--locales','ru')
            adb('reverse',f'tcp:{port}',f'tcp:{port}')
            adb('shell','input','keyevent','KEYCODE_WAKEUP'); adb('shell','wm','dismiss-keyguard')
            adb('shell','am','start','-W','-n','ai.privateai.mobile/.ChatActivity')
            fill(0,base); fill(1,'demo'); fill(2,secret); tap(find('Войти'))
            find('Подключено'); tap(find('Настройки')); find('privateai-mock'); find('Температура')
            tap(find('Анимации:')); find('Анимации:'); tap(find('Готово'))
            tap(find('Новый'))
            find('Пока нет сообщений')
            if screenshot:
                Path(screenshot).with_name('android-new.png').write_bytes(adb('exec-out','screencap','-p'))
            adb('reverse','--remove',f'tcp:{port}')
            fill(0, 'RetryFixture'); tap(find('Отправить')); tap(find('Вернуть вопрос в черновик'))
            assert find(edit=0).get('text') == 'RetryFixture'
            adb('reverse',f'tcp:{port}',f'tcp:{port}')
            # Restoring a failed draft must not send another request on reconnect.
            with database() as db:
                assert not db.execute('SELECT 1 FROM chats').fetchone()
            tap(find('Новый'))
            if update_apk:
                def download():
                    tap(find('Настройки')); tap(find('Проверить обновление')); find('AVD fixture'); tap(find('Загрузить APK'))
                download()
                # A failed download leaves the release dialog open for retry.
                tap(find('Закрыть')); find('SHA-256 не совпал')
                pointer.write_text(json.dumps(manifest), 'utf8')
                download(); find('Установить проверенное обновление?'); tap(find('Отмена'))
                print('Android update: rejected wrong digest, accepted same-signer newer APK, installation cancelled')
                tap(find('Новый'))
            fill(0,'AndroidSmoke',replace=True); tap(find('Отправить')); find('Ответ сохранён')
            find('[Mock Inference]')
            with httpx.Client(base_url=base,trust_env=False) as client:
                token = client.post('/api/auth/login', json={'name':'demo','password':secret}).json()['access_token']
                client.headers['Authorization'] = 'Bearer ' + token
                chat = client.get('/api/chats').json()[0]
                assert client.get('/api/chats/'+chat['id']).json()[-1]['content'].endswith('AndroidSmoke')
            if screenshot:
                Path(screenshot).write_bytes(adb('exec-out','screencap','-p'))
            if vision:
                from PIL import Image
                local = Path(tmp)/filename
                Image.new('RGB',(120,80),'teal').save(local)
                adb('push',str(local),image_path)
                adb('shell','am','broadcast','-a','android.intent.action.MEDIA_SCANNER_SCAN_FILE','-d','file://'+image_path)
                fill(0,'Describe'); tap(find('Вложения')); tap(find('Фото')); tap(find('Show roots',picker=True)); tap(find('Downloads',picker=True))
                tap(find(filename,picker=True)); find('Изображение выбрано локально')
                tap(find('Отправить')); find('Передать снимок на анализ?'); find(base); tap(find('Анализировать'))
                find('120×80'); tap(find('Готово'))
                assert len(client_history(base,token)) == 1
                print('Android Vision: system picker, preview, consent, Mock size and unchanged history passed')
            adb('shell','am','force-stop','ai.privateai.mobile')
            adb('reverse','--remove',f'tcp:{port}')
            if upgrade_apk:
                adb('install','-r',str(upgrade_apk))
            adb('shell','am','start','-n','ai.privateai.mobile/.ChatActivity'); find('Офлайн · сохранённая история')
            tap(find('История')); tap(find('AndroidSmoke')); find('Офлайн · локальная копия'); find('[Mock Inference]')
            adb('reverse',f'tcp:{port}',f'tcp:{port}'); adb('shell','am','force-stop','ai.privateai.mobile')
            adb('shell','am','start','-n','ai.privateai.mobile/.ChatActivity'); find('История обновлена')
            tap(find('История')); fill(0,'Smoke'); tap(find('Изменить')); fill(0,'AndroidSmokeRenamed',replace=True); tap(find('Сохранить')); find('Название сохранено')
            assert client_history(base,token)[0]['title'].endswith('Renamed')
            tap(find('AndroidSmoke')); find('[Mock Inference]'); tap(find('История')); tap(find('Изменить'))
            tap(find('Удалить диалог')); tap(find('Отмена')); assert len(client_history(base,token)) == 1
            tap(find('Изменить')); tap(find('Удалить диалог')); tap(find('Удалить')); find('Диалог удалён')
            assert not client_history(base,token)
            adb('shell','input','keyevent','KEYCODE_BACK')
            if upgrade_apk:
                tap(find('Новый')); fill(0,'Variation'); tap(find('Отправить')); find('Ответ сохранён')
                tap(find('Другой ответ')); tap(find('Отмена')); assert len(client_history(base,token)) == 1
                tap(find('Другой ответ')); tap(find('Отправить')); find('Ответ сохранён')
                assert len(client_history(base,token)) == 2
            tap(find('Настройки')); tap(find('Выйти')); find('Вы вышли')
            print('Android: login, SSE, second device, Keystore restore, history and logout passed')
        finally:
            try:
                if 'original_locale' in locals():
                    args = ['--locales', original_locale] if original_locale else []
                    adb('shell','cmd','locale','set-app-locales','ai.privateai.mobile',*args)
                if vision: subprocess.run(['adb','-s',serial,'shell','rm','-f',image_path],timeout=10)
                subprocess.run(['adb','-s',serial,'reverse','--remove',f'tcp:{port}'],timeout=10)
            finally: proc.terminate(); proc.wait(10)


def client_history(base,token):
    with httpx.Client(base_url=base,trust_env=False,headers={'Authorization':'Bearer '+token}) as client:
        return client.get('/api/chats').raise_for_status().json()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('serial')
    parser.add_argument('--vision', action='store_true')
    parser.add_argument('--update-apk', type=Path, help='Debug APK 0.1.1 signed with the installed debug key')
    parser.add_argument('--upgrade-apk', type=Path, help='Install the new debug APK over a legacy client before offline restore')
    parser.add_argument('--screenshot', type=Path, help='Explicit output path for the chat screenshot')
    run(**vars(parser.parse_args()))
