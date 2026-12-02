"""Drive the real panel on one synthetic form and an isolated Mock API."""
import multiprocessing as mp
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from unittest.mock import patch
from uuid import uuid4

from cli.computer import panel
from server.store import database, digest, initialize


def run(dynamic=False, multi_window=False, local_engine=False):
    title = 'PrivateAI Route QA ' + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / 'value.txt'
        source = Path(tmp) / 'input.txt'
        os.environ.update(PRIVATEAI_DB=str(Path(tmp)/'db.sqlite3'), PRIVATEAI_ENV='development', PRIVATEAI_INFERENCE='mock')
        if local_engine:
            os.environ.update(PRIVATEAI_INFERENCE='llama.cpp', PRIVATEAI_ENGINE_URL='http://127.0.0.1:8080', PRIVATEAI_MODEL='chat')
            os.environ.pop('PRIVATEAI_DATABASE_URL_FILE',None); os.environ.pop('PRIVATEAI_DATABASE_URL',None)
        initialize(); token = secrets.token_urlsafe()
        with database() as db:
            db.execute("INSERT INTO users(id,name,password) VALUES(1,'demo','unused')")
            db.execute('INSERT INTO sessions(hash,owner,expires) VALUES(?,1,unixepoch()+180)', (digest(token),))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port = sock.getsockname()[1]
        server = subprocess.Popen([sys.executable,'-m','uvicorn','server.app:app','--port',str(port),'--log-level','error'])
        fixture = subprocess.Popen(['powershell.exe','-NoProfile','-STA','-Command', '''Add-Type -AssemblyName System.Windows.Forms
$f=New-Object Windows.Forms.Form; $f.Text=$env:QA_TITLE
$e=New-Object Windows.Forms.TextBox; $e.AccessibleName='Input'; $f.Controls.Add($e)
$e.Add_TextChanged({[IO.File]::WriteAllText($env:QA_INPUT,$e.Text)})
$b=New-Object Windows.Forms.Button; $b.Text='Apply'; $b.Top=50; $f.Controls.Add($b)
$b.Add_Click({[IO.File]::WriteAllText($env:QA_MARKER,$e.Text)})
[void]$f.ShowDialog()'''],env={**os.environ,'QA_TITLE':title,'QA_MARKER':str(marker),'QA_INPUT':str(source)})
        second = None
        if multi_window:
            second = subprocess.Popen(['powershell.exe','-NoProfile','-STA','-Command','''Add-Type -AssemblyName System.Windows.Forms
$f=New-Object Windows.Forms.Form; $f.Text=$env:QA_TITLE
$b=New-Object Windows.Forms.Button; $b.Text='Commit'; $f.Controls.Add($b)
$b.Add_Click({[IO.File]::WriteAllText($env:QA_MARKER,[IO.File]::ReadAllText($env:QA_INPUT))})
[void]$f.ShowDialog()'''],env={**os.environ,'QA_TITLE':title+' second','QA_MARKER':str(marker),'QA_INPUT':str(source)})
        root = tk.Tk(); stage = 0; failures = []; deadline = time.monotonic()+(150 if local_engine else 45)
        checked_pause = False
        def widgets(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from widgets(widget)
        def drive():
            nonlocal stage, checked_pause
            try:
                if time.monotonic()>deadline: raise TimeoutError(f'panel stage {stage}')
                all_widgets = list(widgets(root))
                windows, elements = [w for w in all_widgets if isinstance(w,ttk.Combobox)]
                buttons = {w.cget('text'):w for w in all_widgets if isinstance(w,ttk.Button)}
                if stage == 0:
                    if local_engine and not checked_pause and 'Пауза' in buttons:
                        buttons['Пауза'].invoke()
                        assert buttons['Пауза'].cget('text') == 'Продолжить'
                        buttons['Пауза'].invoke(); checked_pause = True
                    if not windows.winfo_viewable(): buttons['Управление'].invoke()
                    for i,label in enumerate(windows.cget('values')):
                        if (title+' second' if multi_window else title) in label:
                            windows.current(i); windows.event_generate('<<ComboboxSelected>>'); stage=1; break
                    else: buttons['Окна'].invoke()
                elif stage == 1 and multi_window and any('Button · Commit' in s for s in elements.cget('values')):
                    entry = next(w for w in all_widgets if type(w) is ttk.Entry)
                    elements.current(next(i for i,s in enumerate(elements.cget('values')) if 'Button · Commit' in s))
                    entry.insert(0,'Invoke the selected Commit button once' if local_engine else 'Подтвердить'); buttons['+ Шаг'].invoke()
                    windows.current(next(i for i,s in enumerate(windows.cget('values')) if s.startswith(title+' ·')))
                    windows.event_generate('<<ComboboxSelected>>'); stage=4
                elif stage == 4 and any('Edit · Input' in s for s in elements.cget('values')):
                    entry = next(w for w in all_widgets if type(w) is ttk.Entry)
                    elements.current(next(i for i,s in enumerate(elements.cget('values')) if 'Edit · Input' in s))
                    entry.delete(0,'end'); entry.insert(0,'Fill the selected text box with exactly RouteValue' if local_engine else 'RouteValue'); buttons['+ Шаг'].invoke()
                    entry.delete(0,'end'); entry.insert(0,'First fill Input with RouteValue, then invoke Commit in the second window.' if local_engine else 'Заполнить первое окно и подтвердить во втором')
                    buttons['По цели'].invoke(); stage=2
                elif stage == 1 and not multi_window and len(elements.cget('values')) >= 2:
                    entry = next(w for w in all_widgets if type(w) is ttk.Entry)
                    grants = [('Edit · Input','RouteValue'),('Button · Apply','Подтвердить')]
                    for label,goal in (reversed(grants) if dynamic else grants):
                        index = next(i for i,s in enumerate(elements.cget('values')) if label in s)
                        elements.current(index); entry.delete(0,'end'); entry.insert(0,goal); buttons['+ Шаг'].invoke()
                    if dynamic: entry.delete(0,'end'); entry.insert(0,'Заполнить и подтвердить форму')
                    buttons['По цели' if dynamic else 'Запустить маршрут'].invoke(); stage=2
                elif stage == 2 and any(('Проверено: 2' if dynamic else 'Маршрут завершён: 2') in str(w.cget('text')) for w in all_widgets if isinstance(w,ttk.Label)):
                    assert marker.read_text('utf-8-sig') == 'RouteValue'
                    if '--screenshot' in sys.argv:
                        from PIL import ImageGrab
                        root.update_idletasks()
                        image = ImageGrab.grab(window=root.winfo_id())
                        image.save('docs/screenshots/redesign/computer-center.png')
                        buttons['Свернуть'].invoke(); root.update_idletasks()
                        assert not windows.winfo_viewable() and buttons['Стоп'].winfo_viewable()
                        ImageGrab.grab(window=root.winfo_id()).save('docs/screenshots/redesign/computer-after.png')
                    stage=3; buttons['Стоп'].invoke(); return
                root.after(100,drive)
            except Exception as exc:
                failures.append(exc); root.destroy()
        try:
            with patch.object(tk,'Tk',return_value=root), patch.object(messagebox,'askyesno',return_value=True):
                root.after(200,drive); panel(f'http://127.0.0.1:{port}',token)
            if failures: raise failures[0]
            assert stage == 3
            print('Panel ->',os.environ['PRIVATEAI_INFERENCE'],'-> fill -> readback -> invoke -> verified marker -> report passed')
        finally:
            if second: second.terminate(); second.wait(5)
            fixture.terminate(); fixture.wait(5); server.terminate(); server.wait(5)


if __name__ == '__main__':
    mp.freeze_support(); run('--dynamic' in sys.argv or '--multi-window' in sys.argv, '--multi-window' in sys.argv, '--local-engine' in sys.argv)
