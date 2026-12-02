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


def run(dynamic=False):
    title = 'PrivateAI Route QA ' + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / 'value.txt'
        os.environ.update(PRIVATEAI_DB=str(Path(tmp)/'db.sqlite3'), PRIVATEAI_ENV='development', PRIVATEAI_INFERENCE='mock')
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
$b=New-Object Windows.Forms.Button; $b.Text='Apply'; $b.Top=50; $f.Controls.Add($b)
$b.Add_Click({[IO.File]::WriteAllText($env:QA_MARKER,$e.Text)})
[void]$f.ShowDialog()'''],env={**os.environ,'QA_TITLE':title,'QA_MARKER':str(marker)})
        root = tk.Tk(); stage = 0; failures = []; deadline = time.monotonic()+45
        def widgets(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from widgets(widget)
        def drive():
            nonlocal stage
            try:
                if time.monotonic()>deadline: raise TimeoutError(f'panel stage {stage}')
                all_widgets = list(widgets(root))
                windows, elements = [w for w in all_widgets if isinstance(w,ttk.Combobox)]
                buttons = {w.cget('text'):w for w in all_widgets if isinstance(w,ttk.Button)}
                if stage == 0:
                    for i,label in enumerate(windows.cget('values')):
                        if title in label:
                            windows.current(i); windows.event_generate('<<ComboboxSelected>>'); stage=1; break
                    else: buttons['Окна'].invoke()
                elif stage == 1 and len(elements.cget('values')) >= 2:
                    entry = next(w for w in all_widgets if type(w) is ttk.Entry)
                    grants = [('Edit · Input','RouteValue'),('Button · Apply','Подтвердить')]
                    for label,goal in (reversed(grants) if dynamic else grants):
                        index = next(i for i,s in enumerate(elements.cget('values')) if label in s)
                        elements.current(index); entry.delete(0,'end'); entry.insert(0,goal); buttons['+ Шаг'].invoke()
                    if dynamic: entry.delete(0,'end'); entry.insert(0,'Заполнить и подтвердить форму')
                    buttons['По цели' if dynamic else 'Запустить маршрут'].invoke(); stage=2
                elif stage == 2 and any(('Проверено: 2' if dynamic else 'Маршрут завершён: 2') in str(w.cget('text')) for w in all_widgets if isinstance(w,ttk.Label)):
                    assert marker.read_text('utf-8-sig') == 'RouteValue'; stage=3; buttons['Стоп'].invoke(); return
                root.after(100,drive)
            except Exception as exc:
                failures.append(exc); root.destroy()
        try:
            with patch.object(tk,'Tk',return_value=root), patch.object(messagebox,'askyesno',return_value=True):
                root.after(200,drive); panel(f'http://127.0.0.1:{port}',token)
            if failures: raise failures[0]
            assert stage == 3
            print('Panel -> Mock API -> fill -> readback -> invoke -> verified marker -> report passed')
        finally:
            fixture.terminate(); fixture.wait(5); server.terminate(); server.wait(5)


if __name__ == '__main__':
    mp.freeze_support(); run('--dynamic' in sys.argv)
