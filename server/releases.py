"""Read-only distribution: only operator-published files, no GitHub credential on clients."""
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from shared.release import NAMES, Platform, Release
from .access import User

router = APIRouter()


def current():
    directory = os.getenv('PRIVATEAI_RELEASE_DIR')
    if not directory: raise HTTPException(404,'Выпуск не опубликован')
    root = Path(directory)
    try:
        with (root/'current.json').open('rb') as source: raw = source.read(65537)
        if len(raw)>65536: raise ValueError('size')
        return root,Release.model_validate_json(raw)
    except FileNotFoundError: raise HTTPException(404,'Выпуск не опубликован') from None
    except (ValueError,OSError): raise HTTPException(503,'Выпуск недоступен') from None


@router.get('/api/updates/latest', response_model=Release)
def latest(user: User):
    return current()[1]


@router.get('/api/updates/{version}/{platform}')
def download(version: str, platform: Platform, user: User):
    root, release = current()
    if version != release.version: raise HTTPException(404)
    path = root/release.version/NAMES[platform]
    if not path.is_file() or path.stat().st_size != getattr(release,platform).size:
        raise HTTPException(503,'Некорректный файл релиза')
    return FileResponse(path,filename=NAMES[platform],media_type='application/octet-stream',headers={'Cache-Control':'private, no-store'})
