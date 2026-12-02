"""Exercise real UIA on a private Windows Forms fixture, never other windows."""
import ctypes
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from cli.computer import worker


def call(op, args):
    context = mp.get_context('spawn')
    receiver, sender = context.Pipe(False)
    process = context.Process(target=worker, args=(sender, op, args))
    process.start(); sender.close()
    try:
        assert receiver.poll(12), f'{op}: timed out'
        ok, result = receiver.recv()
        assert ok, result
        return result
    finally:
        receiver.close(); process.join(1)
        if process.is_alive(): process.terminate(); process.join(2)


def run():
    title = 'PrivateAI QA ' + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / 'result.txt'
        script = '''Add-Type -AssemblyName System.Windows.Forms
$f=New-Object Windows.Forms.Form
$f.Text=$env:PRIVATEAI_QA_TITLE
$t=New-Object Windows.Forms.TextBox
$t.AccessibleName='Input'; $f.Controls.Add($t)
$b=New-Object Windows.Forms.Button
$b.Text='Apply'; $b.Top=50; $f.Controls.Add($b)
$b.Add_Click({[IO.File]::WriteAllText($env:PRIVATEAI_QA_MARKER,$t.Text)})
[void]$f.ShowDialog()'''
        fixture = subprocess.Popen(['powershell.exe','-NoProfile','-STA','-Command',script],
                                   env={**os.environ,'PRIVATEAI_QA_TITLE':title,'PRIVATEAI_QA_MARKER':str(marker)})
        try:
            user32 = ctypes.windll.user32
            deadline = time.monotonic()+10
            while not (hwnd := user32.FindWindowW(None,title)) and time.monotonic()<deadline:
                time.sleep(.1)
            assert hwnd, 'Test form did not open'
            args = [hwnd, fixture.pid]
            items = call('inspect', args)
            entry = next(item for item in items if item[1]=='Edit')
            button = next(item for item in items if item[1:3]==('Button','Apply'))
            call('fill', [*args, entry, 'Проверка UIA'])
            call('invoke', [*args, button, ''])
            assert marker.read_text('utf-8-sig') == 'Проверка UIA'
            call('keyboard', [*args, entry, 'Второй ввод'])
            call('mouse', [*args, button, ''])
            assert marker.read_text('utf-8-sig') == 'Второй ввод'
            try: call('close', [*args, title+' stale'])
            except AssertionError: assert user32.IsWindow(hwnd)
            else: raise AssertionError('Accepted stale window title')
            call('maximize',[*args,title]); assert user32.IsZoomed(hwnd)
            call('minimize',[*args,title]); assert user32.IsIconic(hwnd)
            call('restore',[*args,title]); assert not user32.IsIconic(hwnd)
            call('close',[*args,title]); fixture.wait(8)
            print('UIA and native mouse/keyboard messages: verified both results')
        finally:
            fixture.terminate(); fixture.wait(5)


if __name__ == '__main__':
    run()
