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

from cli.computer import monitor_bounds, worker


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
    displays = monitor_bounds()
    assert displays and all(r > l and b > t for l,t,r,b in displays)
    title = 'PrivateAI QA ' + uuid4().hex
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / 'result.txt'
        script = '''Add-Type -AssemblyName System.Windows.Forms
$f=New-Object Windows.Forms.Form
$f.Text=$env:PRIVATEAI_QA_TITLE
$t=New-Object Windows.Forms.TextBox
$t.AccessibleName='Input'; $f.Controls.Add($t)
$t.Add_MouseMove({[IO.File]::AppendAllText($env:PRIVATEAI_QA_MARKER+'.gestures',"move:$($_.X);")})
$t.Add_MouseWheel({[IO.File]::AppendAllText($env:PRIVATEAI_QA_MARKER+'.gestures',"wheel:$($_.Delta);")})
$t.Add_MouseDoubleClick({[IO.File]::AppendAllText($env:PRIVATEAI_QA_MARKER+'.gestures','double;')})
$t.Add_MouseDown({if($_.Button -eq 'Right'){[IO.File]::AppendAllText($env:PRIVATEAI_QA_MARKER+'.gestures','right;')}})
$t.ContextMenuStrip=New-Object Windows.Forms.ContextMenuStrip
$b=New-Object Windows.Forms.Button
$b.Text='Apply'; $b.Top=50; $f.Controls.Add($b)
$b.Add_Click({[IO.File]::WriteAllText($env:PRIVATEAI_QA_MARKER,$t.Text)
if (-not $f.Controls.ContainsKey('Later')) { $next=New-Object Windows.Forms.Button; $next.Name='Later'; $next.Text='Later'; $next.Top=95; $f.Controls.Add($next) }})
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
            later = next(row for row in call('discover',args) if row[2]=='Later' and row[0] not in {old[0] for old in items})
            call('drag-to',[*args,entry,later])
            assert marker.read_text('utf-8-sig') == 'Проверка UIA'
            call('keyboard', [*args, entry, 'Второй ввод'])
            for op in ('home','end','select-all'): call(op,[*args,entry,''])
            call('mouse', [*args, button, ''])
            assert marker.read_text('utf-8-sig') == 'Второй ввод'
            for gesture in ('scroll-up','scroll-down','double-click','drag','right-click'):
                call(gesture,[*args,entry,''])
            recorded = Path(str(marker)+'.gestures').read_text('utf-8-sig')
            assert all(s in recorded for s in ('wheel:120;', 'wheel:-120;', 'move:', 'double;', 'right;')), recorded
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
