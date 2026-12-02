"""Interactive local file operations. No shell or model-selected filesystem paths."""
import os
from pathlib import Path
from cli.language import text as tr
import tempfile
from collections.abc import Callable
from uuid import uuid4
import re

from cli.project import location, read_bytes, workspace_root


def operate(root: Path, action: str, name: str, destination: str | None,
            confirm: Callable[[str], bool]) -> str:
    root = workspace_root(root)
    if action == 'mkdir':
        if destination is not None: raise ValueError(tr('mkdir не принимает путь назначения', 'mkdir takes no destination'))
        # Reuse validation of every parent component, including junctions. One directory per approval.
        component = Path(name)
        if (not component.name or component.name in ('.','..') or component.is_reserved()
                or not re.fullmatch(r'[\w-]+(?:\.[\w-]+)*',component.name)):
            raise ValueError(tr('Некорректное имя каталога', 'Invalid directory name'))
        directory = location(root, name + '.txt').with_suffix('')
        if directory.exists() or directory.is_symlink() or directory.is_junction():
            raise FileExistsError(directory)
        if confirm(f'mkdir: {directory}'):
            location(root, name+'.txt'); directory.mkdir(); return str(directory)
        return tr('Отменено', 'Cancelled')
    if action not in ('copy','move','delete'):
        raise ValueError(tr('Неизвестная операция', 'Unknown operation'))
    src = location(root,name)
    original = read_bytes(src)
    if original is None: raise FileNotFoundError(src)
    original.decode('utf8')
    if action == 'delete':
        if destination: raise ValueError(tr('Удаление не принимает путь назначения', 'Delete takes no destination'))
        dst = src.with_name('.'+src.name+'.'+uuid4().hex+'.privateai-bak')
    else:
        if destination is None: raise ValueError(tr('Укажите новый файл назначения', 'Specify a new destination file'))
        dst = location(root,destination)
    if src == dst or dst.exists(): raise FileExistsError(dst)
    if not confirm(f'{action}: {src} → {dst} ({len(original)} байт)'): return tr('Отменено', 'Cancelled')
    if read_bytes(location(root,name)) != original: raise ValueError(tr('Исходный файл изменился', 'Source file changed'))
    if destination is not None: location(root,destination)
    if action == 'copy':
        with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as staged:
            temp = Path(staged.name)
        try:
            temp.write_bytes(original); os.link(temp,dst)
        finally: temp.unlink(missing_ok=True)
    else:
        # Windows rename never overwrites. Elsewhere use exclusive linking before unlinking.
        if os.name == 'nt': src.rename(dst)
        else:
            os.link(src,dst)
            if not src.samefile(dst): raise ValueError(tr('Исходный файл изменился', 'Source file changed'))
            src.unlink()
    return str(dst)
