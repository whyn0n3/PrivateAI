import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from shared.release import NAMES, VERSION, Release
from cli.language import text as tr


def version_tuple(value):
    return tuple(int(n) for n in value.split('.'))


def update(client, *, confirm, show):
    response = client.get('/api/updates/latest')
    if response.status_code == 404: show(tr('Для этого сервера нет опубликованного выпуска.','No release published on this server.')); return
    release = Release.model_validate_json(response.raise_for_status().content)
    show(tr(f'Установлено: {VERSION}. Доступно: {release.version}', f'Installed: {VERSION}. Available: {release.version}') + '\n' + release.changelog)
    if version_tuple(release.version) <= version_tuple(VERSION): return
    if os.name != 'nt' or not getattr(sys,'frozen',False):
        show(tr('Автоматическая замена доступна для подписанного Windows EXE.','Automatic replacement requires a signed Windows EXE.')); return
    if not confirm(tr(f'Загрузить {release.windows.size} байт и обновить после выхода?', f'Download {release.windows.size} bytes and update after exit?')): return
    target=Path(sys.executable).resolve()
    # Temp, target and backup on the same filesystem for atomic File.Replace.
    with tempfile.NamedTemporaryFile(prefix='.privateai-',suffix='.exe',dir=target.parent,delete=False) as stream:
        staged=Path(stream.name)
    handed_off=False
    try:
        written=0; checksum=hashlib.sha256()
        with client.stream('GET',f'/api/updates/{release.version}/windows') as response, staged.open('wb') as stream:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                written+=len(chunk)
                if written>release.windows.size: raise ValueError(tr('Превышен размер обновления','Update exceeds declared size'))
                stream.write(chunk); checksum.update(chunk)
        if written!=release.windows.size or checksum.hexdigest()!=release.windows.sha256:
            raise ValueError(tr('Файл обновления не прошёл проверку SHA-256','Update failed SHA-256 verification'))
        # The PyInstaller bootloader can keep the EXE locked briefly after its Python child exits.
        helper=Path(__file__).with_name('replace.ps1').read_bytes()
        with tempfile.NamedTemporaryFile(prefix='.privateai-',suffix='.ps1',dir=target.parent,delete=False) as script:
            script.write(helper); script_path=Path(script.name)
        shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            process=subprocess.Popen([str(shell),'-NoProfile','-NonInteractive','-File',str(script_path),
                '-Target',str(target),'-Staged',str(staged),'-Hash',release.windows.sha256,
                '-Version',release.version,'-ParentId',str(os.getpid())],
                stdin=subprocess.DEVNULL)
            handed_off=True
        except OSError:
            script_path.unlink(missing_ok=True); raise
        show(tr(f'Проверка подписи и замена: PID {process.pid}. При отказе исходный EXE останется на месте.', f'Verification and replacement: PID {process.pid}. A rejected update leaves the original EXE in place.'))
    finally:
        if not handed_off: staged.unlink(missing_ok=True)
