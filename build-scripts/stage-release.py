"""Operator-side packaging, run on a verified signed release directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from contextlib import closing
import sqlite3


def stage(version, source, root):
    if not re.fullmatch(r'(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){2}',version):
        raise ValueError('Требуется версия X.Y.Z')
    root.mkdir(parents=True,exist_ok=True)
    target=root/version
    sums={}
    for line in (source/'SHA256SUMS').read_text('ascii').splitlines():
        checksum,name=line.split()
        if name in sums or not re.fullmatch('[0-9a-fA-F]{64}', checksum):
            raise ValueError('Некорректная или повторная запись SHA256SUMS')
        sums[name]=checksum.lower()
    if set(sums) != {'PrivateAI-Android.apk', 'PrivateAI-Windows-x64.exe'}:
        raise ValueError('Требуются суммы ровно двух артефактов выпуска')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)/version; folder.mkdir()
        manifest={'version':version,'changelog':(source/'CHANGELOG.md').read_text('utf8')[:32768]}
        for platform,name in [('android','PrivateAI-Android.apk'),('windows','PrivateAI-Windows-x64.exe')]:
            artifact=folder/name; shutil.copyfile(source/name,artifact)
            with artifact.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
            size=artifact.stat().st_size
            if digest!=sums.get(name) or not 0<size<=512*1024*1024: raise ValueError('Неверный файл: '+name)
            manifest[platform]={'sha256':digest,'size':size}
        raw=json.dumps(manifest,ensure_ascii=False).encode('utf8')
        if len(raw)>65536: raise ValueError('Сократите заметки выпуска')
        pointer=Path(tmp)/'current.json'; pointer.write_bytes(raw)
        # Serialize pointer changes across operators. OS releases the lock on process exit.
        with closing(sqlite3.connect(root/'.publication.lock', timeout=30)) as lock:
            lock.execute('BEGIN EXCLUSIVE')
            current = root/'current.json'
            if current.exists():
                published = json.loads(current.read_bytes())['version']
                if tuple(map(int,published.split('.'))) > tuple(map(int,version.split('.'))):
                    raise ValueError('Более новый выпуск уже опубликован')
                if published == version and current.read_bytes() != raw:
                    raise FileExistsError('Манифест опубликованной версии отличается')
            if target.exists():
                # Retry after a crash after rename but before publishing the pointer.
                for platform,name in [('android','PrivateAI-Android.apk'),('windows','PrivateAI-Windows-x64.exe')]:
                    with (target/name).open('rb') as stream:
                        if hashlib.file_digest(stream,'sha256').hexdigest() != manifest[platform]['sha256']:
                            raise FileExistsError('Версия уже содержит другие файлы')
            else:
                folder.rename(target)
            os.replace(pointer,current)


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('version'); p.add_argument('source',type=Path); p.add_argument('destination',type=Path)
    args=p.parse_args(); stage(args.version,args.source,args.destination)
