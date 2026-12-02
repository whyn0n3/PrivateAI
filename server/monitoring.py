import csv
import io
import shutil
import subprocess
import threading
import time
import os
from collections import deque
from pathlib import Path

import psutil
from pydantic import BaseModel, ConfigDict

from fastapi import APIRouter, HTTPException, Request

from .access import Token, administrator
from .store import database
from . import backup_status

router = APIRouter()


@router.get('/api/admin/backup')
def last_backup(token: Token):
    with database() as db:
        administrator(db, token)
    try:
        return {'latest': backup_status.latest()}
    except (OSError, ValueError) as exc:
        raise HTTPException(503, 'Не удалось прочитать отметку резервного копирования') from exc


@router.get('/api/admin/model')
async def model_state(request: Request, token: Token):
    with database() as db:
        administrator(db, token)
    engine = request.app.state.engine
    return {'model': engine.model, 'residency': await engine.residency(), 'accepting':request.app.state.queue.accepting}


class AdmissionChange(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    accepting: bool
    model: str


@router.put('/api/admin/model/admission')
async def set_admission(data: AdmissionChange, request: Request, token: Token):
    with database() as db:
        administrator(db, token)
    if data.model != request.app.state.engine.model:
        raise HTTPException(409, 'Модель изменилась; обновите обзор')
    request.app.state.queue.accepting = data.accepting
    return {'accepting':data.accepting}


_lock = threading.Lock()
_cached = None
_gpu_history: deque[dict] = deque(maxlen=120)
_until = 0.0
_system_lock = threading.Lock()


def sample_gpu():
    executable = shutil.which('nvidia-smi')
    if executable:
        try:
            result = subprocess.run([executable, '--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total',
                                     '--format=csv,noheader,nounits'], timeout=3, check=True, capture_output=True, text=True)
            rows = []
            for name, temp, load, used, total in csv.reader(io.StringIO(result.stdout), skipinitialspace=True):
                def number(value):
                    return int(value) if value.strip().isdigit() else None
                rows.append({'name': name, 'temperature_c': number(temp), 'utilization_pct': number(load),
                             'memory_used_mib': number(used), 'memory_total_mib': number(total)})
            if rows:
                return {'available': True, 'sampled_at': int(time.time()), 'gpus': rows}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return {'available': False, 'sampled_at': int(time.time()), 'gpus': []}


@router.get('/api/admin/gpu')
def gpu(token: Token):
    with database() as db:
        administrator(db, token)
    global _cached, _until
    with _lock:
        if _cached is None or time.monotonic() >= _until:
            _cached = sample_gpu()
            _until = time.monotonic() + 5
            if _cached['available']:
                _gpu_history.append({'time':_cached['sampled_at'], 'gpus':_cached['gpus']})
        return {**_cached, 'history':list(_gpu_history)}


@router.get('/api/admin/system')
def system_samples(token: Token):
    with _system_lock, database() as db:
        administrator(db, token)
        now = int(time.time())
        last = db.execute('SELECT MAX(time) FROM system_samples').fetchone()[0]
        if last is None or now - last >= 5:
            volume = Path(os.getenv('PRIVATEAI_DB', 'privateai.sqlite3')).resolve().parent
            disk = shutil.disk_usage(volume)
            ram = psutil.virtual_memory()
            db.execute('INSERT INTO system_samples(time,cpu,ram,ram_available,ram_total,disk_free,disk_total) '
                       'VALUES(?,?,?,?,?,?,?) ON CONFLICT(time) DO NOTHING',
                       (now, psutil.cpu_percent(interval=.1), ram.percent, ram.available, ram.total,
                        disk.free, disk.total))
            db.execute('DELETE FROM system_samples WHERE time < '
                       '(SELECT time FROM system_samples ORDER BY time DESC LIMIT 1 OFFSET 119)')
        return {'samples': [dict(row) for row in db.execute('SELECT * FROM system_samples ORDER BY time')]}
