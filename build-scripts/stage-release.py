"""Operator-side packaging, run on a verified signed release directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


def stage(version, source, root):
    if not re.fullmatch(r'(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})',version):
        raise ValueError('Требуется версия X.Y.Z')
    root.mkdir(parents=True,exist_ok=True)
    target=root/version
    if target.exists(): raise FileExistsError(target)
    sums={}
    for line in (source/'SHA256SUMS').read_text('ascii').splitlines():
        checksum,name=line.split()
        sums[name]=checksum.lower()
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
        folder.rename(target); os.replace(pointer,root/'current.json')


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('version'); p.add_argument('source',type=Path); p.add_argument('destination',type=Path)
    args=p.parse_args(); stage(args.version,args.source,args.destination)
